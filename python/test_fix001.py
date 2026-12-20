# FIX-001 verification — TokenCrunch mixed-type `json`/TOON columns.
#
# What this proves, per the settled FIX-001 design (research rounds
# 1-8 + DeepSeek's corpus sketch):
#   1. DeepSeek's 6-column mixed-type corpus round-trips losslessly
#      through the v2 encoder/decoder (strict type-aware equality —
#      42 stays a number, "42" stays a string).
#   2. The live Dec 15 failure (synthetic-consult.json, FAILED-VERIFY-TOON
#      on the released engine) compresses and round-trips.
#   3. Homogeneity fast path: inputs the stock encoder already
#      carries losslessly keep BYTE-IDENTICAL output (checked against
#      the stock Toonify package on the full 67-fixture suite + the
#      golden corpus inputs); the only permitted divergences are
#      inputs the stock encoder provably loses, enumerated by name.
#   4. Fail-safe: the RELEASED (stock) decoder, given v2 output, can
#      never silently reproduce the original data — it either raises
#      or returns different data, so a verifying pipeline refuses it.
#   5. Corruption: an out-of-range tag raises unknown_tag with
#      column/row/tag/version diagnostics; a swapped tag raises
#      tag_mismatch (or decodes to different data the gate rejects);
#      an unknown version marker raises unknown_version.
#   6. JS parity: the Python v2 encoder's output is byte-identical
#      to the JavaScript port's (toon.mjs) on every corpus document.
#   7. FIX-026: the engine selftest identifies the vendored toon2
#      fork (toon2_version, read from the imported module) as the
#      running engine, with the stock toonify_version kept as a
#      deprecated reference alias.
#
# Run with the compressor venv python (has the stock `toon` package):
#   <local-workspace>/compressor-v116/venv/bin/python test_fix001.py
import importlib.util
import json
import os
import subprocess
import sys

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

import toon as stock_toon          # the released v1.18 decoder/encoder
import toon2                       # the FIX-001 extension

# app_engine's own strict equality is the pipeline gate's yardstick;
# load the v1.19 engine module for it (module import is side-effect
# free — the worker loop only runs as __main__).
spec = importlib.util.spec_from_file_location(
    "engine_v119", os.path.join(HERE, "app_engine.py"))
E119 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E119)
strict_equal = E119.strict_equal

FAILURES = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""))
    if not ok:
        FAILURES.append(name)


# --- 1. DeepSeek's 6-column corpus -------------------------------------
# Each column is exercised as the `val` column of a 24-row table (the
# crusher/encoder only tables repeated shapes; the shapes below are
# DeepSeek's sketch, one column per document, plus the combined mix).
OBJ = {"a": 1, "b": [2, 3]}
ARR = [1, 2, 3]
COLUMNS = {
    "col1-all-objects": [dict(OBJ) for _ in range(24)],
    "col2-obj-string-number": [OBJ, "hello", 42] * 8,
    "col3-obj-array-null-bool": [OBJ, ARR, None, True] * 6,
    "col4-obj-nonjson-text": [OBJ, "not json"] * 12,
    "col5-all-json-shapes": [OBJ, ARR, "s", 42, True, None] * 4,
    "col6-single-value": [OBJ],
}
MIXED = [OBJ, ARR, "hello", 42, True, None, "not json",
         '{"nested": "object"}', "42", 0.5, "", [5], {"x": {}},
         False, "true", "null", "[1,2]", "01", "a,b", 'say "hi"',
         "line1\nline2", 10000000000000000000005, -0.25, "café"]
COLUMNS["combined-mixed"] = MIXED

corpus_docs = {}
for name, vals in COLUMNS.items():
    doc = [{"id": i, "val": v} for i, v in enumerate(vals)]
    corpus_docs[name] = doc
    enc = toon2.encode(doc)
    try:
        back = toon2.decode(enc)
        ok = strict_equal(back, doc)
    except Exception as exc:
        ok, back = False, f"raised {exc}"
    check(f"corpus round-trip {name}", ok,
          "" if ok else f"back={str(back)[:120]}")

# Type-confusion spot checks inside the combined column: the string
# "42" (row 8) must come back a string, the number 42 (row 3) a
# number — the exact confusion the tags exist to prevent.
back = toon2.decode(toon2.encode(corpus_docs["combined-mixed"]))
check("type confusion: '42' stays str, 42 stays int",
      isinstance(back[8]["val"], str) and back[8]["val"] == "42"
      and isinstance(back[3]["val"], int) and back[3]["val"] == 42
      and isinstance(back[21]["val"], int)
      and back[21]["val"] == 10000000000000000000005)

# --- 2. Consult-shaped document (synthetic public fixture) ------------
# Why synthetic: the document that first exposed this failure was
# private, so the public copy carries a made-up document of the
# same shape (consult string, 10 item rows, 2 new-issue rows, all
# string values). The property under test is structural, not the
# content: toon2 must tag it @v2 and round-trip it strictly,
# while the stock encoder must lose or refuse it. If a future
# edit makes the stock encoder pass here, the fixture no longer
# proves the v2 path and must be strengthened, not weakened.
synthetic_doc = json.load(open(os.path.join(
    # Separation Dec 19 2026: vendored fixture copy -- the original
    # reached <local-workspace>/fix-research, a folder this tree cannot
    # assume exists (found when the clean-env suite NameErrored).
    HERE, "fixtures", "synthetic-consult.json")))
enc = toon2.encode(synthetic_doc)
check("the consult-shaped document encodes with v2", "@v2" in enc)
check("the consult-shaped document round-trips strict", strict_equal(toon2.decode(enc), synthetic_doc))
stock_enc = stock_toon.encode(synthetic_doc)
try:
    stock_ok = strict_equal(stock_toon.decode(stock_enc), synthetic_doc)
except Exception:
    stock_ok = False
check("the consult-shaped document was lossy/refused on the stock encoder", not stock_ok)

# --- 3. Byte-parity with the stock encoder where stock is lossless -----
import glob
import os

TOON67 = os.path.join(os.path.dirname(JS_ENGINE), "tests", "toon67")
diverged_lossy, diverged_bad = [], []
for path in sorted(glob.glob(os.path.join(TOON67, "fixtures", "*.json"))):
    data = json.load(open(path))
    # Bytes, not text: fixture 53's expected file carried a raw CR
    # until FIX-051 escaped it, and text-mode reading silently
    # translates CRs — bytes are the contract either way, so a
    # regression to raw controls cannot hide from this comparison.
    want = open(path.replace("fixtures", "expected").replace(".json", ".toon"),
                "rb").read().decode("utf-8")
    if not isinstance(data, (dict, list)):
        # 0212-0001: stock scalar bytes were undecodable/misread;
        # the named refusal IS the intentional divergence.
        try:
            toon2.encode(data); diverged_bad.append(os.path.basename(path))
        except ValueError as e:
            (diverged_lossy if "root_scalar" in str(e) else diverged_bad).append(os.path.basename(path))
        continue
    got = toon2.encode(data)
    if got != want:
        # Permitted ONLY when the stock output is itself lossy and
        # the v2 output round-trips: an intentional divergence that
        # turns a discarded compression into a kept one.
        try:
            stock_lossless = strict_equal(stock_toon.decode(want), data)
        except Exception:
            stock_lossless = False
        try:
            v2_lossless = strict_equal(toon2.decode(got), data)
        except Exception:
            v2_lossless = False
        if not stock_lossless and v2_lossless:
            diverged_lossy.append(os.path.basename(path))
        else:
            diverged_bad.append(os.path.basename(path))
check("67-fixture parity (divergences only where stock is lossy)",
      not diverged_bad,
      f"intentional divergences: {diverged_lossy}; bad: {diverged_bad}")

# --- 4. Fail-safe against the RELEASED decoder --------------------------
enc = toon2.encode(corpus_docs["combined-mixed"])
try:
    stock_back = stock_toon.decode(enc)
    silent = strict_equal(stock_back, corpus_docs["combined-mixed"])
except Exception:
    silent = False  # raising is a valid fail-safe outcome
check("released decoder cannot silently reproduce v2 data", not silent)

# --- 5. Corruption / unknown tag / unknown version ----------------------
enc = toon2.encode(corpus_docs["combined-mixed"])
lines = enc.split("\n")
tags_idx = next(i for i, ln in enumerate(lines) if "@tags " in ln)
tags_json = lines[tags_idx].split("@tags ", 1)[1]
tags = json.loads(tags_json)
first_col = next(iter(tags))
tags[first_col][0] = 9  # out-of-range tag
bad = list(lines)
bad[tags_idx] = lines[tags_idx].split("@tags ")[0] + "@tags " + json.dumps(tags, separators=(",", ":"))
try:
    toon2.decode("\n".join(bad))
    check("corrupt tag 9 raises unknown_tag", False, "decoded without error")
except ValueError as exc:
    msg = str(exc)
    check("corrupt tag 9 raises unknown_tag",
          "unknown_tag" in msg and f"col={first_col}" in msg
          and "row=0" in msg and "tag=9" in msg and "version=2" in msg, msg)

# Swap a number tag (3) for a string tag (6): the cell '42' is not a
# JSON string literal, so the decoder must refuse with tag_mismatch.
tags = json.loads(tags_json)
num_col = next(c for c, ts in tags.items() if 3 in ts)
row = tags[num_col].index(3)
tags[num_col][row] = 6
bad = list(lines)
bad[tags_idx] = lines[tags_idx].split("@tags ")[0] + "@tags " + json.dumps(tags, separators=(",", ":"))
try:
    out = toon2.decode("\n".join(bad))
    check("swapped tag raises tag_mismatch", False,
          f"decoded to {str(out)[:80]}")
except ValueError as exc:
    check("swapped tag raises tag_mismatch", "tag_mismatch" in str(exc), str(exc))

bad_version = enc.replace("@v2", "@v3", 1)
try:
    toon2.decode(bad_version)
    check("unknown version raises unknown_version", False, "decoded without error")
except ValueError as exc:
    check("unknown version raises unknown_version",
          "unknown_version" in str(exc) and "version=3" in str(exc), str(exc))

# --- 6. JS parity ---------------------------------------------------------
node_script = r"""
import { readFileSync } from 'node:fs';
import { parseJsonLossless } from '__JS_ENGINE__/pyvalue.mjs';
import { encode } from '__JS_ENGINE__/toon.mjs';
// Parse the stdin TEXT losslessly — routing through JSON.parse +
// JSON.stringify would destroy big integers (>2^53) before the
// encoder ever saw them and report a phantom parity failure; the
// real pipeline always parses the original text with
// parseJsonLossless, so the test does the same.
process.stdout.write(encode(parseJsonLossless(readFileSync(0, 'utf8')).value));
""".replace("__JS_ENGINE__", JS_ENGINE)  # FIX-073: Node sees text, not Python vars
for name, doc in list(corpus_docs.items()) + [("the consult-shaped document", synthetic_doc)]:
    p = subprocess.run(["node", "--input-type=module", "-e", node_script],
                       input=json.dumps(doc), capture_output=True, text=True,
                       timeout=60)
    js_enc = p.stdout
    py_enc = toon2.encode(doc)
    check(f"JS/Python byte parity {name}", js_enc == py_enc,
          "" if js_enc == py_enc else f"js {len(js_enc)}B vs py {len(py_enc)}B")

# --- 7. FIX-026: selftest version fields ---------------------------------
# The engine's selftest is the health check the UI runs before a batch,
# and it must identify the engine that ACTUALLY runs — the vendored
# toon2 fork — not the stock package. These pins exist because the
# pre-FIX-026 selftest reported only md.version("toonify") (the stock
# distribution, which the engine does not execute) and test_fix001.py
# had no pin on any version field, so the misreport was invisible.
#
# The primary field is read from the imported module object, so a
# monkeypatched toon2.__version__ must be reflected IMMEDIATELY — that
# is what proves the diagnostic cannot diverge from the executing code
# path (a metadata lookup or a copied constant would fail this pin).
# The stock field stays for one release as a deprecated alias, labelled
# a reference value; note the naming trap it encodes: the stock
# DISTRIBUTION is "toonify" while its import module is "toon" (imported
# above as stock_toon) — and md.version("toon2") must never be used,
# because toon2 ships as plain source with no dist-info and that call
# raises PackageNotFoundError.
import importlib.metadata as _md

# Pin updated with fix001.5 (Dec 17, 2026, late, TokenCrunch v1.22):
# FIX-059 decoder unconsumed-input rejection + quoted keys, with
# safe UTF-16 as the app-layer companion. The pin exists so a fork patch that forgets the
# bump in __init__.py (or bumps it without updating this record of
# what shipped) fails loudly here instead of a selftest claiming a
# version the code no longer is.
check("toon2.__version__ is the fork's pinned marker",
      getattr(toon2, "__version__", None) == "1.6.0+fix001.6",
      f"got {getattr(toon2, '__version__', None)!r}")

_st = E119.selftest()
check("selftest reports toon2_version == toon2.__version__",
      _st.get("toon2_version") == toon2.__version__,
      f"selftest={_st.get('toon2_version')!r} module={toon2.__version__!r}")
check("selftest keeps deprecated toonify_version stock alias",
      _st.get("toonify_version") == _md.version("toonify"),
      f"selftest={_st.get('toonify_version')!r} stock={_md.version('toonify')!r}")

_saved_version = toon2.__version__
try:
    toon2.__version__ = "0.0.0+monkeypatch-pin"
    check("selftest reflects a monkeypatched toon2.__version__ immediately",
          E119.selftest().get("toon2_version") == "0.0.0+monkeypatch-pin")
finally:
    # Restore even on failure: later runs (and the summary below) must
    # see the real marker, never the pin's sentinel.
    toon2.__version__ = _saved_version

# With the stock package's import blocked, the selftest must still
# pass and still name toon2 as the active engine — the vendored fork
# does not import the stock package, and a diagnostic that dies when
# its deprecated reference is unavailable would be worse than useless.
_saved_toonify_module = sys.modules.get("toonify")
try:
    sys.modules["toonify"] = None
    _st_blocked = E119.selftest()
    check("selftest passes with toonify blocked, reports toon2",
          _st_blocked.get("toon2_version") == toon2.__version__)
finally:
    if _saved_toonify_module is None:
        sys.modules.pop("toonify", None)
    else:
        sys.modules["toonify"] = _saved_toonify_module

print()
print("FAILURES:", FAILURES if FAILURES else "none")
sys.exit(1 if FAILURES else 0)
