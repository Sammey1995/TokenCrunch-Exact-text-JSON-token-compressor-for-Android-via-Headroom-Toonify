#!/bin/bash
# Full suites for THIS tree; cross-engine tests point at the staged JS
# copy so nothing silently tests canonical (FIX-073 lesson).
set -u
B="$(cd "$(dirname "$0")" && pwd)"
# Separation (the author, Dec 19 2026): everything below resolves inside
# THIS tree. Why system python3 + PYTHONPATH instead of a copied venv:
# both are 3.12.3, and venv launchers bake in absolute paths that
# would point straight back at compressor-v116. Why TIKTOKEN_CACHE_DIR:
# without a vendored cl100k cache tiktoken fetches it from the network,
# so an "offline" suite would not be independent at all. Node and
# python3 themselves are machine runtimes, not project dependencies.
export TOKENCRUNCH_JS="$B/js" TOKENCRUNCH_JS_ENGINE="$B/js/engine"
export PYTHONPATH="$B/deps/python-site-packages${PYTHONPATH:+:$PYTHONPATH}"
export TIKTOKEN_CACHE_DIR="$B/deps/tiktoken-cache"
PY="${PYTHON:-python3}"
total=0; rc_all=0
for t in test_fix001 test_fix044_051 test_fix053 test_fix063 test_fix070 test_fix054_059_066 test_gates test_fix059_quoted_keys test_utf16 test_utf16_paths test_panel_2026_12_18 test_p1p3_2026_12_19 test_p4p12_2026_12_19; do
  out=$("$PY" -B "$B/python/$t.py" 2>&1); rc=$?
  p=$(printf '%s\n' "$out" | grep -c '^PASS'); f=$(printf '%s\n' "$out" | grep -c '^FAIL ')
  echo "$t rc=$rc PASS=$p FAIL=$f"; total=$((total+p))
  if [ $rc -ne 0 ] || [ "$f" -ne 0 ]; then rc_all=1; printf '%s\n' "$out" | grep -E '^FAIL |Error|Traceback' | head -n 20; printf '%s\n' "$out" > "$B/last-fail-$t.log"; fi
done
echo "PYTHON TOTAL PASS=$total"
for t in tests/run-tests.mjs tests/fix001-v2.mjs tests/panel-gates.mjs tests/p1p3.mjs tests/p4p12.mjs; do
  out=$(node "$B/js/$t" 2>&1); rc=$?; echo "JS $t rc=$rc"; printf '%s\n' "$out" | tail -n 4
  [ $rc -ne 0 ] && rc_all=1
done
exit $rc_all
