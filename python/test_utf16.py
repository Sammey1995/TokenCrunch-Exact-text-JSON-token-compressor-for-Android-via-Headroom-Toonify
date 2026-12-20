# Safe UTF-16 (fix001.5, Dec 17, 2026 23:31 CST; the author's pick,
# automatic, no opt-in). BOM only, strict in both languages (tested,
# not assumed -- Python strict and JS TextDecoder fatal have differed
# historically), re-encode byte-identical proof, UTF-32LE BOM not
# misread as UTF-16LE+NUL, no-BOM refused as before, input_encoding
# metadata, encoding-exact restore (formatting honestly NOT exact:
# compression proves data, and no metadata short of the original file
# can restore pretty-print whitespace), cross-engine parity through
# the real JS bytes entry (pipeline.processBytes).
import base64
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
JS = os.environ.get(
    "TOKENCRUNCH_JS",
    # Separation Dec 19 2026: own js/ copy, never the live Operator
    # (a default into another project tests the wrong engine).
    os.path.join(HERE, "..", "js"))
import app_engine as ae  # noqa: E402
from toon2 import decode  # noqa: E402

FAILURES = []
TMP = Path(tempfile.mkdtemp(prefix="tc16-"))


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" -- {detail}" if detail else ""))
    if not ok:
        FAILURES.append(name)


def run(name, raw, mode="toon"):
    src, out = TMP / f"{name}.in", TMP / f"{name}.out"
    src.write_bytes(raw)
    r = ae.process_file({"job_id": name, "input_path": str(src),
                         "mode": mode, "output_path": str(out)})
    return r, (out.read_text(encoding="utf-8") if out.exists() else None)


# A PowerShell-style export: UTF-16LE BOM, CRLF, emoji, JSON document.
# (Prose logs stay NO-GAIN in every encoding -- admission is not a
# compressor; JSONL below is the other admitted shape.)
DOC = {"rows": [{"id": i, "msg": "héllo 😀 ok", "city": "Exampleton", "n": i % 7}
                for i in range(60)]}
TEXT = json.dumps(DOC, indent=2, ensure_ascii=False).replace("\n", "\r\n")
JSONL = "\r\n".join(json.dumps({"ts": f"t{i}", "msg": "ok 😀", "n": i},
                               ensure_ascii=False) for i in range(60)) + "\r\n"
CASES = {
    "le": b"\xff\xfe" + TEXT.encode("utf-16-le"),
    "be": b"\xfe\xff" + TEXT.encode("utf-16-be"),
    "le-jsonl": b"\xff\xfe" + JSONL.encode("utf-16-le"),
    "le-prose": b"\xff\xfe" + "one short log line, nothing structured here at all today\r\n".encode("utf-16-le"),
    "utf8": TEXT.encode(),
    "utf8-bom": b"\xef\xbb\xbf" + TEXT.encode(),
    "no-bom": TEXT.encode("utf-16-le"),
    "utf32le": TEXT.encode("utf-32"),  # FF FE 00 00 -- not UTF-16LE+NUL
    "utf32be": b"\x00\x00\xfe\xff" + TEXT.encode("utf-32-be"),
    "lone-high": b"\xff\xfe\x00\xd8",
    "lone-low": b"\xff\xfe\x00\xdc",
    "dangling": b"\xff\xfe" + TEXT.encode("utf-16-le") + b"\x3d\xd8",
    "odd": b"\xff\xfe" + TEXT.encode("utf-16-le") + b"x",
    "lone-be": b"\xfe\xff\xd8\x00",
}
results = {k: run(k, v) for k, v in CASES.items()}

r, out = results["le"]
check("UTF-16LE PowerShell JSON compresses",
      r["status"] == "OK" and decode(out) == DOC
      and r["input_encoding"] == "utf-16le-bom",
      f"{r['in_tokens']}->{r['out_tokens']} tokens, {r['stages'][:1]}")
check("UTF-16BE same data, same TOON, same tokens",
      results["be"][0]["status"] == "OK" and results["be"][1] == out
      and results["be"][0]["in_tokens"] == r["in_tokens"]
      and results["be"][0]["input_encoding"] == "utf-16be-bom")
check("in_tokens = decoded text with BOM counted (FIX-054 rule)",
      r["in_tokens"] == ae.count_tokens("\ufeff" + TEXT)
      and r["in_bytes"] == len(CASES["le"]))
check("UTF-8 and UTF-8-BOM unchanged outputs",
      results["utf8"][1] == out and results["utf8-bom"][1] == out
      and results["utf8"][0]["input_encoding"] == "utf-8"
      and results["utf8-bom"][0]["input_encoding"] == "utf-8-bom"
      and results["utf8-bom"][0]["in_tokens"] == r["in_tokens"])
check("UTF-16 JSONL compresses as document list",
      results["le-jsonl"][0]["status"] == "OK"
      and results["le-jsonl"][0]["input_format"] == "jsonl")
check("UTF-16 prose honestly NO-GAIN",
      results["le-prose"][0]["status"] == "NO-GAIN",
      results["le-prose"][0]["status"])
check("no-BOM UTF-16 refused exactly as before (binary sniff)",
      results["no-bom"][0]["reason_code"] == "binary-content")
check("UTF-32LE BOM refused as UTF-32, not UTF-16LE+NUL",
      results["utf32le"][0]["reason_code"] == "unsupported-encoding"
      and "UTF-32LE" in results["utf32le"][0]["reason"])
check("UTF-32BE named refusal",
      "UTF-32BE" in results["utf32be"][0]["reason"])
for k in ("lone-high", "lone-low", "dangling", "odd", "lone-be"):
    check(f"strict refusal {k}",
          results[k][0]["reason_code"] == "invalid-utf16",
          results[k][0]["reason"][:90])

# Encoding layer exact; document layer data-exact. Both pinned, and
# the formatting limit pinned too so nobody later claims otherwise.
check("encoding round-trip byte-identical (BOM, CRLF, emoji)",
      ae.encode_input_text(TEXT, "utf-16le-bom") == CASES["le"]
      and ae.encode_input_text(TEXT, "utf-16be-bom") == CASES["be"])
restored = ae.restore_toon_bytes(out, r["input_encoding"])
check("restore: BOM + endianness + exact data",
      restored[:2] == b"\xff\xfe"
      and json.loads(restored[2:].decode("utf-16-le")) == DOC)
check("restore is NOT formatting-byte-exact (honest limit)",
      restored != CASES["le"])

# JS bytes entry: same verdicts, same TOON, same metadata.
node = r"""
import { readFileSync } from 'node:fs';
import { processBytes, restoreToonBytes, encodeInputText }
  from '__JS__/engine/pipeline.mjs';
const req = JSON.parse(readFileSync(0, 'utf8'));
const out = {};
for (const [k, b64] of Object.entries(req.cases)) {
  const { record, output } = processBytes(
    { job_id: k, mode: 'toon', bytes: Buffer.from(b64, 'base64') });
  out[k] = { status: record.status, code: record.reason_code,
             enc: record.input_encoding, inTok: record.in_tokens,
             outTok: record.out_tokens, output,
             sha: record.in_sha256, inBytes: record.in_bytes };
}
out._restore = Buffer.from(restoreToonBytes(out.le.output, 'utf-16le-bom'))
  .toString('base64');
process.stdout.write(JSON.stringify(out));
""".replace("__JS__", JS)
p = subprocess.run(["node", "--input-type=module", "-e", node],
                   input=json.dumps({"cases": {
                       k: base64.b64encode(v).decode()
                       for k, v in CASES.items()}}),
                   capture_output=True, text=True)
check("JS bytes harness ran", p.returncode == 0, p.stderr[:400])
if p.returncode == 0:
    js = json.loads(p.stdout)
    bad = []
    for k, (rec, output) in results.items():
        j = js[k]
        if (j["status"], j["code"], j["enc"], j["inTok"], j["output"]) != (
                rec["status"], rec["reason_code"], rec["input_encoding"],
                rec["in_tokens"], output):
            bad.append((k, j["status"], j["code"], rec["status"],
                        rec["reason_code"]))
    check(f"cross-engine parity ({len(CASES)} byte cases)", not bad, str(bad))
    rest = base64.b64decode(js["_restore"])
    check("JS restore: BOM + exact data",
          rest[:2] == b"\xff\xfe"
          and json.loads(rest[2:].decode("utf-16-le")) == DOC)

print("\nFAILURES:", FAILURES or "none")
raise SystemExit(1 if FAILURES else 0)
