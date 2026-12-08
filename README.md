# TokenCrunch

TokenCrunch is an Android app that compresses text and structured data (JSON, CSV, and plain text) so it takes fewer tokens — useful before pasting content into an AI chat or anywhere tokens are counted. It runs **entirely on the device**: it works fully offline and has no network permission.

**Platform:** Android only. Requires Android 10 (API 29) or newer.
**Current version:** 1.12 (versionCode 13) — December 7, 2026.

## What it does

TokenCrunch shrinks input using two open-source compression engines bundled inside the app:

- **Headroom** — compresses content while keeping it faithful; the app verifies the result.
- **Toonify (TOON format)** — re-encodes structured data in the compact TOON format, and verifies it by decoding it back and comparing, so a result is only accepted when the round trip is exact.

Every run reports how much was saved: input and output sizes in bytes and in tokens (counted with tiktoken, cl100k_base), plus a per-file stage log showing what the engine did.

## Features

- **Type or paste text** and compress it directly, or **pick files** and compress them in a batch.
- **Batch mode** processes a whole set of files in one run, with per-file results.
- **Result actions** (3×3 grid on the main screen):
  - Copy result / Share result
  - **Save Result** — the compressed output itself, as JSON, CSV, TXT, or under a custom file name you type (Save Result (Custom)). Choosing TXT saves the same content as JSON under a `.txt` name.
  - **Save Report** — a metadata report about the run (what was compressed, sizes, token counts, hashes, verification results, stage log) as JSON, CSV, or TXT. The TXT report carries the JSON report's content under a `.txt` name, so it opens as plain text anywhere.
  - Saving never overwrites an existing file: name collisions are resolved by renaming.
- **Licenses & About screen** listing the bundled open-source components and their licenses (see `tokencrunch-license.md`).
- **Optional debug log** (Settings): a metadata report that can be written automatically at the end of a batch — only when you turn its switch on yourself and choose a folder. It is a diagnostic log, not a compression output.

## Privacy

- No network permission; nothing leaves the device.
- No accounts, no sign-in, no analytics.
- Files are read only when you pick them, and results are written only to the output folder you choose.

## Version history (recent)

- **1.12** — New launcher icon: a hamster with its cheeks stuffed full of tokens, on the artwork's gold background.
- **1.11** — Renamed from TokenPress to **TokenCrunch** (name only; the app, its data, and its package identity are unchanged, so it installs as an in-place update).
- **1.10** — Save Report / Save Result rework: Save Report buttons again save the metadata report (restored original behavior); new Save Result buttons save the compressed output; action grid grows to 3×3 with the report buttons last.
- **1.9** — Renamed from Headroom + Toonify Compressor to TokenPress.

## Installing

TokenCrunch is distributed as a standalone APK (`headroom-toonify-compressor.apk`). Installs and updates are in place — updating never removes the app's data or settings, because the package name and signing certificate never change between versions.

## License

The app bundles open-source components under Apache-2.0, MIT, PSF, LGPL-2.1+, and BSD licenses — see `tokencrunch-license.md` for the full third-party notices, which are also shown in the app's Licenses & About screen.
