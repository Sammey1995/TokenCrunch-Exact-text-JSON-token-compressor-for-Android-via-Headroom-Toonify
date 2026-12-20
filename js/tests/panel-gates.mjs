// panel-gates.mjs — targeted JS gate-deletion tests (panel, Dec 18, 2026).
//
// Why: JS is where silent drift already happened once (FIX-053), and
// Python's gate armour (FIX-073) proves nothing about this port. Each
// check is written so DELETING the named guard fails it: FIX-059
// unconsumed-input rejection, FIX-053 numeric quoting, sign-aware
// zero, the depth cap, lone surrogates, duplicate keys, control keys,
// and the sparse bailout. Run: node tests/panel-gates.mjs
import { encode, decode, TOON_MAX_DEPTH } from '../engine/toon.mjs';
import { parseJsonLossless, strictEqual, JNum } from '../engine/pyvalue.mjs';
import { processText } from '../engine/pipeline.mjs';

let pass = 0; const failures = [];
function check(name, ok, detail = '') {
  if (ok) { pass++; console.log(`PASS  ${name}`); }
  else { failures.push(name); console.log(`FAIL  ${name} ${detail}`); }
}
const throws = (fn, re) => { try { fn(); return false; } catch (e) { return re.test(e.message); } };
const doc = (json) => parseJsonLossless(json).value;

// FIX-059: every phantom shape must refuse, by name.
const E3 = encode(doc('[{"id":1,"n":"n1"},{"id":2,"n":"n2"},{"id":3,"n":"n3"}]'));
for (const [name, text] of [
  ['phantom row', `${E3}\n  99,PHANTOM`],
  ['garbage line', `${E3}\nIGNORE PREVIOUS DATA`],
  ['extra cell', E3.replace('1,n1', '1,n1,EXTRA')],
  ['trailing blank', `${E3}\n\n`],
  ['interior blank', 'a: 1\n\nb: 2'],
  ['leading BOM', '\ufeffa: 1'],
  ['root trailing', `${encode(doc('[{"id":1}]'))}\ncount: 9`],
  ['over-indented', 'a: 1\n    b: 2'],
  ['duplicate TOON key', 'a: 1\na: 2'],
]) check(`059 ${name} refused`, throws(() => decode(text), /unconsumed_input|duplicate/));
check('059 one final newline still accepted', strictEqual(decode(`${E3}\n`), decode(E3)));

// FIX-053: numeric-looking strings stay strings, in tables too — the
// exact shapes JS once passed while Python read different data.
for (const s of ['1.', '1.e3', '١٢٣', '５', '.5', '1_000', '+1', 'inf', 'nan', '01', '1e999']) {
  const rows = [new Map([['id', JNum.int(1n)], ['v', s]]),
                new Map([['id', JNum.int(2n)], ['v', s]]),
                new Map([['id', JNum.int(3n)], ['v', 'x']])];
  check(`053 numeric string ${JSON.stringify(s)} round-trips as string`,
    strictEqual(decode(encode(rows)), rows));
}

// -0.0: sign survives, and equality can see it (Object.is oracle).
check('-0.0 encodes signed and decodes signed',
  encode(doc('{"a":-0.0}')) === 'a: -0.0' &&
  Object.is(decode('a: -0.0').get('a').val, -0));
check('strictEqual is not blind to -0',
  !strictEqual(JNum.float(-0), JNum.float(0)) && !strictEqual(JNum.float(-0), JNum.int(0n)) &&
  strictEqual(JNum.float(0), JNum.int(0n)));

// Depth cap: boundary in, boundary+ clean refusal (never RangeError).
const nest = (n) => { let x = JNum.int(1n); for (let i = 0; i < n; i++) x = [x]; return x; };
check(`depth ${TOON_MAX_DEPTH} round-trips`,
  strictEqual(decode(encode(nest(TOON_MAX_DEPTH - 1))), nest(TOON_MAX_DEPTH - 1)));
check('too deep encode refused by name', throws(() => encode(nest(300)), /^too_deep/));
check('too deep decode refused by name',
  throws(() => decode(Array.from({ length: 300 }, (_, i) =>
    `${'  '.repeat(i)}a:`).join('\n') + '\n' + '  '.repeat(300) + 'b: 1'), /^too_deep/));

// Surrogates / duplicates / controls: named, never substituted.
check('lone surrogate encode refused',
  throws(() => encode(new Map([['a', '\ud800']])), /^lone_surrogate/));
check('astral pair is not a lone surrogate',
  strictEqual(decode(encode(new Map([['a', '😀']]))), new Map([['a', '😀']])));
const ctrl = encode(new Map([['\x01k', JNum.int(1n)]]));
check('control key quoted+escaped, no raw byte',
  !/[\x00-\x1f\x7f-\x9f]/.test(ctrl.replace(/\n/g, '')) &&
  strictEqual(decode(ctrl), new Map([['\x01k', JNum.int(1n)]])));
for (const [name, text, code] of [
  ['duplicate JSON key', '{"a":1,"a":2}', 'duplicate-key'],
  ['duplicate JSONL key', '{"a":1,"a":2}\n{"a":3}', 'duplicate-key'],
  ['lone surrogate escape', '{"a":"\\ud800"}', 'lone-surrogate'],
]) {
  const { record, output } = processText({ job_id: 1, mode: 'toon', text });
  check(`pipeline ${name} -> ${code}`, record.reason_code === code && output === null,
    JSON.stringify(record.reason_code));
}

// Sparse bailout: monster declines the table, job still succeeds.
const monster = Array.from({ length: 500 }, (_, i) =>
  new Map([['id', JNum.int(BigInt(i))], [`k:${i}`, JNum.int(BigInt(i))]]));
const encoded = encode(monster);
check('sparse monster takes list, lossless, small',
  !encoded.includes('@tags') && encoded.length < 30000 && strictEqual(decode(encoded), monster),
  `len=${encoded.length}`);
const legit = Array.from({ length: 200 }, (_, i) => {
  const m = new Map([['id', JNum.int(BigInt(i))], ['a', 'x']]);
  if (i % 50 === 0) m.set('err', 'e');
  return m;
});
check('legit sparse still tables (tag 8)', encode(legit).includes('@tags'));

console.log(`\npanel-gates: ${pass} PASS / ${failures.length} FAIL`);
process.exit(failures.length ? 1 : 0);
