# FIX-070 verification -- byte-identical encode speedup (Dec 17, 2026,
# 15:04 audit; worker B). The whole claim of this fix is "faster,
# no byte moved", so this file proves the second half three ways and
# leaves timing to the benchmark record (a wall-clock assert in a
# regression suite only teaches people to ignore red suites):
#   1. needs_quoting vs the OLD algorithm, verbatim below: every
#      codepoint 0x0-0x2FFF (plus FEFF/FFFE/surrogate/astral) in four
#      positions, and 60,000 seeded fuzz strings. 0 mismatches allowed.
#   2. Before-patch SHA-256 of encode() over 510 documents (golden
#      inputs, the 67 fixtures, 300 uniform tables, seeded nested/
#      config fuzz -- test_fix070_baseline.json, captured before the
#      patch touched a file). The ONLY permitted differences are the
#      two sparse golden inputs FIX-063 legitimately re-forms in the
#      same packet, named below; anything else moving is a failure.
#   3. JS byte parity on the same 510, and JS needsQuoting agreeing
#      with Python on the fuzz probes.
# Plus the cache contract: per-encode (dead afterwards), bounded,
# long strings never retained.
# Public-copy scrub (Dec 19, 2026): corpus city examples and
# three toon67 / two golden inputs were name-scrubbed, so the
# baseline entries for docs containing those strings were
# regenerated with the unchanged encoder (comment-only diff vs
# live; JS/Python parity below re-proves the bytes). The sparse/
# panel docs stay legitimately moved, exactly as before.
# Run:  python3 test_fix070.py   (needs node on PATH)
import glob
import hashlib
import json
import os
import random
import subprocess
import sys

# Self-relative (FIX-059 staging, FIX-073 lesson): a copy tests itself.
# TOKENCRUNCH_JS is the tokencrunch tree (fixtures + engine) under test.
HERE = os.path.dirname(os.path.abspath(__file__))
JS = os.environ.get(
    "TOKENCRUNCH_JS",
    # Separation Dec 19 2026: own js/ copy, never the live Operator
    # (a default into another project tests the wrong engine).
    os.path.join(HERE, "..", "js"))
sys.path.insert(0, HERE)

import toon2
import toon2.utils as U
from toon2.utils import needs_quoting

FAILURES = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" -- {detail}" if detail else ""))
    if not ok:
        FAILURES.append(name)


# --- 1. the old algorithm, verbatim in meaning -------------------------
def needs_quoting_old(value):
    if not value:
        return True
    if value != value.strip():
        return True
    if value[0] == "\ufeff" or value[-1] == "\ufeff":
        return True
    if value.lower() in ("true", "false", "null"):
        return True
    special = {",", ":", "\n", '"', "\t", "|", "\\", "[", "]", "{", "}"}
    if any(char in value for char in special):
        return True
    if any(U.is_control_char(char) for char in value):
        return True
    return bool(U._NUMERIC_STRING_RE.fullmatch(value))


mismatches = []
codepoints = list(range(0x3000)) + [0xFEFF, 0xFFFE, 0xD800, 0x1F600, 0x10FFFF]
for cp in codepoints:
    c = chr(cp)
    for probe in (c, "x" + c + "y", c + "x", "x" + c):
        if needs_quoting(probe) != needs_quoting_old(probe):
            mismatches.append((hex(cp), repr(probe)))
check(f"needs_quoting == old, {len(codepoints)} codepoints x4 positions",
      not mismatches, f"{mismatches[:5]}")

rng = random.Random(70)
alphabet = (list("abcXYZ019 _.,:|[]{}\"'\t\n\r+-eE")
            + ["\x00", "\x1f", "\x7f", "\x85", "\xa0", "\ufeff", "é",
               "日", "\U0001f600", "true", "FALSE", "null", "42", "1.",
               "nan", "1_0", ""])
fuzz = ["".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 9)))
        for _ in range(60000)]
bad = [s for s in fuzz if needs_quoting(s) != needs_quoting_old(s)]
check("needs_quoting == old, 60,000 fuzz strings", not bad, f"{bad[:5]!r}")

# --- corpus (identical generator to the baseline capture) --------------
STRINGS = [
    "alice", "bob smith", "42", "01", "+1", "1.", ".5", "1_000", "true",
    "False", "null", "nan", "inf", "", "a,b", "a:b", "a|b", "[1,2]",
    '{"x": 1}', 'say "hi"', "line1\nline2", "tab\there", "cr\rhere",
    "nul\x00x", "ctl\x01x", "del\x7fx", "c1\x85x", "café", "日本語",
    "emoji\U0001f600", "\ufeffx", "x\ufeff", "x\ufeffy", " lead", "trail ",
    "back\\slash", "{brace}", "1e999", "١٢٣", "2026-12-17", "x" * 300,
    "Exampleton", "Example City", "ok", "error", "y", "-", "@v2", "@tags",
]
NUMBERS = [0, 1, -1, 42, 10000000000000000000005, 0.5, -0.25, 3.14159,
           1e20, 1.23e-7, 0.0001, 2.0, 123456789]


def _prim(rng):
    return rng.choice(STRINGS + NUMBERS + [True, False, None])


def build_corpus():
    docs = {}
    rng = random.Random(70063)
    # 300 uniform tables (FIX-063's byte-identity promise) -- primitive
    # columns, mixed columns, and non-primitive columns in rotation so
    # v1, v2-tagged and list-declined paths all sit in the baseline.
    for i in range(300):
        n = rng.choice([1, 2, 3, 5, 8, 12, 24, 60])
        cols = rng.sample(["id", "name", "city", "note", "val", "a:b",
                           "a b", "", "@tags", "n"], rng.choice([1, 2, 3, 4, 5]))
        rows = []
        for r in range(n):
            row = {}
            for c in cols:
                if i % 3 == 2 and rng.random() < 0.3:
                    row[c] = rng.choice([{"x": r}, [r, "y"], {}, [], [1, [2]]])
                else:
                    row[c] = _prim(rng)
            rows.append(row)
        docs[f"uniform-{i}"] = rows if i % 2 else {"rows": rows, "total": n}
    # 80 nested / list / primitive documents (arrays of dicts, where
    # present, stay uniform -- see module note).
    for i in range(80):
        docs[f"nested-{i}"] = {
            "a": [[_prim(rng), _prim(rng)], [[[_prim(rng)]]]],
            "b": {"c": {"d": [_prim(rng) for _ in range(rng.choice([0, 1, 5, 9]))]}},
            "e": [_prim(rng) for _ in range(rng.choice([0, 1, 4, 17]))],
            "f": {"g": _prim(rng), "h": {}},
        }
    # 40 config-ish documents and scalars/inline shapes.
    for i in range(40):
        docs[f"config-{i}"] = {f"k{j}": _prim(rng) for j in range(rng.choice([1, 3, 9, 20]))}
    docs["scalar-str"] = {"a": "x" * 5000}
    docs["empty"] = {}
    docs["empty-list"] = {"a": []}
    docs["comma-key-table"] = [{"a,b": i, "n": i} for i in range(20)]
    docs["reserved-key"] = [{"@v2": i, "n": "y"} for i in range(20)]
    return docs


# --- 2. before-patch hashes ---------------------------------------------
docs = build_corpus()
for label, pat in [
        ("golden", os.path.join(JS, "tests/golden/inputs/*.json")),
        ("toon67", os.path.join(JS, "tests/toon67/fixtures/*.json"))]:
    for path in sorted(glob.glob(pat)):
        try:
            docs[f"{label}/{os.path.basename(path)}"] = json.load(open(path))
        except Exception:
            pass  # concat-objs is intentionally not JSON
baseline = json.load(open(os.path.join(HERE, "test_fix070_baseline.json")))
# FIX-063 (same packet) legitimately re-forms exactly these two sparse
# golden inputs; toon67's nonuniform fixture stays a list (economy
# gate) and must NOT move. If FIX-063 is ever reverted, this set and
# the baseline note change with it -- loudly, here.
SPARSE_CHANGED = {"golden/logs.json", "golden/rows-nulls.json"}
# fix001.6 (Dec 18, 2026): rows-floats legitimately moves -- thirty
# -0.0 values the old encoder silently wrote as 0. Classified by
# diff (only '-0.0' lines), named here so any OTHER move still fails.
PANEL_CHANGED = SPARSE_CHANGED | {"golden/rows-floats.json"}
encoded, moved = {}, []
for name, doc in list(docs.items()):
    if not isinstance(doc, (dict, list)):
        # 0212: scalars refuse by name now; not a byte-move.
        try:
            toon2.encode(doc); moved.append(name + " (scalar encoded!)")
        except ValueError:
            pass
        del docs[name]; continue
    encoded[name] = toon2.encode(doc)
    if hashlib.sha256(encoded[name].encode()).hexdigest() != baseline["hashes"][name]:
        moved.append(name)
check(f"byte-identical to before-patch ({len(docs)} docs, sparse pair aside)",
      set(moved) == PANEL_CHANGED, f"moved={sorted(moved)}")
check("sparse pair got smaller (063, not a 070 regression)",
      all(len(encoded[n]) < baseline["lens"][n] for n in SPARSE_CHANGED),
      ", ".join(f"{n} {baseline['lens'][n]}->{len(encoded[n])}"
                for n in sorted(SPARSE_CHANGED)))
uniform = [n for n in docs if n.startswith("uniform-")]
check(f"uniform tables byte-identical ({len(uniform)}/300)",
      len(uniform) == 300 and not [n for n in uniform if n in moved])

# --- cache contract -------------------------------------------------------
check("no string cache outside an encode", U._STRING_CACHES.get() is None)
toon2.encode([{"a": "x", "n": i} for i in range(50)])
check("string caches dead after encode (nothing retained)",
      U._STRING_CACHES.get() is None)
saved = U._STRING_CACHE_MAX_ENTRIES
try:
    U._STRING_CACHE_MAX_ENTRIES = 10
    with U.encode_string_caches():
        for i in range(500):
            needs_quoting(f"plain-{i}")
        needs_quoting("z" * 5000)
        caches = U._STRING_CACHES.get()
        check("cache bounded + long strings never retained",
              len(caches[0]) <= 10
              and all(len(k) <= 256 for k in caches[0]),
              f"entries={len(caches[0])}")
finally:
    U._STRING_CACHE_MAX_ENTRIES = saved
doc = [{"a": "42", "b": f"u{i}", "n": i} for i in range(40)]
check("re-encode identical (cache cannot serve stale bytes)",
      toon2.encode(doc) == toon2.encode(doc))

# --- 3. JS parity + needsQuoting agreement --------------------------------
node_script = r"""
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { parseJsonLossless }
  from '__JS__/engine/pyvalue.mjs';
import { encode, needsQuoting }
  from '__JS__/engine/toon.mjs';
const req = JSON.parse(readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify({
  hashes: req.docs.map((t) => {
    try { return createHash('sha256').update(encode(parseJsonLossless(t).value)).digest('hex'); }
    catch (e) { return 'ERR ' + e.message; } }),
  quoting: req.probes.map((s) => needsQuoting(s)),
}));
"""
node_script = node_script.replace("__JS__", JS)

names = list(docs)
probes = fuzz[::12]  # 5,000 of the fuzz strings
proc = subprocess.run(
    ["node", "--input-type=module", "-e", node_script],
    input=json.dumps({"docs": [json.dumps(docs[n]) for n in names],
                      "probes": probes}),
    capture_output=True, text=True, timeout=180)
if proc.returncode != 0:
    check("JS harness ran", False, proc.stderr[:400])
else:
    js = json.loads(proc.stdout)
    bad = [n for n, h in zip(names, js["hashes"])
           if hashlib.sha256(encoded[n].encode()).hexdigest() != h]
    check(f"JS/Python byte parity ({len(names)} docs)", not bad, f"{bad[:6]}")
    qbad = [s for s, q in zip(probes, js["quoting"]) if needs_quoting(s) != q]
    check(f"JS needsQuoting == Python ({len(probes)} probes)",
          not qbad, f"{qbad[:5]!r}")

print()
print("FAILURES:", FAILURES if FAILURES else "none")
sys.exit(1 if FAILURES else 0)
