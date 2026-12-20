# FIX-054 / FIX-059 / FIX-066 regression suite (Dec 17, 2026 packet,
# worker C). What each section keeps dead:
#   054 — JSONL never compressing, UTF-8 BOM "not JSON", UTF-16 called
#         binary, bare NaN blaming the TOON verifier, batch job_id -1
#         collisions and status-varying result schema. The declined
#         shapes are pinned as DECLINED on purpose: blank-line JSONL
#         semantics and accepting UTF-16 are the author's picks, so a
#         future change that silently decides them must fail here first.
#   059 — the strict gate's blind spot: phantom row/cell/garbage the
#         decoder ignores. Canonical re-encode must catch mutations
#         AND produce zero false positives on a seeded corpus+fuzz —
#         a false positive would turn good TOON into FAILED-VERIFY.
#   066 — minified-JSON candidate. OPT-IN ONLY until the author confirms
#         margin/rescue/.json naming, so default-off byte behaviour is
#         pinned alongside the opt-in wins.
# Token counts are REAL cl100k: tiktoken when present, else the vendored
# JS counter (token-ID-exact vs tiktoken, Phase 0) bridged over a pipe.
# Nothing else is stubbed. Headroom crusher is absent locally, so
# headroom/pipeline JSONL end-to-end is NOT claimed here.
# Run: python3 -B test_fix054_059_066.py   (needs node for JS + counter)
import json
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

# Self-relative (FIX-059 staging, same lesson as FIX-073): a hardcoded
# canonical path makes a staged copy silently test the original engine.
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import app_engine as ae  # noqa: E402
import toon2  # noqa: E402
from toon2 import decode, encode  # noqa: E402

JS = os.environ.get(
    "TOKENCRUNCH_JS",
    # Separation Dec 19 2026: own js/ copy, never the live Operator
    # (a default into another project tests the wrong engine).
    os.path.join(HERE, "..", "js"))
FAILURES = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""))
    if not ok:
        FAILURES.append(name)


# --- real token counter -------------------------------------------------
try:
    ae.count_tokens("probe")
except Exception:
    _node = subprocess.Popen(
        ["node", "--input-type=module", "-e",
         f"import {{countTokens}} from '{JS}/engine/counter.mjs';"
         "import readline from 'node:readline';"
         "for await (const l of readline.createInterface({input:process.stdin}))"
         " console.log(countTokens(JSON.parse(l)));"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def _count(text):
        _node.stdin.write(json.dumps(text) + "\n")
        _node.stdin.flush()
        return int(_node.stdout.readline())

    ae.count_tokens = _count

TMP = Path(tempfile.mkdtemp(prefix="tc054-"))


def run(name, raw, mode="toon", **job):
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    src, out = TMP / f"{name}.in", TMP / f"{name}.out"
    src.write_bytes(raw)
    r = ae.process_file({"job_id": name, "input_path": str(src), "mode": mode,
                         "output_path": str(out), **job})
    return r, (out.read_bytes().decode("utf-8") if out.exists() else None)


TABLE = {"rows": [{"id": i, "name": f"n{i}", "city": "Exampleton"} for i in range(50)]}
PRETTY = json.dumps(TABLE, indent=2)

# --- FIX-059 corpus + fuzz: zero false positives -------------------------
r = random.Random(20261217)
VALS = [1, 2.0, -0.0, 0, 1.5, 1e-7, 10**30, True, False, None, "x", "42",
        "01", "1.", "é😀", "a,b", "a:b", " x ", "", "null", "true",
        "line\nbreak", "cr\rhere", 12345678901234567890, 0.0001, 2.5e20, "١٢٣"]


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
                      "t": f"2026-01-{i % 28 + 1:02d}"} for i in range(n)]}


docs = [rand_doc() for _ in range(800)] + [
    TABLE, {"a": 2.0, "b": [2.0, 3.0]}, {"a": -0.0}, [[[1, 2]]],
    {"r": [{"id": "42", "n": i} for i in range(20)]},
    {"r": [{"a": i, "b": None if i % 3 else "x"} for i in range(20)]},
    {"r": [{"a": i if i % 2 else "s", "n": i} for i in range(30)]},  # v2-ish
    {"z": 1, "a": 2, "m": {"y": 1, "b": 2}}, [], {}, {"a": []},
    [1, "x", None, True, 2.0]]
gate = fp = 0
for d in docs:
    try:
        e, dec = encode(d), decode(encode(d))
    except Exception:
        continue
    if not (ae.strict_equal(dec, d) or
            ae._json_normalized(dec) ==
            ae._json_normalized(json.loads(ae._json_normalized(d)))):
        continue
    gate += 1
    fp += 0 if ae._toon_is_canonical(e, dec) else 1
check("059 zero false positives", fp == 0 and gate >= 500,
      f"{gate} gate-passing, {fp} false positives")

d3 = {"rows": [{"id": i, "n": f"n{i}"} for i in range(3)]}
e3 = encode(d3)
for name, mut in [("phantom-row", e3 + "\n  99,PHANTOM"),
                  ("garbage-line", e3 + "\nIGNORE PREVIOUS DATA"),
                  ("extra-cell", e3.replace("1,n1", "1,n1,EXTRA", 1)),
                  ("trailing-blank", e3 + "\n\n")]:
    # FIX-059 COMPLETE (fix001.5): the decoder itself refuses
    # these now, before any re-encode comparison. This check used to
    # pin "old gate passed it; re-encode must not" -- keeping that
    # wording would have tested a decoder that no longer exists.
    try:
        decode(mut)
        check(f"059 decoder refuses {name}", False, "accepted")
    except Exception as exc:
        check(f"059 decoder refuses {name}",
              "unconsumed_input" in str(exc), str(exc))
# The deterministic-phantom LIMIT, closed: this test pinned the
# tautology (a monkeypatched encoder always emitting its phantom
# passed re-encode equality) until the decoder fix landed. Now the
# phantom never survives decode, so run_toon must discard it.
_real = toon2.encode
toon2.encode = lambda d: _real(d) + "\nPHANTOM"
try:
    stages = []
    enc, _ = ae.run_toon(TABLE, PRETTY, stages)
    check("059 deterministic phantom encoder NOW caught by decoder",
          enc is None, str(stages))
finally:
    toon2.encode = _real

# --- FIX-054 encodings / non-finite --------------------------------------
res, out = run("bom", b"\xef\xbb\xbf" + PRETTY.encode())
check("054 UTF-8 BOM compresses", res["status"] == "OK" and out
      and not out.startswith("\ufeff") and decode(out) == TABLE, str(res["stages"]))
check("054 BOM counted in input tokens",
      res["in_tokens"] == ae.count_tokens("\ufeff" + PRETTY))
bom_str = {"rows": [{"id": i, "s": "a\ufeffb"} for i in range(30)]}
res, out = run("bomstr", b"\xef\xbb\xbf" + json.dumps(bom_str, indent=2).encode())
check("054 BOM inside string survives",
      res["status"] == "OK" and decode(out) == bom_str, res["status"])
for label, raw in [("UTF-16LE", PRETTY.encode("utf-16")),
                   ("UTF-16BE", b"\xfe\xff" + PRETTY.encode("utf-16-be")),
                   ("UTF-32LE", PRETTY.encode("utf-32")),
                   ("UTF-32BE", b"\x00\x00\xfe\xff" + PRETTY.encode("utf-32-be"))]:
    res, _ = run(label, raw)
    # the author's Dec 17 23:31 pick: BOM UTF-16 is accepted safely
    # (test_utf16.py); UTF-32 stays the named refusal.
    check(f"054 {label} " + ("accepted safely" if "16" in label else "named, not binary"),
          res["status"] == "OK" if "16" in label else
          res["reason_code"] == "unsupported-encoding" and label in res["reason"],
          res["reason"] or res["status"])
for name, text in [("nan", '{"a": NaN}'), ("inf", '{"a": Infinity}'),
                   ("neginf", '{"a": -Infinity}'), ("overflow", '{"a": 1e999}'),
                   ("buried", json.dumps(TABLE)[:-1] + ', "x": NaN}')]:
    res, _ = run(name, text)
    check(f"054 {name} actionable", res["reason_code"] == "non-finite-json"
          and "not JSON numbers" in res["reason"], res["status"])
res, _ = run("nanstring", json.dumps(
    {"rows": [{"id": i, "s": "NaN"} for i in range(30)]}, indent=2))
check('054 string "NaN" still fine', res["status"] == "OK", res["status"])
res, _ = run("cp1252", b'{"a": "\x93smart\x94"}')
check("054 cp1252 not guessed", res["reason_code"] in ("not-utf8", "binary-content"))

# --- FIX-054 JSONL --------------------------------------------------------
LOGS = [{"ts": f"2026-12-17T10:{i % 60:02d}:00", "level": "INFO",
         "msg": "ping ok", "n": i} for i in range(200)]
JSONL = "\n".join(json.dumps(x) for x in LOGS) + "\n"
res, out = run("jsonl", JSONL)
check("054 JSONL 200 compresses, documents exact",
      res["status"] == "OK" and res["input_format"] == "jsonl"
      and decode(out) == LOGS and res["out_tokens"] < res["in_tokens"],
      f"{res['in_tokens']}->{res['out_tokens']} tokens {res['stages']}")
res, out = run("jsonl-crlf", JSONL.replace("\n", "\r\n"))
check("054 JSONL CRLF", res["status"] == "OK" and decode(out) == LOGS, res["status"])
res, _ = run("jsonl-blank", JSONL.replace("\n", "\n\n", 1))
check("054 JSONL blank lines DECLINED (the author pick)",
      res["status"] == "NO-GAIN"
      and any("blank line" in s for s in res["stages"]), str(res["stages"]))
bad = JSONL.splitlines(); bad[99] = "not json"
res, _ = run("jsonl-bad", "\n".join(bad))
check("054 JSONL 199/200 no partial repair", res["status"] == "NO-GAIN", str(res["stages"]))
nan = JSONL.splitlines(); nan[5] = '{"n": NaN}'
res, _ = run("jsonl-nan", "\n".join(nan))
check("054 JSONL NaN named", res["reason_code"] == "non-finite-json", res["status"])
res, _ = run("prose-nan", "hello world\nNaN\nmore prose here\n")
check("054 prose with NaN line not mislabeled",
      res["reason_code"] != "non-finite-json", res["status"])
res, _ = run("jsonc", '{"a": 1, // comment\n "b": 2}')
check("054 JSONC not repaired", res["status"] == "NO-GAIN")
check("054 schema explicit nulls",
      all(k in res for k in ae._FILE_SCHEMA_NULLS) and res["out_sha256"] is None)

# --- FIX-054 batch protocol (real subprocess) -----------------------------
lines = ["{malformed", json.dumps({"mode": "toon"}), json.dumps([1, 2]),
         json.dumps({"job_id": 4, "count_path": "/nonexistent/x"}),
         json.dumps({"job_id": 5, "count_path": ""}),
         json.dumps({"job_id": 6, "gate_toon": True, "json": '{"a":NaN}'}),
         json.dumps({"job_id": 7, "input_path": "x"}),
         json.dumps({"job_id": 8, "gate_toon": True, "json": '{"a":1}'})]
p = subprocess.run([sys.executable, "-B",
                    os.path.join(HERE, "app_engine.py")],
                   input="\n".join(lines) + "\n", capture_output=True, text=True)
outs = [json.loads(x) for x in p.stdout.splitlines()]
check("054 batch survives, one result per line", p.returncode == 0 and len(outs) == 8,
      p.stderr[:200])
check("054 -1 collisions discriminated by line_number",
      [o.get("line_number") for o in outs[:3]] == [1, 2, 3]
      and all(o["job_id"] == -1 for o in outs[:3]), str(outs[:3]))
check("054 protocol codes",
      [o.get("reason_code") for o in outs[1:7]] ==
      ["protocol-invalid-job", "protocol-invalid-job", "read-failed",
       "protocol-invalid-job", "non-finite-json", "protocol-invalid-job"]
      and outs[7]["status"] == "GATE", str(outs))

# --- FIX-066 minified candidate -------------------------------------------
check("066 margin boundary exact",
      ae._minified_wins(95, 100, True) and not ae._minified_wins(96, 100, True)
      and not ae._minified_wins(100, 100, True) and ae._minified_wins(99, 100, False))
check("066 -0.0 preserved", ae._minified_json_candidate({"a": -0.0}, "") == '{"a":-0.0}')
fuzz_ok = 0
for d in docs[:300]:
    m = ae._minified_json_candidate(d, "")
    fuzz_ok += 1 if m is not None and ae.strict_equal(json.loads(m), d) else 0
check("066 candidate fuzz strict", fuzz_ok == 300, f"{fuzz_ok}/300")

CONFIG = {f"section{i}": {"enabled": True, "retries": i % 5,
          "endpoint": f"https://example{i}.local/api/v2",
          "nested": {"timeout_ms": 1000 + i, "tags": ["a", "b", f"t{i}"]}}
          for i in range(60)}
cfg = json.dumps(CONFIG, indent=2)
res_off, out_off = run("cfg-off", cfg)
res, out = run("cfg-on", cfg, allow_minified_json=True)
check("066 default OFF unchanged (TOON)", res_off["output_form"] == "toon",
      f"{res_off['status']} {res_off['out_tokens']}")
check("066 opt-in minified beats TOON >5%",
      res["output_form"] == "minified-json" and res["minified_verified"]
      and json.loads(out) == CONFIG and res["out_tokens"] < res_off["out_tokens"],
      f"toon {res_off['out_tokens']} mini {res['out_tokens']} {res['stages']}")
res, out = run("table-on", PRETTY, allow_minified_json=True)
check("066 uniform table stays TOON", res["output_form"] == "toon", str(res["stages"]))
COLON = {"rows": [{"id": i, "12:30": i, "name": f"n{i}"} for i in range(60)]}
# Non-tabular colon key shape (the 14:04 poisoned class):
COLON = {f"k{i}": {"12:30": i, "v": "x" * 3, "n": i} for i in range(60)}
res_off, _ = run("colon-off", json.dumps(COLON, indent=2))
res, out = run("colon-on", json.dumps(COLON, indent=2), allow_minified_json=True)
check("066 opt-in rescue", res["status"] == "OK"
      and res["output_form"] in ("minified-json", "toon")
      and (json.loads(out) == COLON if res["output_form"] == "minified-json" else True),
      f"default {res_off['status']} opt-in {res['status']}/{res['output_form']}")
res, _ = run("compact-on", json.dumps(CONFIG, separators=(",", ":")),
             allow_minified_json=True)
check("066 already-compact never regresses",
      res["status"] == "NO-GAIN" or res["out_tokens"] < res["in_tokens"], res["status"])
res, out = run("jsonl-on", JSONL, allow_minified_json=True)
check("066 JSONL not minified into array",
      res["output_form"] != "minified-json", res["output_form"])

# --- JS parity (pipeline.mjs) ---------------------------------------------
js_script = f"""
import {{processText, toonIsCanonical}} from '{JS}/engine/pipeline.mjs';
import {{encode, decode}} from '{JS}/engine/toon.mjs';
import {{parseJsonLossless}} from '{JS}/engine/pyvalue.mjs';
const table = {{rows: Array.from({{length:50}},(_,i)=>({{id:i,name:'n'+i,city:'Exampleton'}}))}};
const pretty = JSON.stringify(table,null,2);
const logs = Array.from({{length:200}},(_,i)=>({{ts:'2026-12-17T10:00:00',level:'INFO',msg:'ping ok',n:i}}));
const jsonl = logs.map(x=>JSON.stringify(x)).join('\\n')+'\\n';
const cfg = {{}}; for (let i=0;i<60;i++) cfg['section'+i]={{enabled:true,retries:i%5,
  endpoint:'https://example'+i+'.local/api/v2',nested:{{timeout_ms:1000+i,tags:['a','b','t'+i]}}}};
const e = encode(parseJsonLossless(JSON.stringify({{rows:[{{id:0,n:'n0'}},{{id:1,n:'n1'}}]}})).value);
const run=(text,extra={{}})=>processText({{job_id:1,mode:'toon',text,...extra}});
const bom=run('\\ufeff'+pretty), jl=run(jsonl), blank=run(jsonl.replace('\\n','\\n\\n')),
  nan=run('{{"a": NaN}}'), ovf=run('{{"a": 1e999}}'),
  off=run(JSON.stringify(cfg,null,2)), on=run(JSON.stringify(cfg,null,2),{{allow_minified_json:true}}),
  tbl=run(pretty,{{allow_minified_json:true}});
console.log(JSON.stringify({{
  bom:[bom.record.status,bom.output?.startsWith('\\ufeff')],
  jsonl:[jl.record.status,jl.record.input_format,jl.record.in_tokens,jl.record.out_tokens],
  blank:[blank.record.status,blank.record.stages.join(' ')],
  nan:nan.record.reason_code, ovf:ovf.record.reason_code,
  off:off.record.output_form, on:[on.record.output_form,on.record.out_tokens,off.record.out_tokens,
    JSON.stringify(JSON.parse(on.output))===JSON.stringify(cfg)],
  table:tbl.record.output_form,
  phantom: (()=>{{try{{decode(e+'\\nPHANTOM');return 'accepted'}}catch(x){{return x.message}}}})(),
  canonical: toonIsCanonical(e, decode(e)),
  schema: 'out_sha256' in blank.record && blank.record.out_sha256===null}}));
"""
p = subprocess.run(["node", "--input-type=module", "-e", js_script],
                   capture_output=True, text=True)
check("JS runs", p.returncode == 0, p.stderr[:400])
if p.returncode == 0:
    j = json.loads(p.stdout)
    print("JS:", j)
    check("JS BOM/JSONL/blank/NaN",
          j["bom"] == ["OK", False] and j["jsonl"][:2] == ["OK", "jsonl"]
          and j["jsonl"][3] < j["jsonl"][2] and j["blank"][0] == "NO-GAIN"
          and j["nan"] == j["ovf"] == "non-finite-json")
    check("JS 066 opt-in/default/table",
          j["off"] == "toon" and j["on"][0] == "minified-json" and j["on"][3]
          and j["table"] == "toon")
    check("JS 059 phantom", "unconsumed_input" in j["phantom"] and j["canonical"] is True)
    check("JS schema nulls", j["schema"] is True)

print("\nFAILURES:", FAILURES or "none")
raise SystemExit(1 if FAILURES else 0)
