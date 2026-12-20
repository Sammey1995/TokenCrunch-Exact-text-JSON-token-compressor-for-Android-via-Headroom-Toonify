"""
app_engine.py — the compressor app's engine worker.

v1.19 (FIX-001, Dec 15, 2026): the TOON stage now runs on the vendored
`toon2` package (bundled beside this file) instead of the stock Toonify
`toon` package. toon2 is Toonify 1.6.0 copied file-for-file plus the
FIX-001 tabular format v2: mixed-type columns that v1 could not carry
losslessly (and refused wholesale — FAILED-VERIFY-TOON) now round-trip
through a tagged tabular form, while every input v1 already carried
keeps byte-identical v1 output. The stock package stays installed and
untouched so the released v1.18 decoder remains the fail-safe reference
for old-decoder tests. The verification chain below is unchanged: v2
output is admitted only through the same strict round-trip gate.

Why this design: the app bundles the REAL Headroom / Toonify / tiktoken
libraries (see BUILD-LOG.md) and runs them in this worker process, spoken
to by the Kotlin UI over stdin/stdout with one JSON object per line. One
worker serves a whole batch so the ~0.3 s engine import is paid once, not
per file; the UI restarts the worker if it ever dies mid-batch and marks
the interrupted file as an error instead of trusting a half-result.

What this worker guarantees (the plan's verification chain — none of it
may be weakened):
  * Token counts are MEASURED with the real tiktoken cl100k_base encoder,
    never estimated. (The panel tool's chars//4 fallback is deliberately
    absent here: a wrong count would corrupt the NO-GAIN decision.)
  * Headroom runs ONLY in its documented lossless strict mode
    (SmartCrusherConfig(lossless_only=True), CCR disabled) plus the
    fail-closed CCR-marker scan inherited from panel_compress.py — if an
    offload reference ever appears in an output, that output is discarded.
  * Every Headroom output that is kept must pass the recoverability
    proof: an INDEPENDENT recovery parser (below) rebuilds the data from
    the final written bytes and the result is data-compared against the
    input. The table format is information-preserving, not
    byte-reconstructible (key order is re-sorted, whitespace normalized —
    true of the original tool too), so the comparison is on parsed data,
    and SHA-256 of both input and output is recorded in the report so the
    exact bytes are pinned down either way. Mismatch =
    FAILED-VERIFY-HEADROOM and nothing is kept.
  * Every TOON output must pass the strict type-aware decode round-trip
    (decode(encode(data)) identical to data) or it is rejected:
    FAILED-VERIFY-TOON in TOON-only mode; in Pipeline mode the TOON stage
    is dropped and the verified Headroom form is kept instead (the panel
    pattern), with the stage log saying so.
  * NO-GAIN is honesty, not failure: when the final token count is not
    strictly lower than the input's, the result is NO-GAIN and NO output
    file is produced (the author's decision, Dec 2, 2026).
  * The 24,000-token budget from panel_compress.py is a panel-payload
    rule and deliberately does NOT exist here (PLAN.md section 6).

Protocol (one JSON object per line):
  in : {"job_id": N, "input_path": str, "mode": "headroom"|"toon"|"pipeline",
        "output_path": str}                      # a single file job
       {"job_id": N, "selftest": true}           # engine health check
       {"job_id": N, "count_path": str}          # token-count-only job
  out: one result object per job (see _result() for the schema), flushed.

The worker never writes anywhere except the caller-provided output_path,
and only after every applicable verification has passed on the final
bytes (it writes the temp file, re-reads it, verifies THAT, and only
then reports success — the UI renames it into place).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
import sys

# --------------------------------------------------------------------------
# CCR fail-closed scan (inherited verbatim in spirit from panel_compress.py).
#
# Headroom's default deployment can offload content behind references like
# <<ccr:220c5723db46,string,4.4KB>> that only its proxy store can resolve.
# In a standalone file compressor such a reference is silent data loss, so
# any NEW reference in an output (one not already present in that stage's
# input, where it would be quoted content) discards the stage's output.
# --------------------------------------------------------------------------
# 0447-0001: the WHOLE marker (id AND payload), case-insensitive hex,
# ids from 4 hex -- the old id-prefix set blessed same-id/different-
# payload, any number of repeats, uppercase and short ids. Defence in
# depth only (CCR is disabled), but a scan that claims fail-closed
# must actually see the shapes it names.
_OFFLOAD_RE = re.compile(r"<<ccr:[0-9a-fA-F]{4,},[^>]*>>|<<ccr:[0-9a-fA-F]{4,},")
# JSON spells it quoted, TOON spells the key bare; either is the sentinel.
_SENTINEL_KEY = "_ccr_dropped"


def _offload_refs(text: str):
    from collections import Counter
    return Counter(_OFFLOAD_RE.findall(text))


def has_ccr_marker(text: str, reference: str | None = None) -> bool:
    """True if `text` carries a CCR offload reference needing a store.

    References already present in `reference` (the stage's input) count
    as quoted content -- by COUNT, so one quoted marker in the input
    does not license fifty in the output (0447). With no reference,
    any reference counts (strictest, fail-closed).
    """
    if text.count(_SENTINEL_KEY) > (0 if reference is None
                                     else reference.count(_SENTINEL_KEY)):
        return True
    refs = _offload_refs(text)
    if reference is None:
        return bool(refs)
    ref_refs = _offload_refs(reference)
    return any(n > ref_refs[r] for r, n in refs.items())


# --------------------------------------------------------------------------
# Token counting — measured, never estimated.
# --------------------------------------------------------------------------
_ENC = None


def _encoder():
    """Load cl100k_base once. The BPE table ships inside the app (the
    TIKTOKEN_CACHE_DIR directory the UI extracts from the payload), so
    this works fully offline; a failure here is fatal to the worker
    because every downstream decision (NO-GAIN included) depends on
    exact counts."""
    global _ENC
    if _ENC is None:
        import tiktoken

        _ENC = tiktoken.get_encoding("cl100k_base")
    return _ENC


def count_tokens(text: str) -> int:
    # 0309-0001: ordinary text ABOUT LLMs contains literal
    # <|endoftext|> etc.; tiktoken encode() raises on disallowed
    # specials, so such a file crashed as generic engine-exception
    # before parsing. encode_ordinary counts the literal characters
    # -- the honest count of the text as pasted, and the JS counter
    # now does the identical thing (disallowedSpecial: empty).
    return len(_encoder().encode_ordinary(text))


# --------------------------------------------------------------------------
# Strict, type-aware data equality (from panel_compress.py).
#
# JSON-normalized comparison alone can mask type drift (an int coming
# back as a string). Types must match exactly — bool is not int, int is
# not float — and containers compare element-wise. Used by both the TOON
# round-trip gate and the Headroom recovery proof.
# --------------------------------------------------------------------------
def strict_equal(a, b) -> bool:
    # JSON has ONE number type; Python splits it into int and float, and
    # a serializer may render the float 2.0 as "2", which decodes as the
    # int 2 — the same JSON number. So int/float cross-compare by VALUE.
    # bool is excluded from that equivalence on purpose: in Python
    # True == 1, and a bool silently becoming a number (or vice versa)
    # is real type drift that must fail. Strings never equal numbers.
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        # Sign-aware zero (Dec 18): -0.0 == 0, so plain equality is
        # blind to a dropped sign bit in ANY stage, Headroom included.
        if a == 0 and b == 0:
            return (math.copysign(1.0, a) < 0) == (math.copysign(1.0, b) < 0)
        return a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(strict_equal(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(strict_equal(x, y) for x, y in zip(a, b))
    return a == b


def recovery_equal(a, b) -> bool:
    """Equality for the Headroom recovery proof ONLY. `a` is the
    recovered data, `b` the original input data.

    The crusher's table format normalizes each row to the union schema:
    a key that is ABSENT in a source row and a key present with value
    null are both encoded as an empty cell — the format provably cannot
    express the distinction (the desktop reference output for
    logs.json, the Phase 0 parity fixture, relies on exactly this).
    So the recovery comparison treats absent ≡ null for dict keys,
    recursively. Every value the format CAN express is still compared
    with strict_equal: values, numeric values, types, row counts, and
    the non-null key sets are all fully checked — a changed value, a
    dropped row, or a null turned into a value still fails the proof.
    """
    # Wrapped-table case (fix, Dec 10, 2026 — the run16 failure in the
    # Android 17 test matrix). The crusher substitutes its table form
    # for a crushable array WHEREVER the array sits in the document:
    # for {"records": [...30 rows...]} the output is the JSON object
    # {"records": "[30]{...}\n..."} — the table survives only as a
    # STRING value inside the recovered JSON, while the original holds
    # the list itself. recover_headroom_output() only unwraps a table
    # when it is the entire document, so every wrapped array used to
    # fail the proof ("recovered data differs from input data") even
    # though the encoding is exactly lossless — recover_table() on
    # that string rebuilds the original rows to the cell.
    #
    # The interpretation is therefore applied HERE, at the one place
    # that knows both sides: a recovered string is read as a table
    # ONLY when the original value at the same position is a list —
    # the one shape the crusher can have substituted it for. A genuine
    # string in the original is always compared as a string and can
    # never be silently reinterpreted as a table (an input carrying a
    # table-lookalike string behaves exactly as it did before this
    # fix). And the reading stays fail-closed: recover_table() is
    # strict (declared row count, row widths, per-type cell
    # conversion), so a string that is not a complete, well-formed
    # table encoding of the original list still fails the proof.
    if isinstance(a, str) and isinstance(b, list):
        try:
            a = recover_table(a)
        except ValueError:
            return False
    # 0424/0288-0001: absent==null is a TABLE-ROW property, not a
    # licence everywhere. A recovered table carries its columns;
    # they must be exactly the original rows' union (a ghost null
    # column or a dropped column fails), and only row cells get
    # absent==null. Every other dict compares exact key sets, so
    # {} != {"a": None} and a nested null-key drop fails.
    if isinstance(a, _RecoveredTable) and isinstance(b, list):
        if len(a) != len(b) or not all(isinstance(r, dict) for r in b):
            return False
        union = set().union(*(r.keys() for r in b)) if b else set()
        if set(a.columns) != union:
            return False
        return all(recovery_equal(row.get(k), orig.get(k))
                   for row, orig in zip(a, b) for k in a.columns)
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(
            recovery_equal(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(recovery_equal(x, y) for x, y in zip(a, b))
    return strict_equal(a, b)


# --------------------------------------------------------------------------
# Headroom table recovery parser — the INDEPENDENT decode path for the
# recoverability proof.
#
# The crusher's lossless table form looks like:
#   [100]{level:string,message:string,status_code:int?,note:string?}
#   INFO,hello,200,
#   WARN,careful,,read the docs
# i.e. a header line "[<row count>]{name:type,name:type?,...}" followed by
# CSV rows ('?' marks a nullable column). This parser shares no code with
# the crusher: it rebuilds the list of objects from the written bytes so
# the proof compares the crusher's output against the original data
# through a genuinely separate path.
#
# The cell encoding contract (measured against the crusher's actual
# output, Dec 10, 2026 — see the v1.17 notes; every line below is a
# shape the crusher demonstrably writes):
#   absent key                     -> empty cell, unquoted
#   explicit JSON null (any type)  -> the bare literal: null
#   genuine string "null"          -> CSV-quoted: "null"
#   genuine empty string ""        -> CSV-quoted: ""
#   any other string               -> bare, or CSV-quoted when it
#                                     contains a comma, quote, or
#                                     newline (standard CSV quoting)
#   int / float / bool values      -> bare literals (200, 1.5, true)
# The quoting of "null" and "" is what makes the format decodable at
# all: the encoder guarantees that a string value which would collide
# with the null/empty encodings is ALWAYS quoted, so an unquoted empty
# or "null" cell can only mean null, and a quoted cell is always a
# genuine string. Decoding therefore has to know whether each cell was
# quoted — which is why this parser cannot use csv.reader (it erases
# exactly that distinction; see _parse_csv_rows).
#
# A column whose values mix JSON types (or hold nested objects/arrays)
# is declared with type `json` instead of a scalar type, and its cells
# follow a two-layer contract (measured against the crusher's actual
# output, Dec 11, 2026 — see the v1.18 notes; the CSV layer is the same
# one above, the JSON layer sits inside it):
#   absent key / explicit null     -> as above (empty cell / bare null)
#   number / bool value            -> bare JSON literal (1, 0.5, 1.0,
#                                     true; big ints in full digits)
#   nested object / array value    -> compact JSON text ({"a":1},
#                                     [0,1]), CSV-quoted
#   empty string                   -> CSV-quoted empty cell, exactly
#                                     as in a string column
#   any other string               -> the raw string, CSV-quoted only
#                                     when the CSV layer needs it —
#                                     UNLESS the raw form could be
#                                     misread as a JSON text of some
#                                     other value, in which case the
#                                     string's JSON form ("...") is
#                                     written instead. The encoder is
#                                     conservative here: it JSON-forms
#                                     not only strings that parse as
#                                     JSON ("123", "true", "[1,2]",
#                                     " 1") but also near-misses
#                                     ("01", "1.", "1_000", "0x1F",
#                                     dates, "NaN", "Infinity",
#                                     bracket-led and quote-led
#                                     strings). See _convert_json_cell
#                                     for how this makes the decode
#                                     exact rather than a guess.
# --------------------------------------------------------------------------
# 0425-0001: canonical count, header must end the line ([001]{a:int}5
# recovered before); ASCII digits only, like every other count.
_TABLE_HEADER_RE = re.compile(r"^\[(0|[1-9][0-9]*)\]\{(.+)\}(?:\n|\Z)")


class _RecoveredTable(list):
    """Rows plus declared columns (0424): provenance recovery_equal
    needs to scope absent==null and refuse ghost columns. A list
    subclass so every other consumer sees plain rows."""
    columns = ()


def _parse_csv_rows(body: str):
    """Parse a table body into rows of (value, was_quoted) cell pairs.

    A hand-rolled scanner instead of csv.reader for one reason: whether
    a cell was quoted is PART OF THE ENCODING (see the contract above) —
    a quoted "null" is the string "null", an unquoted null is JSON
    null, and csv.reader returns the same 'null' for both, which made
    every explicit null in a crushed array undecodable (the v1.17 bug:
    typed columns raised on int("null") and string columns compared
    'null' != None, so valid data failed the proof and was refused).

    The scanner follows the same field grammar csv.reader applies to
    everything the crusher can write (a quote is special only at the
    start of a field; "" inside a quoted field is an escaped quote;
    quoted fields may contain commas and newlines; rows end at \n,
    \r\n, or a lone \r; a completely empty line yields an empty row,
    matching csv.reader, which the caller filters out). It is STRICTER
    than csv.reader in exactly two places, both fail-closed on purpose:
    an unterminated quoted field, and any character other than a comma
    or a row end after a closing quote, raise ValueError — the crusher
    never writes either, and a recovery parser that guesses at
    malformed bytes could turn a corrupt table into a false proof.
    """
    rows = []
    row = []
    field = []
    quoted = False
    state = "start"  # start | unquoted | quoted | after_quote

    def end_field():
        nonlocal field, quoted, state
        row.append(("".join(field), quoted))
        field = []
        quoted = False
        state = "start"

    i, n = 0, len(body)
    while i < n:
        ch = body[i]
        if state == "quoted":
            if ch == '"':
                if i + 1 < n and body[i + 1] == '"':
                    field.append('"')
                    i += 2
                    continue
                state = "after_quote"
                i += 1
                continue
            field.append(ch)
            i += 1
            continue
        if ch == ",":
            end_field()
            i += 1
            continue
        if ch == "\n" or ch == "\r":
            if ch == "\r" and i + 1 < n and body[i + 1] == "\n":
                i += 1
            if state == "start" and not row:
                # A completely empty line: csv.reader yields [] here,
                # and recover_table filters empty rows out, exactly as
                # it did when it read csv.reader's output directly.
                rows.append([])
            else:
                end_field()
                rows.append(row)
                row = []
            i += 1
            continue
        if state == "after_quote":
            raise ValueError(f"junk after closing quote: {ch!r}")
        if ch == '"' and state == "start":
            quoted = True
            state = "quoted"
            i += 1
            continue
        # Any other character is literal field content — including a
        # quote in the middle of an unquoted field, which csv.reader
        # also treats as data, not syntax.
        field.append(ch)
        state = "unquoted"
        i += 1
    if state == "quoted":
        raise ValueError("unterminated quoted field")
    if state != "start" or row:
        end_field()
        rows.append(row)
    return rows


def _reject_json_constant(name: str):
    """parse_constant hook for the strict JSON parse in
    _convert_json_cell: Python's json module accepts the non-standard
    literals NaN / Infinity / -Infinity by default, but they are not
    JSON, and treating a bare cell containing one as a float would
    extend the format beyond what the encoder speaks (it JSON-forms
    the STRINGS "NaN"/"Infinity", so those arrive as quoted JSON
    string texts and parse through the normal string path; non-finite
    float VALUES never reach a table at all — the crusher passes such
    documents through uncompressed). Raising keeps the parse strict:
    a bare NaN/Infinity cell is outside the contract and the caller
    falls back to the raw string, which then fails the comparison
    against any genuine non-string original — fail-closed."""
    raise ValueError(f"non-JSON constant in json cell: {name}")


def _convert_json_cell(raw: str, was_quoted: bool):
    """Convert one cell of a `json`-typed column back to its value.

    A `json` column is how the crusher declares a column whose values
    mix JSON types or hold nested objects/arrays; until v1.18 the
    recovery parser never implemented the type, so _convert_cell
    raised "unknown column type: 'json'" and the proof failed closed
    for the whole table — valid files refused, exactly the failure
    class the v1.17 null fix removed for the scalar types.

    The decode works in the contract's two layers, and the layering
    is the whole design:

    * The CSV layer (_parse_csv_rows) has already removed any CSV
      quoting. For THIS column type, was_quoted carries no meaning of
      its own — the encoder CSV-quotes json cells for purely
      mechanical reasons (a comma, quote, or newline inside the JSON
      text or the raw string), and even quotes container texts that
      contain nothing special ("[5]"). So, unlike string columns,
      the decode must NOT branch on quoting — with one exception,
      next bullet.
    * The empty string is the one value the encoder spends the CSV
      layer on even here: it is written as a CSV-quoted empty cell,
      identically to a string column. So a quoted empty cell is ""
      (the string), while an unquoted empty cell is an absent key /
      null, and a bare `null` is null — the same null encodings as
      every other column type.
    * Every remaining cell holds either a JSON text (numbers, bools,
      nested values, and strings the encoder wrote in JSON form) or
      a raw string the encoder left bare. Trying a strict JSON parse
      and falling back to the raw string is EXACT, not a guess,
      because of the encoder guarantee measured in the contract
      above: a string whose raw form parses as JSON — or comes near
      it (whitespace-padded, digit-led, bracket-led, quote-led) — is
      ALWAYS written in JSON form, so a bare cell that parses is
      never a string, and a bare cell that does not parse is the
      string itself. The two classes cannot collide on encoder
      output, which is what keeps this branch injective: recovered
      data can equal the original only when it IS the original. On
      tampered bytes the decode yields whatever it yields and the
      strict comparison in recovery_equal decides — a mismatch
      fails the proof, as before.

    Strictness choices, all fail-closed and all measured against
    the encoder's actual output (the positive-control suite in the
    v1.18 notes exercises every shape named here):

    * The parse rejects Python's non-standard NaN/Infinity literals
      (see _reject_json_constant), and a bare cell that IS one of
      those words raises instead of falling back to a string: the
      encoder JSON-forms the strings "NaN"/"Infinity", and
      non-finite float values never reach a table, so the bare word
      is never genuine in this column.
    * A cell with leading or trailing whitespace is never parsed
      as JSON — the encoder never pads a JSON text (nested values
      are compact, JSON-form strings carry their quotes at both
      ends), so a padded cell is a raw string such as " a"
      (measured: written bare) or tampering.
    * CSV quoting must match the encoder's use of it. The encoder
      CSV-quotes every container text (even "[5]", which contains
      nothing the CSV layer needs quoted) and never CSV-quotes a
      bare scalar token (a number/bool/null text contains nothing
      quotable and is always written bare). So a container parsed
      from an UNQUOTED cell, or a number/bool/null parsed from a
      QUOTED cell, is outside the contract and raises — this is
      what makes quoting-only tampering with a json cell (strip
      the CSV quotes off a nested value, wrap a bare `null` or
      `1` in quotes) fail the proof instead of decoding to the
      same value through a form the encoder never writes. It is
      the same posture as the scalar columns' rule that a quoted
      cell under a typed column raises.
    """
    if not was_quoted and (raw == "" or raw == "null"):
        # Absent key or explicit null — the shared null encodings.
        return None
    if was_quoted and raw == "":
        # The empty string: the encoder writes it as a CSV-quoted
        # empty cell in json columns too (see above).
        return ""
    if raw != raw.strip():
        # Whitespace-padded: a raw string, never a JSON text.
        return raw
    if raw in ("NaN", "Infinity", "-Infinity"):
        raise ValueError(f"non-JSON constant as json cell: {raw!r}")
    try:
        value = _loads_strict(raw)  # 0424 neighbour: dup/NaN/1e999 refuse, not last-wins
    except ValueError:
        # Not a JSON text -> the raw string itself. Exact, per the
        # encoder guarantee in the docstring: a string that would
        # parse is always written in JSON form instead.
        return raw
    if isinstance(value, (dict, list)) and not was_quoted:
        raise ValueError(f"unquoted container text in json column: {raw!r}")
    if was_quoted and not isinstance(value, (str, dict, list)):
        raise ValueError(f"quoted scalar token in json column: {raw!r}")
    return value


def _convert_cell(raw: str, type_name: str, was_quoted: bool):
    """Convert one CSV cell back to its JSON value per the declared type.

    The null cases are decided by quoting BEFORE type conversion,
    because the encoder spends its quoting exactly there (see the
    contract above): a quoted cell is a genuine string the encoder
    protected from colliding with the null/empty encodings, while an
    unquoted empty cell or bare `null` literal is JSON null. The
    pre-v1.17 decoder knew only the empty-cell case, so an explicit
    null — written as the bare literal `null` in EVERY column type —
    raised in int/float/bool columns and compared unequal ('null' the
    string vs None) in string columns, and valid files were refused.

    `json` columns dispatch to _convert_json_cell first: their cells
    follow the two-layer contract documented there (CSV quoting is
    mechanical for them, so the quoting-first logic below would
    misread them — e.g. it would raise on the quoted nested values
    that are a json column's normal contents).
    """
    if type_name == "json":
        return _convert_json_cell(raw, was_quoted)
    if was_quoted:
        # A quoted cell is a string value, verbatim — including the
        # strings "null" and "", which is precisely why the encoder
        # quoted them. Only a string column can hold one: the values of
        # a typed column are numbers/bools/null, whose written forms
        # never need quoting, so a quoted cell under a typed column is
        # outside the encoder's contract and fails closed rather than
        # being interpreted.
        if type_name != "string":
            raise ValueError(f"quoted cell in {type_name} column: {raw!r}")
        return raw
    if raw == "" or raw == "null":
        # Empty cell: an absent key, or an explicit null in the
        # encoder's shorter form. Bare `null`: an explicit null. Both
        # decode to None; recovery_equal's documented absent ≡ null
        # normalization is what compares them against the original, so
        # this cannot pass differing data — an original string "null"
        # at this position compares unequal to None and fails.
        return None
    if type_name == "string":
        return raw
    # 0288/0425-0001: bare int()/float() accepted 1_000, +2, 007,
    # padded, Arabic-Indic digits, .5, inf/nan -- forms the crusher
    # never writes, so tampering could hide in spellings. JSON-number
    # grammar only; floats must be finite.
    if type_name == "int":
        if not re.fullmatch(r"-?(0|[1-9][0-9]*)", raw):
            raise ValueError(f"bad int cell: {raw!r}")
        return int(raw)
    if type_name == "float":
        if not re.fullmatch(
                r"-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?", raw):
            raise ValueError(f"bad float cell: {raw!r}")
        value = float(raw)
        if not math.isfinite(value):
            raise ValueError(f"non-finite float cell: {raw!r}")
        return value
    if type_name == "bool":
        if raw == "true":
            return True
        if raw == "false":
            return False
        raise ValueError(f"bad bool cell: {raw!r}")
    raise ValueError(f"unknown column type: {type_name!r}")


def recover_table(text: str):
    """Parse the crusher's table form back into a list of dicts.

    Raises ValueError on anything that does not fit the format — the
    caller treats that as a failed proof, never as a pass.
    """
    m = _TABLE_HEADER_RE.match(text)
    if not m:
        raise ValueError("no table header")
    declared_rows = int(m.group(1))
    columns = []
    for spec in m.group(2).split(","):
        name, _, typ = spec.rpartition(":")
        # 0425: one trailing ? at most, known type -- int??? and
        # type-swaps to invented types recovered before.
        nullable = typ.endswith("?")
        typ = typ[:-1] if nullable else typ
        if not name or typ not in ("string", "int", "float", "bool", "json"):
            raise ValueError(f"bad column spec: {spec!r}")
        columns.append((name, typ, nullable))
    # 0424/0288: duplicate headers collapsed last-wins, hiding a
    # phantom column an LLM would read. Refuse, never pick one.
    names = [c[0] for c in columns]
    if len(set(names)) != len(names):
        raise ValueError("duplicate column in table header")
    body = text[m.end():]
    # _parse_csv_rows preserves each cell's quoted-ness, which is part
    # of the encoding (see the contract above); its values agree with
    # csv.reader on every well-formed body (fuzz-verified, v1.17).
    # A trailing newline yields no phantom row, but a final empty line
    # can appear as []; drop exactly-empty rows.
    parsed_rows = _parse_csv_rows(body)
    # 0425: blank lines were silently dropped (TOON refuses them by
    # name); a trailing terminator yields no row, so any empty row
    # here is a real blank line.
    if any(not r for r in parsed_rows):
        raise ValueError("blank line in table body")
    rows = parsed_rows
    if len(rows) != declared_rows:
        raise ValueError(f"row count {len(rows)} != declared {declared_rows}")
    out = []
    for row in rows:
        if len(row) != len(columns):
            raise ValueError(f"row width {len(row)} != columns {len(columns)}")
        record = {}
        for (name, typ, nullable), (cell, was_quoted) in zip(columns, row):
            value = _convert_cell(cell, typ, was_quoted)
            # 0288: honour '?' -- null in a non-nullable column is
            # outside the encoder contract.
            if value is None and not nullable:
                raise ValueError(f"null in non-nullable column {name!r}")
            record[name] = value
        out.append(record)
    table = _RecoveredTable(out)
    table.columns = tuple(names)
    return table


def recover_headroom_output(output_text: str):
    """Rebuild the original data from a Headroom output, independently.

    Legitimate output shapes: still-JSON text (parse it); a JSON string
    whose value is the compact table form (the crusher returns the table
    as a JSON string document — unwrap it, then parse the table); and
    bare table text. Anything else is unverifiable and raises —
    fail-closed by construction.
    """
    try:
        # 0424 neighbour: still-JSON output parses STRICTLY (duplicate
        # keys / NaN must not last-wins their way through the proof).
        parsed = _loads_strict(output_text)
    except (json.JSONDecodeError, ValueError):
        return recover_table(output_text)
    if isinstance(parsed, str):
        try:
            return recover_table(parsed)
        except ValueError:
            return parsed  # a genuine string document, passed through
    return parsed


# --------------------------------------------------------------------------
# Content admission guards (PLAN.md section 6).
#
# The app accepts ANY text-readable file by content, not extension. A
# disguised binary must be rejected before parsing: NUL bytes or a high
# non-printable ratio in a bounded prefix are the tell. Strict UTF-8
# validation happens at read time (decode with errors='strict').
# --------------------------------------------------------------------------
_SNIFF_BYTES = 8192
# Panel Dec 18, 2026: 200, the engines' shared application cap
# (toon2.utils.TOON_MAX_DEPTH; rationale there). The old 512 was
# unreachable honesty -- the encoder RecursionError'd near 400, so
# the cap never got to refuse anything cleanly.
_MAX_DEPTH = 200


def looks_binary(prefix: bytes) -> bool:
    """Decide from a bounded prefix only (see the section header): the
    whole file is never scanned for this, because admission must stay
    cheap on large inputs and a binary's tell is in its first bytes.
    A NUL is definitive — no UTF-8 text this app accepts contains one.
    The 30% non-printable ratio is the heuristic backstop for formats
    without NULs (e.g. UTF-16 or compressed data); it is set high so
    ordinary text with a few control characters is not rejected."""
    if b"\x00" in prefix:
        return True
    if not prefix:
        return False
    non_printable = sum(1 for b in prefix if b < 9 or (13 < b < 32))
    return non_printable / len(prefix) > 0.30


def measure_depth(data) -> int:
    """Iterative depth walk — recursion here could itself blow the stack
    on the hostile inputs this cap exists to catch."""
    deepest = 0
    stack = [(data, 1)]
    while stack:
        node, depth = stack.pop()
        deepest = max(deepest, depth)
        if isinstance(node, dict):
            stack.extend((v, depth + 1) for v in node.values())
        elif isinstance(node, list):
            stack.extend((v, depth + 1) for v in node)
    return deepest


# --------------------------------------------------------------------------
# FIX-054 (Dec 17, 2026) — admission: BOM/encoding names, non-finite
# numbers, and a CONSERVATIVE JSONL (NDJSON) admission.
#
# Why these live together: they are all "what real files never get into
# the engine, and what non-JSON sneaks in as JSON" (10:04 audit).
# Posture throughout is fail-closed: nothing is repaired or guessed.
# A UTF-8 BOM is stripped because utf-8-sig semantics are exact (only
# the leading BOM; a BOM inside a string survives). BOM-marked
# UTF-16/32 is NAMED, not accepted — PLAN §6 says strict UTF-8, so
# accepting those encodings is the author's call, but calling ordinary
# Windows text "binary" was simply wrong. Legacy encodings (cp1252)
# are never guessed. Bare NaN/Infinity (Python json.dump's default
# output, not JSON) and overflow literals (1e999) get their own
# actionable reason instead of accusing the TOON verifier. JSONL is
# admitted only in the exact form whose documents+order the existing
# strict gate can prove — see _parse_jsonl for the declined shapes.
# --------------------------------------------------------------------------
class _NonFiniteJSON(ValueError):
    """Input carries NaN/Infinity or a float literal that overflows.

    A ValueError subclass so generic parse-failure handlers still work,
    but distinct so process_file can surface `non-finite-json` with an
    actionable reason rather than NO-GAIN or FAILED-VERIFY-TOON.
    Supporting non-finite values end-to-end (encoder token + equality
    carve-out + JS/Kotlin parity) is a bigger the author pick, not done here:
    strict_equal(NaN, NaN) is False, so no encoder could pass the gate.
    """


def _reject_nonfinite_constant(name: str):
    raise _NonFiniteJSON(f"non-finite JSON constant {name!r}")


def _finite_float(literal: str) -> float:
    # 1e999 is valid JSON syntax that Python parses to inf; admitting
    # it only to fail the TOON proof later mislabels the cause exactly
    # as bare Infinity did. Underflow (1e-999 -> 0.0) stays admitted:
    # that normalization happens at parse on every engine.
    value = float(literal)
    if not math.isfinite(value):
        # 0290: never embed the whole literal -- a 20,000-digit
        # 9...e999 made a 20 KB reason for UI/report/debug log.
        shown = literal if len(literal) <= 40 else literal[:37] + "..."
        raise _NonFiniteJSON(
            f"JSON number {shown!r} ({len(literal)} chars) overflows to infinity")
    return value


class _IntegerTooLong(ValueError):
    """0227-0001: integer literal past the shared 4300-digit bound."""


class _DuplicateKey(ValueError):
    """An object spells one key twice. Both stock parsers agree on
    last-wins, so object comparison can NEVER see the lost value
    (DeepSeek's text-level oracle point, Dec 18, 2026) -- the only
    honest handling at admission is a named refusal, never a silent
    pick of one of the author's two values."""


def _object_no_duplicates(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise _DuplicateKey(f"duplicate object key {k!r}")
        obj[k] = v
    return obj


def _loads_strict(text: str):
    """json.loads with the non-finite hooks. Used for every INPUT parse
    (whole document, JSONL lines, gate_toon) so parity fixtures cannot
    contain what the file path refuses (the old gate_toon returned the
    lossy `a: null` for {"a":NaN} as a reference encoding)."""
    def _bounded_int(literal):
        # 0227-0001 residual: a 5000-digit int hit CPython's 4300
        # limit as a bare ValueError, which admission folded into
        # "not JSON". Name it; JS BigInt has no such limit, so the
        # JS strict parse enforces the same bound for parity.
        if len(literal.lstrip('-')) > 4300:
            raise _IntegerTooLong(
                f"JSON integer has {len(literal.lstrip('-'))} digits "
                "(limit 4300)")
        return int(literal)
    return json.loads(text, parse_constant=_reject_nonfinite_constant,
                      parse_float=_finite_float, parse_int=_bounded_int,
                      object_pairs_hook=_object_no_duplicates)


# BOM signatures, longest first: UTF-32LE (FF FE 00 00) starts with the
# UTF-16LE BOM, so order is load-bearing. No-BOM UTF-16 is heuristic
# and deliberately NOT detected — BOM-marked only.
_BOMS = (
    (b"\xff\xfe\x00\x00", "UTF-32LE"),
    (b"\x00\x00\xfe\xff", "UTF-32BE"),
    (b"\xef\xbb\xbf", "UTF-8"),
    (b"\xff\xfe", "UTF-16LE"),
    (b"\xfe\xff", "UTF-16BE"),
)


def _detect_bom(raw: bytes) -> str | None:
    for sig, label in _BOMS:
        if raw.startswith(sig):
            return label
    return None


# Safe UTF-16 (Dec 17, 2026, 23:31 CST; the author's pick, automatic -- no
# checkbox or opt-in). The exact design he was promised, and why each
# piece is load-bearing:
#   * BOM only. FF FE is UTF-16LE, FE FF is UTF-16BE, and FF FE 00 00
#     is UTF-32LE (longest-first in _BOMS above), still a named
#     refusal -- this pick is UTF-16 only. No BOM means no UTF-16: the
#     NULs trip the binary sniff exactly as before. Content guessing
#     is how a compressor silently mangles a file that was never text.
#   * Strict decode, no replacement characters ever. Python's
#     utf-16-le/be strict modes were TESTED, not assumed, to refuse
#     lone surrogates, dangling high surrogates and odd byte counts
#     (test_utf16.py; JS TextDecoder fatal proven the same there).
#   * The proof: the decoded text is re-encoded to the original
#     encoding, BOM included, and must be BYTE-IDENTICAL to the file.
#     A decode that normalized, dropped or substituted anything
#     cannot pass, whatever the codec claimed.
#   * input_encoding is recorded in every file result, so a restore
#     can put the data back in the encoding it came in. Honest limit,
#     stated rather than papered over: compression proves DATA
#     equality, not formatting -- pretty-print whitespace, CRLF line
#     endings, number spellings and JSONL line breaks are not in the
#     TOON and cannot be restored by any metadata short of storing
#     the original file. The ENCODING layer is exact (the byte proof
#     above); the document layer is data-exact. The TOON wire is
#     deliberately unchanged: outputs may also be Headroom or minified
#     JSON, old decoders read the TOON data fine, and the result record
#     -- which the app already saves beside the output -- is where
#     encoding belongs.
class _InvalidUTF16(ValueError):
    """BOM-marked UTF-16 that is not strictly valid, or whose
    re-encoding is not the original bytes."""


_INPUT_ENCODINGS = {
    "utf-8": (b"", "utf-8"),
    "utf-8-bom": (b"\xef\xbb\xbf", "utf-8"),
    "utf-16le-bom": (b"\xff\xfe", "utf-16-le"),
    "utf-16be-bom": (b"\xfe\xff", "utf-16-be"),
}


def encode_input_text(text: str, input_encoding: str) -> bytes:
    """Text back to bytes in a recorded input_encoding, BOM included.
    The restore half of the encoding layer; strict, so a lone
    surrogate raises instead of being substituted."""
    bom, codec = _INPUT_ENCODINGS[input_encoding]
    return bom + text.encode(codec)


def _decode_utf16(raw: bytes, label: str) -> tuple[str, str]:
    """(text, input_encoding) for BOM-marked UTF-16, or _InvalidUTF16."""
    encoding = "utf-16le-bom" if label == "UTF-16LE" else "utf-16be-bom"
    codec = _INPUT_ENCODINGS[encoding][1]
    try:
        text = raw[2:].decode(codec)  # strict is the default, and meant
    except UnicodeDecodeError as exc:
        raise _InvalidUTF16(
            f"{label} text is not strictly valid ({exc}); lone "
            f"surrogates and truncated sequences are refused, never "
            f"replaced") from exc
    if encode_input_text(text, encoding) != raw:
        raise _InvalidUTF16(
            f"{label} re-encoding is not byte-identical to the "
            f"original file; refusing rather than compressing a "
            f"normalization of it")
    return text, encoding


def restore_toon_bytes(toon_text: str, input_encoding: str) -> bytes:
    """Minimal honest restore: TOON -> data -> JSON -> the recorded
    encoding, BOM included. Data-exact, encoding-exact, NOT
    formatting-exact (see the section header). There was no
    decompress verb in the app or the Operator before this -- verify
    was the only decode-side path -- so this is a library function a
    future UI can call, not a claim that one exists today."""
    from toon2 import decode as toon_decode
    return encode_input_text(
        json.dumps(toon_decode(toon_text), indent=2, ensure_ascii=False),
        input_encoding)


class _InputRefused(ValueError):
    """Named admission refusal (code, message) for non-file paths."""
    def __init__(self, code, message):
        super().__init__(message); self.code = code


def decode_input_bytes(raw: bytes) -> tuple[str, str]:
    """(text, input_encoding) under the SAME rules as process_file
    (Dec 19, 2026; the author + Helium Low). Why shared: count_path used
    plain strict UTF-8, so a BOM UTF-16 file the compressor accepts
    was 'not-utf8' to the counter, and BOM-less garbage deserves the
    engine's loud binary refusal, not a guess. BOM-only UTF-16 LE/BE
    (strict + byte-proof via _decode_utf16), UTF-32 named, binary
    sniff, strict UTF-8 otherwise. No content guessing, ever."""
    bom = _detect_bom(raw)
    if bom and bom.startswith("UTF-32"):
        raise _InputRefused("unsupported-encoding", f"{bom} text (BOM-marked), not binary")
    if bom and bom.startswith("UTF-16"):
        try: text, enc = _decode_utf16(raw, bom)
        except _InvalidUTF16 as exc: raise _InputRefused("invalid-utf16", str(exc)) from exc
        if looks_binary(text.encode("utf-8")[:_SNIFF_BYTES]):
            raise _InputRefused("binary-content", "content sniffs as binary, not text")
        return text, enc
    if looks_binary(raw[:_SNIFF_BYTES]):
        raise _InputRefused("binary-content", "content sniffs as binary, not text (BOM-less UTF-16 is not guessed)")
    try: return raw.decode("utf-8-sig" if bom == "UTF-8" else "utf-8"), ("utf-8-bom" if bom == "UTF-8" else "utf-8")
    except UnicodeDecodeError as exc:
        raise _InputRefused("not-utf8", f"strict UTF-8 validation failed: {exc}") from exc


def _parse_jsonl(text: str):
    """Conservative NDJSON admission. Returns (documents, decline).

    Exactly one of the two is not None, or both None when the text is
    not JSONL-like at all (prose — no stage noise owed).

    Admitted ONLY when reconstruction of the documents is exact and
    provable by the existing strict gate: >=2 lines, EVERY line a
    valid strict-JSON document, no blank lines (one trailing newline
    at end of file is the line terminator, not a blank line; CRLF is
    accepted by stripping the CR of the terminator). The documents
    become a list in line order, so the TOON/Headroom proof covers
    count, order, and every value unchanged.

    Declined, never repaired — these are the author's semantics picks,
    flagged in the stage log rather than silently decided:
      * blank lines anywhere (preserving vs dropping them changes
        what the file says; line boundaries as such are NOT preserved
        even in the admitted form — output is a TOON/Headroom list,
        not JSONL, and the stage log says so loudly);
      * any invalid line (199/200 good lines stays NO-GAIN; no
        partial repair);
      * JSONC comments, trailing commas, concatenated pretty docs,
        CR-only line endings (repair ambiguity, unlike NDJSON's
        exact line grammar).
    A non-finite line raises _NonFiniteJSON only when every other
    line parses — prose that happens to contain a `NaN` line must not
    be mislabeled as non-finite JSON.
    """
    if "\n" not in text:
        return None, None
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()  # the final terminator, not a blank line
    lines = [ln[:-1] if ln.endswith("\r") else ln for ln in lines]
    if len(lines) < 2 or any("\r" in ln for ln in lines):
        return None, None
    documents, blanks, bad, nonfinite, duplicate, longint = [], 0, 0, None, None, None
    for ln in lines:
        # 0446: pinned blank set (JSON whitespace on a line) --
        # Python strip()/JS trim() disagree on U+001C/U+FEFF etc.
        if re.fullmatch(r"[ \t]*", ln):
            blanks += 1
            continue
        try:
            documents.append(_loads_strict(ln))
        except _NonFiniteJSON as exc:
            nonfinite = exc
        except _DuplicateKey as exc:
            duplicate = exc
        except _IntegerTooLong as exc:
            longint = exc  # 0227: named, same prose guard below
        except ValueError:
            bad += 1
    # 0446-0001: NaN-only / duplicate-only / good+NaN+blank used to
    # fall through silent (prose NO-GAIN) because the raise demanded
    # documents and no blanks. The prose guard that matters is
    # bad == 0: every non-blank line was JSON or a named refusal.
    if bad == 0:
        for named in (nonfinite, duplicate, longint):
            if named is not None:
                raise named
    if bad == 0 and nonfinite is None and duplicate is None and longint is None and len(documents) >= 2:
        if blanks:
            return None, (f"{blanks} blank line(s) — blank-line semantics "
                          f"are the author's pick, not guessed")
        return documents, None
    if len(documents) >= 2 and bad:
        return None, f"{bad} of {len(lines)} lines are not JSON — no partial repair"
    return None, None


# --------------------------------------------------------------------------
# FIX-066 (Dec 17, 2026) — minified-JSON candidate, OPT-IN ONLY.
#
# The engine never competed its output against plain minification, so
# pretty-printed heterogeneous/nested files kept TOON 21-27% worse in
# measured tokens (14:04 audit; config was fewer CHARS yet 21%
# more tokens — tokens must arbitrate, never chars). The candidate
# below is strict-gated and cannot regress already-compact input.
#
# Why opt-in (job["allow_minified_json"], default off) rather than on:
# margin/readability, TOON-mode rescue vs purity, and above all output
# NAMING are the author's calls, and the Kotlin UI (not in this tree) owns
# the filename — a minified-JSON result must not wear a .toon name.
# Until the author confirms those and the UI honours output_form, shipped
# behaviour is byte-for-byte the old behaviour. The 5% margin is the
# evidence's suggested starting point, NOT a the author-confirmed default.
# --------------------------------------------------------------------------
_MINIFIED_MARGIN_PERCENT = 5


def _minified_json_candidate(data, reference: str):
    """Compact JSON for `data`, or None. Admitted only if it strict-
    round-trips to the exact data (so -0.0, big ints, numeric strings,
    colon keys all survive by proof, not by assumption), carries no
    new CCR marker, and is encodable UTF-8 (a lone-surrogate string
    from a \\ud800 escape dumps fine but can never be written).
    Normalizations are the post-json.loads ones TOON shares: number
    spelling (1.50 -> 1.5), duplicate keys already gone at parse."""
    try:
        mini = json.dumps(data, ensure_ascii=False,
                          separators=(",", ":"), allow_nan=False)
        mini.encode("utf-8")
    except (ValueError, UnicodeEncodeError):
        return None
    if has_ccr_marker(mini, reference=reference):
        return None
    try:
        if not strict_equal(_loads_strict(mini), data):
            return None
    except ValueError:
        return None
    return mini


def _minified_wins(mini_tokens: int, current_tokens: int,
                   current_is_verified: bool) -> bool:
    """Objective selection rule. Against a VERIFIED form (TOON or
    Headroom) minified must be at least the margin smaller in measured
    tokens — within the margin the existing form wins, preserving
    TOON readability on ties (the scalar-arrays tie stays TOON).
    Against the raw original / a failed TOON there is nothing to
    preserve, so any strict token gain wins (the caller still applies
    the NO-GAIN gate against the raw input afterwards). Integer math
    only, so the margin boundary is exact on every engine."""
    if current_is_verified:
        return mini_tokens * 100 <= current_tokens * (100 - _MINIFIED_MARGIN_PERCENT)
    return mini_tokens < current_tokens


# --------------------------------------------------------------------------
# Compression stages.
# --------------------------------------------------------------------------
def _safe_crusher():
    """Headroom in its documented lossless strict mode, CCR disabled —
    the only configuration this app is allowed to run (see module doc)."""
    from headroom import SmartCrusher, SmartCrusherConfig
    from headroom.config import CCRConfig

    return SmartCrusher(
        config=SmartCrusherConfig(lossless_only=True),
        ccr_config=CCRConfig(enabled=False, inject_retrieval_marker=False),
    )


def run_headroom(text: str, data, stages: list[str]):
    """Crush `text` (a JSON document). Returns (output_text, ok).

    ok=False means the stage produced nothing keepable (CCR guard); the
    caller decides the file-level outcome. The recoverability proof is
    NOT run here — it runs later, on the final written bytes, so what is
    verified is exactly what lands on disk.
    """
    result = _safe_crusher().crush(text)
    crushed = result.compressed
    if has_ccr_marker(crushed, reference=text):
        # Fail closed: a dangling reference must never reach a file.
        stages.append(
            f"headroom:DISCARDED (CCR marker in output despite safe config; "
            f"strategy={result.strategy}) — original kept"
        )
        return text, False
    stages.append(f"headroom:{result.strategy}")
    return crushed, True


def _json_normalized(obj) -> str:
    # Canonical form for the weaker verification tier in run_toon /
    # the final-bytes check: sort_keys removes key-order noise and
    # default=str keeps a non-JSON-native value (e.g. a datetime the
    # TOON dialect renders as ISO text) from crashing the comparison.
    # This tier exists only to accept representation-only differences;
    # it is always recorded distinctly from the strict tier, never as
    # a substitute for it (see run_toon's docstring).
    return json.dumps(obj, sort_keys=True, default=str)


def _toon_is_canonical(encoded: str, decoded) -> bool:
    """FIX-059 (Dec 17, 2026) — the phantom-content check.

    The strict gate is strict_equal(decode(output), original), so
    whatever the decoder IGNORES the gate cannot see: the 12:04
    audit proved a phantom table row, an extra cell, and stray
    garbage lines all pass verification while an LLM reading the file
    sees data that was never in the input. No encoder bug emits such
    content today — this closes the regression blind spot so a future
    encoder change cannot ship it as "strict verified".

    Canonical re-encode was the cheap format-agnostic hardening; the
    complete fix (fix001.5) taught both decoders to reject
    unconsumed input outright, which is what catches a deterministic
    encoder's own phantom -- a tautology here. This check stays as
    defence in depth for consumed-but-non-canonical excess:
    encode(decode(output)) must be
    byte-identical to output. Excess content cannot survive it,
    because the decoder drops it and the re-encode therefore differs.
    Proven zero false positives before landing: 535/535 in the
    audit prototype, re-verified in test_fix054_059_066.py on a
    seeded corpus+fuzz (tables, v2, unicode, numeric strings,
    json-normalized floats, empties). Cost is one extra encode per
    check; phone timing is still owed before ship (see packet notes).

    Fail-closed: a re-encode that raises is a failed check, not a pass.
    """
    from toon2 import encode as toon_encode

    try:
        return toon_encode(decoded) == encoded
    except Exception:
        return False


def run_toon(data, current_text: str, stages: list[str]):
    """TOON-encode `data`. Returns (encoded_text, how_verified) or
    (None, None).

    The encoding is a candidate only: smaller than the current form, no
    CCR markers, and — the gate that actually matters — a decode
    round-trip back to `data`. The gate is the panel tool's, unchanged:
    strict type-aware equality first; if that fails, JSON-normalized
    equality (representation-only differences, e.g. TOON renders the
    float 2.0 as "2" and it decodes as the int 2 — the same JSON number)
    is accepted but recorded distinctly as "json-normalized", never
    silently upgraded to "strict". Anything else discards the encoding.
    """
    from toon2 import decode as toon_decode
    from toon2 import encode as toon_encode

    if not isinstance(data, (dict, list)):
        # 0212: Headroom's table form re-parses as a JSON string;
        # that scalar has no TOON form (the encoder now refuses by
        # name), so the stage declines instead of crashing.
        stages.append("toonify:skipped (root scalar has no TOON form)")
        return None, None
    encoded = toon_encode(data)
    if has_ccr_marker(encoded, reference=current_text):
        stages.append("toonify:DISCARDED (CCR marker in output) — pre-Toonify form kept")
        return None, None
    # 0335-0001: MEASURED tokens arbitrate, never chars -- a
    # char-smaller/token-larger TOON replaced Headroom and a
    # char-larger/token-smaller one was never considered.
    if count_tokens(encoded) >= count_tokens(current_text):
        stages.append("toonify:no-gain (kept pre-Toonify form)")
        return None, None
    try:
        round_tripped = toon_decode(encoded)
    except Exception as exc:  # decode itself blew up — a failed gate
        stages.append(f"toonify:round-trip check errored ({exc})")
        return None, None
    if strict_equal(round_tripped, data):
        how, label = "strict", "strict type-aware round-trip identical (object key order not compared)"
    elif _json_normalized(round_tripped) == _json_normalized(
        json.loads(_json_normalized(data))
    ):
        how = "json-normalized"
        label = "JSON-normalized round-trip identical (types normalized)"
    else:
        stages.append("toonify:DISCARDED (decode round-trip differs) — pre-Toonify form kept")
        return None, None
    # FIX-059: equality alone cannot see excess content the decoder
    # ignored (phantom row/cell/line). Checked HERE, at encode time,
    # so pipeline mode can still drop TOON and keep verified Headroom
    # instead of failing hard at the final-bytes proof — which repeats
    # the check on the bytes actually on disk.
    if not _toon_is_canonical(encoded, round_tripped):
        stages.append(
            "toonify:DISCARDED (re-encode differs — output carries "
            "content the decoder ignores) — pre-Toonify form kept"
        )
        return None, None
    stages.append(
        f"toonify:applied ({len(current_text)} -> {len(encoded)} chars; {label})"
    )
    return encoded, how


# --------------------------------------------------------------------------
# Job processing.
# --------------------------------------------------------------------------
# FIX-054 schema gaps: field presence used to vary by status (only OK
# carried the full set), so the UI had to null-handle every numeric or
# totals silently skewed/crashed. One schema for file results, explicit
# nulls for what a status does not produce. Non-file results (SELFTEST/
# GATE/COUNT) keep their own shapes — padding them would be noise.
_FILE_STATUSES = {"OK", "NO-GAIN", "ERROR", "FAILED-VERIFY-HEADROOM",
                  "FAILED-VERIFY-TOON", "FAILED-VERIFY-MINIFIED"}
_FILE_SCHEMA_NULLS = {
    "reason_code": None, "reason": "", "in_bytes": None,
    "in_tokens": None, "in_sha256": None, "out_bytes": None,
    "out_tokens": None, "out_sha256": None, "input_format": None, "input_encoding": None,
    "output_form": None, "headroom_verified": False,
    "toon_verified": False, "toon_verify_how": None,
    "minified_verified": False, "stages": [],
}


def _result(job_id, status, **kw):
    out = {"job_id": job_id, "status": status}
    if status in _FILE_STATUSES:
        # Copy the mutable default: sharing one stages list across
        # results would leak one file's stages into the next.
        out.update({k: (list(v) if isinstance(v, list) else v)
                    for k, v in _FILE_SCHEMA_NULLS.items()})
    out.update(kw)
    return out


def process_file(job: dict) -> dict:
    """Run one file through the full chain and report everything.

    Status values: OK (output written + verified), NO-GAIN (nothing
    written, by the honesty rule), FAILED-VERIFY-HEADROOM,
    FAILED-VERIFY-TOON, ERROR (admission/IO problems). The UI shows
    these verbatim; reason_code is the machine-stable short form.
    """
    job_id = job["job_id"]
    mode = job["mode"]
    stages: list[str] = []
    if mode not in ("toon", "headroom", "pipeline"):
        # 0335-0001: an unknown/case-mismatched mode ran no stage and
        # reported a plausible NO-GAIN. A typo'd caller gets the
        # protocol error it actually made.
        return _result(job_id, "ERROR", reason_code="protocol-invalid-job",
                       reason=f"unknown mode {mode!r}", stages=stages)
    try:
        raw = open(job["input_path"], "rb").read()
    except OSError as exc:
        return _result(job_id, "ERROR", reason_code="read-failed", reason=str(exc),
                       stages=stages)
    in_sha = hashlib.sha256(raw).hexdigest()

    # --- admission guards -------------------------------------------------
    # FIX-054: BOM first. UTF-16/32 NULs would otherwise trip the binary
    # sniff and call an ordinary PowerShell export "binary"; naming the
    # encoding is the actionable truth. Accepting it is the author's call
    # (PLAN §6 strict UTF-8), so this is a clean label, not a decode.
    bom = _detect_bom(raw)
    if bom is not None and bom.startswith("UTF-32"):
        return _result(job_id, "ERROR", reason_code="unsupported-encoding",
                       reason=f"{bom} text (BOM-marked), not binary — "
                              f"re-save as UTF-8 to compress it",
                       in_bytes=len(raw), in_sha256=in_sha, stages=stages)
    if bom is not None and bom.startswith("UTF-16"):
        # Safe UTF-16 (section header): BOM only, strict, byte-proof.
        # The binary sniff then runs on the DECODED text, so a UTF-16
        # file full of NULs is still called binary, not parsed.
        try:
            text, input_encoding = _decode_utf16(raw, bom)
        except _InvalidUTF16 as exc:
            return _result(job_id, "ERROR", reason_code="invalid-utf16",
                           reason=str(exc), in_bytes=len(raw),
                           in_sha256=in_sha, stages=stages)
        if looks_binary(text.encode("utf-8")[:_SNIFF_BYTES]):
            return _result(job_id, "ERROR", reason_code="binary-content",
                           reason="content sniffs as binary, not text",
                           in_bytes=len(raw), in_sha256=in_sha,
                           input_encoding=input_encoding, stages=stages)
        stages.append(
            f"encoding:{bom} BOM decoded strictly, re-encode "
            f"byte-identical (counted in input tokens)")
    else:
        if looks_binary(raw[:_SNIFF_BYTES]):
            return _result(job_id, "ERROR", reason_code="binary-content",
                           reason="content sniffs as binary, not text",
                           in_bytes=len(raw), in_sha256=in_sha, stages=stages)
        try:
            # utf-8-sig strips ONLY a leading BOM (a BOM inside a
            # string survives, verified); plain strict UTF-8 otherwise.
            text = raw.decode("utf-8-sig" if bom == "UTF-8" else "utf-8")
        except UnicodeDecodeError as exc:
            return _result(job_id, "ERROR", reason_code="not-utf8",
                           reason=f"strict UTF-8 validation failed: {exc}",
                           in_bytes=len(raw), in_sha256=in_sha, stages=stages)
        input_encoding = "utf-8-bom" if bom == "UTF-8" else "utf-8"
        if bom == "UTF-8":
            stages.append("encoding:UTF-8 BOM stripped (counted in input tokens)")

    # The BOM was in the file the author would have pasted, so in_tokens
    # counts it -- UTF-16 exactly as UTF-8 (FIX-054) -- on the DECODED
    # text, because tokens are a property of text, not of the bytes
    # that carried it. in_bytes/in_sha256 stay the original file's.
    raw_tokens = count_tokens(
        "\ufeff" + text if input_encoding.endswith("-bom") else text)
    base = dict(in_bytes=len(raw), in_tokens=raw_tokens, in_sha256=in_sha,
                input_encoding=input_encoding)

    # --- parse ------------------------------------------------------------
    # FIX-054: strict constants (NaN/Infinity/1e999 get their own
    # reason, below), then conservative JSONL when the whole-document
    # parse fails. input_format is recorded so no later stage has to
    # guess what `data` is, and original_data pins the proof target
    # (the old code re-parsed `text`, which JSONL cannot survive).
    data = None
    input_format = None
    try:
        try:
            data = _loads_strict(text)
            input_format = "json"
        except (_NonFiniteJSON, _DuplicateKey, _IntegerTooLong):
            raise
        except ValueError:
            documents, decline = _parse_jsonl(text)
            if documents is not None:
                data = documents
                input_format = "jsonl"
                stages.append(
                    f"ndjson:{len(documents)} documents (every line valid "
                    f"JSON, no blank lines; line order becomes list order "
                    f"— output is not JSONL)"
                )
            elif decline:
                stages.append(f"ndjson:declined ({decline})")
    except _DuplicateKey as exc:
        return _result(
            job_id, "ERROR", reason_code="duplicate-key",
            reason=f"input contains a {exc}; JSON parsers silently keep "
                   f"only one value, so compressing it would lose data "
                   f"without saying so — fix the exporter or rename one key",
            stages=stages, **base)
    except _IntegerTooLong as exc:
        return _result(job_id, "ERROR", reason_code="integer-too-long",
                       reason=f"input contains an over-long integer ({exc}); "
                              "quote it as a string or fix the exporter",
                       stages=stages, **base)
    except _NonFiniteJSON as exc:
        return _result(
            job_id, "ERROR", reason_code="non-finite-json",
            reason=f"input contains a non-finite number ({exc}); NaN and "
                   f"Infinity are not JSON numbers — replace them with "
                   f"null or a string, or fix the exporter (Python "
                   f"json.dump emits bare NaN by default)",
            stages=stages, **base)
    base["input_format"] = input_format
    original_data = data
    # 0212-0001: a parsed root scalar (123, "a: b", true, and null --
    # formerly conflated with parse failure because data is None)
    # has no TOON/Headroom structure to compress. Skip both stages
    # by name; opt-in minified JSON may still win, else honest
    # NO-GAIN below, never FAILED-VERIFY for valid JSON.
    root_scalar = input_format == "json" and not isinstance(data, (dict, list))
    if root_scalar:
        stages.append("root-scalar:valid JSON scalar; TOON/Headroom skipped (nothing to restructure)")
    if data is not None:
        # Lone surrogates arrive through JSON \uXXXX escapes, past the
        # strict-UTF-8 byte check; refuse by name before any stage can
        # crash on write or substitute U+FFFD (Dec 18, 2026).
        from toon2.utils import validate_toon_tree
        try:
            validate_toon_tree(data)
        except ValueError as exc:
            if str(exc).startswith("lone_surrogate"):
                return _result(job_id, "ERROR", reason_code="lone-surrogate",
                               reason=str(exc), stages=stages, **base)
            # too_deep falls through to the named cap refusal below
    if data is not None and measure_depth(data) > _MAX_DEPTH:
        return _result(job_id, "ERROR", reason_code="nesting-too-deep",
                       reason=f"JSON nesting exceeds the {_MAX_DEPTH}-level safety cap",
                       stages=stages, **base)

    current = text
    headroom_applied = False
    headroom_output = None  # the crusher's output text, kept for its proof
    headroom_verified = False
    toon_verified = False
    data_at_encode = None  # the exact data handed to the TOON encoder

    # --- Headroom stage (modes: headroom, pipeline) -----------------------
    if mode in ("headroom", "pipeline") and data is not None and not root_scalar:
        # FIX-054: the crusher eats ONE JSON document, so JSONL is
        # re-serialized as the document list for it. in_tokens stays
        # the original file's (base, above), and the recovery proof
        # compares against original_data — the re-serialization is a
        # stage input, never the thing being proven.
        crusher_text = text
        if input_format == "jsonl":
            crusher_text = json.dumps(data, ensure_ascii=False)
            stages.append("ndjson:list re-serialized as JSON for the crusher")
        crushed, ok = run_headroom(crusher_text, data, stages)
        if ok:
            current = crushed
            headroom_applied = True
            headroom_output = crushed
            # The data TOON may encode next is the crusher output parsed
            # back — when it is still JSON at all (the table string form
            # is not, and then TOON is skipped, as in the panel tool).
            try:
                data = _loads_strict(crushed)
            except ValueError:
                data = None
                stages.append("toonify:skipped (headroom output is a compact string form)")
    elif mode in ("headroom", "pipeline") and not root_scalar:
        stages.append("headroom:skipped (input is not JSON; prose passes through)")

    # --- TOON stage (modes: toon, pipeline) -------------------------------
    toon_failed_hard = False
    toon_verify_how = None
    if mode in ("toon", "pipeline") and data is not None and not root_scalar:
        data_at_encode = data
        encoded, toon_verify_how = run_toon(data, current, stages)
        if encoded is not None:
            current = encoded
            toon_verified = True  # the round-trip gate inside run_toon passed
        elif mode == "toon" and any("DISCARDED" in s or "errored" in s for s in stages):
            # TOON-only mode with a failed round-trip: the plan marks the
            # file FAILED-VERIFY-TOON rather than silently passing the
            # original through as if it were a result.
            toon_failed_hard = True
    elif mode == "toon" and not root_scalar:
        stages.append("toonify:skipped (input is not JSON)")

    # --- FIX-066 minified-JSON candidate (opt-in; see helper header) -----
    # Whole-document JSON only: minifying JSONL would turn it into a
    # JSON array, a format change beyond the admitted list semantics.
    # Competes on MEASURED tokens against whatever form currently
    # stands, including rescuing a hard TOON failure — but only under
    # the explicit job flag, because rescue-vs-purity and .json naming
    # are the author's unconfirmed calls.
    minified_verified = False
    output_form = ("toon" if toon_verified else
                   "headroom" if headroom_applied else "original")
    if job.get("allow_minified_json") and input_format == "json":
        # 0212: original_data None here is the JSON null document,
        # not a parse failure (input_format proves it parsed).
        mini = _minified_json_candidate(original_data, reference=text)
        if mini is not None:
            mini_tokens = count_tokens(mini)
            current_tokens = count_tokens(current)
            if _minified_wins(mini_tokens, current_tokens,
                              toon_verified or headroom_applied):
                stages.append(
                    f"minified-json:applied (~{current_tokens} -> "
                    f"~{mini_tokens} tokens vs {output_form}; strict "
                    f"round-trip identical; output is JSON, not TOON — "
                    f".json naming required)"
                )
                current = mini
                minified_verified = True
                output_form = "minified-json"
                # The dropped stages carry no proof for THIS output;
                # claiming their flags would be a blanket "verified"
                # for bytes they never produced.
                toon_verified = False
                toon_verify_how = None
                headroom_applied = False
                toon_failed_hard = False
            else:
                stages.append(
                    f"minified-json:not chosen (~{mini_tokens} tokens vs "
                    f"~{current_tokens} {output_form}; "
                    f"{_MINIFIED_MARGIN_PERCENT}% margin preserves the "
                    f"verified form)"
                )

    if toon_failed_hard:
        return _result(job_id, "FAILED-VERIFY-TOON",
                       reason_code="toon-round-trip",
                       reason="TOON decode round-trip did not reproduce the input",
                       stages=stages, **base)

    # --- token-gain gate (the NO-GAIN honesty rule) ------------------------
    out_tokens = count_tokens(current)
    # Gain is judged against the BOM-free text: in_tokens counts the
    # BOM (it was in the file), but stripping it is not compression,
    # and a BOM alone must never turn uncompressible prose into an OK
    # passthrough (found by the UTF-16 prose case; UTF-8 BOM too).
    gain_tokens = count_tokens(text)
    if out_tokens >= gain_tokens:
        stages.append(
            f"token-gain:NO-GAIN (final ~{out_tokens} tokens >= raw ~{gain_tokens} BOM-free)"  # 0290: log the numbers actually compared
        )
        reason = "tokens not reduced"
        if root_scalar:
            reason = "valid JSON root scalar — nothing to restructure"
        elif input_format is None:
            # input_format, not `data`: data is also None after a
            # Headroom table-string stage, which is very much JSON.
            reason = "not JSON — nothing for the lossless tools to restructure"
        return _result(job_id, "NO-GAIN", reason_code="no-gain", reason=reason,
                       out_tokens=out_tokens, stages=stages, **base)
    stages.append(f"token-gain:ok (~{raw_tokens} -> ~{out_tokens} tokens)")

    # --- write temp output, then verify the FINAL WRITTEN BYTES ------------
    out_path = job["output_path"]
    # FIX-076 companion (panel Dec 18, 2026): temp + atomic rename.
    # The verified bytes are written to a sibling temp (same
    # filesystem, so os.replace is atomic), every final-bytes proof
    # below runs on that temp, and only a fully proven temp is
    # renamed over the output -- a worker dying mid-write or mid-proof
    # can no longer leave a partial file wearing the output's name.
    # No silent retry of a sent job is added: FIX-076's death honesty
    # stands, this only removes the partial-output artifact.
    import os as _os
    _tmp_path = f"{out_path}.tmp-{_os.getpid()}"
    # newline="" disables newline translation on write: the bytes on
    # disk must be exactly `current`, because the proof below and the
    # recorded SHA-256 both run on the written bytes — a translated
    # newline would make the hash describe bytes nobody verified.
    with open(_tmp_path, "w", encoding="utf-8", newline="") as fh:
        fh.write(current)
        fh.flush()
        _os.fsync(fh.fileno())  # rename must not outrun the bytes
    # FIX-051: newline="" on the READ-BACK too — the paired half of
    # the write above. Text-mode reading translates \r and \r\n to
    # \n, so a raw CR that survived encoding (a control inside a
    # KEY, which the dialect cannot escape) used to make the proof
    # below fail on bytes that were never on disk, and out_sha
    # described the translated text instead of the file. The encoder
    # now escapes CR/controls in string values; this makes the
    # verification honest for everything else as well.
    written = open(_tmp_path, encoding="utf-8", newline="").read()
    out_sha = hashlib.sha256(written.encode("utf-8")).hexdigest()

    # Verification of the FINAL WRITTEN BYTES, link by link. The report
    # records which proof each stage carries — never a blanket "verified"
    # for a stage that was checked differently or not at all.
    #
    # Final form is TOON (pipeline or toon mode): decode the written
    # bytes with the real decoder and strict-compare against the exact
    # data that was encoded — this proves the file on disk encodes that
    # data. If Headroom ran before TOON, its own output is then recovered
    # and compared against the original document, so every link of the
    # chain is proven, not assumed.
    #
    # Final form is the Headroom output: the independent recovery parser
    # rebuilds the data from the written bytes and strict-compares
    # against the original document.
    def _fail_headroom(exc):
        # Fail closed: an unverifiable output is not a result. Remove
        # the temp file so nothing half-trusted can be renamed into
        # place by mistake.
        try:
            import os

            os.unlink(_tmp_path)
        except OSError:
            pass
        return _result(job_id, "FAILED-VERIFY-HEADROOM",
                       reason_code="headroom-recovery",
                       reason=f"recoverability proof failed: {exc}",
                       out_bytes=len(written.encode('utf-8')),
                       out_tokens=out_tokens, out_sha256=out_sha,
                       stages=stages, **base)

    if toon_verified:
        try:
            from toon2 import decode as toon_decode

            decoded_final = toon_decode(written)
            # Same two-tier gate as the encode-time check: strict, else
            # JSON-normalized — and the tier that carried it must match
            # the tier recorded at encode time, so the final-bytes check
            # can never quietly pass at a weaker tier than the first.
            if strict_equal(decoded_final, data_at_encode):
                final_how = "strict"
            elif _json_normalized(decoded_final) == _json_normalized(
                json.loads(_json_normalized(data_at_encode))
            ):
                final_how = "json-normalized"
            else:
                final_how = None
            if final_how is None or final_how != toon_verify_how:
                raise ValueError("written TOON decodes to different data than was encoded")
            # FIX-059 on the bytes on disk, not only at encode time:
            # equality cannot see a phantom row/cell/line the decoder
            # ignores; canonical re-encode can.
            if not _toon_is_canonical(written, decoded_final):
                raise ValueError("written TOON carries content the decoder "
                                 "ignores (re-encode differs)")
        except Exception as exc:
            try:
                import os

                os.unlink(_tmp_path)
            except OSError:
                pass
            return _result(job_id, "FAILED-VERIFY-TOON",
                           reason_code="toon-final-bytes",
                           reason=f"final-bytes TOON decode check failed: {exc}",
                           out_bytes=len(written.encode('utf-8')),
                           out_tokens=out_tokens, out_sha256=out_sha,
                           stages=stages, **base)
        stages.append("toonify:verified on final written bytes (decode == encoded data)")
    if headroom_applied:
        try:
            proof_text = written if not toon_verified else headroom_output
            recovered = recover_headroom_output(proof_text)
            # original_data, not json.loads(text): JSONL text does not
            # re-parse as one document (FIX-054), and the proof target
            # must be exactly what admission accepted.
            if not recovery_equal(recovered, original_data):
                raise ValueError("recovered data differs from input data")
            headroom_verified = True
            stages.append(
                "headroom:verified (independent recovery == original data; "
                "absent-key ≡ null normalization of the table format applied)"
                if not toon_verified else
                "headroom:verified (stage output recovered == original data; "
                "absent-key ≡ null normalization of the table format applied)"
            )
        except Exception as exc:
            return _fail_headroom(exc)

    if minified_verified:
        # Same final-bytes discipline as TOON/Headroom: re-parse what
        # is on disk and strict-compare. The encode-time candidate
        # check alone would trust the write.
        try:
            if not strict_equal(_loads_strict(written), original_data):
                raise ValueError("written minified JSON differs from input data")
        except Exception as exc:
            try:
                import os

                os.unlink(_tmp_path)
            except OSError:
                pass
            return _result(job_id, "FAILED-VERIFY-MINIFIED",
                           reason_code="minified-final-bytes",
                           reason=f"final-bytes minified-JSON check failed: {exc}",
                           out_bytes=len(written.encode('utf-8')),
                           out_tokens=out_tokens, out_sha256=out_sha,
                           output_form=output_form, stages=stages, **base)
        stages.append("minified-json:verified on final written bytes")

    _os.replace(_tmp_path, out_path)  # the one atomic publish
    return _result(
        job_id, "OK",
        reason_code="ok", reason="",
        out_bytes=len(written.encode("utf-8")), out_tokens=out_tokens,
        out_sha256=out_sha, output_form=output_form,
        headroom_verified=headroom_verified, toon_verified=toon_verified,
        toon_verify_how=toon_verify_how,
        minified_verified=minified_verified,
        stages=stages, **base,
    )


def selftest() -> dict:
    """Engine health check the UI runs before a batch: versions plus the
    tiktoken gate string whose IDs are pinned in the parity records."""
    import importlib.metadata as md

    # FIX-026 (Dec 15, 2026): the TOON engine that actually encodes and
    # decodes in this worker is the VENDORED toon2 fork (every engine
    # import above is `from toon2 import ...`), so the primary version
    # field must identify toon2 — read from the imported module object
    # itself, so the diagnostic can never diverge from the code path
    # that is executing. Importing it here (rather than at module top)
    # matches this file's existing pattern of paying engine imports
    # inside the functions that use them.
    #
    # NEVER "fix" this to md.version("toon2"): toon2 ships as plain
    # source inside enginecode.zip with NO dist-info, so that call
    # raises PackageNotFoundError on-device and would take the whole
    # selftest down with it. toon2.__version__ (declared in
    # toon2/__init__.py, beside the docstring prose carrying the fork's
    # identity) is the fork's single source of truth.
    import toon2

    # The stock reference, kept for ONE release as a deprecated alias
    # (FIX-026 deprecation window): toonify_version is the version of
    # the STOCK toonify distribution — the v1.18 fail-safe reference
    # value — NOT the engine in use. Reporting it alongside the
    # vendored version also catches accidental import shadowing if
    # stock toonify is ever reinstalled into the environment. It is
    # guarded because it is only a secondary reference: its dist-info
    # rides along in the APK's pruned wheel payload only incidentally,
    # and the absence of a reference value must never fail a health
    # check whose primary subject (toon2) is present and identified —
    # a missing stock package reports None, it does not raise.
    #
    # Naming trap behind both fields: THREE names, TWO packages — the
    # stock distribution is named "toonify" but its import module is
    # "toon", while the vendored fork's import module is "toon2" and
    # it has no distribution name at all.
    try:
        stock_toonify_version = md.version("toonify")
    except md.PackageNotFoundError:
        stock_toonify_version = None

    ids = _encoder().encode("Hello, world! This is a tiktoken gate test: PG-5523.")
    return {
        "python": sys.version.split()[0],
        "tiktoken_version": md.version("tiktoken"),
        "headroom_version": md.version("headroom-ai"),
        # Primary: the vendored engine actually running (FIX-026).
        "toon2_version": toon2.__version__,
        # Deprecated alias (one release): the STOCK toonify package's
        # version — a reference value only, not the engine in use.
        "toonify_version": stock_toonify_version,
        "gate_ids": ids,
    }


_JOB_KEYS = {"job_id", "selftest", "gate_toon", "json", "count_path",
             "input_path", "mode", "output_path", "allow_minified_json"}


def _envelope_error(job):
    """0212-0001 F2 shape gate, or None. Why each: gate_toon:"false"
    is truthy in Python and ran the gate; unknown keys usually mean
    a sender/worker version skew that must not be silently ignored
    (every in-tree sender was censused: BatchService/MainActivity/
    Ports/Engine send only _JOB_KEYS); gate json must be a string
    or the reference encoder crashes as engine-exception."""
    unknown = set(job) - _JOB_KEYS
    if unknown:
        return f"unknown job keys {sorted(unknown)}"
    for k in ("selftest", "gate_toon", "allow_minified_json"):
        if k in job and not isinstance(job[k], bool):
            return f"{k} must be a boolean"
    if job.get("gate_toon") is True and not isinstance(job.get("json"), str):
        return "gate_toon needs a json string"
    return None


def _is_duplicate_id(seen, job_id):
    # Records first sight as a side effect so the elif chain stays a
    # chain; True only on a genuine repeat (0212-0001 F2).
    if job_id in seen:
        return True
    seen.add(job_id)
    return False


def main() -> int:
    # Line-buffered stdout: the UI reads one result per line as jobs
    # finish, so a long batch reports progress file by file.
    sys.stdout.reconfigure(line_buffering=True)
    # FIX-054 batch protocol: every unidentifiable job used to collapse
    # to job_id -1, so several bad lines in one batch were
    # indistinguishable to a UI matching results by job_id. Inventing
    # job_ids would be worse (they could collide with real ones), so an
    # unidentifiable line stays -1 but is protocol-fatal FOR THAT LINE
    # ONLY, named as such, and carries its line_number — the one exact
    # discriminator the worker actually knows.
    _seen_ids = set()  # 0212 F2: results route by job_id; a repeat misroutes
    for line_number, line in enumerate(sys.stdin, 1):
        line = line.strip()
        if not line:
            continue
        job = None
        try:
            # 0212-0001 F2: the envelope itself is strict JSON now --
            # duplicate keys / NaN used to last-win/parse silently,
            # so the worker could run a different job than was sent.
            job = _loads_strict(line)
            job_id = job.get("job_id") if isinstance(job, dict) else None
            if not isinstance(job, dict) or isinstance(job_id, bool) \
                    or not isinstance(job_id, (int, str)):
                out = _result(-1, "ERROR", reason_code="protocol-invalid-job",
                              reason="job is not an object with an int/str "
                                     "job_id; protocol-fatal for this line only",
                              line_number=line_number, stages=[])
            elif _is_duplicate_id(_seen_ids, job["job_id"]):
                out = _result(job["job_id"], "ERROR",
                              reason_code="protocol-invalid-job",
                              reason="duplicate job_id in this worker stream",
                              line_number=line_number, stages=[])
            elif _envelope_error(job):
                out = _result(job["job_id"], "ERROR",
                              reason_code="protocol-invalid-job",
                              reason=_envelope_error(job),
                              line_number=line_number, stages=[])
            elif job.get("selftest") is True:
                out = _result(job["job_id"], "SELFTEST", **selftest())
            elif job.get("gate_toon") is True:
                # Parity-gate support (Ports.kt): expose the reference
                # TOON encoder so the Kotlin port can be differentially
                # tested against it byte for byte before it is trusted.
                from toon2 import encode as _toon_encode
                # FIX-054: strict constants here too — the old parse
                # returned the lossy `a: null` for {"a":NaN} as the
                # REFERENCE encoding; a parity fixture must not contain
                # what the file path refuses. _NonFiniteJSON is caught
                # below and named, not folded into engine-exception.
                out = _result(job["job_id"], "GATE",
                              toon=_toon_encode(_loads_strict(job["json"])))
            elif "count_path" in job:
                # Parity-gate support (Ports.kt): expose the reference
                # counter so the Kotlin cl100k port can be differentially
                # tested against it text for text before it is trusted
                # for estimates.
                # newline="" (FIX-051): a counter parity gate must
                # count the bytes that exist, CRs included, not a
                # newline-translated copy of them.
                # FIX-054: keyed on presence, not truthiness — "" used
                # to fall through into process_file and KeyError 'mode',
                # and a missing file was a generic engine-exception
                # instead of the read-failed it plainly is.
                if not isinstance(job["count_path"], str) or not job["count_path"]:
                    out = _result(job["job_id"], "ERROR",
                                  reason_code="protocol-invalid-job",
                                  reason="count_path must be a non-empty string",
                                  line_number=line_number, stages=[])
                else:
                    try:
                        # Bytes + shared admission (Dec 19): BOM UTF-16
                        # counts, BOM-less garbage refuses loud; newline
                        # translation never happens on bytes (FIX-051).
                        text, _enc = decode_input_bytes(
                            open(job["count_path"], "rb").read())
                        if _enc.endswith("-bom"): text = "\ufeff" + text
                    except OSError as exc:
                        out = _result(job["job_id"], "ERROR",
                                      reason_code="read-failed", reason=str(exc),
                                      line_number=line_number, stages=[])
                    except _InputRefused as exc:
                        out = _result(job["job_id"], "ERROR",
                                      reason_code=exc.code, reason=str(exc),
                                      line_number=line_number, stages=[])
                    else:
                        out = _result(job["job_id"], "COUNT",
                                      tokens=count_tokens(text))
            elif not all(isinstance(job.get(k), str) and job.get(k)
                         for k in ("input_path", "mode", "output_path")):
                out = _result(job["job_id"], "ERROR",
                              reason_code="protocol-invalid-job",
                              reason="file job needs non-empty input_path, "
                                     "mode, and output_path",
                              line_number=line_number, stages=[])
            else:
                out = process_file(job)
        except (_DuplicateKey, _IntegerTooLong) as exc:
            # 0212 F2: a malformed ENVELOPE is protocol-invalid, not
            # an engine crash; the line number is the discriminator.
            out = _result(-1, "ERROR", reason_code="protocol-invalid-job",
                          reason=f"job envelope refused: {exc}",
                          line_number=line_number, stages=[])
        except _NonFiniteJSON as exc:
            out = _result(job.get("job_id", -1) if isinstance(job, dict) else -1,
                          "ERROR", reason_code="non-finite-json",
                          reason=f"non-finite number ({exc}); NaN and "
                                 f"Infinity are not JSON numbers",
                          line_number=line_number, stages=[])
        except Exception as exc:  # one bad job must never kill the batch
            # line_number + stages always present (FIX-054): an
            # engine-exception used to carry neither, and an
            # unidentifiable line needs its discriminator here too
            # (malformed JSON never reaches the job_id check above).
            out = _result(job.get("job_id", -1) if isinstance(job, dict) else -1,
                          "ERROR", reason_code="engine-exception",
                          reason=f"{type(exc).__name__}: {exc}",
                          line_number=line_number, stages=[])
        print(json.dumps(out), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
