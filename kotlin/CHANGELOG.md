# TokenCrunch — Change Log

This file is the change log for TokenCrunch (Android app, package `com.samuelfalk.compressor`). It records what changed, why, and how each change was verified.

**Rule: every shipped or source change to TokenCrunch appends an entry here.** Newest first. Entries are grouped by version; changes not yet in a shipped version go under "Unreleased."

All dates and times are CST.

---

## v1.23 (Dec 18-19, 2026) — panel guardrails + Dec 19 packets, toon2 1.6.0+fix001.6

- **What changed:** the author's Dec 18, 2026 panel-improvements build
  (all of batch 1). No new wire syntax, no default flips: minified
  JSON stays opt-in/off, triple-decode kept. FIX-075: engine
  extraction is content-hash proven (actual extracted bytes vs the
  bundled zip entries, staging + atomic promotion, stamp last; the
  versionCode stamp is gone, so same-version rebuilds, partial
  extractions and corruption repair themselves). Atomic output
  publish (temp, verify the temp, os.replace; a dead worker leaves
  no partial output, and no sent job is silently re-run). Explicit
  200-level depth cap both engines. -0.0 keeps its sign and equality
  is sign-aware. Control keys (FIX-100(d)) route through the existing
  quoted-key marker, escaped; headers decline the table, never the
  job. Duplicate JSON keys and lone surrogates are named refusals.
  Sparse width/cells/density bailout declines the expensive table
  only. Generated cross-engine Unicode skew probe, targeted JS gate
  tests, @tags comprehension eval fixture (offline), v3 freeze
  trigger documented.
- **Verification (source):** Python 295 PASS, JS golden 66/66 (exactly
  1 record moved: rows-floats, thirty -0.0 signs restored), JS panel
  gates 34/34, Kotlin EngineExtract 10/10 + EngineWait 21/21 JVM,
  full Kotlin tree kotlinc exit 0. **OWED: APK build, Android 10-17
  WHPX sweep, Device A canary, fleet on the author's go; canonical/Operator
  integration and sync.**

- **Dec 19, 2026 additions under the same v1.23 / versionCode 23 /
  fix001.6 numbers** (why the numbers did not move: v1.23 had never
  been built or shipped, so there is no shipped build to collide
  with; this entry was completed Dec 19 before the first v1.23 APK
  build so the APK's own record names everything inside it):
  UTF-16 BOM-only admission shared by Kotlin `InputDecode` and the
  Python engine (0362 exact-BOM); 0310 `EstimateGuard` so a slow old
  estimate can never paint over a newer selection; 0337 frozen
  fix001.4 JS-engine fixture with hash pins; Gemini packets P1-P12,
  including 0518 reserved-marker/header-bait key quoting, 0519 empty
  key, 0212 root-scalar named refusal (honest NO-GAIN/minified, no
  new wire syntax), 0186/0468/0469 decoder refusals, 0335 TOON-stage
  measurement, 0424 duplicate recovery columns, and Kotlin SAF
  overwrite/rename, rotation/state restore (0332, large text result
  deliberately not restored), notification and idle-only test-hook
  work (0312 hooks stay triggerable when idle by design - built-in
  samples only, no INTERNET).
- **Verification before the Dec 19 build (cloud audit that day):**
  Python 396 PASS / 0 FAIL, JS all gates pass, Kotlin JVM
  EngineWait 21/0, EngineExtract 10/0, EstimateGuard 11/0,
  FileGuards 9/0, InputDecode 11/0, P4P12 10/0, full-tree compile OK.
  APK build / emulator sweep / canary results are recorded in the
  Dec 19 proof notes, not claimed here in advance.
- **Known open lows shipped knowingly, NOT fixed in this build**
  (no unreviewed engine changes mid-proof): 0534 (JS-only double
  UTF-8 BOM), 0535 (`\u003c`-escaped CCR-looking content refused),
  0537 (`1e-999` underflows to 0 under the strict claim), 0538
  (very deep input label/RecursionError path), 0582 (output-path
  guards), 0583 (toon2 library-only NaN/Inf nulls), 0608 (decoder
  leniency; own pipeline gated).

---

## v1.22 (Dec 17, 2026) — FIX-059 decoder rejection + quoted keys + safe UTF-16 + FIX-076: toon2 1.6.0+fix001.5

- **What changed:** the author's picks Dec 17, 2026 (23:21 decoder,
  23:25 quoted keys, 23:26 death-aware wait, 23:31 UTF-16 automatic,
  23:32 build when source settles). FIX-059 complete: the strict
  decoder rejects unconsumed input (phantom rows/lines/cells, blank
  lines past one final terminator, duplicate keys, missing cells, a
  leading BOM), so a deterministic encoder's own phantom can no
  longer pass the re-encode gate by tautology. Quoted keys: colon,
  newline and edge-whitespace keys ride as JSON-quoted keys behind
  one `@toon-quoted-keys[0]{@v3}:` marker; shipped fix001.4 decoders
  refuse every marked document loudly (`unknown_version`), never
  misread it — **old phones/Operator installs error on quoted-key
  files until updated**. Previously-carried documents are
  byte-identical. Safe UTF-16: BOM only (LE/BE), strict decode,
  decoded text must re-encode byte-identical or refusal,
  `input_encoding` in every file result, no wire change. **Honest
  limit: exact original formatting bytes are impossible** —
  whitespace, CRLF and number spellings are not in the TOON; the
  encoding layer (BOM + endianness + exact data) is byte-exact.
- **FIX-076 (Kotlin):** death-aware engine waiting. A worker that
  dies mid-job is reported in about a second as `engine-died` with
  cause, exit code and a bounded stderr tail, never as a 120 s
  timeout; timeouts are unchanged and only for a worker alive the
  whole time. One restart; a sent file job is never silently re-run
  (that file gets the honest error, the batch continues); read-only
  jobs and never-sent jobs may be sent once to the fresh worker.
  Failed selftests are no longer cached forever.
- **Kotlin companions:** `input_encoding` read null-safely and
  carried into the JSON report; five proven quoted-key parity-gate
  cases keep the stock-v1 encoder unadmitted (there is still no
  Kotlin TOON decoder); UTF-16 is proven by a real fixture-hook file
  job, not the text gate. `.code-v22` stamp re-extracts the engine
  on upgrade (FIX-075).
- **Verified:** recorded with the v1.22 build notes (suites, APK
  inspection, Android 10-17 sweep, Device A canary). Fleet only on
  the author's go.

## v1.21 (Dec 17, 2026) — FIX-063 tag 8 + 054/059/066/070/073: toon2 1.6.0+fix001.4

- **What changed:** the author confirmed Dec 17, 2026 20:44 CST, "Ship
  tag-8 in the next build." FIX-063: sparse arrays (rows that do not
  all carry the same keys) can become union-column v2 tables, absent
  key = empty cell + tag 8 in `@tags`, only when simulation with the
  real decoder proves the table lossless and worth it; absent, null
  and "" stay distinct; uniform arrays byte-identical; old decoders
  refuse tag-8 text loudly (`unknown_tag`), so a v1.20 phone errors
  on a new sparse file and never misreads it. FIX-070: byte-identical
  encoder speedup (the triple-decode skip was NOT taken). FIX-054:
  UTF-8 BOM stripped, UTF-16/32 and NaN/Infinity named refusals,
  strict JSONL (at least 2 lines, blank lines declined, output is
  the document list), one explicit-null result schema. FIX-059:
  re-encode byte-equality hardening only — decoder unconsumed-input
  rejection is deliberately not in this build. FIX-066: minified
  JSON opt-in only, default off; this UI never sends the flag.
  FIX-073: gate test armour.
- **Kotlin:** there is no Kotlin TOON decoder, and the stock-v1
  Kotlin encoder is used nowhere outside its own parity gate, so no
  Kotlin code can misread tag 8. The gate corpus gains four cases
  proven to emit tag 8 in the reference (sparse log, absent/null/"",
  the JSONL document list, nested sparse), keeping the unported
  encoder unadmitted; the embedded engine does every encode/write.
  Result reads are explicit-null safe (Android `optString` turns a
  JSON null into the string "null"), `input_format`/`output_form`/
  `minified_verified` are carried, naming honours `output_form`, and
  the versions line names toon2 beside the stock alias.
- **Upgrade extraction fix (found while building v1.21):** the
  engine-code directory shared the payload stamp `.payload-v2`,
  unchanged since v1.2, so an upgraded install kept the first
  `enginecode.zip` it ever extracted; only fresh installs or cleared
  data saw a new engine. The code stamp is now the build's
  versionCode, so every upgrade re-extracts the bundled engine code
  (the ~39 MB CPython payload still re-extracts only on its own
  stamp). Devices that upgraded through v1.20 may therefore have
  been running a much older engine than their APK claimed -- the
  v1.21 selftest versions line is the check.
- **Verified before build:** 219 Python checks and all JS gates green
  on the integrated tree, re-run after the fix001.4 bump. APK
  verification, sweep, Device A and fleet are recorded with the build
  notes; nothing installs on the author's devices without his go.

## v1.20 (Dec 17, 2026) — FIX-026/044/049/050/051/053: toon2 1.6.0+fix001.3

- **What changed:** the embedded engine is toon2 `1.6.0+fix001.3`.
  FIX-044: header-unsafe tabular keys (comma, `}`) decline the table
  for a form that round-trips instead of emitting undecodable v2.
  FIX-049: numeric strings (`"42"`, `"1e999"`, `"1."`, Unicode digits)
  keep their type in values and inline arrays. FIX-050: deep lists
  decode (decoder-only; encoder bytes unchanged). FIX-051: CR, control
  characters and NUL escape and read back exactly, and written bytes
  are verified without newline translation. FIX-053: one shared
  Python/JS numeric grammar, FEFF edges, small floats keep a
  round-tripping form, nested uniform arrays no longer encode
  exponentially. FIX-026: the selftest reports `toon2_version`, the
  vendored engine actually running, beside the deprecated stock
  `toonify_version` alias. The 794,748 B `enginecode.zip.bak` backup
  that shipped inside v1.19's assets is dropped.
- **Kotlin preview port:** not yet ported to these fixes. Its parity
  gate corpus now includes cases for them, so it cannot be admitted
  for previews until it matches the reference; the write path always
  ran the embedded engine's full verification chain.
- **Still fail-closed:** keys no plain form can carry (newline or
  edge-space keys, colon in a non-tabular key) are refused, not
  mangled — the quoted-key extension is the author's open decision.
- **Verified before build:** golden corpus byte-identical 66/66,
  67/67 fixtures, test_fix001 / test_fix044_051 / test_fix053 green
  (193 docs cross-decoded both directions). Built on the Desktop Mint
  VM with the established offline pipeline; NOT installed anywhere —
  Android 10-17 sweep, Device A canary and fleet remain the author's calls.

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

---

## Unreleased

Changes not in any shipped build. The Dec 8, 2026 app-source fixes formerly listed here shipped in v1.14 (below), and the stale-output-folder fix below shipped in v1.15 (below that); what remains is phase-0 build tooling, which never ships inside the app. The deliverable APK (`<local-workspace>/your_files/headroom-toonify-compressor.apk`, sha256 `a2e64158…`) is still the v1.12 build — replacing it waits for the author's test + approval of v1.14.

### Dec 8, 2026 — Stale last-used output folder made every save fail (MainActivity.kt)

- **Status (Dec 8, 2026): SHIPPED in v1.15** — see the v1.15 section below.

- **What changed:** `restoreOutputTree` now probes the restored tree's root document after the persisted-grant check (new `outputTreeRootGone` helper): a tree whose folder no longer answers is no longer restored as chosen — `clearStaleOutputTree` drops it, removes the `output_tree` preference, and the label reads "Last-used folder is gone — choose a folder". `saveReport` and `saveCompressed` probe again when a write fails outright, and when the folder is gone they clear the stale tree and say so ("…the output folder no longer exists. Choose the output folder again.") instead of the bare "Report could not be saved." or the misleading name-collision message. Why-comments at all three sites record the incident.
- **Why:** the author's live test, Dec 8, 2026, ~06:04 CST on the v1.13 build: typed-text run (NO-GAIN, no output written), then Save Report (CSV) → "Report could not be saved." The no-output state was NOT the cause — the identical save succeeded at 06:07 after he re-picked the folder. The last-used folder was a "TokenPress" folder from the app's old-name era, deleted since it was picked; a persisted URI grant outlives the folder it points at, so the app restored the dead tree as "Chosen (last used)" and every write threw inside ExternalStorageProvider (phone logcat, 06:06:54: FileNotFoundException, "Missing file for primary:TokenPress at /storage/emulated/0/TokenPress"; the folder is confirmed absent). Re-picking Documents was the cure — nothing in the app pointed at it. The bug is equally in v1.14 (the relabel changed no app code).
- **Verified:** Emulator reproduction (Mint VM, roku31 / Android 12): on the unfixed v1.13 build — pick a folder, delete it, relaunch — the dead tree is restored and labeled "Chosen (last used)", the author's exact state. On the fixed build the same state yields "Last-used folder is gone — choose a folder" (verified twice, including on a tree picked by the fixed build), and with the folder present the restore still shows "Chosen (last used)" — no regression. Full tree build via `build-apk.sh` exit 0 (scratch APK only). The save-time toast branches could not be click-driven on the x86_64 emulator — the arm64 engine payload cannot run there, so no result grid can be produced (the known venue limit); they share the probe helper proven live at restore. Escaper harnesses re-run against the current tree: 18/18 + 18/18 PASS. Backup `MainActivity.kt.bak-20261208-staletree` was made and hash-verified before the edit and deleted after all checks passed. NOT in any build yet: nothing was installed from this fix and neither the deliverable nor the v1.13/v1.14 stagings were touched — a corrected build is a separate step.

- **Recheck (Dec 8, 2026, after the author's correction — evidentiary basis revised; the fix itself stands):** the author disputed the account above: he personally selected the Documents folder, and the previous session's folder was not what his successful save used. The phone's persisted-grant record (dumpsys activity permissions; the app never releases grants, so the list is its complete pick history) settles the timeline: the app has held exactly three output-tree grants — Download/Compressed (persisted Dec 6, 14:54), TokenPress (Dec 6, 17:34), and Documents (Dec 8, 06:06:58). Both Dec 6 folders are deleted (verified absent); the Documents grant did not exist until 06:06:58 — four seconds after the logcat line quoted above and six seconds before the successful 06:07:04 save. So: (1) the author's Documents selection is real and is his own pick, timestamped 06:06:58, between the failure and the success — it is why the second attempt worked. (2) The 06:04 failing save cannot have been aimed at Documents: restore reads the `output_tree` preference (written only by the pick handler; the last pre-Dec-8 pick was TokenPress) and requires a matching persisted grant, and with no folder chosen the toast would have been "No output folder chosen.", not "Report could not be saved." The failing save was aimed at the restored, deleted TokenPress tree — the mechanism above stands. (3) The 06:06:54 logcat line quoted above is REATTRIBUTED: it falls inside the re-pick window (picker opening on its last location, or a retry tap), ~3 minutes after the failure, and is not a recording of the failing save; the incident-window logcat has since rolled off the phone and cannot be re-read. The proof of the 06:04 target rests on the grant record + preference mechanics + the observed label/toast, not on that log line. The fix above addresses the actual failure (a restored dead tree failing saves silently); no Documents-save defect exists — the only Documents save on record succeeded. Side note: the saved report's on-disk name is `compressor-report-20261208-060704.csv.txt` — the provider appended `.txt` because the report writer passes MIME text/plain for a `.csv` name; the toast shows the requested name.

### Dec 8, 2026 — Phase-0 build tooling fixes (not part of the shipped app)

These three fixes are in the phase-0 spike/build tooling under `<local-workspace>/headroom-toon-android-app/phase0/`; none of them ships in the app.

- **gate_test.py exit code:** the script printed `ROUNDTRIP_OK: False` but exited 0. The comparison is now captured in `roundtrip_ok` and the script ends with `sys.exit(0 if roundtrip_ok else 1)` under a why-comment (the exit code is the verdict scripts and build steps actually see); exit 3 stays reserved for "the encoder never loaded." The printed line is byte-identical and what the test checks is unchanged. Verified both directions: the real file prints `ROUNDTRIP_OK: True` and exits 0; a sabotaged scratch copy prints False and exits 1; the import-failure path still exits 3; py_compile PASS.
- **compare_results.py dead keys + hardcoded path:** two provably dead diagnostic keys (`versions`, `peak_rss_mb` — never emitted by spike_main) were removed from the diagnostic tuple under a why-comment; the live keys (`import_seconds`, `total_seconds`) stay untouched. The hardcoded `REF_PATH` (`<local-home>/...`) now derives from the script's own location (`Path(__file__).resolve().parent / "reference_desktop.json"`), resolving to the identical file on this machine. Verified: before/after runs on the real device result were byte-identical (exit 0, both timing lines still printed), a scratch copy resolved REF_PATH to its own sibling file with identical output, and no "hatch" string remains in the file.
- **relay.py hardening:** two changes, following the author's backup-first workflow (pre-fix copy `relay.py.bak-20261208-hardening` made and verified byte-identical, then deleted after all tests passed — the fixed relay.py is the one and only copy). (1) The CONNECT host is validated by a new `_leaf_path()` helper before it becomes a leaf-cert filename: it must be a plain DNS name (non-empty, no `..`, characters limited to `[A-Za-z0-9.-]`); anything else raises ValueError before any key/cert work or file write (the host is untrusted request-line input). (2) Minted leaf certificates now carry KeyUsage (digitalSignature + keyEncipherment, critical) and ExtendedKeyUsage [serverAuth], so a TLS server leaf says so. Upstream verification was confirmed fully on before the fix and is untouched. Verified: 23/23 checks PASS — a normal host's leaf extensions inspected exactly as intended via both Python cryptography and openssl, SAN unchanged, leaf signature verifies against the relay CA, a real TLS handshake + round-trip through the minted context succeeded, and ten hostile hosts (`../../tmp/evil`, `a/b`, `..\evil`, empty, `..`, `ho st`, `a..b`, `/etc/passwd`, `x/y/../../z`, `under_score.example`) were all rejected with nothing written anywhere.


---

## v1.18 — Dec 11, 2026 (Device A test build)

- **What it is:** v1.17 plus ONE engine fix: the Headroom recoverability proof falsely rejected every crusher table containing a mixed-type column (the gap documented, deliberately unfixed, in the v1.16 and v1.17 entries). Engine-only change (`app_engine.py`); no Kotlin/UI changes. the author approved it as its own job Dec 11, 2026, 00:06 CST.
- **Version identity:** versionName 1.18 / versionCode 18 / label "TokenCrunch"; package `com.samuelfalk.compressor` unchanged; signer cert SHA-256 `806e9cea…`, identical to v1.9–v1.17, so it installs as an in-place update.
- **The gap (proven on the v1.17 engine):** when a crushed array's column mixes JSON types (e.g. integers and strings in one column), Headroom's crusher declares that column's type as `json`, and the recovery parser never implemented the `json` column type — `_convert_cell` raised "unknown column type", so the proof failed closed for the whole table (compression refused, original untouched), with or without nulls. Measured declarations: int+string, int+float (declared `json`, NOT numeric widening), string+bool, bool+int, null+typed, and columns holding nested objects/arrays all declare `json`; a column of ints with integral floats (7 and 7.0) stays `int` and round-trips by numeric equality. Absent from the run16 sample and all 5 fixtures.
- **The measured `json`-column cell contract** (from real crusher output, pinned library versions): the header declares `val:json` (or `val:json?` when the column also holds nulls/absent keys). Cells: absent key → empty unquoted; explicit null → bare `null`; number/bool → the bare JSON literal (big integers in full digits — 2^64+5 survives exactly); nested object/array → compact JSON text, ALWAYS CSV-quoted (even `"[5]"`, `"[]"`); empty string → CSV-quoted `""`, as in string columns; any other string → raw text, CSV-quoted only per CSV rules — UNLESS the raw form could be misread as a JSON text, in which case the encoder writes the string's JSON form instead (the cell then carries the quoted JSON string literal). Measured JSON-formed strings include "123", "0.5", "1e5", "01", "1.", "-0", " 1", "1 ", "null ", "NaN", "Infinity", "1_000", "0x1F", "2024-01-01" (dates), partial and spaced JSON texts, and strings containing control characters; measured written bare (never parse as JSON under a strict parser) include "+1", ".5", "trueX", "TRUE", "False", "None", "]", "}", " a", "a ", "café".
- **The fix:** in the recovery parser only. `_convert_cell` now dispatches `json` columns to a new `_convert_json_cell` (the shared null/quoting layer runs first, exactly as for every other type): an unquoted empty cell or bare `null` is JSON null; a quoted empty cell is the empty string; a whitespace-padded cell is a raw string, never parsed (the encoder CSV-quotes such strings precisely so their padding survives); anything else is read with a strict JSON parse (non-standard constants rejected), and a parse failure means the cell was a raw string. Two guards keep the mapping injective where the bare parse alone would collide, both fail-closed and both derived from the measured contract: a container (object/array) parsed from an UNQUOTED cell raises (the encoder always CSV-quotes containers, so an unquoted container-shaped cell can only be a raw string the encoder would have JSON-formed — a contradiction, i.e. tampered or foreign input), and a scalar (number/bool/null) parsed from a QUOTED cell raises (scalar tokens are always written bare; a quoted scalar token is the JSON form of a string, which the quoted-cell layer above has already claimed as a genuine string). Extensive why-comments at both sites record the contract and the injectivity argument: the encoder JSON-forms every string that would parse as JSON, so the bare-parse class and the raw-string class can never collide on genuine output, and each guard's input class is empty for genuine output (proven: the positive controls below include every measured shape). Nothing else in the engine changed.
- **Soundness (the proof was not weakened):** adversarial battery against the fixed decoder, all rejected — int digit changed; bare string altered; null cell swapped for `0`; value cell swapped for `null`; bool flipped; float changed; nested object value changed; nested string altered; string "123" altered inside its JSON form; the JSON form stripped from strings "null" and "123" (to CSV-quoted and to bare forms); a genuine int cell wrapped in JSON form; a container wrapped in JSON form; a genuine null cell CSV-quoted; a genuine int cell CSV-quoted; a container's CSV quotes stripped; an empty-string cell unquoted; a value cell replaced with bare `NaN` or bare `Infinity`; the declared row count altered (30→29); a whole row dropped. Direct strictness checks: quoted scalar token, quoted `null` token, unquoted container, bare `NaN`, bare `-Infinity` all raise. Positive controls all round-trip exactly: the 12-shape mixed-type matrix (including int+integral-float and null-vs-"null"), ~65 boundary strings end-to-end (JSON-formed and bare classes), wrapped shapes (object, siblings, deeper nesting, outer list), and a 40-trial randomized fuzz over mixed-type columns — zero failures, so the new guards trip on no genuine shape. The v1.17 null battery and soundness suite re-run against the v1.18 engine: all pass, including the formerly failing mixed-type case.
- **Verified:**
  - End-to-end on a document exercising every mixed shape at once: v1.17 FAILED-VERIFY-HEADROOM (pipeline and headroom), v1.18 OK with headroom_verified=true, at identical token counts (383 → 203).
  - Regression: all 5 fixtures × 3 modes plus the run16 sample in all 3 modes, run against the v1.17 and v1.18 engines — statuses, output bytes (SHA-256), token counts, and verified flags identical in every combination (run16 pipeline `04333f3f…`, headroom `757991ec…` unchanged); the OK pipeline outputs still match the Phase 0 desktop reference SHA-256s (logs.json `42fc23f2…`, nested.json `8fed0eee…`, records.json `e123329f…`).
  - On the Device A after install: the app's own hooks report selftest_ok=true, versions "python 3.13.18 · headroom 0.45.0 · toonify 1.6.0 · tiktoken 0.14.0", all 5 fixtures at their reference hashes, text samples as before (json_array OK + headroom_verified, plain_sentence NO-GAIN), port gates passed (69/69, 28/28) — identical to the v1.16/v1.17 on-device results.
  - No Android version sweep was run (the author's rule: full Android 10–17 sweep or none; the desktop harness + on-device verification above stands in its place).
- **Build + verification:** built Dec 11, 2026 on the Mint VM via `build-apk.sh app-v112 compressor-v1.18.apk`. Badging 1.18/18/"TokenCrunch"; `apksigner verify` passes, signer `806e9cea…`. `assets/enginecode.zip` was re-packed from the updated codepkg, and the fixed engine was verified INSIDE the built APK (assets/enginecode.zip → app_engine.py md5 `242a2b2b…`, matching codepkg + enginetest). APK: 51,676,278 bytes, sha256 `04ac85a690e2fd5da50b45981ec575b99c638500435cc01e671539fed2cc78cf`. Staged at `<local-workspace>/compressor-v118/` with build notes. The deliverable APK in `<local-workspace>/your_files/` is NOT replaced — that waits for the author's test + approval. (Build note: the PC hibernated mid-job under the newly fixed hibernation checker before the build started; the PC was woken by Wake-on-LAN from the Device A and the build proceeded under a fresh automation work mark.)
- **Install state:** installed on the author's Device A ONLY, Dec 11, 2026, at his direction ("Fix the mixed-type column gap as its own job"): on-device SHA-256 verified before install, staged via rish, `pm install -r` → Success; dumpsys confirms versionCode=18 / versionName=1.18, lastUpdateTime 2026-12-11 00:22:50, firstInstallTime unchanged (2026-12-03 22:52:16). Device B, Device C, and a test tablet remain on v1.9. The v1.18 backups on the VM (`app_engine.py.bak-20261211-v118`, `enginecode.zip.bak-20261211-v118`) were deleted once every check above had passed.
- **Known separate issues (NOT fixed here, both fail closed and unchanged from v1.17, verified identical on both engines):** (1) a column of UNIFORM nested objects is flattened by the crusher into dotted columns (`val.a:int`, `val.b:string`) — no `json` column is emitted, and the recovery parser has never un-flattened dotted names for ANY column type, so those tables fail the proof; a different mechanism from this fix. (2) Documents containing NaN/Infinity float values pass through the crusher uncompressed and can never satisfy strict equality (nan ≠ nan) — pre-existing Python-side semantics, no table arises.

---

## v1.17 — Dec 10, 2026 (Device A test build)

- **What it is:** v1.16 plus ONE engine fix: the Headroom recoverability proof falsely rejected every crusher table containing an explicit JSON null (the separate issue documented, deliberately unfixed, in the v1.16 entry). Engine-only change (`app_engine.py`); no Kotlin/UI changes. the author approved it as its own job Dec 10, 2026, 23:49 CST.
- **Version identity:** versionName 1.17 / versionCode 17 / label "TokenCrunch"; package `com.samuelfalk.compressor` unchanged; signer cert SHA-256 `806e9cea…`, identical to v1.9–v1.16, so it installs as an in-place update.
- **Root cause (proven, per case, against the crusher's actual bytes):** the encoder's cell contract — measured on real crusher output — is: absent key → empty unquoted cell; explicit null → the bare literal `null` in EVERY column type; genuine string `"null"` → CSV-quoted `"null"`; genuine empty string → CSV-quoted `""`; other strings bare or CSV-quoted per standard CSV rules. The decoder broke it in three places, all downstream of one fact — `csv.reader` erases whether a cell was quoted: (1) typed columns (int/float/bool): `_convert_cell` knew only the empty-cell null, so the bare `null` literal raised (`int("null")`, "bad bool cell") and the whole table was rejected; (2) string columns: an explicit null decoded to the STRING `"null"` and compared unequal to None; (3) the same erasure made a genuine empty string (written quoted) decode to None instead of `""`. The string-column null case is NOT ambiguous once quoting is known: the encoder guarantees a colliding string is always quoted, so unquoted `null` can only be JSON null. Reproduced on the unmodified v1.16 engine for int, float, bool, and string columns, top-level and wrapped, plus hetero rows mixing absent keys, nulls, and a genuine `"null"` string in one table.
- **The fix:** in the recovery parser only. `recover_table` now reads the body with a small quote-aware scanner (`_parse_csv_rows`) that returns each cell's value AND whether it was quoted, and `_convert_cell` decides nulls by quoting before type conversion: a quoted cell is a genuine string, verbatim (only legal in a string column — a quoted cell under a typed column raises, fail-closed); an unquoted empty cell or bare `null` literal is JSON null; everything else converts per the declared type exactly as before. The scanner follows the same field grammar csv.reader applies to everything the crusher writes (verified value-identical on fuzz + edge bodies) and is stricter in exactly two places, both fail-closed: an unterminated quoted field and junk after a closing quote raise instead of being guessed at. Extensive why-comments at both sites record the contract. Nothing else in the engine changed; the absent ≡ null normalization in `recovery_equal` is untouched.
- **Soundness (the proof was not weakened):** the decode mapping is a function of the cell bytes alone and is injective on every value the encoder can emit, so recovered data can equal the original only when it IS the original. Adversarial battery, all rejected: a digit changed in an int cell; a `null` cell changed to `0`; a value cell changed to `null`; a genuine `"null"` string cell unquoted; a genuine null cell quoted; the declared row count altered; a bool cell flipped; a string cell altered by one character; a float cell altered; a whole row dropped. A document whose genuine string `"null"` must round-trip as a string does so (including beside real nulls in the same column). End-to-end on one document exercising every null shape at once: v1.16 FAILED-VERIFY-HEADROOM (both pipeline and headroom), v1.17 OK with headroom_verified=true, at identical output token counts.
- **Verified:**
  - Minimal cases (typed-column null; string-column null; string `"null"`; null and `"null"` mixed in one column; all-null column; CSV-hostile strings — commas, quotes, embedded newline — beside a null; reserved-looking strings `"true"`/`"123"` beside a null; hetero wrapped rows): all FAILED on the v1.16 engine where a null was present, all recover exactly on v1.17. The run16 sample still passes in all three modes with unchanged output hashes.
  - Regression: all 5 fixtures × 3 modes run against the v1.16 and v1.17 engines — statuses, output bytes (SHA-256), token counts, and verified flags identical in all 15 combinations; the OK pipeline outputs still match the Phase 0 desktop reference SHA-256s (logs.json `42fc23f2…`, nested.json `8fed0eee…`, records.json `e123329f…`).
  - On the Device A after install: the app's own hooks report selftest_ok=true, versions "python 3.13.18 · headroom 0.45.0 · toonify 1.6.0 · tiktoken 0.14.0", all 5 fixtures at their reference hashes, text samples as before (json_array OK + headroom_verified, plain_sentence NO-GAIN), port gates passed (69/69, 28/28) — identical to the v1.16 on-device results.
  - No Android version sweep was run (the author's rule: full Android 10–17 sweep or none; the desktop harness + on-device verification above stands in its place).
- **Build + verification:** built Dec 10, 2026 on the Mint VM via `build-apk.sh app-v112 compressor-v1.17.apk` (exit 0). Badging 1.17/17/"TokenCrunch"; `apksigner verify` passes, signer `806e9cea…`. `assets/enginecode.zip` was re-packed from the updated codepkg, and the fixed engine was verified INSIDE the built APK (assets/enginecode.zip → app_engine.py md5 `19d662d6…`, matching codepkg + enginetest). APK: 51,672,182 bytes, sha256 `7be61188ac3498a14c1a1474dc6877419e433a4e9e3295558250fbe6b59b394d`. Staged at `<local-workspace>/compressor-v117/` with build notes. The deliverable APK in `<local-workspace>/your_files/` is NOT replaced — that waits for the author's test + approval.
- **Install state:** installed on the author's Device A ONLY, Dec 10, 2026, at his direction ("Fix the null bug as its own job"): on-device SHA-256 verified before install, staged via rish, `pm install -r` → Success; dumpsys confirms versionCode=17 / versionName=1.17, lastUpdateTime 2026-12-10 23:58:51, firstInstallTime unchanged (2026-12-03 22:52:16). Device B, Device C, and a test tablet remain on v1.9.
- **Also completed (v1.16 leftovers):** the v1.16 entry was spliced into the VM's `app-v112/CHANGELOG.md` (the workspace mirror already had it; the two copies match again), and the v1.16 backups on the VM (`app_engine.py.bak-20261210-v116`, `enginecode.zip.bak-20261210-v116`) were deleted after the live files were hash-verified as the v1.16 fixed engine. The v1.17 backups (`app_engine.py.bak-20261210-v117`, `enginecode.zip.bak-20261210-v117`) were likewise deleted once every check above had passed.
- **Known separate issue (NOT fixed here):** a column of mixed JSON types (e.g. ints and strings in one column) is declared with type `json`, which the recovery parser has never implemented — `_convert_cell` raises "unknown column type" and the proof fails CLOSED (output refused, original untouched), with or without nulls present. Proven pre-existing on the v1.16 engine; a different gap (an unimplemented column type, not the null encoding), absent from the sample and all fixtures. It needs its own fix decision, like the null bug did.

---

## v1.16 — Dec 10, 2026 (Device A test build)

- **What it is:** v1.15 plus ONE engine fix: the Headroom recoverability proof falsely rejected crusher output whenever a crushed array sits inside a JSON document instead of being the whole document (the FAILED-VERIFY-HEADROOM recorded in the Android 17 test matrix, run 16). Engine-only change (`app_engine.py`); no Kotlin/UI changes.
- **Version identity:** versionName 1.16 / versionCode 16 / label "TokenCrunch"; package `com.samuelfalk.compressor` unchanged; signer cert SHA-256 `806e9cea…`, identical to v1.9–v1.15, so it installs as an in-place update.
- **Root cause (proven, not conjectured):** for an input like `{"records": [...30 uniform rows...]}`, Headroom's lossless crusher substitutes its compact table for the array IN PLACE, emitting `{"records": "[30]{...}\n..."}` — the table survives as a STRING value inside the JSON. The encoding is exactly lossless (the engine's own `recover_table()` rebuilds all 30 records from that string, cell for cell). But `recover_headroom_output()` only unwrapped a table when it was the ENTIRE output document, so the proof compared the original list against the unparsed string and failed: "recovered data differs from input data", output refused, nothing written. Reproduced off-device with the shipped engine file (md5-identical to the codepkg copy) and the exact library versions (headroom-ai 0.45.0, toonify 1.6.0, tiktoken 0.14.0): the run16 sample failed identically (1,419 → 413 tokens, FAILED-VERIFY-HEADROOM) in pipeline and headroom modes — so the matrix failure was a genuine engine bug, NOT an x86-emulator translation artifact. The same failure was confirmed for every wrapped shape: array nested in a deeper object, array beside sibling keys, and array as an element of an outer list. The fixture set never caught it because no fixture wraps an array of objects in an object.
- **The fix:** in `recovery_equal()` only — a recovered string is now read as a crusher table ONLY when the original value at the same position is a list, the one shape the crusher can have substituted it for (extensive why-comments at the site). A genuine string in the original is always compared as a string and can never be reinterpreted, so an input carrying a table-lookalike string behaves exactly as before (verified: still OK). The reading stays fail-closed: `recover_table()` is strict (declared row count, row widths, per-type cell conversion), so a string that is not a complete, well-formed table encoding of the original list still fails the proof. Nothing else in the engine changed; `recover_headroom_output()` is untouched.
- **Verified:**
  - The run16 sample (`sample-redundant-run16.json`, 4,653 B, sha256 `5f25cc11…`): FAILED-VERIFY-HEADROOM → **OK with headroom_verified=true** in pipeline (1,419 → 413 tokens) and headroom (→ 414) modes; toon mode unchanged (OK).
  - All four wrapped shapes (nested object, sibling keys, outer list, top-level array) recover exactly (recovery_equal and strict_equal both true).
  - Regression: all 5 fixtures × 3 modes run against the pre-fix and post-fix engines — statuses, output bytes, and verified flags identical in all 15 combinations; the OK pipeline outputs still match the Phase 0 desktop reference SHA-256s (logs.json `42fc23f2…`, nested.json `8fed0eee…`, records.json `e123329f…`).
  - On the Device A after install: the app's own hooks report selftest_ok=true, versions "python 3.13.18 · headroom 0.45.0 · toonify 1.6.0 · tiktoken 0.14.0", all 5 fixtures at their reference hashes, text samples as before (json_array OK + headroom_verified, plain_sentence NO-GAIN), port gates passed (69/69, 28/28). The exact sample was additionally run on the phone's own CPU (Debian proot, pinned library versions, the shipped engine file) — see the build notes.
  - Adversarial: a document whose data contains a well-formed table-lookalike STRING plus a real crushable array now compresses and verifies (the string is compared as a string); a document with ONLY the lookalike string is unchanged from v1.15 (OK).
- **Build + verification:** built Dec 10, 2026 on the Mint VM via `build-apk.sh app-v112 compressor-v1.16.apk` (exit 0). Badging 1.16/16/"TokenCrunch"; `apksigner verify` passes, signer `806e9cea…`. The fixed engine was verified INSIDE the built APK (assets/enginecode.zip → app_engine.py md5 `d23f70de…`, matching codepkg + enginetest). APK: 51,672,182 bytes, sha256 `de8e07cea9b1febdf9766a4718ccd4a095ad8b14d33c2fdfaa7b764c9784c417`. Staged at `<local-workspace>/compressor-v116/` with build notes. The deliverable APK in `<local-workspace>/your_files/` is NOT replaced — that waits for the author's test + approval.
- **Install state:** installed on the author's Device A ONLY, Dec 10, 2026, at his direction ("Fix it"): on-device SHA-256 verified before install, staged via rish, `pm install -r` → Success; dumpsys confirms versionCode=16 / versionName=1.16, lastUpdateTime 2026-12-10 22:46:29, firstInstallTime unchanged (2026-12-03 22:52:16). Device B, Device C, and a test tablet remain on v1.9.
- **Process note:** the APK's `assets/enginecode.zip` is packed by hand from the codepkg staging and had drifted from it by two comment blocks (Dec 4 comment pass; code identical). For this build the zip was re-packed from the updated codepkg, and the engine inside the APK was hash-verified — a build that skips the re-pack silently ships the old engine.
- **Known separate issue (NOT fixed here, by design):** explicit JSON nulls inside a crushed array also fail the v1.15 proof — the crusher writes a literal `null` cell for an explicit null in a typed column (and CSV-quotes the string `"null"` to disambiguate), but the recovery parser's `_convert_cell` treats only an empty cell as null, so int/float/bool columns raise and string columns compare unequal. Proven pre-existing: it fails identically on the unmodified v1.15 engine, at top level as well as wrapped, and it fails CLOSED (output refused, original untouched). It is a different root cause (cell encoding, not document shape), the run16 sample and all fixtures are free of it, and the string-column case is genuinely ambiguous at the CSV layer — it needs its own fix decision rather than riding along in this build. Full reproduction evidence is in the v1.16 build notes.

---

## v1.15 — Dec 8, 2026 (Device A test build)

- **What it is:** v1.14 plus two fixes, both from the author's Dec 8, 2026 live testing: the stale last-used output-folder fix (recorded under Unreleased above; it first ships here) and the createDocument MIME-type fix (entry below). No feature or UI changes.
- **Version identity:** versionName 1.15 / versionCode 15 / label "TokenCrunch"; package `com.samuelfalk.compressor` unchanged; signer cert SHA-256 `806e9cea…`, identical to v1.9–v1.14, so it installs as an in-place update.
- **Build + verification:** built Dec 8, 2026 on the Mint VM via `build-apk.sh app-v112 compressor-v1.15.apk` (exit 0). Badging 1.15/15/"TokenCrunch"; `apksigner verify` passes. APK: 51,672,182 bytes, sha256 `a22ccaa1e5b7052a36b5ef813ce30ba7e68b0869c63365282d3f7c94f23a0906`. Staged at `<local-workspace>/compressor-v115/compressor-v1.15.apk` (hash verified after transfer; notes alongside it). The deliverable APK in `<local-workspace>/your_files/` is NOT replaced — that waits for the author's test + approval.
- **Install state:** installed on the author's Device A ONLY, Dec 8, 2026, at his direction ("Fix any issues. Then I will test it on my Device A."): on-device SHA-256 verified before install, `pm install -r` → Success; dumpsys confirms versionCode=15 / versionName=1.15, lastUpdateTime 2026-12-08 07:02:57, firstInstallTime unchanged (2026-12-03 22:52:16). Device B, Device C, and a test tablet remain on v1.9.
- **PC Android 17 test (Dec 8, 2026):** the full button/feature test on the Android emulator on the build PC could NOT run — the API 37 (Android 17) x86_64 guest cannot boot on this host: no hypervisor is running (`emulator -accel-check` code 6), the AEHD driver is no longer distributed via sdkmanager and its standalone installer was not run, and WHPX is disabled (HypervisorPlatform off, hypervisorlaunchtype Off) with enabling it requiring a host reboot the author has not directed. The API 37 platform + google_apis x86_64 image were installed and AVD `tc37` created; the boot attempt found the image and exited with "x86_64 emulation currently requires hardware acceleration!". No feature is marked tested from the PC pass; the author's own Device A test of this build is the first full pass. Full record: `<local-workspace>/compressor-v114/android17-test/REPORT.md`.

### Dec 8, 2026 — createDocument MIME-type fix in SafIO.kt (ships in v1.15)

- **What changed:** `SafIO.writeOutput` — the single funnel every saved file passes through (Save result from MainActivity, Save report and the debug log via `writeTextAtRoot`, the BatchService log) — no longer passes `text/plain` for every non-.json name. A new `mimeForName(finalName)` helper derives the type from the FINAL name (after any collision rename): `.csv` → `text/csv`, `.json` → `application/json`, `.txt` → `text/plain`, and anything else (the `.toon` suffix chains, extensionless custom names) → `application/octet-stream`, which claims nothing about the content and carries no extension of its own for a provider to append. A why-comment at the helper records the reasoning.
- **Why:** a documents provider keeps the requested display name only when its extension agrees with the MIME type passed to createDocument; on a mismatch the stock ExternalStorageProvider appends the type's own extension. Proven on the author's Device A (Dec 8, 2026, found by the Save Report recheck): his saved CSV report landed on disk as `compressor-report-20261208-060704.csv.txt` while the app toasted the requested `.csv` name.
- **Verified:** kotlinc/JVM harness driving the real `SafIO.mimeForName`: 10/10 (csv/json/txt, suffix chains, collision-renamed names, uppercase .CSV, extensionless). The CSV escaper harness against the real `ReportBuilder.toCsv` re-run on the same tree: 10/10. Full tree build exit 0; the fix is in the v1.15 build above. End-to-end on-disk naming in a live folder is part of the author's Device A test — the PC emulator pass that would have exercised it could not boot (see the v1.15 section). Backup `SafIO.kt.bak-20261208-mimefix` was made and hash-verified before the edit and deleted after all checks passed, per the author's workflow. Nothing was installed anywhere except the Device A install recorded in the v1.15 section.

## v1.14 — Dec 8, 2026 (Device A test build)

- **What it is:** v1.12 plus the four Dec 8, 2026 source changes detailed below — the CSV formula-injection fix, the raw-field escaper routing, the Engine.kt zip-slip guard, and the full comment refresh. No feature or UI changes.
- **Relabel:** this build was first produced as versionName 1.13 and relabeled 1.14 the same morning at the author's direction (Dec 8, 2026 — "then call it version 1.14"), with versionCode 14 throughout. The only change for the relabel is the manifest's `android:versionName` (1.13 → 1.14) plus a version note in the manifest comment; no app code changed.
- **Version identity:** versionName 1.14 / versionCode 14 / label "TokenCrunch"; package `com.samuelfalk.compressor` unchanged; signer cert SHA-256 `806e9cea…`, identical to v1.9–v1.12, so it installs as an in-place update. (versionCode is 14, not 13: v1.12 already carries versionCode 13.)
- **Authorization:** the author, Dec 8, 2026 — build a fresh release carrying the Dec 8 fixes and install it on his Device A for his test; the fleet rollout and the deliverable replacement wait for his test + approval. The 1.14 name is also the author's direction, same morning.
- **Build + verification:** First built Dec 8, 2026 on the Mint VM via `build-apk.sh app-v112 compressor-v1.13.apk` (exit 0) as versionName 1.13 — 51,672,182 bytes, sha256 `f96d3a7fa2b0349e341a0576d8852f13527f3807d85beefc48c1c50a396f68d8`, still staged at `<local-workspace>/compressor-v113/compressor-v1.13.apk` as the historical record of the 1.13-named build. After the relabel, rebuilt via `build-apk.sh app-v112 compressor-v1.14.apk` (exit 0). Badging: package `com.samuelfalk.compressor`, versionName 1.14, versionCode 14, application-label "TokenCrunch". `apksigner verify` passes; signer cert SHA-256 `806e9cea3ec3ccd4f9a97b2f387c40d9a093fa001aefe351870e14f423272e7e` — identical to v1.12's and to the original 1.13 build's, verified against both APKs. APK: 51,672,182 bytes, sha256 `0c1c5ae0298b656e4d0e4840ebdbb7b016192733e7bc4924c582c730b0cf415c`. Staged at `<local-workspace>/compressor-v114/compressor-v1.14.apk` (hash verified after transfer). The deliverable APK in `<local-workspace>/your_files/` is NOT replaced — that waits for the author's test + approval.
- **Install state:** Installed on the author's Device A ONLY, Dec 8, 2026, as a true in-place update. The 1.13 build went on first (on-device SHA-256 verified before install, `f96d3a7f…`; staged to /data/local/tmp and installed via rish, `pm install -r` → Success; dumpsys confirmed versionCode=14 / versionName=1.13 with firstInstallTime unchanged, 2026-12-03 22:52:16). After the relabel, the v1.14 build was installed the same way: on-device SHA-256 verified before install (`0c1c5ae0…`), `pm install -r` → Success, and dumpsys confirms versionCode=14 / versionName=1.14 with lastUpdateTime 2026-12-08 06:14:50 and firstInstallTime still 2026-12-03 22:52:16. Smoke (on the 1.13 build, identical code): the app launches and the engine self-check passes ("Engine ready — python 3.13.18 · headroom 0.45.0 · toonify 1.6.0 · tiktoken 0.14.0"); the built-in text-test hook — the exact function the Compress button calls — compressed its JSON sample 1,171→519 bytes / 362→164 tokens with headroom_verified=true, and the plain-sentence sample returned NO-GAIN as expected. The on-device "Save report (CSV)" tap-through was NOT completed: the author was actively using the phone throughout the attempt (the foreground kept returning to his chat app within seconds), so UI driving was stopped rather than risk stray taps in his conversation; the CSV escaper itself stands on the Dec 8 harness verification of this exact code (18/18 escaper cases + 18/18 field cases against the real `toCsv`). Device B, Device C, and a test tablet remain on v1.9 pending the author's test + approval of v1.14.
- **PC emulator GUI sweep (Dec 8, 2026):** the complete Android 10–17 GUI sweep the author ordered on the Android emulator on the build PC could not run — **no version passed, because no guest could boot**: the current emulator (37.3.10) refuses arm64 guests on an x86_64 host outright (`Avd's CPU Architecture 'arm64' is not supported by the QEMU2 emulator on x86_64 host`), and x86_64 guests require hardware acceleration this host does not currently have (no hypervisor running; AEHD no longer distributed; WHPX would need a reboot and still could not load this arm64-only APK's engine). All eight versions (API 29–36) were attempted individually and are recorded NOT RUN — blocked, a venue limitation, not an app failure. Full record: `<local-workspace>/compressor-v114/gui-sweep-pc/REPORT.md`.

### Dec 8, 2026 — CSV formula-injection fix in Shared.kt (app-v112 tree)

- **What changed:** `ReportBuilder.toCsv`'s `esc()` in Shared.kt now neutralizes spreadsheet-formula-leading values before CSV quoting. The check examines the value itself and its whitespace-stripped form; it triggers on a first character of `=`, `+`, `-`, `@`, tab, CR, or LF (or a stripped first character of `=`, `+`, `-`, `@`) and prefixes `'` ahead of the original value, so the stored characters stay visible and non-formula values pass through byte-identical.
- **Why:** Report file names come from user-picked documents (semi-untrusted input); a name starting with a formula character would execute as a formula when the CSV report is opened in a spreadsheet. This is the same class fixed in Media Dedup Hunter on Dec 7, 2026, and the semantics mirror that fix exactly (a first-character-only guard is bypassable because spreadsheets trim leading whitespace before the formula decision). A why-comment at `esc()` records the reasoning.
- **Verified:** Premise confirmed in code first (toCsv is the app's only CSV writer; esc() is its only escaper). A kotlinc/JVM harness driving the real `ReportBuilder.toCsv` with 18 crafted names passed 18/18 on the fixed code; the same harness against the pre-fix backup passed the 7 parity cases and failed exactly the 11 formula cases. Full tree build via `build-apk.sh` exited 0; the signed test APK was produced to a scratch path and apksigner-verified. Backup `Shared.kt.bak-20261208-csvfix` was made and hash-verified before the edit and deleted after all tests passed. Nothing was installed on any device.
- **Follow-up (completed the same morning):** toCsv wrote `outputName` and `toonVerifyHow` raw, without passing through `esc()` at all — closed by the raw-field routing entry below.

### Dec 8, 2026 — Raw-field escaper routing in Shared.kt

- **What changed:** `ReportBuilder.toCsv` was writing TWELVE fields raw, bypassing `esc()` entirely: `status`, `reasonCode`, `inBytes`, `outBytes`, `inTokens`, `outTokens`, `headroomVerified`, `toonVerified`, `toonVerifyHow`, `inSha256`, `outSha256`, and `outputName`. All twelve now pass through the existing `esc()` (`esc()` itself is byte-unchanged, verified by diff), so every field in the row gets the formula guard plus quoting, and no field can be appended raw in the future. A why-comment at the row loop records the reasoning.
- **Why:** `outputName` is user-derived (the final save name, set at save time), so the formula hole closed above stayed open through this side door; routing every field through the one escaper removes the whole class rather than the two flagged fields.
- **Verified:** A kotlinc/JVM harness driving the real `toCsv`: the original 18 name-field cases pass 18/18 (no regression), 18 new field cases pass 18/18 (plain values byte-identical; formula-leading and comma/quote values guarded or quoted), a parity set of three realistic all-plain rows is byte-identical old-vs-new, and the same harness against the pre-fix backup fails exactly the 11 crafted raw-field cases. Full tree build via `build-apk.sh` exited 0; the signed test APK was produced to a scratch path and apksigner-verified. Backup `Shared.kt.bak-20261208-rawfields` was made and hash-verified before the edit and deleted after all tests passed. Nothing was installed on any device; the deliverable APK is untouched.

### Dec 8, 2026 — Zip-slip guard in Engine.kt (app-v112 tree)

- **What changed:** `Engine.kt`'s `unzipAsset` now validates every zip entry: each entry is resolved via `canonicalFile` against the destination directory's canonical path, and any entry landing outside (../ runs, absolute paths, or a symlink planted by an earlier entry — canonical resolution catches those too) throws `IllegalStateException` ("asset $name entry ${entry.name} escapes its target directory"). The write target is the canonical file, so what was checked is exactly what gets written; nested in-tree directories extract as before. A why-comment records that entry names come from the zip, not from us.
- **Why:** The extractor had no zip-entry path validation at all. Today's zips are the app's own bundled assets (low present risk), but shipped extraction code must never trust entry names — a corrupted or replaced asset would have written outside the extraction tree.
- **Verified:** A JVM harness carrying the patched extraction loop verbatim refused `../evil.txt`, `a/../../evil2.txt`, an absolute-path entry, and a hostile-first zip, with a whole-sandbox sweep finding no escape file anywhere; normal entries (plain file, nested dir/file) extracted byte-identical. The guard was also run over every entry name of the two real bundled zips (engine.zip, 2,695 entries; enginecode.zip, 9 entries) with zero rejections. Full tree build via `build-apk.sh` exited 0 and produced a signed APK at a scratch path. Backup `Engine.kt.bak-20261208-zipslip` was made and hash-verified before the edit and deleted after all tests passed. Nothing was installed; the deliverable APK was not replaced.

### Dec 8, 2026 — Full comment refresh (Bug Check+ comment pass, area (f))

- **What changed:** Comments only, in both the phase-0 tooling and the current app source tree (app-v112). Phase-0: relay.py (+17 lines — the upstream-TLS block now states accurately that upstream verification is fully on via `create_default_context`; only the downstream Gradle→relay leg uses the deliberately trusted local CA), chaquopy-spike `panel_compress.py` (+12) and `spike_main.py` (+8); gate_test.py and compare_results.py were verified already-good. App source (full-line `//` comments only): BatchService.kt, Engine.kt, Ports.kt, SafIO.kt, MainActivity.kt, Shared.kt gap-fills (e.g. Ports.kt `count()` throws rather than fabricating 0; SafIO depth-first SAF walk; Shared.kt snapshotResults copy-under-lock); LicensesActivity.kt was already good.
- **Why:** the author's Dec 3, 2026 comment rule — comments explain intent and reasoning (why a check, gate, or fallback exists), not bare restatements — applied as a full refresh across all Bug Check+ scripts.
- **Verified:** Comments-only proven per file: tokenize comparison on the Python files; on-VM diff plus nesting- and template-aware strip comparison (STRIP_IDENTICAL) on all 6 edited Kotlin files; pushed-file md5s matched the verified local copies. No Gradle build was run for the comments pass itself (proof rests on the diff + strip checks). The pass surfaced the observations that became the CSV and zip-slip fixes above. The six `*.kt.bak-commentpass` backups the pass left beside the edited files were deleted later on Dec 8 at the author's decision.
---

## v1.12 — Dec 7, 2026

- **What changed:** v1.11 + the hamster icon the author picked Dec 7, 2026 — no functional changes. The project ships an adaptive icon only, so the artwork became the foreground: new `res/drawable-nodpi/ic_fg.png` (1080×1080; the source's central crop scaled to 75% and centered in the safe zone) over `ic_bg` changed from blue #1565C0 to the artwork's own gold #EDB743. Applied identically to the app-clean, app, and app-v112 trees (foreground PNG byte-identical across trees).
- **Version identity:** versionName 1.12 / versionCode 13 / label "TokenCrunch"; package `com.samuelfalk.compressor` unchanged; signer cert SHA-256 `806e9cea…`, identical to v1.9–v1.11 (in-place updates stay compatible).
- **Deliverable:** `<local-workspace>/your_files/headroom-toonify-compressor.apk`, 51,668,086 bytes, sha256 `a2e641584b2ce1e3aa332763c887efbfbbe0b58b659051c019896981d360a3af` (verified on the delivered copy). Badging verified; the packaged APK's icon extracted pixel-identical to the source foreground.
- **Install state:** installed on the author's Device A Dec 7, 2026 as a true in-place update (on-device hash verified before install; staged to /data/local/tmp and installed via rish, `pm install -r` Success; dumpsys confirmed versionCode 13 / versionName 1.12, firstInstallTime unchanged from Dec 3). Device B, Device C, and a test tablet remain on v1.9 pending the author's test + approval of v1.12. Record: `<local-workspace>/compressor-v112/notes-2026-12-07.md`.

## v1.11 — Dec 7, 2026 (built, never installed)

- **What changed:** v1.10 renamed TokenPress → TokenCrunch (the author's direction, Dec 7, 2026, 16:54 CST), following the v1.9 rename pattern: manifest label, MainActivity title, Licenses & About header literal, `assets/NOTICE.txt` line 1, and the Shared.kt report stamp all read "TokenCrunch" (the stamp comment records both renames). versionName 1.11 / versionCode 12; package unchanged. Applied identically to app-clean, app, and the new app-v111 tree.
- **Deliverable:** `<local-workspace>/your_files/headroom-toonify-compressor.apk`, 51,201,133 bytes, sha256 `f2336c82b054dfe96a8ac6f9486755c114b5cbaeca812efb0038f581b1ceba96` (verified on the delivered copy). Badging verified (1.11 / 12 / "TokenCrunch"); signer cert identical to v1.9/v1.10. The emulator install check was not run (the only emulator up belonged to the Roku sweep).
- **Install state:** never installed anywhere — superseded the same day by v1.12. Record: `<local-workspace>/compressor-v111/notes-2026-12-07.md`.

## v1.10 — Dec 7, 2026 (built, never installed)

- **What changed (the author's spec, Dec 7, 2026, 16:39 CST):** the Results-panel Save Report / Save Result rework. (1) The "Save report (CUSTOM)" button and its associated code were removed. (2) The Save Report buttons were restored to their original function — saving a metadata report about the compression (restored from the preserved pre-v1.5 code), not the compressed output. (3) Four new Save Result buttons save the compressed output itself: Save Result (CSV), (JSON), (TXT), (Custom). Per the author's grid-order correction (16:41 CST), the 3×3 grid reads: row 1 — Copy result | Share result | Save result (CSV); row 2 — Save result (JSON) | Save result (TXT) | Save result (Custom); row 3 — Save report (JSON) | Save report (CSV) | Save report (TXT). Save Report (TXT) and Save Result (TXT) both save the JSON content under a `.txt` name (the author's decisions, Dec 7). One widening versus the pre-v1.5 original: a current typed-text result is included as a single report entry so a text-only run's report is not empty. Also on Dec 7, the report stamp in Shared.kt was changed from "Headroom + Toonify Compressor" to "TokenPress" (the author's decision) — it first shipped in this build.
- **Version identity:** versionName 1.10 / versionCode 11 / label "TokenPress"; signer cert SHA-256 `806e9cea…`, identical to v1.9.
- **Deliverable:** `<local-workspace>/your_files/headroom-toonify-compressor.apk`, 51,201,133 bytes, sha256 `ca0c2b5a547a94ac78f7ad57c5ffd869bbf0c1aee694098024d845ae7542cdd0` (verified on the delivered copy). The emulator install check was not run (the VM's only emulator was the Roku sweep's); verification rests on badging + signature continuity.
- **Install state:** never installed — superseded the same day by the TokenCrunch rename (v1.11). Record: `<local-workspace>/compressor-v110/notes-2026-12-07.md`.

## v1.9 — Dec 7, 2026 (fleet baseline)

- **What it is:** the last version rolled out fleet-wide. versionName 1.9 / versionCode 10, sha256 `154b055e…`.
- **Install state:** the author approved the fleet rollout Dec 7, 2026 (02:36 CST, "TokenPress looks good. Go for it") after his own testing. v1.9 was installed as an in-place update on the Device B, the Device C, and the a test tablet — on each device the transferred APK's SHA-256 matched the master copy before install, `pm install` returned Success, and dumpsys verified versionName 1.9 / versionCode 10 afterward. All four devices (Device A, Device B, Device C, a test tablet) ran v1.9 from that point; the Device A has since moved to v1.12 (above), and the other three remain on v1.9 pending the author's test + approval of v1.12.
- **Name note:** the app was renamed Headroom + Toonify Compressor → TokenPress on Dec 6, 2026, and TokenPress → TokenCrunch on Dec 7, 2026 (both at the author's direction). The package name `com.samuelfalk.compressor` never changed, so every rename still installs as an in-place update. Reports generated by v1.9 as installed still stamp the old "Headroom + Toonify Compressor" name — the stamp change first shipped in v1.10.
