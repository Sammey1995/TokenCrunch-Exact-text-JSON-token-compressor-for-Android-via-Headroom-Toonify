# P4-P12 regressions (Dec 19 2026), synthetic. Why: every guard here
# was a proven silent/tamper hole; deletion of a guard must go red.
import json,os,sys,tempfile
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from toon2 import encode,decode
import app_engine as ae
P=F=0
def check(n,ok,d=""):
 global P,F
 if ok:P+=1;print(f"PASS {n}")
 else:F+=1;print(f"FAIL {n} {d}")
def raises(fn,needle=""):
 try:fn();return False
 except Exception as e:return needle in str(e)
# 0519/0496/0312b/0468/0469/0470/0497
for v in [{"":[{"id":1},{"id":2}]},{"":[{"id":1}],"z":2},{"":1},{"":[[1],[2]]},
          {"@toon-quoted-keys[0]{@v3}":{"a":1}}]:
 check(f"0519/0312 {list(v)[:1]}",decode(encode(v))==v,encode(v))
check("0468",raises(lambda:decode("a: 1e999"),"non_finite"))
for s in ["x: [1,,3]","x: [1,2,]","t[1]{a,b,c}:\n  1,,3"]:
 check(f"0469 {s[:12]}",raises(lambda s=s:decode(s),"empty_cell"))
check("0470 pair",decode(r'a: "\ud83d\ude00"')=={"a":"\U0001f600"})
check("0470 lone",raises(lambda:decode(r'a: "\ud83d"'),"lone_surrogate"))
check("0497 indent",raises(lambda:encode({"a":1},{"indent":4}),"unsupported_option"))
check("0497 unknown",raises(lambda:encode({"a":1},{"bogus":1}),"unsupported_option"))
check("0497 collision",decode(encode({"a":{"b":1},"a.b":2},{"key_folding":"safe"}))=={"a":{"b":1},"a.b":2})
check("0497 depth1",encode({"a":{"b":{"c":{"d":1}}}},{"key_folding":"safe","flatten_depth":1}).startswith("a.b:\n  c:\n"))
check("0468 string still",decode(encode({"r":[{"a":"1e999","b":i} for i in range(6)]}))=={"r":[{"a":"1e999","b":i} for i in range(6)]})
# 0424/0288/0425 recovery
check("0424 dup",raises(lambda:ae.recover_table("[1]{a:int,a:int}\n999,1"),"duplicate"))
t=ae.recover_table("[1]{a:int,ghost:int?}\n1,")
check("0424 ghost",not ae.recovery_equal(t,[{"a":1}]))
check("0288 absent row ok",ae.recovery_equal(ae.recover_table("[2]{a:int,b:int?}\n1,2\n3,"),[{"a":1,"b":2},{"a":3}]))
check("0288 nested null",not ae.recovery_equal({},{"a":None}))
check("0288 nonnullable",raises(lambda:ae.recover_table("[1]{a:int}\nnull"),"non-nullable"))
for s in ["[1]{a:int}\n1_000","[1]{a:int}\n+2","[1]{a:int}\n007","[1]{a:int}\n٥",
 "[1]{a:float}\n.5","[1]{a:float}\ninf","[1]{a:int???}\n1","[001]{a:int}\n1",
 "[1]{a:int}5","[1]{a:int}\n\n1","[1]{a:float}\n1e999"]:
 check(f"0425 {s!r}",raises(lambda s=s:ae.recover_table(s)))
check("0425 genuine float",ae.recover_table("[1]{a:float}\n1e+20")[0]["a"]==1e20)
# 0447 CCR
m="<<ccr:ABCD1234,string,4KB>>"
check("0447 upper",ae.has_ccr_marker(m,""))
check("0447 repeats",ae.has_ccr_marker(m*50,m))
check("0447 payload",ae.has_ccr_marker("<<ccr:abcd1234,string,9KB>>",m.lower()))
check("0447 toon sentinel",ae.has_ccr_marker("_ccr_dropped: 1","x: 1"))
check("0447 quoted ok",not ae.has_ccr_marker(m,m))
# 0446 JSONL
for s in ["NaN\nNaN\n",'{"a":1,"a":2}\n{"a":1,"a":2}\n','{"a":1}\n{"a":2}\nNaN\n\n']:
 check(f"0446 {s[:10]!r}",raises(lambda s=s:ae._parse_jsonl(s)))
check("0446 prose",ae._parse_jsonl("hello world\nNaN\nmore prose\n")==(None,None))
check("0446 blank pin",ae._parse_jsonl('{"a":1}\n\x1c\n{"a":2}\n')[0] is None)
# 0335/0290/0258 app
def run(text,mode="toon",**x):
 d=tempfile.mkdtemp();src=os.path.join(d,"in");out=os.path.join(d,"out")
 open(src,"wb").write(text if isinstance(text,bytes) else text.encode())
 return ae.process_file({"job_id":1,"input_path":src,"output_path":out,"mode":mode,**x}),out
r,_=run('{"a":1}',mode="banana");check("0335 mode",r["reason_code"]=="protocol-invalid-job")
r,_=run('{"a":'+'9'*20000+'e999}');check("0290 reason bounded",len(r["reason"])<500,r["reason"][:100])
r,o=run('{"s":"\\ud800x","rows":['+','.join('{"id":%d}'%i for i in range(30))+']}')
check("0258 named no output",r["reason_code"]=="lone-surrogate" and not os.path.exists(o),str(r)[:160])
r,_=run(b'\xef\xbb\xbfplain prose here, nothing to compress at all really')
check("0290 BOM log",any("BOM-free" in s for s in r["stages"]),str(r["stages"]))
# 0426 score
import subprocess
d=tempfile.mkdtemp();f=os.path.join(d,"a.json")
json.dump({"x":{"count-errors":8.0,"note-type":"string"}},open(f,"w"))
out=subprocess.run([sys.executable,os.path.join(os.path.dirname(__file__),"..","tags-comprehension-eval","score.py"),f],capture_output=True,text=True).stdout
check("0426 float wrong","count-errors" in out,out)
print(f"TOTAL PASS={P} FAIL={F}");sys.exit(1 if F else 0)
