# FIX-073 gate regression suite — TokenCrunch's safety gates, tested as
# gates (Dec 17, 2026).
#
# Why this file exists, in one measurement: the three dialect suites
# (test_fix001.py, test_fix044_051.py, test_fix053.py) pin the TOON file
# format very well — utils 94%, encoder 83%, decoder 80% line coverage —
# but app_engine.py sat at 35% (155/438 executable lines), and when the
# Dec 17, 2026 16:04 audit deleted or widened 31 named guards one at
# a time in a /tmp copy (each mutant the way a careless refactor would
# actually do it — no random operator flips), 22 of the 31 sabotaged
# engines still passed every shipped suite. The survivors included the
# TOON round-trip gate forced always-pass, the NO-GAIN honesty rule
# deleted, the Headroom recovery proof deleted, lossless_only=False, CCR
# enabled, the token count replaced by len//4, and the FIX-051 read-back
# newline="" dropped. The code was correct; the armour was missing, so a
# future speedup or refactor could have broken a fail-closed gate in
# silence. This suite is that armour: checks that pass on clean code
# and kill 21 of those 22 survivors (the last, A9, proven equivalent) (app_engine coverage 35% -> 66% as
# measured with the prototype). Each check names the mutant it kills, so
# a future editor can see what a "harmless" simplification would cost
# before deleting the check that caught it.
#
# The 3 survivors this file originally did NOT chase were re-examined
# Dec 17, 2026 late (v1.22, the author's pick) against the CURRENT engine,
# because two of the classifications had aged out:
#   * E1 uniform key-set widening — byte-identical in the pre-sparse
#     engine (the decode-simulation gate saved it), and still identical
#     on 1,152 fuzzed heterogeneous cases, BUT a reserved "@v2" field
#     FORCES the v2 plan without the lossless simulation, so the widened
#     mutant silently drops the odd key there. Killed below.
#   * D2 tag-range check — the fall-through still raises for 99/-1, but
#     Python equality makes True == 1 and 1.0 == 1, so without the range
#     check's type test a bool/float tag is ACCEPTED as tag 1. Killed
#     below with non-integer tags, not just out-of-range ones.
#   * A9 final-tier match — proven EQUIVALENT below, not chased: for the
#     JSON-typed data the pipeline can hold, json-normalized equality
#     implies strict equality, so the weaker tier can never be the one
#     that carries a result. The implication is pinned as a property
#     check so a future change to either equality re-opens it loudly.
# The depth-cap mutant is caught by RecursionError rather than by the
# clean reason_code, and is named as such at its check.
#
# Still untested after this file (named so the next pass starts there,
# not from scratch): main()'s batch JSONL worker loop,
# _convert_json_cell, and the key-folding pair (_apply_key_folding /
# _expand_paths, unused options). JS/Kotlin gate strength is unmeasured;
# this file is the Python canonical tree only.
#
# Paths: everything this suite imports is resolved relative to THIS
# file, never a hardcoded canonical path. That matters beyond tidiness —
# the audit found the shipped suites hardcoded
# <local-workspace>/compressor-v119, so a copy of the tree silently
# tested the ORIGINAL engine instead of itself, which is exactly how a
# mutant (or a staged fix) hides. A copy of this tree tests itself.
#
# Run with the compressor venv python (real tiktoken + real Headroom —
# the headroom checks below run the genuine crusher, and the pinned
# token count is a genuine cl100k count; stub versions would prove
# nothing about either):
#   <local-workspace>/compressor-v116/venv/bin/python test_gates.py
#
# Record: <local-workspace>/audit-evidence/2026-12-17-1604/f-tokencrunch.md
# (coverage + mutation method and numbers) and the prototype beside it,
# f-tokencrunch-test_gates-prototype.py, which this file lands.
import atexit
import json
import os
import shutil
import sys
import tempfile
import types

# This tree first on sys.path, resolved from __file__ — see "Paths" in
# the header. app_engine and toon2 must be the copies beside this test,
# even if some other compressor tree is importable in the environment.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import app_engine as E
from toon2 import encode, decode
from toon2.encoder import _strict_equal

FAILURES = []


def check(name, ok, detail=""):
    # Same harness shape as the dialect suites (PASS/FAIL line per check,
    # FAILURES summary, exit code) so all four suites read identically in
    # a run log and a failure is never hidden behind a traceback format
    # change.
    print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""))
    if not ok:
        FAILURES.append(name)


# Every process_file probe gets its own scratch directory, removed at
# exit. Isolation matters: several checks assert that NO output file was
# written, and that assertion is only meaningful in a directory nothing
# else has ever written to.
_SCRATCH = []


def _cleanup_scratch():
    for d in _SCRATCH:
        shutil.rmtree(d, ignore_errors=True)


atexit.register(_cleanup_scratch)


def proc(text, mode="toon"):
    """Run one real process_file job on real files; return (result,
    output_exists). Files, not mocks, because half the gates under test
    (NO-GAIN writes nothing, recovery mismatch removes the output, the
    FIX-051 byte read-back) are statements about what is on disk."""
    d = tempfile.mkdtemp(prefix="tokencrunch-gates-")
    _SCRATCH.append(d)
    i, o = os.path.join(d, "i.json"), os.path.join(d, "o.txt")
    with open(i, "wb") as fh:
        fh.write(text if isinstance(text, bytes) else text.encode())
    r = E.process_file({"job_id": "t", "mode": mode,
                        "input_path": i, "output_path": o})
    return r, os.path.exists(o)


def raises(fn):
    # Decoder corruption checks care that decode REFUSES, not which
    # exception type carries the refusal — pinning the type here would
    # make the suite brittle against a diagnostics refactor while adding
    # no safety. (The dialect suites pin the exact unknown_tag /
    # tag_mismatch / unknown_version strings where those are the point.)
    try:
        fn()
        return False
    except Exception:
        return True


# --- Equality: bool is not int, in BOTH copies ---------------------------
# A1/E3: Python's True == 1 is the classic silent type drift, and the
# engine carries two strict-equality implementations (app_engine's gate
# yardstick and the encoder's simulation check) that can drift
# separately — so each is pinned separately. Either one accepting
# True == 1 would let a bool become a number through a gate that
# reported "identical".
check("A1 strict_equal True!=1",
      not E.strict_equal(True, 1) and not E.strict_equal({"a": False}, {"a": 0}))
check("E3 encoder _strict_equal True!=1", not _strict_equal(True, 1))

# --- CCR scan: new refs are offload, quoted refs are content -------------
# A3: a <<ccr:...>> reference the input did not contain means the crusher
# offloaded data behind a store this standalone app cannot resolve —
# silent data loss if kept. The paired check matters just as much: the
# same text already present in the input is quoted content, and a scan
# that rejected it would refuse legitimate files that merely MENTION a
# CCR ref. The mutant inverted the detection; only the pair catches both
# directions.
check("A3 CCR new ref detected",
      E.has_ccr_marker("x <<ccr:0123abcd,1>>", reference="x"))
check("A3 CCR quoted ref allowed",
      not E.has_ccr_marker("x <<ccr:0123abcd,1>>",
                           reference="x <<ccr:0123abcd,1>>"))

# --- Admission sniff: binary never reaches the encoders ------------------
# A4/A14: a NUL byte is definitive binary; the non-printable-ratio
# backstop catches binary that happens to contain no NUL in the sniffed
# window; and clean repetitive JSON must still be admitted, because an
# over-eager sniff would refuse exactly the log-shaped files TokenCrunch
# exists for.
check("A4 NUL is binary", E.looks_binary(b'{"a":1}\x00' + b" " * 50))
check("A14 ratio backstop", E.looks_binary(bytes([1, 2, 3, 4] * 10) + b"a" * 40))
check("A14 clean text admitted", not E.looks_binary(b'{"a": "hello"}\n' * 20))

# --- Depth cap, end to end -----------------------------------------------
# A5: 600 levels against the 512 cap. End to end through process_file,
# not just the walker, because the contract is a clean ERROR with the
# nesting-too-deep reason and no output — the iterative walk must refuse
# it without blowing the Python stack. (With the cap mutant-deleted this
# input dies by RecursionError instead; either way it must never come
# back OK, and on clean code the exact reason_code is pinned.)
deep = 1
for _ in range(600):
    deep = [deep]
r, exists = proc(json.dumps(deep))
check("A5 depth cap",
      r["status"] == "ERROR" and r.get("reason_code") == "nesting-too-deep"
      and not exists, r["status"])

# --- The TOON candidate gates --------------------------------------------
# A6 char gate: an encoding that is not smaller than the current form is
# not a candidate at all. Feeding run_toon a one-character "current form"
# makes any real encoding larger, so a non-None return can only mean the
# gain check is gone.
st = []
enc, how = E.run_toon({"aaaa": "bbbb"}, "x", st)
check("A6 char-gain gate", enc is None, str(st))

# A7 round-trip gate — the single most important test in this file,
# because it IS the lossless contract. Its original witness, an
# edge-space key, was RETIRED Dec 17, 2026 when quoted keys made it
# lossless (fix001.5) -- a gate test whose lossy example stops
# being lossy would silently stop testing the gate. The witness is
# now a non-finite float handed straight to run_toon (the JSON layer
# refuses these earlier, which is the point: only this gate stands
# here): the encoder writes it as null, the padded current form makes
# the loss look like a huge win, and run_toon must DISCARD it and say
# so. The always-pass mutant dies here exactly as before.
st = []
enc, how = E.run_toon({"a": float("inf")}, "x" * 200, st)
check("A7 lossy TOON discarded",
      enc is None and any("DISCARDED" in s for s in st), str(st))

# --- NO-GAIN honesty -------------------------------------------------------
# A8: prose is not JSON and cannot compress, so the honest answer is
# NO-GAIN and NO output file (the author's Dec 2, 2026 decision). Writing a
# same-size copy and claiming OK would corrupt every downstream savings
# number; the mutant that deleted the gate did exactly that, green.
r, exists = proc("just some prose that is not json at all, repeated. " * 5)
check("A8 NO-GAIN writes nothing", r["status"] == "NO-GAIN" and not exists,
      r["status"])

# --- Tokens are measured, never estimated --------------------------------
# A13: pin a real cl100k_base count. The string is chosen so the chars//4
# estimator the mutant substituted gives a different answer (44 chars
# // 4 = 11, measured = 10) — a pin an estimator could also satisfy
# would guard nothing. A wrong count corrupts the NO-GAIN decision,
# which is why the panel tool's fallback is deliberately absent here.
check("A13 real token count",
      E.count_tokens("hello world, this is a test of the tokenizer") == 10)

# --- FIX-051 paired half: verification reads the bytes on disk -----------
# A15: a CR inside a KEY is unescapable in the dialect (keys are never
# quoted), so the written file genuinely contains a raw CR. The final
# verification must read it back with newline="" — text-mode universal
# newlines would translate the CR away, verify a copy that does not
# exist on disk, and fail (or worse, record a SHA of translated bytes).
# OK here proves the proof ran on the real bytes; dropping newline=""
# turns this exact input into a verify failure.
rows = [{"a\rb": i, "name": f"person{i}", "city": "Exampleton"} for i in range(30)]
r, exists = proc(json.dumps({"rows": rows}, indent=2))
check("A15 CR-key final bytes", r["status"] == "OK" and exists,
      r["status"] + str(r.get("stages")))

# --- Encoder structure: heterogeneous rows, reserved field names ---------
# E1: rows whose key sets differ must keep every key through whatever
# form the planner picks — a tabular shortcut that dropped the odd key
# would be silent loss the round-trip check here makes loud.
# E2: "@v2" as a DATA field name collides with the v2 header marker, so
# it is reserved (^@v\d+$) and forces the tagged form, where the name
# rides as a normal field ahead of the marker. Round-trip alone cannot
# see the E2 mutant — without the reserved check the encoder's own
# simulation still saves the DATA, but emits different bytes (extra
# tagged columns, or an untagged {@v2,a} header), which is a JS-parity
# break. Hence three checks: round-trip, tagged form present, and an
# exact byte golden.
for name, data in [
        ("E1 hetero",
         {"rows": [{"a": {"x": 1}, "b": 2}, {"a": {"x": 2}, "c": 4}] * 10}),
        ("E2 reserved @v2",
         {"rows": [{"a": "x", "@v2": 1}, {"a": "y", "@v2": 2}]})]:
    t = encode(data)
    check(name + " round-trip", E.strict_equal(decode(t), data), repr(t[:100]))
check("E2 reserved is tagged",
      "@tags" in encode({"rows": [{"a": "x", "@v2": 1}, {"a": "y", "@v2": 2}]}))
check("E2 reserved bytes",
      encode({"rows": [{"@v2": 1, "a": "x"}, {"@v2": 2, "a": "y"}]})
      == 'rows[2]{@v2,a,@v2}:\n  @tags {"@v2":[3,3]}\n  1,x\n  2,y')

# --- Decoder corruption: corrupt v2 payloads are refused -----------------
# D2-D6: the downstream half of lossless. An encoder gate proves what WE
# write; these prove a payload that was corrupted (or written by
# something that did not follow the format) is refused loudly instead of
# decoded into plausible wrong data. The fixture is a real v2 table whose
# columns mix bool/string, null/string and object/array, so every column
# is tagged; 100 rows because 30 stays in list form under the encoder's
# v2-must-be-clearly-smaller margin, and a fixture that is not actually
# v2 would make every corruption check below vacuous — which is why the
# fixture itself is checked first.
rows = [{"a": True if i % 2 else "42", "b": None if i % 2 else "42",
         "c": {"x": i} if i % 2 else [i]} for i in range(100)]
good = encode({"rows": rows})
check("v2 fixture is v2",
      "@tags" in good and E.strict_equal(decode(good), {"rows": rows}))
lines = good.splitlines()
tags = json.loads(lines[1].strip()[len("@tags "):])


def with_tags(mut):
    """Rebuild the v2 text with ONE promise in the @tags metadata broken.
    Everything else — header, rows, spacing — stays byte-identical, so a
    refusal can only be credited to the check that owns that promise."""
    t = json.loads(json.dumps(tags))
    mut(t)
    return "\n".join(
        [lines[0], "  @tags " + json.dumps(t, separators=(",", ":"))]
        + lines[2:])


# D3: @tags naming a column the header does not have.
check("D3 @tags unknown column",
      raises(lambda: decode(with_tags(lambda t: t.update(zz=[0] * 100)))))
# D4: a tag array longer than the row count — metadata and rows disagree
# about the table's shape, so neither can be trusted.
check("D4 @tags wrong length",
      raises(lambda: decode(with_tags(
          lambda t: t.__setitem__("c", t["c"] + [1])))))
# D2: an unknown tag raises. The tag used is 99, deliberately NOT the
# next allocatable value: the enum runs 0-7 today and a future format
# extension may legitimately claim 8 (FIX-063's absent-cell tag is
# exactly that proposal), so pinning "8 raises" would make this suite
# fight a sanctioned extension instead of guarding the contract, which
# is only that a tag nobody has defined is refused.
check("D2 unknown tag 99",
      raises(lambda: decode(with_tags(
          lambda t: t["c"].__setitem__(0, 99)))))
# D5/D6: retag a cell whose text cannot honour the tag — a bool tag (4)
# or null tag (5) placed on a JSON-looking-string cell (tag 7, the "42"
# strings) must raise tag_mismatch, never coerce "42" into True or None.
# The columns are found from the fixture's own tags rather than hardcoded
# letters, so a planner change that reorders tagging cannot silently
# point these checks at the wrong column.
col_a = next(c for c in tags if 4 in tags[c])   # the bool/string column
col_b = next(c for c in tags if 5 in tags[c])   # the null/string column
check("D5 bool tag on non-bool", raises(lambda: decode(with_tags(
    lambda t: t[col_a].__setitem__(
        tags[col_a].index(7) if 7 in tags[col_a] else 0, 4)))))
check("D6 null tag on non-null", raises(lambda: decode(with_tags(
    lambda t: t[col_b].__setitem__(
        tags[col_b].index(7) if 7 in tags[col_b] else 0, 5)))))

# --- Headroom recovery proof ----------------------------------------------
# A10: every kept Headroom output must survive an independent recovery
# parse of the final written bytes, data-compared against the input.
# First the clean run, with the REAL crusher, must come back OK and
# verified — without that, the mismatch check below could pass merely
# because headroom mode never works at all. Then recovery is
# monkeypatched to return different data: that is the only honest way to
# reach this branch without a corrupt crusher, and what is under test is
# not the parser but the GATE — mismatch must fail closed as
# FAILED-VERIFY-HEADROOM and the unverified output must be REMOVED, not
# left on disk for a caller to pick up. The original function is restored
# in a finally so a failure here cannot poison later checks.
rows = [{"id": i, "name": f"person{i}", "city": "Exampleton", "note": "same text"}
        for i in range(30)]
doc = json.dumps({"rows": rows}, indent=2)
r, exists = proc(doc, mode="headroom")
check("headroom clean OK+verified",
      r["status"] == "OK" and r.get("headroom_verified"), r["status"])
orig = E.recover_headroom_output
try:
    E.recover_headroom_output = lambda text: {"rows": []}
    r, exists = proc(doc, mode="headroom")
    check("A10 recovery mismatch fails closed",
          r["status"] == "FAILED-VERIFY-HEADROOM" and not exists, r["status"])
finally:
    E.recover_headroom_output = orig

# --- Safe crusher configuration is a contract, not a default -------------
# A11/A12: lossless_only=True and CCR disabled are the two settings that
# make Headroom safe in a standalone file compressor, and both mutants
# (lossless_only=False, CCR enabled=True) stayed green everywhere,
# because no behavioural test on small inputs can see them — the crusher
# only behaves lossily on inputs big enough to trigger it. So the kwargs
# _safe_crusher passes are captured directly with fake headroom modules:
# no crusher behaviour is needed, only the configuration it is ASKED for.
# The real modules are restored afterwards, including the case where they
# were never imported.
captured = {}
fake = types.ModuleType("headroom")
fake_cfg = types.ModuleType("headroom.config")
fake.SmartCrusher = lambda **kw: captured.update(kw) or object()
fake.SmartCrusherConfig = lambda **kw: ("crusher", kw)
fake_cfg.CCRConfig = lambda **kw: ("ccr", kw)
saved = {k: sys.modules.get(k) for k in ("headroom", "headroom.config")}
try:
    sys.modules["headroom"], sys.modules["headroom.config"] = fake, fake_cfg
    E._safe_crusher()
finally:
    for k, v in saved.items():
        if v is None:
            sys.modules.pop(k, None)
        else:
            sys.modules[k] = v
check("A11 lossless_only=True",
      captured.get("config") == ("crusher", {"lossless_only": True}),
      str(captured))
check("A12 CCR disabled",
      captured.get("ccr_config", (None, {}))[1].get("enabled") is False,
      str(captured))

# --- FIX-073 remaining mutants (Dec 17, 2026 late, v1.22) ----------------
# E1, the case the simulation does NOT save: a field literally named
# "@v2" forces the tagged plan (its header must never be misread as a
# version marker), and the forced path returns that plan without first
# proving the table lossless. With exact key sets that is safe; widen
# _uniform_key_set_fields to accept heterogeneous rows and the forced
# table is built from the FIRST row's fields, silently dropping every
# later key -- proven on a mutant copy (z=9 vanished, round-trip False),
# while 1,152 non-reserved heterogeneous fuzz cases stayed
# byte-identical, which is why this looked equivalent in 2026-12-17's
# first pass. The checks are observable (round-trip + the odd key in the
# output), not a mirror of the field finder.
for name, data in [
        ("E1 reserved hetero small",
         {"rows": [{"@v2": 1, "a": "x"}, {"@v2": 2, "a": "y", "z": 9}]}),
        ("E1 reserved hetero sparse",
         {"rows": [dict({"@v2": i, "a": f"n{i}"},
                        **({"z": i} if i % 2 else {})) for i in range(20)]})]:
    t = encode(data)
    check(name + " keeps odd key",
          E.strict_equal(decode(t), data) and "z" in t, repr(t[:160]))

# D2, the tags the fall-through does NOT catch: 99 and -1 raise either
# way, but True == 1 and 1.0 == 1 in Python, so a decoder without the
# range check's isinstance/bool test accepts a bool or float tag as
# tag 1 and decodes the object cell as if the metadata were valid
# (proven on a mutant copy; false was accepted as tag 0 and returned
# the raw JSON text as a string -- plausible wrong data). Corrupt
# metadata must refuse whatever JSON type it arrives in.
_d2rows = [{"a": {"x": i}, "b": i} for i in range(20)]
_d2good = encode({"rows": _d2rows})
_d2lines = _d2good.splitlines()
_d2tags = json.loads(_d2lines[1].strip()[len("@tags "):])


def _d2_with_tag(value):
    t = json.loads(json.dumps(_d2tags))
    t[next(iter(t))][0] = value
    return "\n".join(
        [_d2lines[0], "  @tags " + json.dumps(t, separators=(",", ":"))]
        + _d2lines[2:])


for _label, _value in (("true", True), ("1.0", 1.0), ("false", False),
                       ("8.0", 8.0), ("string", "1")):
    check(f"D2 non-integer tag {_label} refused",
          raises(lambda v=_value: decode(_d2_with_tag(v))))

# A9, proven equivalent rather than chased. The json-normalized tier in
# run_toon and the final-bytes check only runs when strict_equal has
# already FAILED, over data that is JSON-typed by construction (the
# pipeline's data comes from json.loads / strict JSONL; the decoder
# returns only str/int/float/bool/None/dict/list). For that domain,
# _json_normalized equality IMPLIES strict equality: JSON text keeps
# true apart from 1, "1" apart from 1, null apart from everything, and
# dict/list structure exact -- the one place strict is looser is
# int/float by value (1 vs 1.0), which normalized text actually
# DISTINGUISHES. So no input can fail strict and pass normalized, and
# deleting or inverting the tier changes nothing observable. A mock
# that reached it would pin the mock. Instead the implication itself is
# pinned over the value pool and container mutations: if a future edit
# loosens either equality (say, normalized starts folding types), this
# check goes red and A9 must be re-examined as a live tier.
_pool = [None, True, False, 0, 1, 2, -1, 0.0, -0.0, 1.0, 2.5, 1e30,
         10 ** 30, "", "1", "true", "null", "x", "caf\u00e9", [], {},
         [1], [1.0], [True], {"a": 1}, {"a": 1.0}, {"a": True},
         {"a": [1, "x"]}, {"b": 1}]
_a9_bad = []
_a9_strict_only = 0
for _a in _pool:
    for _b in _pool:
        _norm = E._json_normalized(_a) == E._json_normalized(
            json.loads(E._json_normalized(_b)))
        if _norm and not E.strict_equal(_a, _b):
            _a9_bad.append((_a, _b))
        if E.strict_equal(_a, _b) and not _norm:
            _a9_strict_only += 1
check("A9 normalized implies strict (tier unreachable)",
      not _a9_bad, str(_a9_bad[:4]))
# Non-vacuity: strict really is the looser relation on this pool (1 vs
# 1.0 and friends), so the implication above is not two equal relations
# agreeing by construction.
check("A9 strict is looser than normalized", _a9_strict_only > 0,
      str(_a9_strict_only))

print()
print("FAILURES:", FAILURES if FAILURES else "none")
sys.exit(1 if FAILURES else 0)
