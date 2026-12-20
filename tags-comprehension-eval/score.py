#!/usr/bin/env python3
"""Score eval answers mechanically: score.py answers.json
answers.json = {form: {question_id: <parsed JSON answer>}}.
Exact equality only -- a comprehension eval scored by vibes would
prove nothing about absent vs null. 0426-0001: == was not exact
(6.0==6, True==1, missing==None all scored right); type-aware,
sign-aware, and a missing answer is wrong, never null."""
import json, math, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
fixture = json.load(open(os.path.join(HERE, "fixture.json")))
def exact(a, b):
    if type(a) is not type(b): return False
    if isinstance(a, float) and a == 0: return math.copysign(1,a) == math.copysign(1,b)
    if isinstance(a, dict): return a.keys()==b.keys() and all(exact(a[k],b[k]) for k in a)
    if isinstance(a, list): return len(a)==len(b) and all(exact(x,y) for x,y in zip(a,b))
    return a == b
answers = json.load(open(sys.argv[1]))
for form, got in answers.items():
    results = {q["id"]: q["id"] in got and exact(got[q["id"]], q["answer"]) for q in fixture["questions"]}
    print(form, f"{sum(results.values())}/{len(results)}",
          "wrong:", [k for k, v in results.items() if not v] or "none")
