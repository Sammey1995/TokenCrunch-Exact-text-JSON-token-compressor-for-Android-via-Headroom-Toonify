# TokenCrunch

TokenCrunch compresses text and structured data (JSON, CSV, and plain
text) so it takes fewer tokens — useful before pasting content into an
AI chat or anywhere tokens are counted. A result is only accepted when
measured token counts actually drop and the output provably decodes
back to the input data.

**Android app:** runs entirely on the device, fully offline, no network
permission. Requires Android 10 (API 29) or newer.
**Current version:** 1.23 (versionCode 23), December 19, 2026.

This repository also contains the Python engine the app bundles and a
browser/Node JavaScript port of the same engine (with the Headroom
SmartCrusher compiled from Rust to WebAssembly), plus the test suites
that prove the engines agree byte-for-byte.

## Honest status of v1.23

v1.23 is emulator-proven on Android APIs 30, 31, 34, 35, 36, and 37
(translated ARM, not native; APIs 29, 32, and 33 had no usable emulator
image) and installed as a canary on one physical device. It has not been
rolled out to a fleet of devices.

Behavior changes worth knowing:

- Duplicate JSON keys are now refused with a named error. Older
  versions silently kept one value and lost the others, so a file that
  "worked" before may now be refused — that refusal is the honest answer.
- Nesting depth is capped at 200 levels in both engines. Real files are
  almost never anywhere near that; anything past it gets a clear error
  instead of a crash or a silent bad result.
- UTF-16 input is admitted by byte-order mark only (LE/BE), strictly
  decoded; BOM-less or malformed input is refused loudly.
- Lone surrogates and root scalars are named refusals, never guesses.

Known low-severity issues, shipped knowingly and not fixed in this
build: escaped CCR-looking genuine JSON is refused (0535); `1e-999`
underflows to 0 under a strict claim (0537); a JS-only double-BOM case
(0534); very-deep-input labeling (0538); output-path guards (0582);
library-only NaN/Inf nulls in toon2 (0583); decoder leniency outside
the gated pipeline (0608); a relative output-path bug in the local APK
build script (0637). Issue numbers refer to the project's internal
fix log; the changelog (`kotlin/CHANGELOG.md`) records what each build
contains.

## What it does

TokenCrunch restructures input losslessly using two open-source engines:

- **Headroom** — lossless tables / SmartCrusher compression, with an
  independent recovery parser proving the output can be read back.
- **TOON format** (via `toon2`, a modified Toonify 1.6.0) — re-encodes
  structured data in the compact TOON format and verifies it by strict
  decoding, so a result is only accepted when the round trip is exact.

Every run reports input and output sizes in bytes and in tokens
(cl100k_base), hashes, which proofs passed, and a per-file stage log.

## Android features

- Type or paste text, or pick files and compress them in a batch.
- Per-file results, token estimates that never paint a stale count over
  a newer selection, and honest named errors instead of partial output.
- Copy / share the result; save the compressed output or a metadata
  report as JSON, CSV, or TXT. Saving never overwrites an existing file.
- Licenses & About screen; optional debug log, off unless you turn it on.
- No network permission, no accounts, no analytics. Files are read only
  when you pick them.

## Repository layout

- `kotlin/` — the Android app (manifest, sources, `CHANGELOG.md`).
- `python/` — the engine the app bundles (`app_engine`, `toon2`), its
  tests, and frozen old-version fixtures.
- `js/` — the browser/Node port: engine, workbench page, Rust crusher
  source plus its built WebAssembly package, vendored cl100k tokenizer,
  and the parity/golden test gates. See `js/README.md`.
- `kotlin-tests/`, `tags-comprehension-eval/`, `run-suites.sh`,
  `regen-golden.py` — JVM tests and test tooling.

## Building — what a clean clone can and cannot do

The JavaScript engine and its test gates run from this tree with Node.
The Python tests need the engine dependencies installed (versions
below); they are not vendored here.

**The Android APK is not buildable from a clean clone yet.** The app
bundles an embedded CPython payload (`engine.zip`, about 39 MB),
`enginecode.zip`, `NOTICE.txt`, and native libraries that are produced
by a local build leg not yet published, and `res/` plus the APK build
script in older revisions of this repository are from the v1.12 era and
unverified against the v1.23 payload. The signing keystore is never
published. Until the payload build notes land, treat the Android source
as readable and auditable, and use the release APK to install.

Dependency versions the engines were proven against: headroom 0.45.0,
tiktoken 0.14.0, Toonify 1.6.0 (base of `toon2`), gpt-tokenizer 4.1.2,
CPython 3.13.18 embedded, Rust 1.95.0 + wasm-bindgen for the crusher.

## Installing

The APK is distributed as a GitHub Release asset, not committed into
the repository. Updates install in place and keep app data, because the
package name (`com.samuelfalk.compressor`) and signing certificate do
not change between versions. The first launch after an update
re-extracts the engine once, so that start may be slower.

## License

Third-party components are under Apache-2.0, MIT, PSF, LGPL-2.1+, and
BSD licenses — see `LICENSE.md`, `js/crusher/LICENSE`, and
`js/vendor/gpt-tokenizer/`.
