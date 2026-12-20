# FIX-053 verification — JS/Python numeric divergence (Dec 17, 2026,
# 02:04 audit). The bug class this file exists to keep dead is
# CROSS-ENGINE silent corruption: toon.mjs needsQuoting had the shared
# numeric grammar but pyvalue.mjs parseNumber was still ASCII \d with a
# digit demanded after the dot, so the JS encoder's simulation called
# ["1.", x] / ["1.e3"] / Arabic-Indic ids safe, its own gate passed,
# and the Python decoder read 1.0 / 1000.0 / 123. Own-engine
# round-trips and byte parity on a corpus that missed tables of these
# could not see it — so the core checks here are CROSS-decodes, both
# directions, on the exact shapes that diverged: JS-encoded text read
# by Python, Python-encoded text read by JS, plus byte parity.
#
# Also pinned: FEFF-edge values (Python emitted them bare, JS trim()
# ate them), small floats (:.15f lost TOON for the whole document),
# and the exponential nested-uniform-array encode (memoized decision).
#
# Run:  python3 test_fix053.py   (needs node on PATH)
import json
import os
import random
import subprocess
import sys
import time

# FIX-073 (Dec 17, 2026): paths are resolved relative to THIS file,
# never hardcoded to the canonical tree. The mutation-testing pass
# found the old absolute paths meant a COPY of this tree silently
# tested the ORIGINAL engine instead of itself -- exactly how a mutant
# or a staged fix hides. HERE is the engine under test; WORKSPACE is
# only for the genuinely external fixtures (the JS engine, the stock
# toon package in the v116 venv), and TOKENCRUNCH_WORKSPACE overrides
# it so a copy staged outside the workspace can still find those
# fixtures while testing its own engine.
HERE = os.path.dirname(os.path.abspath(__file__))
# Separation (the author, Dec 19 2026): this tree owns its JS copy and
# its Python deps, so defaults resolve INSIDE the tree. Why: the old
# defaults reached the live Operator / v116 venv, meaning a separated
# copy would silently test another project's engine. Env overrides
# stay for deliberate cross-tree staging, never as the default.
TREE = os.path.dirname(HERE)  # TokenCrunch/ root, this copy only
# TOKENCRUNCH_JS_ENGINE (FIX-059 staging): when BOTH engines are staged
# in copies, the Python suite must cross-test the STAGED JS tree, never
# silently fall back to the canonical one it is supposed to be changing.
JS_ENGINE = os.environ.get(
    "TOKENCRUNCH_JS_ENGINE",
    os.path.join(TREE, "js", "engine"))

sys.path.insert(0, HERE)

import toon2
from toon2.encoder import _strict_equal
from toon2.utils import format_float, parse_number

FAILURES = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""))
    if not ok:
        FAILURES.append(name)


NUMERIC_STRINGS = [
    "1.", "1.e3", "١٢٣", "５", "१२", "١_٢", "1e٥", "٥.٥", "𝟙", "42",
    "01", "+1", "1_000", ".5", "-0", "1e999", "+١", "1_0.0_1e1_0",
    "𝟙.𝟝", "๑๒๓", "১২৩",
]
# Strings NEITHER parser may convert (the grammar's outside).
NOT_NUMERIC = ["nan", "inf", "infinity", "0x10", "1__0", "_1", "1_",
               "1,000", "²", "½", "1.2.3", "e5", ".", "+", "1e", "−1"]

DOCS = {}
for i, s in enumerate(NUMERIC_STRINGS + NOT_NUMERIC):
    # Every context the audit proved or the dialect has: plain
    # value, inline-array candidate, table cell (many rows, so v2 is
    # genuinely in play), mixed table, nested list.
    DOCS[f"val-{i}"] = {"a": s, "b": "x"}
    DOCS[f"inline-{i}"] = {"a": [s, "x", 1]}
    DOCS[f"table-{i}"] = {"r": [{"id": s, "n": n, "t": "y"}
                                for n in range(12)]}
    DOCS[f"mixed-{i}"] = {"r": [{"id": s if n % 2 else n, "n": n}
                                for n in range(12)]}
    DOCS[f"nested-{i}"] = {"a": [[s], {"k": [s, s]}]}

DOCS["feff-value"] = {"a": "\ufeffx", "b": "x\ufeff", "c": "x\ufeffy"}
DOCS["feff-inline"] = {"a": ["\ufeffx", "y"]}
DOCS["feff-table"] = {"r": [{"a": "\ufeffx", "n": n} for n in range(8)]}
DOCS["small-floats"] = {"r": [{"p": 1.234567890123e-7, "q": 1e-100,
                               "r": 5.555555555555e-5, "n": n}
                              for n in range(100)]}
DOCS["float-shapes"] = {"a": 1.5e-5, "b": 0.0001, "c": 1e-5,
                        "d": 9.876543210987e-99, "e": 1.7e308,
                        "f": 5e-324, "g": 0.1, "h": 1 / 3,
                        "i": [1.23e-8, 2.5, 1e20]}

# Python's own parser is the reference the shared grammar claims to
# match: every numeric string above really converts, none of the
# others does (guards the corpus itself against a wrong entry).
# 0468-0001: 1e999 is numeric-shaped but REFUSED (was inf); the
# corpus keeps it as a string document, the parser must not convert.
check("corpus numeric strings convert in Python",
      all(not isinstance(parse_number(s), str) for s in NUMERIC_STRINGS if s != "1e999"))
check("corpus non-numeric strings stay strings in Python",
      all(isinstance(parse_number(s), str) for s in NOT_NUMERIC))

# --- small floats: format_float round-trips or keeps the repr --------
rng = random.Random(53)
lossy = []
for exp in range(-100, 0):
    for _ in range(20):
        v = rng.uniform(1, 10) * 10 ** exp
        if float(format_float(v)) != v:
            lossy.append(v)
check("format_float round-trips 2000 small floats", not lossy,
      f"{len(lossy)} lossy, first {lossy[:2]}")
# Exact fixed forms keep their old bytes (the golden-parity promise).
check("exact fixed forms unchanged",
      format_float(1.5e-5) == "0.000015" and format_float(0.0001) == "0.0001"
      and format_float(2.5) == "2.5" and format_float(0.0) == "0")

# --- exponential encode is memoized ----------------------------------
def nested(depth):
    a = [{"x": 1, "s": "42"}]
    for _ in range(depth):
        a = [{"x": a, "s": "42"}]
    return {"r": a}


for depth in (18, 24, 40):
    doc = nested(depth)
    started = time.time()
    text = toon2.encode(doc)
    elapsed = time.time() - started
    # Depth 18 was 7.95 s; the bound is deliberately loose for loaded
    # machines and still two orders under the old curve at depth 24.
    check(f"nested uniform depth {depth} fast + exact",
          elapsed < 2.0 and _strict_equal(toon2.decode(text), doc),
          f"{elapsed:.3f}s")
    DOCS[f"nested-uniform-{depth}"] = doc

# --- the cross-engine core -------------------------------------------
# Hand-written TOON too: a decoder pair that agrees only on what the
# encoders emit can still diverge on a file a human wrote ("a: 1." was
# 1.0 in Python and "1." in JS).
HAND = [
    ("a: 1.", {"a": 1.0}),
    ("a: 1.e3", {"a": 1000.0}),
    ("a: ١٢٣", {"a": 123}),
    ("a: 1e٥", {"a": 100000.0}),
    ("a: nan", {"a": "nan"}),
    ("a: 1__0", {"a": "1__0"}),
]
check("hand-written TOON reads as expected in Python",
      all(_strict_equal(toon2.decode(t), want) for t, want in HAND))

node_script = r"""
import { readFileSync } from 'node:fs';
import { parseJsonLossless, strictEqual, parseNumber, formatFloat }
  from '__JS_ENGINE__/pyvalue.mjs';
import { encode, decode }
  from '__JS_ENGINE__/toon.mjs';
const req = JSON.parse(readFileSync(0, 'utf8'));
const docs = req.docs.map(({ json: text, pyEnc }) => {
  const doc = parseJsonLossless(text).value;
  const started = Date.now();
  const jsEnc = encode(doc);
  const ms = Date.now() - started;
  let jsReadsPy = false, jsReadsOwn = false;
  try { jsReadsPy = strictEqual(decode(pyEnc), doc); } catch {}
  try { jsReadsOwn = strictEqual(decode(jsEnc), doc); } catch {}
  return { jsEnc, jsReadsPy, jsReadsOwn, ms };
});
const hand = req.hand.map(({ text, json: want }) => {
  try { return strictEqual(decode(text), parseJsonLossless(want).value); }
  catch { return false; }
});
// The parser grammar directly: kind + value, so Python can compare
// against its own parse_number on the same strings.
const probes = req.probes.map((s) => {
  let v; try { v = parseNumber(s); } catch { return { kind: 'refused' }; }
  if (typeof v === 'string') return { kind: 'str' };
  return v.isInt ? { kind: 'int', v: v.big.toString() }
                 : { kind: 'float', v: String(v.val) };
});
const floats = req.floats.map((t) => formatFloat(Number(t)));
process.stdout.write(JSON.stringify({ docs, hand, probes, floats }));
""".replace("__JS_ENGINE__", JS_ENGINE)  # FIX-073: Node sees text, not Python vars

names = list(DOCS)
float_probes = [1.234567890123e-7, 1e-100, 1.5e-5, 0.0001, 5e-324,
                9.876543210987e-99, 0.1, 1 / 3, 1e20, 2.5]
proc = subprocess.run(
    ["node", "--input-type=module", "-e", node_script],
    input=json.dumps({
        "docs": [{"json": json.dumps(DOCS[n]), "pyEnc": toon2.encode(DOCS[n])}
                 for n in names],
        "hand": [{"text": t, "json": json.dumps(w)} for t, w in HAND],
        "probes": NUMERIC_STRINGS + NOT_NUMERIC + [" 42 ", "\x851", "\ufeff1", "\x1c1"],
        "floats": [repr(v) for v in float_probes],
    }),
    capture_output=True, text=True, timeout=180)
if proc.returncode != 0:
    check("JS cross-engine harness ran", False, proc.stderr[:400])
else:
    js = json.loads(proc.stdout)
    py_bad, parity_bad, js_py_bad, own_bad = [], [], [], []
    for name, r in zip(names, js["docs"]):
        doc = DOCS[name]
        # JS -> Python: the direction that silently corrupted.
        try:
            if not _strict_equal(toon2.decode(r["jsEnc"]), doc):
                py_bad.append(name)
        except Exception as exc:
            py_bad.append(f"{name} ({exc})")
        if r["jsEnc"] != toon2.encode(doc):
            parity_bad.append(name)
        if not r["jsReadsPy"]:
            js_py_bad.append(name)
        if not r["jsReadsOwn"]:
            own_bad.append(name)
    check(f"JS-encoded read exactly by Python ({len(names)} docs)",
          not py_bad, f"bad: {py_bad[:6]}")
    check(f"Python-encoded read exactly by JS ({len(names)} docs)",
          not js_py_bad, f"bad: {js_py_bad[:6]}")
    check(f"JS/Python byte parity ({len(names)} docs)",
          not parity_bad, f"bad: {parity_bad[:6]}")
    check("JS own round-trip", not own_bad, f"bad: {own_bad[:6]}")
    check("hand-written TOON agrees in JS", all(js["hand"]),
          f"{js['hand']}")
    nested_ms = [r["ms"] for n, r in zip(names, js["docs"])
                 if n.startswith("nested-uniform-")]
    check("JS nested uniform encode fast", all(ms < 2000 for ms in nested_ms),
          f"{nested_ms} ms")

    probes = NUMERIC_STRINGS + NOT_NUMERIC + [" 42 ", "\x851", "\ufeff1", "\x1c1"]
    disagreements = []
    for s, got in zip(probes, js["probes"]):
        try:
            want = parse_number(s)
        except ValueError:
            if got["kind"] != "refused": disagreements.append((s, "refused", got))
            continue
        if isinstance(want, str):
            ok = got["kind"] == "str"
        elif isinstance(want, int):
            ok = got["kind"] == "int" and int(got["v"]) == want
        else:
            ok = got["kind"] == "float" and (
                float(got["v"].replace("Infinity", "inf")) == want)
        if not ok:
            disagreements.append((s, repr(want), got))
    check(f"parseNumber == Python parse_number ({len(probes)} probes)",
          not disagreements, f"{disagreements[:4]}")
    check("formatFloat == format_float",
          js["floats"] == [format_float(v) for v in float_probes],
          f"js={js['floats']} py={[format_float(v) for v in float_probes]}")

print()
print("FAILURES:", FAILURES if FAILURES else "none")
sys.exit(1 if FAILURES else 0)
