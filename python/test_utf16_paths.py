# Dec 19, 2026 (the author + Helium Low): the paths OUTSIDE process_file
# must obey the same BOM-only rule -- count_path accepted only UTF-8,
# the Kotlin estimate replaced malformed bytes (0310-0001). These pin
# decode_input_bytes: LE/BE BOM parity with UTF-8, BOM-less UTF-16 and
# garbage refused loud (never guessed), UTF-32 named, lone surrogate
# refused. Kotlin twin: kotlin-tests/InputDecodeTest.kt.
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app_engine as ae
F=[]
def check(n,ok,d=""):
    print(("PASS " if ok else "FAIL ")+n+(f" -- {d}" if d else ""))
    if not ok: F.append(n)
T='{"a": "café 😀", "n": 1}\r\n'
for label,raw,enc in [("LE",b"\xff\xfe"+T.encode("utf-16-le"),"utf-16le-bom"),
                      ("BE",b"\xfe\xff"+T.encode("utf-16-be"),"utf-16be-bom"),
                      ("UTF8",T.encode(),"utf-8"),("UTF8BOM",b"\xef\xbb\xbf"+T.encode(),"utf-8-bom")]:
    t,e=ae.decode_input_bytes(raw); check(f"{label} parity",t==T and e==enc,f"{e} {t!r}")
for label,raw,code in [("BOM-less UTF-16LE",T.encode("utf-16-le"),"binary-content"),
    ("BOM-less UTF-16BE",T.encode("utf-16-be"),"binary-content"),
    ("binary garbage",bytes(range(256))*4,"binary-content"),
    ("invalid UTF-8",b"hello \xff\xfe world".replace(b"\x00",b""),"not-utf8"),
    ("UTF-32LE",b"\xff\xfe\x00\x00"+T.encode("utf-32-le"),"unsupported-encoding"),
    ("lone surrogate",b"\xff\xfe"+b"\x00\xd8","invalid-utf16"),
    ("odd bytes",b"\xff\xfeA","invalid-utf16"),
    ("UTF16 NUL binary",b"\xff\xfe"+"ab\x00c".encode("utf-16-le"),"binary-content")]:
    try: ae.decode_input_bytes(raw); check(label+" refused",False,"accepted!")
    except ae._InputRefused as x: check(label+" refused loud",x.code==code,x.code)
print("FAILURES:",F or "none"); raise SystemExit(1 if F else 0)
