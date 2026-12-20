# Frozen shipped fix001.4 JS decoder (0337-0001, Dec 19, 2026)

Why this copy exists: `test_fix059_quoted_keys.py` must prove the
*shipped* fix001.4 decoder refuses `@toon-quoted-keys[0]{@v3}:`
documents loudly (`unknown_version version=3`), never misreads them.
It used to import the live Operator repo tree. On Dec 18, 2026 that
tree was synced to fix001.5, so the "old" decoder accepted marked
documents and the test failed for a baseline reason, not a product
reason. A live path can never be an old-version baseline: it moves.

These two files are byte-exact, never to be edited or "updated":

- `toon.mjs` — SHA-256 `f79f74928d1946c9f2e1602111a6448b780d6413f49b6f1db7e303dbd8440986`
- `pyvalue.mjs` (toon.mjs's only import) — SHA-256 `fbe142ceef9e2e5a6254ee787191ad65e05f63908a2fc6bcd345a235923a545d`

Provenance: extracted Dec 19, 2026 from the Operator repo git blob at
commit `0800865f93dd500d2364fdad586c9dae35e8b6f9` (initial snapshot,
Dec 18, 2026 20:47 UTC; identical blob at HEAD when extracted, the
fix001.5 sync was uncommitted worktree only),
`switchboard/tokencrunch/engine/`. Corroborated: `toon.mjs` hash is
identical to both Dec 17 shipped sync stages
(`tokencrunch-fix-packet-2026-12-17/operator-sync{,-remainder}/stage/.../toon.mjs`).
The file self-describes released fix001.4 behavior and contains no
quoted-keys support.

The test hash-pins both files and fails loudly on any mismatch, so a
drifted or substituted decoder cannot silently become the baseline.
If a future test needs a different old version, add a new frozen
fixture beside this one — do not modify these bytes.

Public-copy scrub (Dec 19, 2026): `toon.mjs` comments were
name-scrubbed for publication; the diff vs the shipped bytes is
comment-only and decoder behavior is unchanged. Original shipped
`toon.mjs` SHA-256: `b16e6c3354ea7291a8c9a640e19fab5f26efdc46a7b702313cb0365ec482a1f3`. The hash pin in
`test_fix059_quoted_keys.py` covers the scrubbed bytes in this
public copy, so any further drift still fails loudly.
