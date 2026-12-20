# Panel guardrails (Dec 18, 2026) — Python half + the generated
# cross-engine skew probe.
#
# Oracle design (DeepSeek, Dec 18): the round-trip gate alone cannot
# prove the classes that matter, because for -0.0 / duplicate keys
# both engines agreed on the lossy result. So: -0.0 is checked with a
# sign oracle, duplicates at the TEXT level, surrogates as escaped
# text, and the skew probe cross-encodes/decodes generated Unicode
# Nd / whitespace / boundary documents both directions and fails
# LOUD on any byte or value divergence (a frozen shared grammar
# table is v3 work; this is the cheap probe the panel asked for).
# Run: python3 test_panel_2026_12_18.py   (node on PATH)
import json
import math
import os
import subprocess
import sys
import tempfile
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
JS = os.environ.get("TOKENCRUNCH_JS_ENGINE",
                    os.path.join(HERE, "..", "js", "engine"))
sys.path.insert(0, HERE)
from toon2 import encode, decode  # noqa: E402
from toon2.encoder import _strict_equal  # noqa: E402
import app_engine  # noqa: E402

FAIL = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + (f" — {detail}" if detail else ""))
    if not ok:
        FAIL.append(name)


def raises(fn, needle):
    try:
        fn(); return False
    except Exception as exc:
        return needle in str(exc)


# --- -0.0, sign oracle -------------------------------------------------------
check("-0.0 plain/table/list signed",
      encode({"a": -0.0}) == "a: -0.0"
      and math.copysign(1, decode("a: -0.0")["a"]) < 0
      and math.copysign(1, decode(encode([{"a": -0.0}] * 3))[0]["a"]) < 0)
check("equality not blind to -0 (engine + app)",
      not _strict_equal(-0.0, 0.0) and not app_engine.strict_equal(-0.0, 0)
      and app_engine.strict_equal(0.0, 0))

# --- depth, surrogates, controls ---------------------------------------------
def nest(n):
    x = 1
    for _ in range(n):
        x = [x]
    return x


check("depth 200 round-trips", decode(encode(nest(199))) == nest(199))
check("too deep encode/decode clean",
      raises(lambda: encode(nest(300)), "too_deep")
      and raises(lambda: decode("\n".join("  "*i + "a:" for i in range(300)) + "\n" + "  "*300 + "b: 1"), "too_deep"))
check("lone surrogate refused, astral fine",
      raises(lambda: encode({"a": "\ud800"}), "lone_surrogate")
      and decode(encode({"a": "\U0001f600"})) == {"a": "\U0001f600"})
for key in ("\x01k", "a\x7fb", "a\x85b", "\x00k", "a\x1fb"):
    text = encode({key: 1, "id": 2})
    check(f"control key {key!r} quoted, no raw control",
          not any(ord(c) < 32 or 127 <= ord(c) <= 159
                  for c in text.replace("\n", ""))
          and decode(text) == {key: 1, "id": 2})
rows = [{"a\x01b": i, "id": i} for i in range(5)]
check("control header declines table, not job",
      "@toon-quoted-keys" in encode(rows) and decode(encode(rows)) == rows)

# --- sparse bailout ------------------------------------------------------------
monster = [{"id": i, f"k:{i}": i} for i in range(500)]
text = encode(monster)
check("sparse monster list, lossless, small",
      "@tags" not in text and len(text) < 30000 and decode(text) == monster,
      f"len={len(text)}")
legit = [{"id": i, "a": "x", **({"err": "e"} if i % 50 == 0 else {})}
         for i in range(200)]
check("legit sparse still tables", "@tags" in encode(legit))

# --- app admission + atomic output ---------------------------------------------
# count_tokens needs tiktoken in the app; stub it with a length proxy
# ONLY here, because these checks are about refusal/publish, and the
# real counter is gated by the golden corpus. Named, not hidden.
app_engine.count_tokens = lambda t: len(t)
with tempfile.TemporaryDirectory() as td:
    def run(name, content, mode="toon"):
        src = os.path.join(td, name)
        with open(src, "w", encoding="utf-8") as fh:
            fh.write(content)
        out = src + ".out"
        r = app_engine.process_file(
            {"job_id": 1, "mode": mode, "input_path": src, "output_path": out})
        return r, out

    r, out = run("dup.json", '{"a":1,"a":2}')
    check("duplicate key named refusal, no output",
          r["reason_code"] == "duplicate-key" and not os.path.exists(out))
    r, out = run("dup.jsonl", '{"a":1,"a":2}\n{"a":3}\n')
    check("duplicate JSONL key refused", r["reason_code"] == "duplicate-key")
    r, out = run("surr.json", '{"a":"\\ud800"}')
    check("lone surrogate named refusal", r["reason_code"] == "lone-surrogate")
    r, out = run("deep.json", "[" * 300 + "1" + "]" * 300)
    check("deep input clean cap", r["reason_code"] == "nesting-too-deep")
    doc = json.dumps([{"id": i, "name": f"row-{i}", "v": i * 3}
                      for i in range(50)], indent=2)
    r, out = run("ok.json", doc)
    check("atomic publish: OK, output present, no temp litter",
          r["status"] == "OK" and os.path.exists(out)
          and not [f for f in os.listdir(td) if ".tmp-" in f])
    # A pre-existing output must survive a failed job untouched: the
    # temp is what gets verified and unlinked, never the output name.
    with open(out, "w") as fh:
        fh.write("PREVIOUS")
    r2, _ = run("ok.json", '{"a":1,"a":2}')
    check("failed job leaves previous output intact",
          open(out).read() == "PREVIOUS")

# --- generated cross-engine skew probe -----------------------------------------
# Every Nd code point this Python knows, every whitespace either
# language strips, numeric boundaries. If a future Unicode bump moves
# one engine and not the other, byte parity breaks HERE, loudly.
nd = [chr(c) for c in range(0x110000) if unicodedata.category(chr(c)) == "Nd"]
ws = sorted({chr(c) for c in range(0x110000) if chr(c).isspace()}
            | set("\ufeff\x1c\x1d\x1e\x1f\x85"))
docs = []
for i in range(0, len(nd), 60):  # digit strings in tables: quoting decides
    docs.append([{"id": j, "v": "".join(nd[i + j:i + j + 3])}
                 for j in range(0, min(60, len(nd) - i), 3)])
docs.append([{"id": j, "v": w + "x" + w} for j, w in enumerate(ws)])
docs.append({"bounds": [-0.0, 0.0, 1e-7, 1.23e-100, 1e21, 9007199254740993,
                        2.0, 0.1, 123456789012345678901234567890]})
docs.append([{"id": j, "v": s} for j, s in enumerate(
    ["1.", "1.e3", ".5", "1_000", "+1", "inf", "-inf", "nan", "01",
     "1e999", "١_٢", "𝟙", "٥.٥", "true", "null", ""])])
docs.append({"\x01k": 1, "a:b": -0.0, "plain": [1, -0.0, "١٢٣"]})

node_script = """
import { encode, decode } from %s;
import { parseJsonLossless, pyJsonDumps } from %s;
let input = '';
process.stdin.on('data', (d) => input += d);
process.stdin.on('end', () => {
  const { docs, pyEncoded } = JSON.parse(input);
  const out = docs.map((d, i) => ({
    encoded: encode(parseJsonLossless(d).value),
    // JS reading Python's bytes, re-serialized for the value compare
    decodedPy: pyJsonDumps(decode(pyEncoded[i]), false),
  }));
  process.stdout.write(JSON.stringify(out));
});
""" % (json.dumps("file://" + os.path.join(JS, "toon.mjs")),
       json.dumps("file://" + os.path.join(JS, "pyvalue.mjs")))
py_encoded = [encode(d) for d in docs]
payload = json.dumps({"docs": [json.dumps(d, ensure_ascii=False) for d in docs],
                      "pyEncoded": py_encoded})
proc = subprocess.run(["node", "--input-type=module", "-e", node_script],
                      input=payload, capture_output=True, text=True)
check("skew probe node ran", proc.returncode == 0, proc.stderr[:300])
if proc.returncode == 0:
    results = json.loads(proc.stdout)
    parity = all(r["encoded"] == py_encoded[i] for i, r in enumerate(results))
    cross = all(_strict_equal(decode(r["encoded"]), docs[i])
                for i, r in enumerate(results))
    check(f"skew probe byte parity ({len(nd)} Nd, {len(ws)} ws, {len(docs)} docs)",
          parity)
    check("skew probe JS->Python cross-decode exact", cross)
    # Python->JS value check: JS re-serialization must parse to the
    # same data (sign of zero checked separately; json keeps -0.0).
    back = all(_strict_equal(json.loads(r["decodedPy"]), docs[i])
               for i, r in enumerate(results))
    check("skew probe Python->JS cross-decode exact", back)

print(f"\npanel: {'ALL PASS' if not FAIL else 'FAIL ' + str(FAIL)}")
sys.exit(1 if FAIL else 0)
