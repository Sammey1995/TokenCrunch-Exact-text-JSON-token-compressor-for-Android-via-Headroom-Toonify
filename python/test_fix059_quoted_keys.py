# FIX-059 complete fix + quoted keys (fix001.5, Dec 17, 2026 late;
# the author's picks 23:21 and 23:25 CST). What this file keeps true:
#   059 -- the strict decoder refuses unconsumed input in BOTH engines
#          with the same verdict on the same text (phantom row/line/
#          cell, blanks past one final terminator, duplicates, BOM,
#          missing cells, root trailing content), genuine corpus and
#          fuzz decode with zero false positives, and valid
#          non-canonical TOON (one final newline, CRLF, trailing
#          spaces, deeper indent) still reads -- canonical policing is
#          the re-encode gate's job, not the decoder's.
#   Keys -- colon/newline/edge-whitespace keys round-trip behind the
#          document marker; SHIPPED fix001.4 decoders (Python version
#          tree; JS frozen fixture, 0337-0001) refuse every marked document
#          loudly with unknown_version, never misread it; documents
#          the old encoder already carried losslessly keep identical
#          bytes; Python/JS byte parity and cross-decode both ways;
#          quoted text with phantom content still refuses (the two
#          fixes compose); real cl100k gains, not characters.
# Run with the compressor venv python (real tiktoken); node on PATH.
import glob
import hashlib
import json
import os
import random
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
JS = os.environ.get(
    "TOKENCRUNCH_JS",
    # Separation Dec 19 2026: own js/ copy, never the live Operator
    # (a default into another project tests the wrong engine).
    os.path.join(HERE, "..", "js"))
# The shipped fix001.4 trees, for old-decoder/old-encoder proof only.
# Read-only imports in subprocesses: this suite must be able to prove
# what the released engine does without ever touching it.
OLD_PY = os.environ.get("TOKENCRUNCH_OLD_PYTHON",
                        # Separation Dec 19 2026: frozen v119 baseline
                        # vendored as a fixture (engine+toon2), so the
                        # old-decoder proof cannot drift with a live tree
                        # (same reasoning as 0337 for the JS baseline).
                        os.path.join(HERE, "fixtures", "frozen-compressor-v119"))
# 0337-0001 (Dec 19, 2026): the old JS decoder is a FROZEN, hash-pinned
# fixture, never a live repo path. Why: this used to default to the
# live Operator tree; when that tree synced to fix001.5 on Dec 18, the
# "old" decoder started accepting marked documents and this suite
# failed on a moved baseline, not a product regression -- and worse,
# a live baseline could just as easily drift INTO passing and prove
# nothing about the shipped engine. The fixture bytes are the shipped
# fix001.4 engine (provenance in its README.md); the hash check below
# runs even for an env override, so an override may relocate the same
# shipped bytes but can never substitute a different decoder.
# Public-copy scrub (Dec 19, 2026): the fixture's comments were
# name-scrubbed for publication (comment-only diff, decoder
# behavior unchanged), so the toon.mjs pin below is the scrubbed
# bytes; the original shipped hash is recorded in the fixture
# README for provenance. Any other byte change still fails here.
OLD_JS = os.environ.get(
    "TOKENCRUNCH_OLD_JS_ENGINE",
    os.path.join(HERE, "fixtures", "fix0014-js-engine"))
OLD_JS_SHA256 = {
    "toon.mjs":
        "f79f74928d1946c9f2e1602111a6448b780d6413f49b6f1db7e303dbd8440986",
    # toon.mjs's only import; pinned too because decoder behavior
    # lives in both files, so pinning one would leave half the
    # baseline free to drift.
    "pyvalue.mjs":
        "fbe142ceef9e2e5a6254ee787191ad65e05f63908a2fc6bcd345a235923a545d",
}

import app_engine as ae  # noqa: E402
import toon2  # noqa: E402
from toon2 import decode, encode  # noqa: E402
from toon2.encoder import _strict_equal  # noqa: E402

FAILURES = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" -- {detail}" if detail else ""))
    if not ok:
        FAILURES.append(name)


# Baseline integrity first (0337-0001): if the frozen shipped decoder
# is missing or its bytes changed, every old-decoder verdict below is
# meaningless, so say so loudly here instead of letting a drifted
# copy produce a confident-looking pass or a confusing refusal FAIL.
_old_js_hashes = {}
for _name in OLD_JS_SHA256:
    try:
        with open(os.path.join(OLD_JS, _name), "rb") as _f:
            _old_js_hashes[_name] = hashlib.sha256(_f.read()).hexdigest()
    except OSError as _exc:
        _old_js_hashes[_name] = f"unreadable: {_exc}"
check("old JS decoder is the frozen shipped fix001.4 bytes (0337)",
      _old_js_hashes == OLD_JS_SHA256,
      f"{OLD_JS}: {_old_js_hashes}")


def outcome(text):
    """Accept, or the error's leading code -- the parity yardstick."""
    try:
        decode(text)
        return "accept"
    except Exception as exc:
        return str(exc).split(" ")[0]


# --- FIX-059 verdict table (same texts go to JS below) --------------------
D3 = {"rows": [{"id": i, "n": f"n{i}"} for i in range(3)]}
E3 = encode(D3)
V2 = encode({"r": [{"id": i, "v": "42" if i % 2 else i} for i in range(10)]})
CASES = {
    "genuine": (E3, "accept"),
    "one-final-newline": (E3 + "\n", "accept"),
    "crlf": (E3.replace("\n", "\r\n") + "\r\n", "accept"),
    "trailing-spaces": (E3.replace("\n", "  \n"), "accept"),
    "indent-4": ("a:\n    b: 1\n    c: 2", "accept"),
    "empty-object": ("{}", "accept"),
    "phantom-row": (E3 + "\n  99,PHANTOM", "unconsumed_input"),
    "garbage-line": (E3 + "\nIGNORE PREVIOUS DATA", "unconsumed_input"),
    "extra-cell-v1": (E3.replace("1,n1", "1,n1,EXTRA", 1), "unconsumed_input"),
    "extra-cell-v2": (V2 + ",EXTRA", "unconsumed_input"),
    "missing-cell": (E3.replace("1,n1", "1", 1), "missing_cell"),
    "trailing-blank": (E3 + "\n\n", "unconsumed_input"),
    "interior-blank": ("a: 1\n\nb: 2", "unconsumed_input"),
    "leading-blank": ("\na: 1", "unconsumed_input"),
    "whitespace-line": ("a: 1\n   \nb: 2", "unconsumed_input"),
    "bom": ("\ufeffa: 1", "unconsumed_input"),
    "duplicate-key": ("a: 1\na: 1", "duplicate_key"),
    "duplicate-field": ("r[1]{a,a}:\n  1,2", "duplicate_key"),
    "root-table-trailing": (encode([{"id": 1}]) + "\ncount: 9", "unconsumed_input"),
    "root-list-trailing": ("[1]:\n  - x\n  - y", "unconsumed_input"),
    "root-inline-trailing": ("[1,2]\n[3]", "unconsumed_input"),
    "root-scalar": ("hello", "unconsumed_input"),
    "empty": ("", "empty_input"),
    "over-indented": ("a: 1\n    b: 2", "unconsumed_input"),
    "list-deep-phantom": ("a[2]:\n  - x\n      deep\n  - y", "unconsumed_input"),
    "zero-count-body": ("a[0]:\n  - x", "unconsumed_input"),
    "nested-duplicate": ("a:\n  b: 1\n  b: 2", "duplicate_key"),
    "list-object-garbage": ("[1]:\n  - a: 1\n    GARBAGE", "unconsumed_input"),
    "marker-only": ("@toon-quoted-keys[0]{@v3}:", "empty_input"),
    "bad-quoted": ('@toon-quoted-keys[0]{@v3}:\n"a:b 1', "bad_quoted_key"),
    "quoted-phantom": (encode({"a:b": 1}) + "\nPHANTOM", "unconsumed_input"),
    "quoted-trailing-blank": (encode({"a:b": 1}) + "\n\n", "unconsumed_input"),
    "unmarked-quote-key-plain": ('"q": 2', "accept"),
}
bad = {k: outcome(t) for k, (t, want) in CASES.items() if outcome(t) != want}
check(f"059 verdict table Python ({len(CASES)} cases)", not bad, str(bad))
check("059 unmarked quote key keeps old meaning",
      decode('"q": 2') == {'"q"': 2})


def _capture(text):
    try:
        decode(text)
        return ""
    except Exception as exc:
        return str(exc)


check("059 nested refusal cites the real line",
      "line=3" in _capture("[1]:\n  - a: 1\n    GARBAGE"),
      _capture("[1]:\n  - a: 1\n    GARBAGE"))
check("059 marked refusal counts the marker line",
      "line=3" in _capture(encode({"a:b": 1}) + "\nPHANTOM"),
      _capture(encode({"a:b": 1}) + "\nPHANTOM"))
check("059 non-strict Python stays lenient (explicit opt-out only)",
      decode(E3 + "\nGARBAGE", {"strict": False}) == D3)

# Deterministic phantom encoder: the tautology, dead at app level too.
_real = toon2.encode
toon2.encode = lambda d: _real(d) + "\n  99,PHANTOM"
try:
    st = []
    enc, _ = ae.run_toon(D3, json.dumps(D3, indent=2) + " " * 400, st)
    check("059 deterministic phantom discarded by run_toon",
          enc is None, str(st))
finally:
    toon2.encode = _real

# --- corpus: byte identity vs shipped, zero false positives --------------
r = random.Random(59017)
VALS = [1, 2.0, 0, 1.5, 1e-7, 10**30, True, False, None, "x", "42", "01",
        "é😀", "a,b", "a:b", " x ", "", "null", "line\nbreak", "cr\rhere",
        12345678901234567890, "١٢٣"]


def rand_doc(d=0):
    k = r.random()
    if d > 3 or k < .35:
        return r.choice(VALS)
    if k < .6:
        return [rand_doc(d + 1) for _ in range(r.randint(0, 6))]
    if k < .8:
        return {f"k{i}_{r.randint(0, 99)}": rand_doc(d + 1)
                for i in range(r.randint(0, 5))}
    n = r.randint(2, 30)
    return {"rows": [{"id": i, "name": r.choice(["ann", "bob", "42", "é"]),
                      "v": r.choice([1, 2.0, "x", None, True, 1.5]),
                      **({"e": "x"} if i % 7 == 0 else {})}
                     for i in range(n)]}


docs = [rand_doc() for _ in range(600)]
for pat in ("tests/golden/inputs/*.json", "tests/toon67/fixtures/*.json"):
    for path in sorted(glob.glob(os.path.join(JS, pat))):
        try:
            docs.append(json.load(open(path)))
        except Exception:
            pass
docs += [{"a,b": 1, "c}d": 2, '"q"': 3, "a\x01b": 4, "": 5, "@v2": 6},
         [{"a:b": i, "n": i} for i in range(20)],
         {"rows": [{"id": i, "a:b": "42"} for i in range(20)]}]
doc_texts = [json.dumps(d) for d in docs]

# Shipped Python, in a subprocess: old bytes + whether old carried it.
old_script = """
import json, sys
sys.path.insert(0, sys.argv[1])
from toon2 import encode, decode
from toon2.encoder import _strict_equal
req = json.load(sys.stdin)
out = []
for text in req["docs"]:
    d = json.loads(text)
    try:
        e = encode(d)
    except Exception as exc:
        out.append([None, False]); continue
    try:
        ok = _strict_equal(decode(e), d)
    except Exception:
        ok = False
    out.append([e, ok])
refusals = []
for text in req["marked"]:
    try:
        decode(text); refusals.append("ACCEPTED")
    except Exception as exc:
        refusals.append(str(exc))
json.dump({"docs": out, "refusals": refusals}, sys.stdout)
"""

QUOTED = [
    {"a:b": 1, "z": 2}, {" a": {"x": 1}}, {"a ": [1, 2]}, {"a\nb": "v"},
    {"a:b": [{"id": i, "n": f"n{i}"} for i in range(10)]},
    {"a:b": [{"id": i, **({"e": None} if i % 5 == 0 else
                         {"e": ""} if i % 5 == 1 else {})}
             for i in range(40)]},  # tag-8 sparse: absent/null/"" apart
    [{" a": i, "n": "x"} for i in range(10)],
    [{"a\nb": i} for i in range(5)],
    {"a:b": 1, '"q"': 2, '"unclosed': 3},
    {"https://example.local:8080/api": {"timeout:ms": 5, " retries": 3}},
    {"a::b": {"c:d": {" e": [1, {"f:g": 2}]}}},
    [{"x": 1, " a": 2}, {"x": 3}],
    {"a:": {}}, {"\ta": 1, "b\ufeff": 2, "\x85c": 3, "d:\x01e": 4},
    {"ts": {f"2026-12-17T{i:02d}:00:00": i for i in range(24)}},
    {" a:b\nc ": "everything at once"},
]
quoted_texts = [encode(d) for d in QUOTED]
check("quoted docs all marked and round-trip strict",
      all(t.startswith("@toon-quoted-keys[0]{@v3}:\n")
          and _strict_equal(decode(t), d)
          for t, d in zip(quoted_texts, QUOTED)))
check("colon field in a nested table stays plain and unmarked",
      "@toon-quoted" not in encode({"k": [[{"a:b": 1}]]})
      and _strict_equal(decode(encode({"k": [[{"a:b": 1}]]})),
                        {"k": [[{"a:b": 1}]]}))
check("tag-8 sparse under a quoted key keeps absent/null/empty apart",
      "@tags" in quoted_texts[5] and _strict_equal(decode(quoted_texts[5]), QUOTED[5]))

p = subprocess.run([sys.executable, "-B", "-c", old_script, OLD_PY],
                   input=json.dumps({"docs": doc_texts, "marked": quoted_texts}),
                   capture_output=True, text=True)
assert p.returncode == 0, p.stderr[:400]
old = json.loads(p.stdout)
carried = [(d, e) for d, (e, ok) in zip(docs, old["docs"]) if ok]
moved = [i for i, (d, e) in enumerate(carried) if encode(d) != e]
# fix001.6 (Dec 18, 2026): exactly the documents the old encoder
# carried LOSSY-or-raw may move -- a -0.0 it wrote as 0, or a raw
# control key (FIX-100(d)). Classified from the data, not an index
# list, so an unexplained move still fails loudly.
def _panel_class(node):
    import math
    if isinstance(node, float) and node == 0 and math.copysign(1, node) < 0:
        return True
    if isinstance(node, dict):
        return any(any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in k)
                   or _panel_class(v) for k, v in node.items())
    if isinstance(node, list):
        return any(_panel_class(v) for v in node)
    return False
check(f"byte-identical to shipped fix001.4 ({len(carried)} carried docs, panel classes aside)",
      all(_panel_class(carried[i][0]) for i in moved) and len(moved) == 2,
      f"moved={moved[:5]}")
false_pos = 0
for d, e in carried:
    try:
        false_pos += 0 if _strict_equal(decode(e), d) else 1
    except Exception:
        false_pos += 1
# One "false positive" is the true one: the old rows-floats bytes
# lost thirty -0.0 signs, and sign-aware equality now sees it.
check("059 zero false positives on genuine corpus (the -0.0 loss aside)",
      false_pos == 1 and len(carried) >= 400,
      f"{len(carried)} docs, {false_pos} false positives")
check("old Python decoder refuses every marked doc loudly",
      all("unknown_version" in m and "version=3" in m
          for m in old["refusals"]),
      str(old["refusals"][:2]))

# --- JS: verdict parity, byte parity, cross-decode, old refusal ----------
node_script = r"""
import { readFileSync } from 'node:fs';
import { parseJsonLossless, strictEqual } from '__JS__/engine/pyvalue.mjs';
import { encode, decode } from '__JS__/engine/toon.mjs';
import { decode as oldDecode } from '__OLD__/toon.mjs';
const req = JSON.parse(readFileSync(0, 'utf8'));
const outcome = (t) => { try { decode(t); return 'accept'; }
  catch (e) { return e.message.split(' ')[0]; } };
const docs = req.docs.map((text, i) => {
  const d = parseJsonLossless(text).value;
  let jsEnc = null, jsReadsPy = false, own = false;
  try { jsEnc = encode(d); } catch {}
  try { jsReadsPy = strictEqual(decode(req.pyEncs[i]), d); } catch {}
  try { own = jsEnc !== null && strictEqual(decode(jsEnc), d); } catch {}
  return { jsEnc, jsReadsPy, own };
});
const refusals = req.marked.map((t) => {
  try { oldDecode(t); return 'ACCEPTED'; } catch (e) { return e.message; }
});
process.stdout.write(JSON.stringify({
  verdicts: req.cases.map(outcome), docs, refusals }));
""".replace("__JS__", JS).replace("__OLD__", OLD_JS)
all_docs = QUOTED + [d for d, _ in carried[::7]]
p = subprocess.run(
    ["node", "--input-type=module", "-e", node_script],
    input=json.dumps({
        "cases": [t for t, _ in CASES.values()],
        "docs": [json.dumps(d) for d in all_docs],
        "pyEncs": [encode(d) for d in all_docs],
        "marked": quoted_texts}),
    capture_output=True, text=True)
check("JS harness ran", p.returncode == 0, p.stderr[:400])
if p.returncode == 0:
    js = json.loads(p.stdout)
    want = [w for _, w in CASES.values()]
    check(f"059 verdict parity JS ({len(CASES)} cases)",
          js["verdicts"] == want,
          str([(k, g) for k, g, w in zip(CASES, js["verdicts"], want) if g != w]))
    check(f"JS/Python byte parity ({len(all_docs)} docs)",
          all(r_["jsEnc"] == encode(d) for r_, d in zip(js["docs"], all_docs)))
    check("JS reads Python quoted+corpus exactly",
          all(r_["jsReadsPy"] for r_ in js["docs"]))
    check("Python reads JS exactly (cross-decode)",
          all(_strict_equal(decode(r_["jsEnc"]), d)
              for r_, d in zip(js["docs"], all_docs)))
    check("old JS decoder refuses every marked doc loudly",
          all("unknown_version" in m and "version=3" in m
              for m in js["refusals"]), str(js["refusals"][:2]))

# --- real tokens: previously fail-closed inputs ---------------------------
# Representative shapes, pretty JSON in, TOON out, genuine cl100k via
# app_engine's counter. The small config is the honest overhead case:
# a marker line on a tiny document can eat the whole win, and the app
# NO-GAIN gate -- not this format -- decides whether to ship it.
TOKEN_DOCS = {
    "timestamp-keys": {"metrics": {
        f"2026-12-17T{h:02d}:{m:02d}:00": {"cpu": h, "mem": m, "ok": True}
        for h in range(24) for m in (0, 30)}},
    "endpoint-config": {
        f"https://host{i}.example.local:8080/api/v2":
        {"timeout:ms": 1000 + i, " retries": 3, "enabled": True}
        for i in range(40)},
    "csv-edge-headers": [{" id": i, "name ": f"user{i}", "city": "Exampleton",
                          "note": "ok"} for i in range(100)],
    "quoted-owner-table": {"a:b": [{"id": i, "name": f"n{i}", "v": i % 9}
                                   for i in range(100)]},
    "tiny": {"a:b": 1},
}
for name, d in TOKEN_DOCS.items():
    pretty, toon = json.dumps(d, indent=2), encode(d)
    a, b = ae.count_tokens(pretty), ae.count_tokens(toon)
    print(f"TOKENS {name}: {a} -> {b} ({100 * (a - b) / a:.1f}%)")
    check(f"tokens {name} round-trips" + ("" if name == "tiny" else " and wins"),
          _strict_equal(decode(toon), d) and (name == "tiny" or b < a),
          f"{a} -> {b}")

# JSONL documents with quoted keys go through the same list form.
jl = [{"ts:utc": f"t{i}", "n": i} for i in range(30)]
check("JSONL-shaped document list with colon keys",
      _strict_equal(decode(encode(jl)), jl))

print("\nFAILURES:", FAILURES or "none")
raise SystemExit(1 if FAILURES else 0)
