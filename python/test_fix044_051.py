# FIX-044 / FIX-049 / FIX-050 / FIX-051 verification — the Dec 17, 2026
# fail-closed TOON compression-loss family.
#
# What this proves, per bug:
#   044  A tabular key with a comma or '}' declines the table (and v2,
#        whose header has the same grammar) and round-trips in list
#        form instead of emitting undecodable v2. Keys no plain form
#        can carry (newline, edge spaces, a colon outside a table)
#        still FAIL CLOSED — decode differs or raises, never silently
#        equals — because representing them needs a quoted-key format
#        extension, which is the author's decision, not a planner tweak.
#   049  Numeric strings ("42", "01", "+1", "1e999", "1.", "1_000",
#        Unicode digits) keep their type in objects, inline-declined
#        arrays, nested arrays and tables; 'nan'/'inf' keep their old
#        bare bytes (the decoder never turned them into numbers);
#        a quoted list item containing a colon is a string, not an
#        invented object; a large mixed table still takes v2 (the
#        15%-margin rule) instead of regressing to a key-repeating
#        list.
#   050  Lists 3+ deep, lists of tables, and v2 tables behind a dash
#        round-trip. The encoder bytes for these did not change — the
#        decoder learned the headers the encoder always wrote.
#   051  CR/controls/NUL in string values go out as \r / \uXXXX, no
#        raw control byte in the output, a literal backslash-u stays
#        text, and the app's written-bytes proof (newline="" read-back)
#        passes with a SHA that describes the file on disk.
#   Plus: JS/Python byte parity AND JS round-trip on every corpus doc,
#   byte-identical output vs the stock encoder for working inputs,
#   and a deterministic 300-document fuzz over safe keys.
#
# Run with the compressor venv python (stock `toon` + tiktoken):
#   <local-workspace>/compressor-v116/venv/bin/python test_fix044_051.py
import hashlib
import importlib.util
import json
import random
import subprocess
import sys
import tempfile
import os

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
# Own deps copy (full v116 site-packages; system python3 3.12.3
# matches the venv, so no venv absolute paths are needed).
sys.path.insert(0, os.path.join(TREE, "deps", "python-site-packages"))

import toon as stock_toon
import toon2

spec = importlib.util.spec_from_file_location(
    "engine_v119", os.path.join(HERE, "app_engine.py"))
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)
strict_equal = E.strict_equal

FAILURES = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""))
    if not ok:
        FAILURES.append(name)


def round_trips(doc):
    try:
        return strict_equal(toon2.decode(toon2.encode(doc)), doc)
    except Exception:
        return False


CORPUS = {
    # FIX-044: header-unsafe keys decline the table, keep the data.
    "044-comma-key": [{"a,b": 1, "c": 2}, {"a,b": 3, "c": 4}],
    "044-brace-key": [{"a}b": 1}, {"a}b": 2}],
    "044-comma-key-keyed": {"rows": [{"a,b": "42"}, {"a,b": "x"}]},
    "044-colon-key-in-table": [{"a:b": 1}, {"a:b": 2}],
    "044-safe-odd-keys": [{"a{b": 1, "a|b": 2, "": 3, "a b": 4}],
    # FIX-049: numeric strings everywhere a value can sit.
    "049-string-id": {"id": "42", "n": 42},
    "049-numeric-shapes": {"a": "01", "b": "+1", "c": "1e999", "d": "1.",
                           "e": "1_000", "f": ".5", "g": "-0", "h": "1.e3"},
    "049-unicode-digits": {"id": "٤٢"},
    "049-nan-inf-bare": {"a": "nan", "b": "inf", "c": "Infinity"},
    "049-inline-declined": ["42", "true", "", " lead", "x"],
    "049-keyed-array": {"ids": ["0042", "0043"]},
    "049-nested-numeric": [[["42"]]],
    "049-quoted-colon-item": [{"a": 1}, "a:b", "x"],
    "049-literals": {"lines": ["true", "False", "NULL", "null"]},
    "049-big-mixed-table": [
        {"id": i, "val": ({"a": 1} if i % 3 == 0 else "42" if i % 3 == 1 else 42)}
        for i in range(36)],
    # FIX-050: deep lists and tables behind dashes.
    "050-three-deep": [[[1, 2]]],
    "050-six-deep": [[[[[[1]]]]]],
    "050-keyed-deep": {"k": [[[1, 2], [3]]]},
    "050-list-of-tables": [[{"k": "v"}], [{"k": "w", "n": 2}]],
    "050-v2-behind-dash": [[{"a": "42"}, {"a": 1}]],
    "050-empty-nesting": {"k": [[], [[1]], [[]]]},
    "050-mixed-deep": ["x", [[1]], {"b": [[2]]}, [[{"c": "42"}]]],
    # FIX-051: controls escaped, never raw.
    "051-cr": {"s": "a\rb"},
    "051-crlf": {"s": "a\r\nb"},
    "051-nul-and-controls": {"s": "a\x00b\x01c\x7fd\x85e"},
    "051-literal-backslash-u": {"s": "\\u0001"},
    "051-controls-in-array": ["a\rb", "a\x00b", "x"],
    "051-controls-in-table": [{"s": "a\rb"}, {"s": "a\x00b"}],
}

for name, doc in CORPUS.items():
    check(f"round-trip {name}", round_trips(doc),
          "" if round_trips(doc) else repr(toon2.encode(doc))[:140])

# 044: the declined table must not contain a v2 header at all — the
# original bug was undecodable v2, not merely a lost table.
check("044 comma key emits no v2 header",
      "@v2" not in toon2.encode(CORPUS["044-comma-key"]))
# 049: 'nan' bytes unchanged from stock, and the big mixed table is
# still a tagged table (compression did not regress to a list).
check("049 nan/inf byte-identical to stock",
      toon2.encode(CORPUS["049-nan-inf-bare"])
      == stock_toon.encode(CORPUS["049-nan-inf-bare"]))
check("049 big mixed table still v2",
      "@v2" in toon2.encode(CORPUS["049-big-mixed-table"]))
# 051: no raw control byte (other than the line breaks that ARE the
# format) may appear in any corpus encoding.
raw = [n for n, d in CORPUS.items()
       if any((ord(c) < 0x20 and c != "\n") or 0x7F <= ord(c) <= 0x9F
              for c in toon2.encode(d))]
check("051 no raw controls in any encoding", not raw, f"raw in {raw}")

# The quoted-key class, DECIDED Dec 17, 2026 23:25 CST (the author) and
# built in fix001.5: these exact inputs now round-trip behind the
# document marker old decoders refuse. Full proof (old-decoder refusal
# both engines, parity, tokens) is test_fix059_quoted_keys.py; this
# suite keeps the original four shapes honest.
for name, doc in {
    "newline-key": [{"a\nb": 1}, {"a\nb": 2}],
    "edge-space-key": {" a ": 1},
    "colon-key-object": {"a:b": 1},
    "edge-space-tabular": [{" a": 1}],
}.items():
    check(f"quoted-key round-trips {name}", round_trips(doc)
          and toon2.encode(doc).startswith("@toon-quoted-keys"))

# Working inputs keep stock bytes: the fast path is the contract.
for name, doc in {
    "plain-table": [{"id": 0, "name": "alpha"}, {"id": 1, "name": "beta"}],
    "plain-object": {"app": "spike", "version": 3, "ok": True},
    "inline-ints": {"xs": [1, 2, 3]},
    "two-deep": [[1, 2], [3, 4]],
    "unicode": {"s": "café", "t": "日本語"},
}.items():
    check(f"stock byte-parity {name}",
          toon2.encode(doc) == stock_toon.encode(doc))

# Old (stock) decoder vs new escapes: different data or an error, so a
# verifying pipeline refuses — never the original by accident.
enc = toon2.encode(CORPUS["051-nul-and-controls"])
try:
    silent = strict_equal(stock_toon.decode(enc), CORPUS["051-nul-and-controls"])
except Exception:
    silent = False
check("051 stock decoder cannot silently reproduce \\uXXXX data", not silent)

# --- App-level FIX-051: written bytes, SHA, no raw CR/NUL ---------------
with tempfile.TemporaryDirectory() as tmp:
    doc = {"records": [{"id": f"{i:04d}", "note": "a\rb\x00c",
                        "grid": [[[1, 2]]]} for i in range(40)]}
    src = os.path.join(tmp, "in.json")
    out = os.path.join(tmp, "out.toon")
    with open(src, "w", encoding="utf-8", newline="") as fh:
        fh.write(json.dumps(doc, indent=2))
    result = E.process_file({"job_id": 1, "mode": "toon",
                             "input_path": src, "output_path": out})
    disk = open(out, "rb").read() if os.path.exists(out) else b""
    check("051 app CR/NUL/numeric/deep doc is OK",
          result["status"] == "OK", str(result.get("stages"))[:200])
    check("051 recorded SHA describes the file on disk",
          result.get("out_sha256") == hashlib.sha256(disk).hexdigest())
    check("051 no raw CR/NUL bytes in output file",
          b"\r" not in disk and b"\x00" not in disk)
    check("051 output file decodes to the input",
          strict_equal(toon2.decode(disk.decode("utf-8")), doc))

# --- Deterministic fuzz (safe keys; the quoted-key class is above) ------
rng = random.Random(20261217)
STRINGS = ["x", "42", "01", "true", "", "a,b", "a:b", " lead", "a\rb",
           "a\x00b", 'say "hi"', "one\ntwo", "café", "[1,2]", "-3.5",
           "nan", "a|b", "back\\slash"]


def fuzz_value(depth):
    if depth <= 0 or rng.random() < 0.35:
        return rng.choice(STRINGS + [0, 1, 42, -7, True, False, None, 2.5])
    if rng.random() < 0.5:
        return [fuzz_value(depth - 1) for _ in range(rng.randint(0, 4))]
    return {k: fuzz_value(depth - 1)
            for k in rng.sample(["a", "b", "id", "name", "x y"],
                                rng.randint(1, 3))}


fuzz_docs = []
for _ in range(300):
    d = fuzz_value(4)
    fuzz_docs.append(d if isinstance(d, (dict, list)) else {"v": d})
bad = [d for d in fuzz_docs if not round_trips(d)]
check("fuzz 300 documents round-trip", not bad,
      f"{len(bad)} bad; first {repr(bad[0])[:160]}" if bad else "")

# --- JS parity: byte-identical encode AND JS round-trip -----------------
# Docs travel as JSON texts and are parsed losslessly in Node, exactly
# as the real pipeline parses them; routing through JS objects would
# destroy big ints and key order before the encoder saw them.
node_script = r"""
import { readFileSync } from 'node:fs';
import { parseJsonLossless, strictEqual } from '__JS_ENGINE__/pyvalue.mjs';
import { encode, decode } from '__JS_ENGINE__/toon.mjs';
const texts = JSON.parse(readFileSync(0, 'utf8'));
const out = texts.map((t) => {
  const doc = parseJsonLossless(t).value;
  const enc = encode(doc);
  let ok = false;
  try { ok = strictEqual(decode(enc), doc); } catch { ok = false; }
  return { enc, ok };
});
process.stdout.write(JSON.stringify(out));
""".replace("__JS_ENGINE__", JS_ENGINE)  # FIX-073: Node sees text, not Python vars
all_docs = list(CORPUS.values()) + fuzz_docs[:60]
proc = subprocess.run(
    ["node", "--input-type=module", "-e", node_script],
    input=json.dumps([json.dumps(d) for d in all_docs]),
    capture_output=True, text=True, timeout=120)
if proc.returncode != 0:
    check("JS parity harness ran", False, proc.stderr[:300])
else:
    js = json.loads(proc.stdout)
    mismatched = [i for i, (d, r) in enumerate(zip(all_docs, js))
                  if r["enc"] != toon2.encode(d)]
    js_bad = [i for i, r in enumerate(js) if not r["ok"]]
    check(f"JS/Python byte parity ({len(all_docs)} docs)", not mismatched,
          f"mismatched indexes {mismatched[:6]}")
    check(f"JS round-trip ({len(all_docs)} docs)", not js_bad,
          f"bad indexes {js_bad[:6]}")

print()
print("FAILURES:", FAILURES if FAILURES else "none")
sys.exit(1 if FAILURES else 0)
