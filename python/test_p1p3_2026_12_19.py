# P1-P3 regressions (Dec 19, 2026): 0518 bait keys, 0186 truncation,
# 0194 embedded JSON, 0205 ASCII, 0212 scalars/envelope, 0227 long
# int, 0309 special-token text, 0259 already-fixed proof. Why: each
# check fails if its guard is deleted; synthetic only.
import json, math, os, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from toon2 import encode, decode
import app_engine as ae
P=F=0
def check(name, ok, detail=""):
    global P,F
    if ok: P+=1; print(f"PASS {name}")
    else: F+=1; print(f"FAIL {name} {detail}")
def raises(fn, needle):
    try: fn(); return False
    except Exception as e: return needle in str(e)

for v in [{"x[2]":{"a":1,"b":2}},{"x[2]":[{"a":1},{"a":2}]},{"[2]":{"a":1}},
          {"x[2]{id}":{"a":1}},{"x[2|]":{"a":1}},{"x[2]":[[1],[2]]},
          {"o":{"x[2]":{"a":1,"b":2}}},{"x[2]":5,'"q':1},
          {"items[0]":[{"id":i,"v":"x"*20} for i in range(20)]}]:
    check(f"0518 {list(v)[:1]}", decode(encode(v))==v, encode(v)[:80])
check("0518 plain stays", encode({"x[2]y":{"a":1}}).startswith("x[2]y:"))
check("0518 field stays", decode(encode({"r":[{"x[2]":1},{"x[2]":2}]}))=={"r":[{"x[2]":1},{"x[2]":2}]})
s=encode({"rows":[{"id":2,"name":"Bob, B"}]})
check("0186 trunc", raises(lambda: decode(s[:s.rfind('"')]),"unterminated_quote"))
check("0186 genuine", decode(s)=={"rows":[{"id":2,"name":"Bob, B"}]})
# 0194: build v2 doc then poison its JSON cell / @tags
v2=encode({"r":[{"a":{"k":1},"b":i} for i in range(12)]})
check("0194 v2 shape", "@tags" in v2, v2[:120])
check("0194 dup cell", raises(lambda: decode(v2.replace('1}",0','1, ""k"": 2}",0',1)),"duplicate"))
check("0194 1e999 cell", raises(lambda: decode(v2.replace(': 1}',': 1e999}',1)),"overflows"))
check("0205 unicode count not header", decode("x[١]: 5")=={"x[١]":5})
check("0205 @v02 refused", raises(lambda: decode("r[1]{a,@v02}:\n  1"),""))
for x in [123,"a: b",None,True]:
    check(f"0212 encode {x!r}", raises(lambda x=x: encode(x),"root_scalar"))
check("0227 -0", math.copysign(1,decode(encode({"a":-0.0}))["a"])<0)
check("0259 dup input", raises(lambda: ae._loads_strict('{"x":1,"\\u0078":2}'),"duplicate"))
check("0309 counter", ae.count_tokens("literal <|endoftext|> <|fim_prefix|> text")>3)

def run_file(text, mode="toon", **extra):
    d=tempfile.mkdtemp(); src=os.path.join(d,"in.json"); out=os.path.join(d,"out")
    open(src,"w").write(text)
    return ae.process_file({"job_id":1,"input_path":src,"output_path":out,"mode":mode,**extra})
for t in ["123",'"a: b"',"null","true"]:
    r=run_file(t); check(f"0212 app {t}", r["status"]=="NO-GAIN" and "scalar" in r["reason"], str(r)[:160])
r=run_file('{"a":'+'1'*5000+'}'); check("0227 long int", r["reason_code"]=="integer-too-long", str(r)[:160])
r=run_file(json.dumps({"x[2]":[{"id":i,"v":"y"*30} for i in range(30)]}))
check("0518 app OK not FAILED", r["status"]=="OK", str(r)[:200])
r=run_file(json.dumps({"note":"<|endoftext|> "*20,"rows":[{"id":i} for i in range(20)]}))
check("0309 app", r["status"] in ("OK","NO-GAIN"), str(r)[:160])

# envelope via real worker stdin
lines=['{"job_id":1,"gate_toon":"false","json":"{}"}',
 '{"job_id":2,"job_id":3,"selftest":true}',
 '{"job_id":4,"bogus":1}',
 '{"job_id":5,"gate_toon":true}',
 '{"job_id":6,"gate_toon":true,"json":"{\\"a\\":1}"}',
 '{"job_id":6,"gate_toon":true,"json":"{\\"a\\":1}"}',
 '{"job_id":7,"gate_toon":true,"json":"123"}']
p=subprocess.run([sys.executable,os.path.join(os.path.dirname(__file__),"app_engine.py")],
                 input="\n".join(lines),capture_output=True,text=True)
outs=[json.loads(l) for l in p.stdout.splitlines()]
check("0212 envelope count", len(outs)==7, p.stdout+p.stderr)
check("0212 bool flag", outs[0]["reason_code"]=="protocol-invalid-job")
check("0212 dup keys", outs[1]["reason_code"]=="protocol-invalid-job")
check("0212 unknown", outs[2]["reason_code"]=="protocol-invalid-job")
check("0212 gate shape", outs[3]["reason_code"]=="protocol-invalid-job")
check("0212 gate ok", outs[4]["status"]=="GATE")
check("0212 dup id", outs[5]["reason_code"]=="protocol-invalid-job")
check("0212 gate scalar named", "root_scalar" in outs[6].get("reason",""), str(outs[6])[:160])
print(f"TOTAL PASS={P} FAIL={F}"); sys.exit(1 if F else 0)
