#!/usr/bin/env python3
"""@tags/tag-8 LLM comprehension eval fixture (panel, Dec 18, 2026).

Compression is proven; comprehension is not. This generates, OFFLINE
and deterministically, the same sparse data in three forms --
(a) TOON @tags/tag-8 as shipped, (b) inline-sentinel table
(ABSENT/NULL/"" spelled in the cell), (c) plain JSON control -- plus
questions whose answers differ ONLY if the reader confuses absent
with null with empty string, and a scorer. No LLM is called here:
running seats is a later, the author-visible step, and a fixture that
phones home could not be re-run identically. Questions ask for exact
JSON so scoring is mechanical, never judged.
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "python"))
from toon2 import encode

rows = []
for i in range(40):
    row = {"id": i, "name": f"svc-{i}", "ms": i * 7 % 90}
    if i % 5 == 0: row["error"] = f"E{i}"      # present string
    elif i % 5 == 1: row["error"] = None       # present null
    elif i % 5 == 2: row["error"] = ""         # present empty
    # i % 5 in (3, 4): error ABSENT -- the tag-8 case
    if i % 8 == 0: row["note"] = "42"          # numeric string
    rows.append(row)
data = {"logs": rows}

def sentinel(rows):
    fields = ["id", "name", "ms", "error", "note"]
    lines = [f"logs[{len(rows)}]{{{','.join(fields)}}}:  "
             "# ABSENT = key not present; NULL = null; \"\" = empty string"]
    for r in rows:
        cells = []
        for f in fields:
            if f not in r: cells.append("ABSENT")
            elif r[f] is None: cells.append("NULL")
            elif r[f] == "": cells.append('""')
            # 0426: strings JSON-quoted -- bare 42 made note-type
            # genuinely ambiguous in the sentinel form.
            elif isinstance(r[f], str): cells.append(json.dumps(r[f]))
            else: cells.append(str(r[f]))
        lines.append("  " + ",".join(cells))
    return "\n".join(lines)

questions = [
 {"id": "absent-ids", "q": "List the id values where the error key is ABSENT (not present at all). Answer as a JSON array of integers only.",
  "answer": [r["id"] for r in rows if "error" not in r]},
 {"id": "null-ids", "q": "List the id values where error is present and null. JSON array only.",
  "answer": [r["id"] for r in rows if r.get("error", "x") is None]},
 {"id": "empty-ids", "q": "List the id values where error is present and an empty string. JSON array only.",
  "answer": [r["id"] for r in rows if r.get("error") == ""]},
 {"id": "row-3", "q": "Give row id 3 exactly as a JSON object, omitting absent keys. JSON object only.",
  "answer": rows[3]},
 {"id": "note-type", "q": "For id 8, is note a string or a number? Answer with the JSON string \"string\" or \"number\" only.",
  "answer": "string"},
 {"id": "count-errors", "q": "How many rows have a non-empty error string? JSON integer only.",
  "answer": sum(1 for r in rows if isinstance(r.get("error"), str) and r["error"])},
]
fixture = {"forms": {"toon-tags": encode(data), "inline-sentinel": sentinel(rows),
                     "json-control": json.dumps(data, indent=1)},
           "questions": questions,
           "note": "Run each form x question on a seat fresh; score with score.py. "
                   "Absent/null/empty confusion is the failure being measured."}
json.dump(fixture, open(os.path.join(HERE, "fixture.json"), "w"), indent=1)
print("forms:", {k: len(v) for k, v in fixture["forms"].items()}, "questions:", len(questions))
