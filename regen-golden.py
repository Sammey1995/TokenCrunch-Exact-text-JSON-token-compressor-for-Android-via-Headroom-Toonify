#!/usr/bin/env python3
"""Regenerate golden CANDIDATE from THIS tree's real Python stack
(never the JS port -- a port bug must not ratify itself). Adapted
from the Dec 17 regen script; paths are this tree, not canonical,
so a staged copy tests itself (FIX-073 lesson). Diff-review before
blessing: an unexplained change stops the bless."""
import json, os, sys
HERE=os.path.dirname(os.path.abspath(__file__))
GOLDEN=os.path.join(HERE,"js","tests","golden")
sys.path.insert(0,os.path.join(HERE,"python"))
import app_engine
scratch=sys.argv[1]; out_dir=os.path.join(scratch,"outputs"); os.makedirs(out_dir,exist_ok=True)
old=json.load(open(os.path.join(GOLDEN,"golden.json"),encoding="utf-8"))
cand=[]
for rec in old:
    out=os.path.join(out_dir,f"{rec['input']}.{rec['mode']}.out")
    if os.path.exists(out): os.remove(out)
    r=app_engine.process_file({"job_id":rec["result"]["job_id"],"input_path":os.path.join(GOLDEN,"inputs",rec["input"]),"mode":rec["mode"],"output_path":out})
    assert os.path.exists(out)==(r["status"]=="OK"),(rec,r["status"])
    cand.append({"input":rec["input"],"mode":rec["mode"],"result":r})
json.dump(cand,open(os.path.join(scratch,"candidate.json"),"w",encoding="utf-8"),indent=1)
changed=[(c["input"],c["mode"]) for c,o in zip(cand,old) if c!=o]
print("records",len(cand),"changed",changed)
