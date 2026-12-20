"""TOON decoder - convert TOON format to Python objects.

TokenCrunch note (FIX-001, engine v1.19): this is a vendored copy of
Toonify 1.6.0's decoder with the v2 tabular extension added (search
"FIX-001"). v1 inputs decode exactly as the original; the v2 branch
is reached only through the header's "@v2" marker token.
"""
import json
import re
from typing import Any, Dict, List, Optional, Tuple
from .constants import (
    COMMA, TAB, PIPE, COLON, QUOTE, NEWLINE, SPACE,
    DEFAULT_DELIMITER, DEFAULT_STRICT,
    EXPAND_PATHS_OFF, EXPAND_PATHS_SAFE,
    LEFT_BRACKET, RIGHT_BRACKET, LEFT_BRACE, RIGHT_BRACE
)
from .utils import unescape_string, parse_literal, validate_toon_tree, TOON_MAX_DEPTH

# A keyless array header: [N]:, [N\t]{fields}:, [N|]{fields}:.
# Shared by the root dispatch in decode() and, since FIX-050, by the
# list-item dispatch in _parse_list_array — one pattern so a header
# can never be a header at the root but plain text inside a list.
_ROOT_ARRAY_RE = re.compile(
    r'^\[([0-9]+)([\t|])?\](?:\{([^}]+)\})?' + COLON + r'\s*$')  # 0205: ASCII counts, JS parity


def detect_indent(toon_string: str) -> int:
    """
    Detect the indentation size used in a TOON string.

    Args:
        toon_string: TOON formatted string

    Returns:
        Detected indent size (default 2 if unable to detect)
    """
    lines = toon_string.split(NEWLINE)

    for line in lines:
        if not line or not line[0].isspace():
            continue

        # Count leading spaces
        indent = 0
        for char in line:
            if char == SPACE:
                indent += 1
            elif char == '\t':
                # Treat tab as 4 spaces
                return 4
            else:
                break

        # If we found indentation, return it
        if indent > 0:
            return indent

    # Default to 2 if no indentation found
    return 2


class DecoderOptions:
    """Options for TOON decoding."""
    
    def __init__(
        self,
        strict: bool = DEFAULT_STRICT,
        expand_paths: str = EXPAND_PATHS_OFF,
        default_delimiter: str = DEFAULT_DELIMITER
    ):
        """
        Initialize decoder options.
        
        Args:
            strict: Validate structure strictly
            expand_paths: Path expansion mode ('off' | 'safe')
            default_delimiter: Default delimiter for arrays
        """
        self.strict = strict
        self.expand_paths = expand_paths
        self.default_delimiter = default_delimiter
        # Quoted keys (below) are recognised ONLY under the document
        # marker; decode() sets this, callers never do.
        self.quoted_keys = False


# ---------------------------------------------------------------------------
# FIX-059 complete fix (Dec 17, 2026; the author's pick 23:21 CST) -- the
# decoder rejects unconsumed input, in strict mode (the default, and
# the only mode the app and the JS port use).
#
# Why this layer, when the app already re-encodes and compares bytes?
# Re-encode equality catches a MUTATED file, but against a
# deterministic encoder that always emits its own phantom it is a
# tautology: decode(encode(d)) == d, so re-encoding re-emits the
# phantom byte-for-byte and the gate applauds. The only layer that can
# see the phantom at all is the one that was dropping it. So every
# place this decoder used to skip, stop early, or invent a value now
# raises, with the 1-based source line: lines after a root array,
# over-indented lines, lines with no key colon, blank lines, extra
# table cells, duplicate keys/fields (consumed, but one value silently
# overwrote the other -- the same phantom in a different coat), a
# leading BOM (which used to rename the first key), and a missing
# untagged cell (which used to invent null; tagged cells already
# raised tag_mismatch and still do, with their richer coordinates).
#
# Whitespace semantics, chosen deliberately rather than inherited:
# the encoder joins lines with "\n" and emits NO trailing newline and
# NO blank line, and the app writes those bytes exactly. One optional
# final newline is accepted anyway, because it is a line terminator,
# not content -- every text tool that touches a file may add it, and
# rejecting it would break valid non-canonical TOON (verify.mjs
# claims included) for zero safety. Anything beyond it -- a second
# trailing newline, an interior or leading blank line, a
# whitespace-only line -- is a line no parser consumes, so it refuses.
# Trailing spaces and CRLF endings stay accepted: the parsers have
# always trimmed them, they carry no data an LLM could misread as a
# value, and rejecting them would be canonical-form policing, which
# is the re-encode gate's job, not the decoder's.
#
# Errors name the line and the reason but never quote the line's text:
# a phantom row is still the user's data, and diagnostics end up in
# logs. `origins` threads original 1-based line numbers through the
# one place lines are re-homed (a list item's nested object), so a
# refusal deep in a list still points at the real file line.
# Non-strict mode keeps the historical lenient behaviour untouched:
# a caller who explicitly asks for best-effort parsing gets it, and
# no shipped caller does.
# ---------------------------------------------------------------------------

def _line_number(index, origins):
    """1-based source line for lines[index] (see FIX-059 above)."""
    return origins[index] if origins else index + 1


def _unconsumed(index, origins, detail):
    raise ValueError(
        f'unconsumed_input line={_line_number(index, origins)} '
        f'detail={detail}')


def _set_key(result, key, value, index, origins, opts):
    """Store one object key, refusing a duplicate in strict mode.

    A JSON object cannot carry the same key twice, so a duplicate in
    TOON text is either corruption or phantom content hiding behind
    an overwrite -- either way one of the two values would vanish
    silently, which is exactly the FIX-059 failure shape."""
    if opts.strict and key in result:
        raise ValueError(
            f'duplicate_key line={_line_number(index, origins)} '
            f'key={key!r} detail=key already present in this object')
    result[key] = value


# ---------------------------------------------------------------------------
# Quoted keys (Dec 17, 2026; the author's pick 23:25 CST) -- keys the plain
# dialect cannot carry: a colon outside a table header, a newline, or
# edge whitespace either decoder would strip. Those inputs used to fail
# the pipeline gate closed (safe, but uncompressible). The extension,
# with the same discipline as FIX-063 tag 8:
#
#   * A document that renders any quoted key starts with ONE marker
#     line, "@toon-quoted-keys[0]{@v3}:". That shape was chosen
#     because a SHIPPED fix001.4 decoder already refuses it loudly:
#     it parses as a keyed tabular header whose only field is the
#     version token @v3, and unknown_version is a hard error in both
#     engines. A naive '"a:b": 1' with no marker would instead be
#     silently MISREAD by an old decoder (first colon wins, key '"a')
#     -- the one outcome a wire extension must never produce. A bare
#     "@v3" line was also rejected as a marker: the old lenient parser
#     SKIPPED no-colon lines, so it would have sailed straight past.
#   * Quoted-key syntax is recognised only under the marker. That is
#     what keeps every previously-working document byte-identical AND
#     meaning-identical: a plain key that merely starts with a quote
#     ('"a"') still reads as itself in an unmarked document, and the
#     encoder quotes such keys too whenever a marker is present.
#   * The token itself is a JSON string -- one grammar both engines
#     already parse exactly (escapes, controls, surrogates), readable
#     by an LLM with no new rules to learn beyond "the key is quoted".
#   * Tabular HEADERS stay plain. Colon fields already table exactly;
#     newline/edge fields decline the table (FIX-044) and take the
#     list form, where each key is quoted. Quoting header fields too
#     would need a second header grammar for a shape the list already
#     carries -- refused as scope, not overlooked. A quoted key can
#     still OWN a table or a tag-8 sparse table ('"a:b"[3]{id}:').
#   * Internal control bytes in a key (a\x01b) stay raw, deliberately:
#     they round-trip today, and the tag-8 discipline says working
#     inputs do not move. Edge controls either decoder strips, and
#     controls inside a key quoted for another reason, are escaped.
#     Empty and bracket-shaped keys stay fail-closed where they were:
#     not in the recorded residual class, and each would move some
#     working bytes to fix.
# ---------------------------------------------------------------------------

QUOTED_KEYS_MARKER = '@toon-quoted-keys[0]{@v3}:'


def _parse_quoted_key(text, index, origins):
    """(key, rest) for a line starting with a JSON string token.

    Escape-aware scan for the token end, then the real JSON parser --
    hand-unescaping here would be a second string grammar to drift
    from the JS port. Malformed tokens raise bad_quoted_key with the
    line, never a best-effort key."""
    i = 1
    while i < len(text):
        if text[i] == '\\':
            i += 2
            continue
        if text[i] == QUOTE:
            break
        i += 1
    else:
        raise ValueError(
            f'bad_quoted_key line={_line_number(index, origins)} '
            f'detail=unterminated quoted key')
    try:
        key = json.loads(text[:i + 1])
    except Exception as exc:
        raise ValueError(
            f'bad_quoted_key line={_line_number(index, origins)} '
            f'detail=quoted key is not a JSON string ({exc})')
    if not isinstance(key, str):
        raise ValueError(
            f'bad_quoted_key line={_line_number(index, origins)} '
            f'detail=quoted key is not a string')
    return key, text[i + 1:]


def _decode_document(toon_string: str, options: Optional[Dict[str, Any]] = None) -> Any:
    """
    Decode TOON format string to Python data structure.
    
    Args:
        toon_string: TOON formatted string
        options: Decoding options
            - strict: bool (default True) - validate structure
            - expand_paths: 'off' (default) or 'safe'
            - default_delimiter: ',' (default)
            
    Returns:
        Python object (dict or list)
        
    Example:
        >>> toon = '''users[1]{id,name}:
        ...   1,Alice'''
        >>> decode(toon)
        {'users': [{'id': 1, 'name': 'Alice'}]}
    """
    if options is None:
        options = {}

    # Auto-detect indent size unless explicitly provided
    indent_size = options.get('indent')
    if indent_size is None:
        indent_size = detect_indent(toon_string)

    opts = DecoderOptions(
        strict=options.get('strict', DEFAULT_STRICT),
        expand_paths=options.get('expand_paths', EXPAND_PATHS_OFF),
        default_delimiter=options.get('default_delimiter', DEFAULT_DELIMITER)
    )

    lines = toon_string.split(NEWLINE)
    if opts.strict:
        # FIX-059 pre-scan (rationale in the section header above):
        # BOM, emptiness, and blank lines are decided once, here, so
        # no sub-parser needs its own opinion about them.
        if toon_string.startswith('\ufeff'):
            _unconsumed(0, None,
                        'leading byte-order mark is not TOON content')
        if not toon_string:
            raise ValueError(
                'empty_input detail=an empty document is not TOON '
                '(the encoder writes {} or [] for empty containers)')
        if lines[-1] == '':
            # The one optional final terminator, not a blank line.
            lines.pop()
        for idx, line in enumerate(lines):
            if not line.strip():
                _unconsumed(idx, None,
                            'blank line (the encoder emits none; one '
                            'final newline is the only terminator)')

    origins = None
    if lines and lines[0].strip() == QUOTED_KEYS_MARKER:
        # Consume the marker, remember real line numbers (every later
        # line is one further down the file than its list index), and
        # only now enable quoted-key syntax (section header above).
        opts.quoted_keys = True
        lines = lines[1:]
        origins = list(range(2, len(lines) + 2))
        if not lines:
            raise ValueError(
                'empty_input detail=quoted-keys marker with no document')

    # Handle special case of top-level inline values
    stripped = NEWLINE.join(lines).strip()

    # Check if it's an empty object
    if stripped == '{}':
        return {}

    # Check if first line is a root-level array header (tabular or list)
    if lines and lines[0].strip():
        first_line = lines[0].strip()
        # Pattern: [N]{fields}: or [N\t]{fields}: or [N|]{fields}: or [N]:
        array_match = _ROOT_ARRAY_RE.match(first_line)
        if array_match:
            count = int(array_match.group(1))
            delimiter_indicator = array_match.group(2)
            fields_str = array_match.group(3)

            # Determine delimiter from indicator if present
            if delimiter_indicator == '\t':
                detected_delimiter = TAB
            elif delimiter_indicator == '|':
                detected_delimiter = PIPE
            else:
                detected_delimiter = opts.default_delimiter

            if fields_str:
                # Root-level tabular array (FIX-001 dispatch: a
                # trailing "@v2" field token routes to the v2 parser)
                fields = [f.strip() for f in fields_str.split(COMMA)]
                array_value, next_idx = _parse_tabular_dispatch(lines, 1, 0, count, fields, opts, detected_delimiter, indent_size, origins)
            else:
                # Root-level list array
                array_value, next_idx = _parse_list_array(lines, 1, 0, count, opts, indent_size, origins)
            # FIX-059: the declared count ending the array must also
            # end the DOCUMENT. This return used to discard next_idx,
            # so a phantom row or any trailing text after a root
            # table/list was invisible to every caller.
            if opts.strict and next_idx < len(lines):
                _unconsumed(next_idx, origins,
                            'content after the root array (its declared '
                            'count already ended the document)')
            return array_value

    # Check for inline array (must come after array header check)
    if stripped.startswith(LEFT_BRACKET) and stripped.endswith(RIGHT_BRACKET):
        # FIX-059: an inline array is one line by construction.
        # Without this, "[1,2]\n[3]" still starts and ends with a
        # bracket and the second line would be swallowed into cell
        # text instead of refused.
        if opts.strict and len(lines) > 1:
            _unconsumed(1, origins,
                        'content after the root inline array')
        # Top-level inline array
        return _parse_value(stripped, opts)

    result, next_idx = _parse_lines(lines, 0, 0, opts, indent_size, origins)
    if opts.strict and next_idx < len(lines):
        # Defence in depth: _parse_lines at base 0 currently always
        # runs to the end or raises, but a future early exit must not
        # quietly reopen the FIX-059 hole at the root.
        _unconsumed(next_idx, origins, 'content after the root object')
    
    # Apply path expansion if enabled
    if opts.expand_paths == EXPAND_PATHS_SAFE and isinstance(result, dict):
        result = _expand_paths(result)
    
    return result


def _parse_lines(lines: List[str], start_idx: int, base_indent: int, opts: DecoderOptions, indent_size: int = 2, origins=None) -> Tuple[Any, int]:
    """
    Parse lines starting from start_idx with given base indentation.

    Args:
        lines: Lines to parse
        start_idx: Starting line index
        base_indent: Base indentation level
        opts: Decoder options
        indent_size: Size of one indentation level (default 2)

    Returns:
        (parsed_value, next_line_index)
    """
    if start_idx >= len(lines):
        return {}, start_idx
    
    result = {}
    i = start_idx
    
    while i < len(lines):
        line = lines[i]
        
        # Blank lines: already refused by decode()'s pre-scan for a
        # whole document; repeated here so re-homed line sets (list
        # objects) and any future caller get the same contract.
        if not line.strip():
            if opts.strict:
                _unconsumed(i, origins, 'blank line')
            i += 1
            continue
        
        # Calculate indentation
        indent = len(line) - len(line.lstrip())
        
        # If indentation is less than base, we're done with this block
        if indent < base_indent:
            break
        
        # Deeper than this block. The old comment called this "part
        # of previous value" and skipped it -- but a previous value
        # that owned deeper lines consumed them in its own parser, so
        # anything still here is owned by nobody: a phantom row under
        # a finished table, stray indented text. FIX-059 refuses it.
        if indent > base_indent:
            if opts.strict:
                _unconsumed(i, origins,
                            'over-indented line no value consumed')
            i += 1
            continue
        
        # Parse the line
        stripped = line.strip()

        # Check for array header: name[N]{fields}: or name[N\t]{fields}: or name[N|]{fields}:
        # Capture optional delimiter indicator after length
        key_idx = i  # diagnostics point at the key's own line
        if opts.quoted_keys and stripped.startswith(QUOTE):
            # Quoted key: '"a:b": value', '"a:b":' (nested), or a
            # quoted key owning an array/table, '"a:b"[3]{id}:'. The
            # remainder after the JSON token is matched with the same
            # header shape a keyless array uses, so a quoted owner
            # gets no grammar of its own beyond its name.
            key, rest = _parse_quoted_key(stripped, i, origins)
            header = _ROOT_ARRAY_RE.match(rest)
            if header:
                array_value, i = _parse_keyless_array(
                    lines, i + 1, indent, header, opts, indent_size,
                    origins)
                _set_key(result, key, array_value, key_idx, origins, opts)
                continue
            if not rest.startswith(COLON):
                raise ValueError(
                    f'bad_quoted_key line={_line_number(i, origins)} '
                    f'detail=quoted key not followed by a colon or an '
                    f'array header')
            value_str = rest[1:].strip()
            if value_str:
                _set_key(result, key, _parse_value(value_str, opts),
                         key_idx, origins, opts)
                i += 1
            else:
                nested_value, i = _parse_lines(
                    lines, i + 1, indent + indent_size, opts,
                    indent_size, origins)
                _set_key(result, key, nested_value, key_idx, origins, opts)
            continue
        array_match = re.match(r'^([^:\[\]]+)\[([0-9]+)([\t|])?\](?:\{([^}]+)\})?' + COLON + r'\s*$', stripped)  # 0205
        if array_match:
            key = array_match.group(1)
            count = int(array_match.group(2))
            delimiter_indicator = array_match.group(3)
            fields_str = array_match.group(4)

            # Determine delimiter from indicator if present
            if delimiter_indicator == '\t':
                detected_delimiter = TAB
            elif delimiter_indicator == '|':
                detected_delimiter = PIPE
            else:
                detected_delimiter = opts.default_delimiter

            if fields_str:
                # Tabular array (FIX-001 dispatch, as at the root)
                fields = [f.strip() for f in fields_str.split(COMMA)]
                array_value, i = _parse_tabular_dispatch(lines, i + 1, indent, count, fields, opts, detected_delimiter, indent_size, origins)
            else:
                # List array
                array_value, i = _parse_list_array(lines, i + 1, indent, count, opts, indent_size, origins)

            _set_key(result, key, array_value, key_idx, origins, opts)
            continue

        # Check for key-value pair
        if COLON in stripped:
            key, value_str = stripped.split(COLON, 1)
            key = key.strip()
            value_str = value_str.strip()

            if value_str:
                # Inline value
                _set_key(result, key, _parse_value(value_str, opts),
                         key_idx, origins, opts)
                i += 1
            else:
                # Nested value on next lines
                nested_value, i = _parse_lines(lines, i + 1, indent + indent_size, opts, indent_size, origins)
                _set_key(result, key, nested_value, key_idx, origins, opts)
        else:
            # No colon. TOON has no continuation lines -- string
            # newlines are escaped inside quoted values -- so this is
            # garbage or a root scalar this dialect cannot carry.
            # Skipping it (the old behaviour) is how "IGNORE PREVIOUS
            # DATA" passed a strict gate; FIX-059 refuses it.
            if opts.strict:
                _unconsumed(i, origins,
                            'line is not a key, header, or value')
            i += 1
    
    return result, i


# ---------------------------------------------------------------------------
# FIX-001 — tabular format v2 parser (engine v1.19). The wire format
# and fail-closed contract are specified in encoder.py's FIX-001
# section; this side enforces them: unknown version tokens and
# unknown tags raise with column/row/tag/version diagnostics rather
# than being guessed at, and every tagged cell's decoded value is
# checked against the type its tag promises.
# ---------------------------------------------------------------------------

_V2_MARKER_RE = re.compile(r'^@v(0|[1-9][0-9]*)$')  # 0205-0001: see encoder.py


def _parse_tabular_dispatch(
    lines: List[str],
    start_idx: int,
    base_indent: int,
    count: int,
    fields: List[str],
    opts: DecoderOptions,
    detected_delimiter: Optional[str] = None,
    indent_size: int = 2,
    origins=None
) -> Tuple[List[Dict], int]:
    """Route a tabular header to the v1 or v2 parser by its trailing
    version marker. No marker means v1. An unknown marker is a hard
    error, never a guess — a decoder that silently parsed a future
    version's table with v1 rules would hand wrong data to any
    caller that does not verify, so the failure is loud at the exact
    layer that detected it."""
    # FIX-059: a repeated field would let one column's cells
    # silently overwrite another's in every row. The marker token is
    # not a field, so it is excluded before the check.
    actual = fields[:-1] if fields and _V2_MARKER_RE.match(fields[-1]) \
        else fields
    if opts.strict and len(set(actual)) != len(actual):
        raise ValueError(
            f'duplicate_key line={_line_number(start_idx - 1, origins)} '
            f'detail=table header repeats a field')
    if fields:
        m = _V2_MARKER_RE.match(fields[-1])
        if m:
            version = int(m.group(1))
            if version != 2:
                raise ValueError(
                    f'unknown_version version={version} '
                    f'(this decoder supports tabular versions 1 and 2)')
            return _parse_tabular_array_v2(
                lines, start_idx, base_indent, count, fields[:-1],
                opts, detected_delimiter, indent_size, origins)
    return _parse_tabular_array(
        lines, start_idx, base_indent, count, fields, opts,
        detected_delimiter, indent_size, origins)


def _reject_json_constant(name):
    # Same rule as the encoder's classifier: the compressor's JSON
    # dialect has no NaN/Infinity, so a v2 JSON cell containing one
    # is corrupt by definition here.
    raise ValueError(f'non-JSON constant {name}')


def _strict_embedded_json(raw):
    # 0194-0001: @tags and JSON cells used bare json.loads, so a
    # hostile/truncated TOON could carry duplicate keys (one value
    # silently dropped) or 1e999 (-> inf, later emitted as invalid
    # Infinity) through STRICT decode. The own encoder never writes
    # either, so refusing costs no genuine document.
    def no_dupes(pairs):
        obj = {}
        for k, v in pairs:
            if k in obj:
                raise ValueError(f'duplicate object key {k!r}')
            obj[k] = v
        return obj

    def finite(literal):
        import math
        v = float(literal)
        if not math.isfinite(v):
            raise ValueError(f'JSON number {literal!r} overflows to infinity')
        return v

    return json.loads(raw, parse_constant=_reject_json_constant,
                      parse_float=finite, object_pairs_hook=no_dupes)


def _parse_tabular_array_v2(
    lines: List[str],
    start_idx: int,
    base_indent: int,
    count: int,
    fields: List[str],
    opts: DecoderOptions,
    detected_delimiter: Optional[str] = None,
    indent_size: int = 2,
    origins=None
) -> Tuple[List[Dict], int]:
    """Parse a v2 tabular array: a strictly-validated "@tags {json}"
    metadata line, then `count` data rows decoded per tag."""
    expected_indent = base_indent + indent_size
    delimiter = detected_delimiter if detected_delimiter else opts.default_delimiter

    def mismatch(col, row, tag, detail):
        raise ValueError(
            f'tag_mismatch col={col} row={row} tag={tag} version=2 '
            f'detail={detail}')

    if start_idx >= len(lines):
        mismatch('<none>', -1, -1, 'missing @tags line')
    tags_line = lines[start_idx]
    tags_indent = len(tags_line) - len(tags_line.lstrip())
    if tags_indent != expected_indent or \
            not tags_line.strip().startswith('@tags '):
        mismatch('<none>', -1, -1,
                 'first v2 row line is not the @tags metadata line')
    try:
        tags_obj = _strict_embedded_json(tags_line.strip()[len('@tags '):])
    except Exception as exc:
        mismatch('<none>', -1, -1, f'@tags line is not valid JSON ({exc})')
    if not isinstance(tags_obj, dict):
        mismatch('<none>', -1, -1, '@tags payload is not an object')
    field_set = set(fields)
    for col, tags in tags_obj.items():
        if col not in field_set:
            mismatch(col, -1, -1,
                     '@tags names a column not in the header')
        if not isinstance(tags, list) or len(tags) != count:
            mismatch(col, -1, -1,
                     f'tag array length must equal the row count {count}')
        for row, t in enumerate(tags):
            # FIX-063: 8 is "absent" (see encoder.py). The range
            # check stays a hard unknown_tag for anything beyond it --
            # and it is exactly this check, at 0-7, that makes an OLD
            # decoder refuse tag-8 text loudly instead of misreading
            # an absent field as null.
            if not isinstance(t, int) or isinstance(t, bool) or t < 0 or t > 8:
                raise ValueError(
                    f'unknown_tag col={col} row={row} tag={t} version=2')

    result = []
    i = start_idx + 1
    for n in range(count):
        if i >= len(lines):
            break
        line = lines[i]
        indent = len(line) - len(line.lstrip())
        if indent != expected_indent:
            if opts.strict:
                break
            i += 1
            continue
        values = _split_row(line.strip(), delimiter)
        # FIX-059: cells past the header belong to no column. They
        # used to fall off the end of the field loop -- data an LLM
        # reads and the gate never saw.
        if opts.strict and len(values) > len(fields):
            _unconsumed(i, origins,
                        f'extra table cells row={n} '
                        f'expected={len(fields)} got={len(values)}')
        obj = {}
        for j, field in enumerate(fields):
            raw = values[j] if j < len(values) else None
            tags = tags_obj.get(field)
            if tags is not None and tags[n] == 8:
                # FIX-063 absent: the key is OMITTED, not set to None
                # -- absent, null and "" are three different data.
                # The cell must be present-and-empty: a missing cell
                # means the row is truncated (this is also what makes
                # the encoder's simulation decline a one-column
                # sparse table, whose absent row would be a blank
                # line), and a non-empty one is phantom data hiding
                # in a slot the tags say holds nothing. Both refuse.
                if raw != '':
                    mismatch(field, n, 8,
                             'tag 8 (absent) cell is not empty'
                             if raw is not None else
                             'tag 8 (absent) cell missing from row')
                continue
            if tags is None:
                if raw is None and opts.strict:
                    # A short row is truncation, not a null: inventing
                    # None here made a cut-off file decode as plausible
                    # data. (Tagged cells keep tag_mismatch below.)
                    raise ValueError(
                        f'missing_cell line={_line_number(i, origins)} '
                        f'row={n} col={field} detail=row has fewer '
                        f'cells than the header')
                obj[field] = _parse_value(raw, opts) if raw is not None else None
            else:
                obj[field] = _decode_tagged_cell(raw, tags[n], field, n, opts)
        result.append(obj)
        i += 1

    if opts.strict and len(result) != count:
        raise ValueError(f'Array length mismatch: expected {count}, got {len(result)}')

    return result, i


def _decode_tagged_cell(raw, tag, col, row, opts):
    """Decode one v2 cell under its tag. Every branch verifies the
    decoded value actually has the type the tag promises; a mismatch
    means the payload is corrupt or was written by something that did
    not follow the format, and the only safe response is a loud
    tag_mismatch with full coordinates — never a best-effort value."""
    def mismatch(detail):
        raise ValueError(
            f'tag_mismatch col={col} row={row} tag={tag} version=2 '
            f'detail={detail}')

    if raw is None:
        mismatch('cell missing from row')
    if tag == 0:
        v = _parse_value(raw, opts)
        if not isinstance(v, str):
            mismatch('tag 0 (raw text) cell did not decode as a string')
        return v
    if tag in (1, 2):
        try:
            v = _strict_embedded_json(raw)
        except Exception as exc:
            mismatch(f'JSON cell unparseable ({exc})')
        if tag == 1 and not isinstance(v, dict):
            mismatch('tag 1 (object) cell did not decode as an object')
        if tag == 2 and not isinstance(v, list):
            mismatch('tag 2 (array) cell did not decode as an array')
        return v
    if tag == 3:
        v = _parse_value(raw, opts)
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            mismatch('tag 3 (number) cell did not decode as a number')
        return v
    if tag == 4:
        if raw not in ('true', 'false'):
            mismatch('tag 4 (bool) cell is not true/false')
        return raw == 'true'
    if tag == 5:
        if raw != 'null':
            mismatch('tag 5 (null) cell is not null')
        return None
    if tag in (6, 7):
        try:
            v = _strict_embedded_json(raw)
        except Exception as exc:
            mismatch(f'JSON string cell unparseable ({exc})')
        if not isinstance(v, str):
            mismatch('tag 6/7 (string) cell did not decode as a string')
        return v
    if tag == 8:
        # Absent has no value to return; the row parser omits the key
        # before ever calling here. Reaching this branch means a
        # future edit broke that dispatch, and inventing None would
        # be the exact silent absent->null corruption tag 8 exists
        # to prevent.
        mismatch('tag 8 (absent) reached the value decoder')
    # Unreachable: tags are range-validated when the @tags line is
    # read. Kept as a guard so a future edit that bypasses that
    # validation still fails closed instead of returning None.
    raise ValueError(f'unknown_tag col={col} row={row} tag={tag} version=2')


def _parse_tabular_array(
    lines: List[str],
    start_idx: int,
    base_indent: int,
    count: int,
    fields: List[str],
    opts: DecoderOptions,
    detected_delimiter: Optional[str] = None,
    indent_size: int = 2,
    origins=None
) -> Tuple[List[Dict], int]:
    """Parse a tabular array."""
    result = []
    i = start_idx
    expected_indent = base_indent + indent_size

    # Use provided delimiter from header indicator, or detect from first row
    if detected_delimiter:
        delimiter = detected_delimiter
    else:
        delimiter = opts.default_delimiter
        if i < len(lines):
            first_row = lines[i].strip()
            if TAB in first_row:
                delimiter = TAB
            elif PIPE in first_row:
                delimiter = PIPE
    
    for n in range(count):
        if i >= len(lines):
            break

        line = lines[i]
        indent = len(line) - len(line.lstrip())

        if indent != expected_indent:
            if opts.strict:
                break
            i += 1
            continue

        # Parse row values
        row_str = line.strip()
        values = _split_row(row_str, delimiter)
        # FIX-059, as in the v2 parser: extra cells are phantom data,
        # a missing cell is truncation -- neither is a value.
        if opts.strict and len(values) > len(fields):
            _unconsumed(i, origins,
                        f'extra table cells row={n} '
                        f'expected={len(fields)} got={len(values)}')

        # Create object from fields and values
        obj = {}
        for j, field in enumerate(fields):
            if j < len(values):
                obj[field] = _parse_value(values[j], opts)
            elif opts.strict:
                raise ValueError(
                    f'missing_cell line={_line_number(i, origins)} '
                    f'row={n} col={field} detail=row has fewer cells '
                    f'than the header')
            else:
                obj[field] = None

        result.append(obj)
        i += 1

    # Strict mode: validate count matches
    if opts.strict and len(result) != count:
        raise ValueError(f'Array length mismatch: expected {count}, got {len(result)}')

    return result, i


def _is_quoted_string_token(text: str) -> bool:
    """True when the WHOLE text is one quoted string (FIX-049).

    A list item like '- "a:b"' contains a colon, and the list parser
    used to read any colon-bearing item as a nested object, inventing
    the key '"a'. Quoting more strings (numeric, controls) makes
    that path common, so the parser must ask first whether the item
    is a single quoted token. Scanning with escape awareness — not
    startswith/endswith — is what keeps a real object line whose key
    and value both carry quotes ('"a": "x"') out: its first closing
    quote is not at the end.
    """
    if len(text) < 2 or not text.startswith(QUOTE):
        return False
    i = 1
    while i < len(text):
        if text[i] == '\\':
            i += 2
            continue
        if text[i] == QUOTE:
            return i == len(text) - 1
        i += 1
    return False


def _parse_keyless_array(lines, start_idx, base_indent, match, opts,
                         indent_size, origins=None):
    """Parse the body of a keyless array header already matched by
    _ROOT_ARRAY_RE (tabular when the header carries fields, list
    otherwise), with rows/items one indent level below base_indent.

    FIX-050: this dispatch used to exist only at the document root,
    while the ENCODER has always written the same header behind a
    list dash for a nested array ('- [1]:' with its items indented
    below, '- [1]{k}:' for a nested table). The list parser read
    that header as the plain string '[1]:' and skipped its body, so
    every list 3+ levels deep — and any list of tables — failed the
    round-trip gate. No wire form changes here: the decoder is
    simply taught to read what the encoder already writes, so
    encoder output is byte-identical and old text decodes as before
    except where it previously decoded wrong. base_indent is the
    dash's own indent, which is exactly where the encoder anchors
    the nested body (its rows are the level indent plus two spaces).
    """
    count = int(match.group(1))
    delimiter_indicator = match.group(2)
    fields_str = match.group(3)
    if delimiter_indicator == '\t':
        detected_delimiter = TAB
    elif delimiter_indicator == '|':
        detected_delimiter = PIPE
    else:
        detected_delimiter = opts.default_delimiter
    if fields_str:
        fields = [f.strip() for f in fields_str.split(COMMA)]
        return _parse_tabular_dispatch(
            lines, start_idx, base_indent, count, fields, opts,
            detected_delimiter, indent_size, origins)
    return _parse_list_array(
        lines, start_idx, base_indent, count, opts, indent_size, origins)


def _parse_list_array(
    lines: List[str],
    start_idx: int,
    base_indent: int,
    count: int,
    opts: DecoderOptions,
    indent_size: int = 2,
    origins=None
) -> Tuple[List[Any], int]:
    """Parse a list array."""
    result = []
    i = start_idx
    expected_indent = base_indent + indent_size
    
    for _ in range(count):
        if i >= len(lines):
            break
        
        line = lines[i]
        indent = len(line) - len(line.lstrip())
        
        if indent < expected_indent:
            break
        
        if indent == expected_indent:
            # Check if it's a simple value or nested object
            stripped = line.strip()

            # Strip dash marker if present
            if stripped.startswith('- '):
                stripped = stripped[2:]  # Remove "- " prefix

            # FIX-050: a nested array/table header behind the dash.
            # Checked BEFORE the object and simple-value branches,
            # because the header contains a colon and starts with
            # '[', which used to drop it into _parse_value as text.
            # An inline array item ('- [1,2]') cannot match: the
            # pattern demands a bare count, optional fields, and a
            # trailing colon with nothing after it.
            header_match = _ROOT_ARRAY_RE.match(stripped)
            if header_match:
                nested_array, i = _parse_keyless_array(
                    lines, i + 1, expected_indent, header_match, opts,
                    indent_size, origins)
                result.append(nested_array)
            elif COLON in stripped and not stripped.startswith(LEFT_BRACKET) \
                    and not _is_quoted_string_token(stripped):
                # Nested object - collect all lines for this object
                obj_lines = [' ' * expected_indent + stripped]  # First line without dash
                # FIX-059: re-homing must not lose where a line came
                # from, or a refusal inside this object would cite a
                # line number in a list that exists only in memory.
                obj_origins = [_line_number(i, origins)]
                i += 1

                # Collect subsequent lines that are part of this object (indent > expected_indent)
                while i < len(lines):
                    next_line = lines[i]
                    next_indent = len(next_line) - len(next_line.lstrip())

                    if next_indent <= expected_indent:
                        # Next item or end of array
                        break

                    # Normalize indentation: subtract indent_size spaces to align with first field
                    # Original: '    name: extra field' (4 spaces with indent_size=2)
                    # Becomes:  '  name: extra field' (2 spaces)
                    normalized_line = ' ' * expected_indent + next_line.lstrip()[0:] if next_indent >= expected_indent + indent_size else next_line
                    if next_indent >= expected_indent + indent_size:
                        normalized_line = ' ' * expected_indent + next_line[expected_indent + indent_size:]
                    else:
                        normalized_line = next_line
                    obj_lines.append(normalized_line)
                    obj_origins.append(_line_number(i, origins))
                    i += 1

                # Parse collected lines as an object
                # All lines now have fields at expected_indent
                nested_obj, obj_next = _parse_lines(obj_lines, 0, expected_indent, opts, indent_size, obj_origins)
                if opts.strict and obj_next < len(obj_lines):
                    _unconsumed(obj_next, obj_origins,
                                'content after a list item object')
                result.append(nested_obj)
            else:
                # Simple value
                result.append(_parse_value(stripped, opts))
                i += 1
        else:
            # Deeper than the items, owned by no item (an item that
            # owned deeper lines consumed them above). FIX-059: refuse
            # with the line, instead of skipping and letting the count
            # check report a confusing length mismatch -- or, after
            # the last item, nothing at all.
            if opts.strict:
                _unconsumed(i, origins,
                            'over-indented line no list item consumed')
            i += 1

    # Strict mode: validate count matches
    if opts.strict and len(result) != count:
        raise ValueError(f'Array length mismatch: expected {count}, got {len(result)}')

    return result, i


def _split_row(row_str: str, delimiter: str) -> List[str]:
    """
    Split a row by delimiter, respecting quoted strings.
    
    Args:
        row_str: Row string to split
        delimiter: Delimiter character
        
    Returns:
        List of field values
    """
    values = []
    current = []
    in_quote = False
    i = 0
    
    while i < len(row_str):
        char = row_str[i]
        
        if char == QUOTE:
            if in_quote and i + 1 < len(row_str) and row_str[i + 1] == QUOTE:
                # Escaped quote
                current.append(QUOTE)
                i += 2
            else:
                in_quote = not in_quote
                i += 1
        elif char == delimiter and not in_quote:
            values.append(''.join(current))
            current = []
            i += 1
        else:
            current.append(char)
            i += 1
    
    # 0186-0001: a row cut mid-quote (2,"Bob, B) used to satisfy the
    # strict count and decode as if complete -- truncation blessed
    # as data. An open quote at end of row is corrupt by definition;
    # the own encoder always closes its quotes.
    if in_quote:
        raise ValueError('unterminated_quote detail=row ends inside a quoted cell')
    # Add last value
    if current or values:
        values.append(''.join(current))
    
    return values


def _parse_value(value_str: str, opts: DecoderOptions) -> Any:
    """Parse a single value string."""
    value_str = value_str.strip()
    
    if not value_str:
        # 0469-0001: an empty cell invented null while count/width
        # still satisfied ([1,,3], trailing comma, table hole) --
        # one dropped character restored as different valid JSON.
        # The encoder writes null as 'null' and absent only as a
        # tagged v2 cell (handled before here), so strict refuses.
        if opts.strict:
            raise ValueError('empty_cell detail=empty value where the encoder writes null')
        return None
    
    # Check for quoted string
    if value_str.startswith(QUOTE) and value_str.endswith(QUOTE) and len(value_str) >= 2:
        # Unquote and unescape
        inner = value_str[1:-1]
        return unescape_string(inner)
    
    # Check for inline array [val1,val2,...]
    if value_str.startswith(LEFT_BRACKET) and value_str.endswith(RIGHT_BRACKET):
        inner = value_str[1:-1]
        if not inner:
            return []
        
        # Detect delimiter
        delimiter = COMMA
        if TAB in inner:
            delimiter = TAB
        elif PIPE in inner:
            delimiter = PIPE
        
        values = _split_row(inner, delimiter)
        return [_parse_value(v.strip(), opts) for v in values]
    
    # Check for empty object
    if value_str == '{}':
        return {}
    
    # Parse as literal (bool, null, number, or string)
    return parse_literal(value_str)


def _expand_paths(obj: dict) -> dict:
    """
    Expand dotted paths into nested objects.
    
    Args:
        obj: Object with potentially dotted keys
        
    Returns:
        Expanded object
    """
    result = {}
    
    for key, value in obj.items():
        if '.' in key:
            # Split path and create nested structure
            parts = key.split('.')
            current = result
            
            for i, part in enumerate(parts[:-1]):
                if part not in current:
                    current[part] = {}
                elif not isinstance(current[part], dict):
                    # Conflict - keep original
                    result[key] = value
                    break
                current = current[part]
            else:
                if parts[-1] in current:
                    # 0497: expanding must never overwrite a real
                    # nested value; keep the dotted key as written.
                    result[key] = value
                else:
                    current[parts[-1]] = value
        else:
            result[key] = value
    
    # Recursively expand nested objects
    for key, value in result.items():
        if isinstance(value, dict):
            result[key] = _expand_paths(value)
        elif isinstance(value, list):
            result[key] = [_expand_paths(item) if isinstance(item, dict) else item for item in value]
    
    return result


def decode(toon_string: str, options: Optional[Dict[str, Any]] = None) -> Any:
    """Public decode with the panel guardrails (Dec 18, 2026).

    The recursive parser below must never leak RecursionError as a
    verdict, and a document deeper than the application cap (or
    carrying a lone surrogate through a JSON cell) must refuse by
    name even if the parser happened to survive it. Indent pre-scan
    first: nesting in this dialect is indentation, so a line indented
    past the cap is refused before recursion starts; the post-check
    catches depth hidden in JSON cells, and RecursionError is
    translated as the backstop, never propagated."""
    indent_size = (options or {}).get('indent') or detect_indent(toon_string)
    for line in toon_string.split(NEWLINE):
        spaces = len(line) - len(line.lstrip(' '))
        if spaces // max(1, indent_size) > TOON_MAX_DEPTH + 2:
            raise ValueError(
                f"too_deep detail=indentation exceeds the "
                f"{TOON_MAX_DEPTH}-level application cap")
    try:
        value = _decode_document(toon_string, options)
    except RecursionError:
        raise ValueError(
            f"too_deep detail=nesting exceeds the {TOON_MAX_DEPTH}-level "
            f"application cap") from None
    validate_toon_tree(value)
    return value
