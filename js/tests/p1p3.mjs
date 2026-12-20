// P1-P3 JS regressions (Dec 19, 2026) — twin of python/test_p1p3.
// Why: parity drift is the historical failure; Python proof alone
// proves nothing about this port.
import { encode, decode } from '../engine/toon.mjs';
import { parseJsonLossless, strictEqual } from '../engine/pyvalue.mjs';
import { processText } from '../engine/pipeline.mjs';
import { countTokens } from '../engine/counter.mjs';
import { spawnSync } from 'node:child_process';
let P=0,F=0;
const check=(n,ok,d='')=>{ if(ok){P++;console.log(`PASS ${n}`)} else {F++;console.log(`FAIL ${n} ${d}`)} };
const throws=(fn,re)=>{ try{fn();return false}catch(e){return re.test(e.message)} };
const doc=j=>parseJsonLossless(j).value;
for (const j of ['{"x[2]":{"a":1,"b":2}}','{"x[2]":[{"a":1},{"a":2}]}','{"[2]":{"a":1}}',
  '{"x[2]{id}":{"a":1}}','{"x[2|]":{"a":1}}','{"o":{"x[2]":{"a":1,"b":2}}}']) {
  check(`0518 ${j.slice(0,18)}`, strictEqual(decode(encode(doc(j))), doc(j)), encode(doc(j)));
}
check('0518 plain stays', encode(doc('{"x[2]y":{"a":1}}')).startsWith('x[2]y:'));
const s=encode(doc('{"rows":[{"id":2,"name":"Bob, B"}]}'));
check('0186 trunc', throws(()=>decode(s.slice(0,s.lastIndexOf('"'))),/unterminated_quote/));
const rows=Array.from({length:12},(_,i)=>({a:{k:1},b:i}));
const v2=encode(doc(JSON.stringify({r:rows})));
check('0194 v2 shape', v2.includes('@tags'), v2.slice(0,120));
check('0194 dup cell', throws(()=>decode(v2.replace('1}",0','1, ""k"": 2}",0')),/duplicate/));
check('0194 1e999', throws(()=>decode(v2.replace(': 1}',': 1e999}')),/overflows/));
check('0212 scalar', throws(()=>encode(doc('123')),/root_scalar/));
check('0212 null', throws(()=>encode(null),/root_scalar/));
check('0309 counter', countTokens('literal <|endoftext|> <|fim_prefix|> text')>3);
for (const t of ['123','"a: b"','null','true']) {
  const {record}=processText({job_id:1,mode:'toon',text:t});
  check(`0212 app ${t}`, record.status==='NO-GAIN' && /scalar/.test(record.reason), JSON.stringify(record).slice(0,160));
}
check('0227 long int', processText({job_id:1,mode:'toon',text:'{"a":'+'1'.repeat(5000)+'}'}).record.reason_code==='integer-too-long');
const big=JSON.stringify({'x[2]':Array.from({length:30},(_,i)=>({id:i,v:'y'.repeat(30)}))});
check('0518 app OK', processText({job_id:1,mode:'toon',text:big}).record.status==='OK');
// 0410 drive base64, real subprocess
const good=Buffer.from('{"a":1}').toString('base64');
const lines=[
 {job_id:1,mode:'toon',bytes_base64:good+'GARBAGE!!!'},
 {job_id:2,mode:'toon',bytes_base64:'!!!not base64 at all!!!'},
 {job_id:3,mode:'toon',bytes_base64:good},
 {job_id:4,mode:'toon',bytes_base64:'QR=='}, // non-canonical pad bits
].map(x=>JSON.stringify(x)).join('\n');
const p=spawnSync('node',[new URL('../drive.mjs',import.meta.url).pathname],{input:lines,encoding:'utf8'});
const outs=p.stdout.trim().split('\n').map(l=>JSON.parse(l));
check('0410 garbage', outs[0].reason_code==='protocol-invalid-job', JSON.stringify(outs[0]));
check('0410 not b64', outs[1].reason_code==='protocol-invalid-job');
check('0410 good passes', outs[2].reason_code!=='protocol-invalid-job', JSON.stringify(outs[2]).slice(0,140));
check('0410 pad bits', outs[3].reason_code==='protocol-invalid-job', JSON.stringify(outs[3]));
console.log(`TOTAL PASS=${P} FAIL=${F}`); process.exit(F?1:0);
