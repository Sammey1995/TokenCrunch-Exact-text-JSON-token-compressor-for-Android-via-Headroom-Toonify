"""toon2 — TokenCrunch's vendored copy of the Toonify 1.6.0 `toon`
package (encoder/decoder/utils/constants, copied file-for-file),
carrying ONE deliberate extension: the FIX-001 tabular format v2.

Why a vendored copy instead of patching the installed package: the
app must ship the extension inside its own engine bundle, and the
installed site-packages copy has to stay pristine so the released
v1.18 decoder remains available as the fail-safe reference (the
FIX-001 tests decode v2 output with the ORIGINAL package to prove an
old decoder can never silently reproduce the original data).

The extension, in one paragraph: v1 tabular cells are bare literals,
so a mixed-type column — the string "42" beside the number 42, a
JSON-looking string, an object or array value — cannot round-trip,
and the compressor refused the whole input (FAILED-VERIFY-TOON). v2
keeps the table, adds a "@v2" marker token to the header and a
"@tags" metadata line with one integer type tag per value for the
columns that need it, and leaves every input v1 already carried
losslessly byte-identical. Unknown versions and unknown tags raise
with full diagnostics (column, row, tag, version) — fail closed,
never guessed. Full design notes live in encoder.py's FIX-001
section; the JavaScript port in The Operator's TokenCrunch engine
(toon.mjs) implements the identical format and the two are gated
byte-for-byte against each other.
"""

# FIX-026 (Dec 15, 2026): __version__ is this fork's SINGLE SOURCE OF
# TRUTH for its identity, declared here — directly beside the module
# docstring above, which is the prose that already carries the fork's
# identity ("vendored copy of the Toonify 1.6.0 toon package + FIX-001
# tabular format v2") — so the machine-readable marker and the prose
# sit in the same file, in the same eyeline, and cannot drift apart
# silently: anyone patching the fork sees both and must bump both
# together. Bump this string on EVERY fork patch (the suffix after
# "+" counts fork revisions: fix001.1 is the first, the FIX-001 v2
# format itself).
#
# Why a module attribute and NOT package metadata: toon2 ships inside
# the app as plain source files in enginecode.zip — there is NO
# dist-info for it anywhere, on any device. Code that asks
# importlib.metadata.version("toon2") therefore raises
# PackageNotFoundError at runtime, and if that call sat in the
# engine's selftest it would take the whole health check down with
# it. Reading __version__ off the actually-imported module object
# cannot fail that way and, better, can never diverge from the code
# that is actually executing — which is the entire point of a
# diagnostic version field.
#
# Naming trap, recorded so nobody "tidies" it away: there are THREE
# names for TWO packages here. The stock distribution is named
# "toonify" (that is what importlib.metadata.version("toonify")
# queries), but its import module is named "toon"; this vendored
# fork's import module is "toon2" and it has no distribution name at
# all. app_engine.selftest() reports both worlds, labelled: the
# vendored fork (toon2_version, primary — the engine that runs) and
# the stock distribution (toonify_version, deprecated reference).
# fix001.2 (Dec 17, 2026): FIX-044/049/050/051 — numeric-string and
# control quoting (\uXXXX escapes), tabular/inline forms declined
# when a simulation proves them lossy, and the decoder taught the
# nested list headers the encoder already wrote. No v2 wire change.
# fix001.3 (Dec 17, 2026): FIX-053 — the JS port's numeric parser
# brought onto the shared grammar (cross-engine silent corruption),
# FEFF-edge quoting here, small floats keep their round-tripping repr,
# and the v2 decision is memoized per encode (nested uniform arrays
# were exponential). No wire change: only previously-lossy or
# previously-discarded values encode differently.
# fix001.4 (Dec 17, 2026; the author confirmed "Ship tag-8 in the next
# build" 20:44 CST): FIX-063 IS a wire-format change — v2 tag 8 means
# "key absent in this row", so sparse arrays (rows that do not all
# carry the same keys) can become union-column tables with an empty
# cell + tag 8 in @tags, but only when a simulation with the real
# decoder proves the table lossless AND (the list form was lossy OR
# the table is at most 85% of the list). Absent, null, and "" stay
# three different things; a reader must consult @tags to tell absent
# from null. Old decoders (tags 0-7) refuse tag-8 text loudly with
# unknown_tag — an error, never a misread — and uniform arrays are
# byte-identical to fix001.3 (the sparse planner refuses them itself).
# FIX-070 in the same revision is a byte-identical speedup only
# (regex needs_quoting, per-encode bounded caches that die with the
# encode, escape fast path; the app-level triple-decode skip was NOT
# taken). App-layer companions shipped beside this fork, not in it:
# FIX-054 (BOM stripped, UTF-16/32 and non-finite JSON named refusals,
# strict JSONL with blank lines declined, explicit-null schema),
# FIX-059 partial hardening (re-encode byte-equality; decoder
# unconsumed-input rejection deliberately NOT in this build), and
# FIX-066 minified JSON opt-in only, default off. Bumped before any
# sync or build so no tree claiming fix001.3 carries tag 8.
__version__ = "1.6.0+fix001.4"

from .encoder import encode
from .decoder import decode

__all__ = ["encode", "decode", "__version__"]
