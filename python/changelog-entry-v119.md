## v1.19 (Dec 15, 2026) — FIX-001: TOON tabular format v2 (mixed-type columns)

- **What changed:** the TOON stage now runs on a vendored copy of the
  Toonify 1.6.0 package, `toon2` (bundled in enginecode.zip beside
  app_engine.py; the stock package stays installed, untouched, as the
  fail-safe reference). toon2 adds the FIX-001 tabular format v2: a
  column whose values mix JSON types — objects/arrays beside strings,
  numbers, bools, nulls — or whose strings a v1 cell cannot carry
  exactly ("42" the string, JSON-looking strings, empty strings,
  strings with quotes/backslashes) is emitted as a table whose header
  carries a "@v2" marker and whose "@tags" metadata line carries one
  integer type tag per value (0 raw text, 1 object, 2 array, 3
  number, 4 bool, 5 null, 6 JSON string, 7 JSON-looking string);
  JSON-carrying cells hold compact JSON text, quote-doubled so the
  row splitter returns it exactly. Engine-only change, no UI changes.
- **Why:** v1 tabular cells are bare literals, so a mixed-type column
  could not round-trip and the whole input was refused
  (FAILED-VERIFY-TOON) — measured live Dec 15, 2026, ~00:00 CST when
  The Operator's tokencrunch_compress refused the FIX research ballot
  package (the consult-shaped document, 2,692 tokens) in TOON mode. v1.18 fixed the
  Headroom-table side of this family (json columns in crusher
  tables); the TOON side was the remaining gap.
- **Fail-closed, unchanged:** v2 is emitted only when a simulation
  with the real v1 encoder/decoder proves the v1 form of that array
  lossy — every input v1 already carried keeps byte-identical v1
  output (the homogeneity fast path). Unknown version markers and
  unknown tags raise with column/row/tag/version diagnostics
  (unknown_version / unknown_tag / tag_mismatch), never a guessed
  decode; the released v1.18 decoder provably cannot reproduce the
  original from v2 text, so a verifying pipeline refuses v2 output
  rather than acting on wrong data. The post-encode decode +
  deep-compare verifier still gates every output.
- **Verified:** desktop harness (compressor-v119/test_fix001.py, all
  PASS): DeepSeek's 6-column mixed-type corpus + combined mix
  round-trip under strict type-aware equality (incl. "42" vs 42 and
  a 2^64+5 integer); the consult-shaped document round-trips and compresses; the 67-fixture
  suite is byte-identical to the stock encoder except exactly the 7
  fixtures the stock encoder provably loses (17, 18, 20, 28, 33, 49,
  52 — regenerated as v1.19 references); tag-corruption and
  unknown-version tests raise the required diagnostics; the Python
  encoder is byte-identical to the JavaScript port (The Operator's
  toon.mjs, same format) on every corpus document. The golden corpus
  regenerated from this engine differs from v1.18 in exactly one of
  66 records (rows-mixed-types.json/toon: FAILED-VERIFY-TOON → OK).
  Android 10–17 emulator sweep + on-device checks: see the FIX-001
  entry in the local issue log for the sweep results. NOT installed
  on any device: fleet rollout waits for the author's test + approval
  (Device A first), per his standing rule.
