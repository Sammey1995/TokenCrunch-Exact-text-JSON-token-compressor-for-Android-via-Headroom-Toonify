# FIX-063 verification -- heterogeneous/sparse tables, v2 tag 8
# "absent" (Dec 17, 2026, 13:04 audit; worker B).
#
# This is a WIRE-FORMAT EXTENSION, so the conditions it was allowed to
# land under are the tests, in order:
#   1. The evidence fixtures actually table (and the disjoint-keys
#      array correctly does NOT), with exact strict round-trips --
#      absent, null and "" stay three different data in one column.
#   2. An OLD decoder (tags 0-7) REFUSES tag-8 text with unknown_tag,
#      in both engines -- never a silent absent->null misread. The old
#      decoder is built by reverting only the tag range check in the
#      current source: that check runs before any row is parsed, so
#      for tag-8 text it is exactly the released behavior.
#   3. Corruption fails closed: phantom data in an absent cell, a
#      truncated absent cell, and tag 9 all raise with coordinates.
#   4. Shapes that must decline do: header-unsafe optional keys, the
#      one-column sparse table (blank absent row), tiny tables under
#      the 15% economy gate, stray non-object rows.
#   5. 300 seeded heterogeneous fuzz documents round-trip exact, and
#      every document here is JS/Python byte-identical and
#      cross-decoded both directions (the FIX-053 lesson: own-engine
#      round-trips cannot see cross-engine corruption).
# Uniform byte-identity (300/300 before-patch hashes) lives in
# test_fix070.py, captured before either fix touched a file.
# NOT proven here, on record: the Kotlin port (owed), on-device
# timing, and the author's explicit confirmation of the tag-8 format
# before any build ships it.
# Run:  python3 test_fix063.py   (needs node on PATH)
import importlib.util
import json
import random
import re
import subprocess
import sys
import tempfile
import os

# Self-relative (FIX-059 staging, FIX-073 lesson): a copy tests itself;
# TOKENCRUNCH_JS_ENGINE points the parity half at a staged JS copy.
HERE = os.path.dirname(os.path.abspath(__file__))
JS_ENGINE = os.environ.get(
    "TOKENCRUNCH_JS_ENGINE",
    # Separation Dec 19 2026: own js/engine copy (see run-suites.sh).
    os.path.join(HERE, "..", "js", "engine"))
sys.path.insert(0, HERE)

import toon2
from toon2.encoder import _strict_equal, _encode_list_array, EncoderOptions

FAILURES = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" -- {detail}" if detail else ""))
    if not ok:
        FAILURES.append(name)


def base(i):
    return {"id": i, "name": f"user-{i}", "city": "Exampleton",
            "note": "ok", "n": i % 97}


DOCS = {}
rows = [base(i) for i in range(200)]; rows[7]["error"] = "boom"
DOCS["one-extra-key"] = rows
rows = [base(i) for i in range(200)]; del rows[7]["city"]
DOCS["one-missing-key"] = rows
DOCS["optional-10pct"] = [
    {**base(i), "error": "boom"} if i % 10 == 0 else base(i)
    for i in range(200)]
DOCS["missing-50pct"] = [
    base(i) if i % 2 else {k: v for k, v in base(i).items() if k != "note"}
    for i in range(200)]
mixed = []
for i in range(200):
    row = base(i)
    if i % 7 == 0:
        row["error"] = None if i % 14 == 0 else "boom"
    if i % 5 == 0:
        del row["note"]
    if i % 11 == 0:
        row["city"] = None
    mixed.append(row)
DOCS["mixed-optionals-nulls"] = mixed
DOCS["first-row-empty"] = [{}] + [base(i) for i in range(199)]
DOCS["nested-plus-missing"] = [
    {**base(i), "meta": {"a": [1, 2], "b": i}} if i % 3 else base(i)
    for i in range(200)]
# Absent vs null vs "" vs a string, one column, in rotation.
DOCS["absent-null-empty"] = [
    base(i) if i % 4 == 0 else
    {**base(i), "error": [None, "", "boom"][i % 4 - 1]}
    for i in range(200)]
DOCS["wrapped"] = {"rows": DOCS["optional-10pct"], "total": 200}
DOCS["in-a-list"] = [DOCS["optional-10pct"][:40], DOCS["one-missing-key"][:40]]
DOCS["tricky-values"] = [
    {**base(i), "id": str(i)} if i % 6 else
    {**base(i), "id": str(i), "error": "42" if i % 12 else "a\rb\x00"}
    for i in range(120)]
DOCS["feff-sparse"] = [
    {**base(i), "name": "\ufeffx"} if i % 9 == 0 else
    ({**base(i), "error": "e"} if i % 9 == 1 else base(i))
    for i in range(120)]
# Header-carried odd keys as the OPTIONAL column (colon keys also
# exercise the list-is-lossy rescue: a list cannot carry "a:b").
for label, key in [("colon", "a:b"), ("space", "a b"), ("reserved", "@v2"),
                   ("tags", "@tags"), ("empty", ""), ("ctor", "constructor"),
                   ("proto", "__proto__"), ("tostring", "toString")]:
    DOCS[f"optional-{label}-key"] = [
        {**base(i), key: "v"} if i % 8 == 0 else base(i) for i in range(160)]
# An untagged Object.prototype column beside a sparse one: the JS
# inherited-property trap found while proving this fix.
DOCS["untagged-constructor"] = [
    {**base(i), "constructor": "c", "error": "e"} if i % 8 == 0
    else {**base(i), "constructor": "c"} for i in range(160)]

TABLED = [n for n in DOCS]
for name in TABLED:
    doc = DOCS[name]
    enc = toon2.encode(doc)
    try:
        ok = _strict_equal(toon2.decode(enc), doc)
    except Exception as exc:
        ok, enc = False, f"raised {exc}"
    check(f"sparse round-trip {name}", ok and "@v2" in enc and "8" in enc,
          f"{len(enc)} chars" if ok else str(enc)[:140])

# Economy on the headline shape, measured against the released list.
doc = DOCS["one-extra-key"]
list_len = len(_encode_list_array(doc, 0, EncoderOptions(), key=None))
enc = toon2.encode(doc)
check("one extra key in 200 rows: table beats list by >50%",
      len(enc) * 2 < list_len, f"list {list_len} -> table {len(enc)}")
back = toon2.decode(toon2.encode(DOCS["absent-null-empty"]))
check("absent/null/\"\" distinguished",
      "error" not in back[0] and back[1]["error"] is None
      and back[2]["error"] == "" and back[3]["error"] == "boom")

# --- declines ---------------------------------------------------------------
DECLINES = {
    "disjoint-20-shapes": [{f"k{i % 20}": i, f"v{i % 20}": "x"}
                           for i in range(200)],
    "header-unsafe-optional": [
        {**base(i), "a,b": 1} if i % 8 == 0 else base(i) for i in range(160)],
    "one-column-sparse": [{"a": i} if i % 2 else {} for i in range(60)],
    "tiny-sparse": [{"a": 1, "b": 2}, {"a": 3}],
    "stray-non-object": [base(i) for i in range(50)] + ["stray"],
    "all-empty-dicts": [{} for _ in range(20)],
}
for name, doc in DECLINES.items():
    enc = toon2.encode(doc)
    try:
        ok = _strict_equal(toon2.decode(enc), doc)
    except Exception:
        ok = False
    check(f"declines safely {name}", ok and "@tags" not in enc,
          f"round-trip={ok} head={enc[:60]!r}")
    DOCS[f"decline-{name}"] = doc

# --- old decoder fail-closed (Python) ---------------------------------------
src = open(os.path.join(HERE, "toon2", "decoder.py")).read()
assert "t > 8" in src
old_src = (src.replace("t > 8", "t > 7")
              .replace("from .constants import", "from toon2.constants import")
              .replace("from .utils import", "from toon2.utils import"))
with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, "old_decoder.py")
    open(path, "w").write(old_src)
    spec = importlib.util.spec_from_file_location("old_decoder", path)
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    refused, messages = 0, []
    for name in TABLED:
        try:
            old.decode(toon2.encode(DOCS[name]))
            messages.append(f"{name}: ACCEPTED")
        except Exception as exc:
            refused += 1
            messages.append(str(exc))
    check(f"old Python decoder refuses all {len(TABLED)} tag-8 docs",
          refused == len(TABLED)
          and all("unknown_tag" in m and "tag=8" in m for m in messages),
          messages[0] if messages else "")

# --- corruption ---------------------------------------------------------------
good = toon2.encode(DOCS["optional-10pct"])
lines = good.split("\n")
# Row 1 (line 3) has an absent error cell at the end: put phantom data in it.
phantom = lines[:]; phantom[3] = phantom[3] + "PHANTOM"
# Truncate the absent cell away entirely.
truncated = lines[:]; truncated[3] = truncated[3].rsplit(",", 1)[0]
for label, text, needle in [
        ("phantom data in absent cell", "\n".join(phantom), "tag_mismatch"),
        ("truncated absent cell", "\n".join(truncated), "tag_mismatch"),
        ("tag 9", good.replace(",8,", ",9,", 1), "unknown_tag")]:
    try:
        toon2.decode(text)
        check(f"corruption refused: {label}", False, "accepted")
    except Exception as exc:
        check(f"corruption refused: {label}", needle in str(exc), str(exc)[:110])

# --- seeded heterogeneous fuzz --------------------------------------------------
rng = random.Random(63)
VALUES = [1, "x", "42", None, True, 0.5, "", "a,b", {"k": 1}, [1, 2],
          "café", "true", 10000000000000000000005]
fuzz_bad = []
for t in range(300):
    cols = rng.sample(["id", "name", "city", "note", "error", "meta", "n", "x"],
                      rng.choice([2, 3, 4, 5, 6]))
    rows = []
    for i in range(rng.choice([2, 5, 12, 30, 80])):
        row = {c: (i if c == "id" else rng.choice(VALUES))
               for c in cols if rng.random() > 0.25}
        rows.append(row)
    doc = rows if t % 2 else {"rows": rows}
    DOCS[f"fuzz-{t}"] = doc
    try:
        if not _strict_equal(toon2.decode(toon2.encode(doc)), doc):
            fuzz_bad.append(t)
    except Exception as exc:
        fuzz_bad.append(f"{t}:{exc}")
check("300 heterogeneous fuzz round-trip exact", not fuzz_bad, f"{fuzz_bad[:5]}")

# Nested sparse chains must not re-open FIX-053's exponential: the
# sparse outcome is memoized per encode like the uniform one. (The
# chain is linear-size by construction -- one inner table per level.)
import time
for depth in (18, 24, 40):
    a = [{"x": 1, "s": "42"}, {"x": 2}]
    for d in range(depth):
        a = [{"x": a, "s": "42", "n": d}, {"x": 1, "n": d}]
    started = time.time()
    text = toon2.encode({"r": a})
    elapsed = time.time() - started
    check(f"nested sparse depth {depth} fast + exact",
          elapsed < 2.0 and _strict_equal(toon2.decode(text), {"r": a}),
          f"{elapsed:.3f}s")

# --- JS parity, cross-decode, old JS decoder ------------------------------------
node_script = r"""
import { readFileSync, writeFileSync } from 'node:fs';
const ENGINE = '__JS_ENGINE__';
import { parseJsonLossless, strictEqual } from '__JS_ENGINE__/pyvalue.mjs';
import { encode, decode } from '__JS_ENGINE__/toon.mjs';
// Old JS decoder: only the tag range reverted (see the Python note).
const src = readFileSync(ENGINE + '/toon.mjs', 'utf8');
if (!src.includes('t > 8')) throw new Error('range check not found');
writeFileSync('/tmp/test-fix063-old-toon.mjs',
  src.replace('t > 8', 't > 7').replace("'./pyvalue.mjs'", "'" + ENGINE + "/pyvalue.mjs'"));
const old = await import('/tmp/test-fix063-old-toon.mjs');
const req = JSON.parse(readFileSync(0, 'utf8'));
const docs = req.docs.map(({ json: text, pyEnc, tabled }) => {
  const doc = parseJsonLossless(text).value;
  const jsEnc = encode(doc);
  let jsReadsPy = false, jsReadsOwn = false, oldRefused = null;
  try { jsReadsPy = strictEqual(decode(pyEnc), doc); } catch {}
  try { jsReadsOwn = strictEqual(decode(jsEnc), doc); } catch {}
  if (tabled) {
    try { old.decode(pyEnc); oldRefused = 'ACCEPTED'; }
    catch (e) { oldRefused = e.message; }
  }
  return { jsEnc, jsReadsPy, jsReadsOwn, oldRefused };
});
const corrupt = req.corrupt.map((text) => {
  try { decode(text); return 'ACCEPTED'; } catch (e) { return e.message; }
});
process.stdout.write(JSON.stringify({ docs, corrupt }));
"""
node_script = node_script.replace("__JS_ENGINE__", JS_ENGINE)

names = list(DOCS)
proc = subprocess.run(
    ["node", "--input-type=module", "-e", node_script],
    input=json.dumps({
        "docs": [{"json": json.dumps(DOCS[n]), "pyEnc": toon2.encode(DOCS[n]),
                  "tabled": n in TABLED} for n in names],
        "corrupt": ["\n".join(phantom), "\n".join(truncated),
                    good.replace(",8,", ",9,", 1)]}),
    capture_output=True, text=True, timeout=180)
if proc.returncode != 0:
    check("JS harness ran", False, proc.stderr[:500])
else:
    js = json.loads(proc.stdout)
    parity, cross, own, old_bad = [], [], [], []
    for name, r in zip(names, js["docs"]):
        if r["jsEnc"] != toon2.encode(DOCS[name]):
            parity.append(name)
        try:
            if not _strict_equal(toon2.decode(r["jsEnc"]), DOCS[name]):
                cross.append(f"py-reads-js {name}")
        except Exception as exc:
            cross.append(f"py-reads-js {name}: {exc}")
        if not r["jsReadsPy"]:
            cross.append(f"js-reads-py {name}")
        if not r["jsReadsOwn"]:
            own.append(name)
        if name in TABLED and not (r["oldRefused"]
                                   and "unknown_tag" in r["oldRefused"]
                                   and "tag=8" in r["oldRefused"]):
            old_bad.append(f"{name}: {r['oldRefused']}")
    check(f"JS/Python byte parity ({len(names)} docs)", not parity, f"{parity[:6]}")
    check("cross-decode both directions exact", not cross, f"{cross[:6]}")
    check("JS own round-trip", not own, f"{own[:6]}")
    check(f"old JS decoder refuses all {len(TABLED)} tag-8 docs",
          not old_bad, f"{old_bad[:3]}")
    check("JS corruption refused (phantom/truncated/tag 9)",
          "tag_mismatch" in js["corrupt"][0]
          and "tag_mismatch" in js["corrupt"][1]
          and "unknown_tag" in js["corrupt"][2], f"{js['corrupt']}")

print()
print("FAILURES:", FAILURES if FAILURES else "none")
sys.exit(1 if FAILURES else 0)
