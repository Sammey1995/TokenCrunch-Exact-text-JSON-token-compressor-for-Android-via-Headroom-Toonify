"""TOON encoder - convert Python objects to TOON format.

TokenCrunch note (FIX-001, engine v1.19): this is a vendored copy of
Toonify 1.6.0's encoder with the v2 tabular extension added at the
bottom (search "FIX-001"). The v1 code paths above the extension are
unmodified; v2 output is produced only for arrays v1 provably cannot
carry losslessly, so every previously-working input keeps
byte-identical v1 output.
"""
import json
import re
from typing import Any, Dict, List, Optional
from datetime import datetime, date
from .constants import (
    COMMA, TAB, PIPE, COLON, NEWLINE,
    DEFAULT_DELIMITER, DEFAULT_INDENT,
    KEY_FOLDING_OFF, KEY_FOLDING_SAFE,
    DELIMITER_TAB, DELIMITER_PIPE, DELIMITER_COMMA,
    LEFT_BRACKET, RIGHT_BRACKET, LEFT_BRACE, RIGHT_BRACE
)
from .utils import (
    needs_quoting, quote_string, is_primitive, is_control_char,
    validate_toon_tree,
    is_uniform_array_of_objects, get_indent, format_float,
    encode_string_caches, cached_string_result, CACHE_V1_CELL_SAFE
)
# The v2 planner SIMULATES the v1 round-trip with the real decoder
# (see _encode_tabular_v2_decision), so the decoder is imported here.
# decoder.py does not import encoder.py, so there is no cycle. The
# row splitter / value parser are imported for the per-string cell
# simulation in _v1_string_cell_safe.
from .decoder import (
    decode as _decode_for_simulation,
    _split_row as _sim_split_row,
    _parse_value as _sim_parse_value,
    DecoderOptions as _SimDecoderOptions,
)


class EncoderOptions:
    """Options for TOON encoding."""
    
    def __init__(
        self,
        delimiter: str = DEFAULT_DELIMITER,
        indent: int = DEFAULT_INDENT,
        key_folding: str = KEY_FOLDING_OFF,
        flatten_depth: Optional[int] = None
    ):
        """
        Initialize encoder options.
        
        Args:
            delimiter: Array value delimiter (',' | '\t' | '|')
            indent: Number of spaces per indentation level
            key_folding: Key folding mode ('off' | 'safe')
            flatten_depth: Maximum depth for key folding (None = unlimited)
        """
        # Normalize delimiter names
        if delimiter == DELIMITER_TAB:
            delimiter = TAB
        elif delimiter == DELIMITER_PIPE:
            delimiter = PIPE
        elif delimiter == DELIMITER_COMMA:
            delimiter = COMMA
        
        self.delimiter = delimiter
        self.indent = indent
        self.key_folding = key_folding
        self.flatten_depth = flatten_depth
        # FIX-053: per-encode v2-decision cache (see
        # _encode_tabular_v2_decision). It lives on the options object
        # because one options object is exactly one encode() call: the
        # input tree is alive and unmutated for that whole call, so
        # id(array) is a sound key, and nothing can leak a stale
        # decision into a later document.
        self._v2_decision_cache = {}
        # Quoted keys (decoder.py section): how many quoted keys this
        # encode has RENDERED, whether a plain quote-starting key was
        # rendered (ambiguous only if a marker ends up present), and
        # whether this pass must quote those too. A count, not a bool,
        # so a simulation can tell whether ITS fragment used one.
        self._qk_used = 0
        self._qk_ambiguous = False
        self._qk_quote_ambiguous = False
        self._qk_disabled = False


def encode(data: Any, options: Optional[Dict[str, Any]] = None) -> str:
    """
    Encode Python data structure to TOON format.
    
    Args:
        data: Python object to encode (dict or list)
        options: Encoding options
            - delimiter: ',' (default), '\t', or '|'
            - indent: int (default 2)
            - key_folding: 'off' (default) or 'safe'
            - flatten_depth: int or None
            
    Returns:
        TOON formatted string
        
    Example:
        >>> data = {'users': [{'id': 1, 'name': 'Alice'}]}
        >>> print(encode(data))
        users[1]{id,name}:
          1,Alice
    """
    if options is None:
        options = {}
    # 0497-0001: options the dialect cannot honour refuse by name
    # instead of emitting undecodable/lossy text. Row/list grammar
    # is built on indent 2 (indent 1/3/4 undecodable, 0 silent
    # diff); the app and JS pass no options, so nothing shipped
    # moves. Unknown keys/values are typos, not defaults.
    _unknown = set(options) - {'delimiter', 'indent', 'key_folding', 'flatten_depth'}
    if _unknown:
        raise ValueError(f'unsupported_option detail=unknown {sorted(_unknown)}')
    if options.get('indent', DEFAULT_INDENT) != DEFAULT_INDENT:
        raise ValueError('unsupported_option detail=indent must be 2 (row grammar)')
    if options.get('delimiter', DEFAULT_DELIMITER) not in (',', '\t', '|'):
        raise ValueError('unsupported_option detail=delimiter')
    if options.get('key_folding', KEY_FOLDING_OFF) not in (KEY_FOLDING_OFF, KEY_FOLDING_SAFE):
        raise ValueError('unsupported_option detail=key_folding')
    _fd = options.get('flatten_depth')
    if _fd is not None and (not isinstance(_fd, int) or isinstance(_fd, bool) or _fd < 0):
        raise ValueError('unsupported_option detail=flatten_depth')
    # Panel Dec 18: clean too_deep / lone_surrogate before any
    # recursive rendering (utils.validate_toon_tree says why).
    validate_toon_tree(data)
    # 0212-0001: TOON has no root-scalar wire form. encode(123) used
    # to emit undecodable '123' and encode('a: b') misdecoded as an
    # object -- a silent corruption at the library boundary. Refuse
    # by name; inventing syntax is a spec/the author decision (v3), and
    # the app pipeline turns parsed scalars into honest NO-GAIN.
    if not isinstance(data, (dict, list)):
        raise ValueError(
            'root_scalar detail=TOON encodes an object or array at '
            'the root; a scalar has no wire form and must not be '
            'emitted as text another decoder misreads')
    
    # Quoted keys: render once quoting only keys the plain dialect
    # cannot carry. If a marker will be present AND a plain
    # quote-starting key was rendered, that key would be ambiguous
    # under the marker, so render again (fresh options -- decision
    # caches from pass one must not leak into different bytes)
    # quoting those too. The second pass happens only for that
    # combination; ordinary and quoted-only documents encode once.
    text, opts = _encode_once(data, options, quote_ambiguous=False)
    if opts._qk_used and opts._qk_ambiguous:
        text, opts = _encode_once(data, options, quote_ambiguous=True)
    if opts._qk_used:
        # The marker is prepended here, once, from what was actually
        # rendered -- a colon key that stayed in a table header never
        # renders quoted, so its document keeps released bytes.
        from .decoder import QUOTED_KEYS_MARKER
        return QUOTED_KEYS_MARKER + NEWLINE + text
    return text


def _encode_once(data, options, quote_ambiguous):
    opts = EncoderOptions(
        delimiter=options.get('delimiter', DEFAULT_DELIMITER),
        indent=options.get('indent', DEFAULT_INDENT),
        key_folding=options.get('key_folding', KEY_FOLDING_OFF),
        flatten_depth=options.get('flatten_depth')
    )
    opts._qk_quote_ambiguous = quote_ambiguous
    # FIX-070: the string-helper caches live exactly as long as this
    # encode (see utils.encode_string_caches) -- the simulation
    # doctrine re-asks the same strings in the plan, the simulated
    # render and the real render, and this is what makes those three
    # interrogations one, without retaining user strings afterwards.
    with encode_string_caches():
        return _encode_value(data, 0, opts), opts


def _encode_value(value: Any, level: int, opts: EncoderOptions) -> str:
    """Encode a value at a given indentation level."""
    if value is None:
        return 'null'
    elif isinstance(value, bool):
        return 'true' if value else 'false'
    elif isinstance(value, datetime):
        # Convert datetime to ISO 8601 string
        iso_string = value.isoformat()
        if needs_quoting(iso_string):
            return quote_string(iso_string)
        return iso_string
    elif isinstance(value, date):
        # Convert date to ISO 8601 date string
        iso_string = value.isoformat()
        if needs_quoting(iso_string):
            return quote_string(iso_string)
        return iso_string
    elif isinstance(value, (int, float)):
        # Handle special float values
        if isinstance(value, float):
            if value != value:  # NaN
                return 'null'
            elif value == float('inf') or value == float('-inf'):
                return 'null'
            # Use format_float to suppress scientific notation
            return format_float(value)
        return str(value)
    elif isinstance(value, str):
        if needs_quoting(value):
            return quote_string(value)
        return value
    elif isinstance(value, list):
        return _encode_array(value, level, opts)
    elif isinstance(value, dict):
        return _encode_object(value, level, opts)
    elif isinstance(value, tuple):
        return _encode_tuple(value)
    else:
        # Handle other types with NotImplementedError
        raise NotImplementedError(f'Encoding for type {type(value)} is not implemented.')


# 0518-0001 header-bait: optional plain prefix (no colon/brackets),
# [N] with optional delimiter mark, optional {fields} -- the whole
# key, because x[2]y and x[] already round-trip plain.
_HEADER_BAIT_RE = re.compile(r'^[^:\[\]]*\[[0-9]+[\t|]?\](?:\{[^}]+\})?$')


def _key_needs_quoting(key: str) -> bool:
    """The recorded quoted-key class, exactly: a colon (the plain
    parser splits on the first one), a newline (it ends the line), or
    edge whitespace either decoder strips (the FIX-044 union plus the
    Python-only \x1c-\x1f/\x85 -- one spelled-out set both engines
    carry, or the encoders would choose different forms). Internal
    controls, brackets, commas, braces and empty keys are NOT here:
    they round-trip plain in the contexts that matter or were not in
    the residual class, and quoting them would move working bytes."""
    if COLON in key or NEWLINE in key:
        return True
    # 0518-0001: a key spelled exactly like an array header
    # (x[2], [2], x[2]{id}, x[2|]) was emitted plain, so the decoder
    # read the KEY as a header: {"x[2]":{"a":1,"b":2}} silently
    # decoded as {"x":[{"a":1},{"b":2}]} and tabular/list values
    # threw. The pattern mirrors the decoder's header regexes
    # (ASCII digits only, 0205-0001); quoting reuses the existing
    # quoted-key syntax, no new wire form. Table FIELDS are not
    # rendered here and x[2] as a field already round-trips.
    if _HEADER_BAIT_RE.match(key):
        return True
    # FIX-100(d) audit, Dec 18, 2026: the shipped planner still
    # emitted RAW C0/DEL bytes in plain keys (probed: '\x01k: 1'),
    # the one non-fail-closed class -- a transport that normalizes
    # controls could mangle the key for a consumer that does not
    # re-verify. The quoted-key syntax already exists and escapes
    # every control, so routing the whole C0/DEL/C1 class there is
    # not new syntax, not a decline, and old decoders refuse the
    # marker loudly. Only documents that carried raw controls move.
    if any(is_control_char(c) for c in key):
        return True
    return bool(key) and (key[0] in _KEY_EDGE_WHITESPACE
                          or key[-1] in _KEY_EDGE_WHITESPACE)


def _render_key(key: str, opts: EncoderOptions, header: bool = False) -> str:
    """A key as it appears on an object line or owning a header.

    Quoted form is a JSON string (ensure_ascii=False so an LLM reads
    the real characters; json already escapes quotes, backslashes and
    C0 controls, and the remaining raw controls -- DEL/C1 -- are
    escaped here so a quoted key never carries a raw control byte).
    The JS port spells the identical rendering. Table header FIELDS
    never pass through here (see decoder.py: headers stay plain)."""
    if opts._qk_disabled:
        return key
    # 0519: empty key only in a HEADER (plain = keyless header, key
    # lost); scalar/inline empty keys round-trip and keep their bytes.
    if (header and key == '') or _key_needs_quoting(key) or (
            opts._qk_quote_ambiguous and key.startswith('"')):
        opts._qk_used += 1
        token = json.dumps(key, ensure_ascii=False)
        return ''.join(
            f'\\u{ord(c):04x}' if is_control_char(c) else c
            for c in token)
    if key.startswith('"'):
        opts._qk_ambiguous = True
    return key


def _outcome_without_qk_leak(compute, opts):
    """Run a planner outcome, then restore the quoted-key counters.

    Simulations render PLAIN, deliberately, and counters are restored.
    Form decisions must be the released ones: a colon-column table
    reached v2 precisely because the plain list lost its keys, and
    letting a quoted list win the economy gate instead moved 18 of
    test_fix070's 300 uniform tables -- working bytes changing for a
    feature they never needed. Plain simulation keeps every released
    decision; quoting only rescues the form actually emitted when no
    released form carried it."""
    used, ambiguous = opts._qk_used, opts._qk_ambiguous
    disabled = opts._qk_disabled
    opts._qk_disabled = True
    try:
        return compute()
    finally:
        opts._qk_used, opts._qk_ambiguous = used, ambiguous
        opts._qk_disabled = disabled


def _simulated_decode(text, opts, used_before):
    """Decode a planner fragment the way the final document will be
    read: with the quoted-keys marker iff THIS fragment rendered a
    quoted key. Without it the simulation would call a quoted list
    lossy and pick forms for a decoder that no longer exists; with it
    unconditionally, a plain quote-starting key would be misjudged."""
    if opts._qk_used > used_before:
        from .decoder import QUOTED_KEYS_MARKER
        text = QUOTED_KEYS_MARKER + NEWLINE + text
    return _decode_for_simulation(text)


def _encode_object(obj: dict, level: int, opts: EncoderOptions) -> str:
    """Encode a dictionary object."""
    if not obj:
        return '{}'
    
    # Apply key folding if enabled
    if opts.key_folding == KEY_FOLDING_SAFE:
        # 0497: depth is from the root, or recursion re-folds the
        # remainder one join per level and the cap means nothing.
        obj = _apply_key_folding(obj, None if opts.flatten_depth is None
                                 else max(0, opts.flatten_depth - level))
    
    lines = []
    indent = get_indent(level, opts.indent)
    
    for key, value in obj.items():
        # Special handling for arrays to include key in header
        if isinstance(value, list):
            encoded_value = _encode_array_with_key(key, value, level, opts)
            if NEWLINE in encoded_value:
                lines.append(encoded_value)
            else:
                lines.append(f'{indent}{_render_key(key, opts)}{COLON} {encoded_value}')
        elif isinstance(value, dict):
            # Nested object handling
            if not value:
                # Empty object - inline
                lines.append(f'{indent}{_render_key(key, opts)}{COLON} {{}}')
            else:
                # Non-empty object - multiline
                encoded_value = _encode_value(value, level + 1, opts)
                lines.append(f'{indent}{_render_key(key, opts)}{COLON}')
                lines.append(encoded_value)
        else:
            # Primitive value
            encoded_value = _encode_value(value, level + 1, opts)
            lines.append(f'{indent}{_render_key(key, opts)}{COLON} {encoded_value}')
    
    return NEWLINE.join(lines)


# ---------------------------------------------------------------------------
# FIX-044 / FIX-049 (Dec 17, 2026) — decline a compact form the decoder
# provably cannot read back, instead of emitting it and letting the
# pipeline gate throw the whole compression away. Both helpers follow
# the FIX-001 principle already in this file: a form is left ONLY when
# it is proven lossy for this input, so every input that already
# round-tripped keeps byte-identical output. No new wire form is
# introduced — the fallbacks are the dialect's own list form, which
# both decoders already read. The JS port (toon.mjs) mirrors both.
# ---------------------------------------------------------------------------

# Characters either decoder strips from a header field's edges
# (Python str.strip() here, JavaScript trim() in the port). The two
# sets differ (\ufeff is JS-only; \x1c-\x1f and \x85 are Python-only
# and arrive via is_control_char), so the UNION is spelled out and
# carried identically on both sides — using each language's own
# strip/trim to decide would make the encoders choose different
# forms for the same document and break byte parity.
_HEADER_EDGE_WHITESPACE = (
    ' \t\n\r\x0b\x0c\xa0\u1680'
    '\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a'
    '\u2028\u2029\u202f\u205f\u3000\ufeff'
)


# Quoted-key edge set: the header union above plus the code points
# only Python strip() eats. Spelled out identically in toon.mjs.
_KEY_EDGE_WHITESPACE = _HEADER_EDGE_WHITESPACE + '\x1c\x1d\x1e\x1f\x85'


def _tabular_header_safe(fields) -> bool:
    """FIX-044: can these field names survive a tabular header?

    The header is '{' + ','.join(fields) + '}:' and the decoder
    reads it with a [^}]+ pattern, splits on commas, and strips
    each field — with NO escaping in the dialect. So a comma in a
    key invents a column, a newline ends the header line, a '}'
    ends the field list early, and edge whitespace is stripped
    away. Before this check the v2 planner still emitted such
    tables (its simulation proved v1 lossy and it reached for v2,
    whose header has the same grammar), producing undecodable v2
    that the gate discarded. Escaping header names would be a
    format change; declining the table is not — the list form
    carries comma/'}' keys exactly ('- a,b: 1' splits on the colon,
    not the comma). Keys NO plain form can carry (newline, edge
    spaces, a colon outside a table) still fail the pipeline's
    round-trip gate closed; representing them needs a quoted-key
    extension, which is a format decision, not a planner tweak.
    Deliberately NOT excluded, because the header provably carries
    them and excluding them would change bytes for working inputs:
    colons, '{', '[', ']', '|', quotes, backslashes, internal
    spaces/tabs/controls, empty names, and '@v2' (FIX-001 reserves
    it and routes it through v2).
    """
    for field in fields:
        if any(char in field for char in (COMMA, NEWLINE, RIGHT_BRACE)):
            return False
        # FIX-100(d): headers have no escaping at all, so a control
        # anywhere in a field declines the TABLE (never the job) to
        # the list form, where the key renders quoted and escaped.
        if any(is_control_char(c) for c in field):
            return False
        if field and (
            field[0] in _HEADER_EDGE_WHITESPACE
            or field[-1] in _HEADER_EDGE_WHITESPACE
            or is_control_char(field[0])
            or is_control_char(field[-1])
        ):
            return False
    return True


def _encode_primitive_array_checked(arr, level, opts, key):
    """FIX-049: inline '[a,b]' only when it provably round-trips.

    The inline form is read back through the CSV-style row splitter,
    which STRIPS quotes and does not undo backslash escapes — so
    quoting alone cannot save a numeric string there ('["42"]'
    splits to a bare 42), nor 'true', '', edge spaces, or a string
    with quotes/newlines/controls. Rather than re-derive that list
    (and drift from the decoder), the inline text is simulated
    against the real decoder, exactly as the FIX-001 planner
    simulates v1 tables: lossless keeps the compact bytes, lossy
    falls back to the list form, where each item is a full
    '- <value>' line and a quoted string is read as a string.
    A value no form can carry (NaN, a float format_float rounds)
    simply takes the list form and still fails the pipeline gate
    closed — this helper chooses a form, it never certifies one.
    """
    # FIX-053: the simulation below is THIS engine's decoder, and one
    # shape passes here while the JS decoder loses it: a U+FEFF-edge
    # string. Quoted in the cell, unquoted by the CSV splitter, then
    # JS trim() eats the FEFF Python strip() keeps. Cross-engine
    # safety cannot be simulated with one decoder, so the known
    # divergence is named explicitly — identically in the JS port,
    # whose simulation already declined it, so bytes stay paired.
    if any(isinstance(v, str) and v and (v[0] == '\ufeff' or v[-1] == '\ufeff')
           for v in arr):
        return _encode_list_array(arr, level, opts, key=key)
    inline = _encode_primitive_array(arr, opts)
    try:
        if _strict_equal(_decode_for_simulation(inline), arr):
            return inline
    except Exception:
        pass  # undecodable inline is lossy by definition; list below
    return _encode_list_array(arr, level, opts, key=key)


def _encode_array(arr: list, level: int, opts: EncoderOptions) -> str:
    """Encode an array."""
    if not arr:
        return '[]'
    
    # Check if it's a uniform array of objects (tabular format)
    fields = is_uniform_array_of_objects(arr)
    # FIX-044: a header-unsafe key set declines tabular AND v2 (same
    # header grammar) and falls through to the list form below.
    if fields and _tabular_header_safe(fields):
        # FIX-001: v2 takes over only when the v1 form of this array
        # would not round-trip (see _encode_tabular_v2_decision).
        v2 = _encode_tabular_v2_decision(arr, fields, fields, level, opts, key=None)
        if v2 is not None:
            return v2
        return _encode_tabular_array(arr, fields, level, opts, key=None)

    # FIX-001: uniform key sets with non-primitive values get no v1
    # tabular form; if the v1 list form would not round-trip either,
    # v2 tabular (any values) is tried before the fallbacks.
    key_fields = _uniform_key_set_fields(arr)
    if key_fields and _tabular_header_safe(key_fields):
        v2 = _encode_tabular_v2_decision(arr, key_fields, None, level, opts, key=None)
        if v2 is not None:
            return v2

    # FIX-063: heterogeneous key sets (an optional field anywhere)
    # get the union-column tagged table when it is proven lossless
    # and worth it -- see _sparse_v2_outcome. Uniform arrays never
    # reach this (the sparse field finder refuses them), so the
    # released uniform bytes are untouched by construction.
    sparse_fields = _sparse_key_fields(arr)
    if sparse_fields and _tabular_header_safe(sparse_fields):
        v2 = _encode_sparse_v2_decision(arr, sparse_fields, level, opts, key=None)
        if v2 is not None:
            return v2

    # Check if all elements are primitives (inline format)
    if all(is_primitive(item) for item in arr):
        return _encode_primitive_array_checked(arr, level, opts, key=None)

    # Mixed array (list format)
    return _encode_list_array(arr, level, opts, key=None)

def _encode_tuple(value: tuple) -> str:
    """Encode a tuple."""
    if not value:
        return '[]'
    
    tuple_data = ','.join(_encode_primitive_value(v) for v in value)
    tuple_string = f'[{tuple_data}]'

    return tuple_string


def _encode_array_with_key(key: str, arr: list, level: int, opts: EncoderOptions) -> str:
    """Encode an array with its key prefix for object context."""
    if not arr:
        return '[]'
    
    indent = get_indent(level, opts.indent)
    
    # Check if it's a uniform array of objects (tabular format)
    fields = is_uniform_array_of_objects(arr)
    # FIX-044: a header-unsafe key set declines tabular AND v2 (same
    # header grammar) and falls through to the list form below.
    if fields and _tabular_header_safe(fields):
        # FIX-001: same v2 decision as _encode_array.
        v2 = _encode_tabular_v2_decision(arr, fields, fields, level, opts, key=key)
        if v2 is not None:
            return v2
        return _encode_tabular_array(arr, fields, level, opts, key=key)

    # FIX-001: uniform key sets with non-primitive values — v2
    # tabular when the v1 list form would not round-trip.
    key_fields = _uniform_key_set_fields(arr)
    if key_fields and _tabular_header_safe(key_fields):
        v2 = _encode_tabular_v2_decision(arr, key_fields, None, level, opts, key=key)
        if v2 is not None:
            return v2

    # FIX-063: heterogeneous key sets (an optional field anywhere)
    # get the union-column tagged table when it is proven lossless
    # and worth it -- see _sparse_v2_outcome. Uniform arrays never
    # reach this (the sparse field finder refuses them), so the
    # released uniform bytes are untouched by construction.
    sparse_fields = _sparse_key_fields(arr)
    if sparse_fields and _tabular_header_safe(sparse_fields):
        v2 = _encode_sparse_v2_decision(arr, sparse_fields, level, opts, key=key)
        if v2 is not None:
            return v2

    # Check if all elements are primitives (inline format)
    if all(is_primitive(item) for item in arr):
        return _encode_primitive_array_checked(arr, level, opts, key=key)

    # Mixed array (list format)
    return _encode_list_array(arr, level, opts, key=key)



def _encode_primitive_array(arr: list, opts: EncoderOptions) -> str:
    """Encode an array of primitives as inline values."""
    encoded_values = []
    for item in arr:
        if item is None:
            encoded_values.append('null')
        elif isinstance(item, bool):
            encoded_values.append('true' if item else 'false')
        elif isinstance(item, (int, float)):
            if isinstance(item, float):
                if item != item or item == float('inf') or item == float('-inf'):
                    encoded_values.append('null')
                else:
                    # Use format_float to suppress scientific notation
                    encoded_values.append(format_float(item))
            else:
                encoded_values.append(str(item))
        elif isinstance(item, str):
            if needs_quoting(item):
                encoded_values.append(quote_string(item))
            else:
                encoded_values.append(item)

    return f'[{opts.delimiter.join(encoded_values)}]'


def _encode_tabular_array(arr: list, fields: list, level: int, opts: EncoderOptions, key: Optional[str] = None) -> str:
    """Encode a uniform array of objects in tabular format."""
    indent = get_indent(level, opts.indent)

    # Delimiter indicator: show delimiter in header for non-comma
    delimiter_indicator = ''
    if opts.delimiter == TAB:
        delimiter_indicator = '\t'
    elif opts.delimiter == PIPE:
        delimiter_indicator = '|'
    # Comma is default, no indicator needed

    # Header: [N]{field1,field2,...}: or key[N\t]{field1,field2,...}: or key[N|]{field1,field2,...}:
    if key is not None:  # 0519: empty key is a key
        header = f'{indent}{_render_key(key, opts, header=True)}[{len(arr)}{delimiter_indicator}]{LEFT_BRACE}{COMMA.join(fields)}{RIGHT_BRACE}{COLON}'
    else:
        header = f'[{len(arr)}{delimiter_indicator}]{LEFT_BRACE}{COMMA.join(fields)}{RIGHT_BRACE}{COLON}'
    
    lines = [header]
    
    # Rows: indented values separated by delimiter
    for obj in arr:
        row_values = []
        for field in fields:
            value = obj.get(field)
            encoded = _encode_primitive_value(value)
            row_values.append(encoded)
        
        row = opts.delimiter.join(row_values)
        lines.append(f'{indent}  {row}')
    
    return NEWLINE.join(lines)


def _encode_primitive_value(value: Any) -> str:
    """Encode a primitive value for use in arrays."""
    if value is None:
        return 'null'
    elif isinstance(value, bool):
        return 'true' if value else 'false'
    elif isinstance(value, datetime):
        # Convert datetime to ISO 8601 string
        iso_string = value.isoformat()
        if needs_quoting(iso_string):
            return quote_string(iso_string)
        return iso_string
    elif isinstance(value, date):
        # Convert date to ISO 8601 date string
        iso_string = value.isoformat()
        if needs_quoting(iso_string):
            return quote_string(iso_string)
        return iso_string
    elif isinstance(value, (int, float)):
        if isinstance(value, float):
            if value != value or value == float('inf') or value == float('-inf'):
                return 'null'
            # Use format_float to suppress scientific notation
            return format_float(value)
        return str(value)
    elif isinstance(value, str):
        if needs_quoting(value):
            return quote_string(value)
        return value
    else:
        return 'null'


def _encode_list_array(arr: list, level: int, opts: EncoderOptions, key: Optional[str] = None) -> str:
    """Encode a non-uniform array in list format."""
    indent = get_indent(level, opts.indent)

    # Header: [N]: or key[N]:
    if key is not None:  # 0519: empty key is a key
        header = f'{indent}{_render_key(key, opts, header=True)}[{len(arr)}]{COLON}'
    else:
        header = f'[{len(arr)}]{COLON}'

    lines = [header]

    # Items: indented encoded values with dash markers
    for item in arr:
        if isinstance(item, dict) and item:
            # Nested object: encode at level + 2 for proper subsequent line indentation
            encoded = _encode_value(item, level + 2, opts)
            encoded_lines = encoded.split(NEWLINE)
            # First line: strip leading indent and add dash
            first_line = encoded_lines[0].lstrip()
            lines.append(f'{indent}  - {first_line}')
            # Subsequent lines: keep as-is (already properly indented)
            for line in encoded_lines[1:]:
                lines.append(line)
        else:
            # Simple value: encode and add dash marker
            encoded = _encode_value(item, level + 1, opts)
            lines.append(f'{indent}  - {encoded}')
    
    return NEWLINE.join(lines)


def _apply_key_folding(obj: dict, max_depth: Optional[int] = None) -> dict:
    """Collapse single-key chains into dotted paths (0497-0001).

    max_depth is the number of JOINS allowed (1: a.b, the rest stays
    nested; None unlimited; 0 no folding) -- the old code measured
    the chain then folded all of it anyway. A fold whose dotted key
    collides with an existing or already-folded key is NOT taken:
    {"a":{"b":1},"a.b":2} used to emit only 'a.b: 2'. Keeping the
    nested form is lossless; picking a winner never is.
    """
    if max_depth == 0:
        return dict(obj)
    result = {}
    for key, value in obj.items():
        parts, current = [key], value
        while (isinstance(current, dict) and len(current) == 1
               and (max_depth is None or len(parts) - 1 < max_depth)):
            (nested_key, current), = current.items()
            parts.append(nested_key)
        folded = '.'.join(parts)
        if len(parts) > 1 and folded not in obj and folded not in result:
            result[folded] = current
        else:
            result[key] = value
    return result

# ---------------------------------------------------------------------------
# FIX-001 — TOON tabular format v2 (TokenCrunch extension, engine
# v1.19; the JavaScript port in The Operator's toon.mjs implements the
# identical format and the two are gated byte-for-byte).
#
# Why v2 exists: v1 tabular cells are bare literals parsed back by
# _parse_value, which cannot distinguish a string from the JSON value
# its text spells. A column holding the STRING "42" next to the
# NUMBER 42, a string that parses as JSON ("[1,2]", "true"), an empty
# string, or a string containing quotes/backslashes (the row
# splitter's CSV-style quote handling does not undo the encoder's
# backslash escapes) decodes to a DIFFERENT value — and a column
# holding objects/arrays is refused tabular form entirely. The
# pipeline's round-trip gate then discards the whole compression
# (FAILED-VERIFY-TOON) for exactly the mixed-type prompt packages
# TokenCrunch is fed. v2 keeps the table and makes every cell
# self-describing instead of refusing the input.
#
# Wire form (only for arrays that need it — see the decision
# function): the header gains a trailing "@v2" marker token inside
# the braces, the first row line is a "@tags {json}" metadata line
# carrying, per TAGGED column, one integer tag per row (the parallel
# tag array the FIX-001 design specifies — tags live in metadata,
# never inline), and cells for JSON-carrying tags hold compact JSON
# text, quote-doubled and wrapped in quotes so the row splitter hands
# the decoder the exact JSON text back. Tag enum:
#   0 raw text (a string whose v1 cell round-trips exactly)
#   1 JSON object   2 JSON array   3 number   4 bool   5 null
#   6 JSON string (cell is a JSON string literal)
#   7 JSON-looking string (a string whose own text parses as JSON;
#     distinct from 6 so diagnostics can tell "42"-the-string from an
#     ordinary string)
# Fail-closed contract: an old (v1-only) decoder can never reproduce
# the original from v2 text (its header grammar reads "@v2" as an
# extra column and its row parser consumes the @tags line as a data
# row), so the pipeline verifier refuses it instead of acting on
# wrong data — proven against the released v1.18 decoder in the
# FIX-001 tests. This decoder rejects unknown versions/tags with
# diagnostics. Field names matching ^@v\d+$ are RESERVED: the
# encoder never emits one as a plain v1 column (it forces v2, where
# the name rides as a normal field ahead of the marker).
# ---------------------------------------------------------------------------

# 0205-0001: ASCII digits, no leading zero -- Python \d accepted
# @v٢ / @v02 where JS refused, a parity break in a reserved token.
_V2_MARKER_RE = re.compile(r'^@v(0|[1-9][0-9]*)$')


def _uniform_key_set_fields(arr):
    """Field list when every item is a dict with the exact same key
    SET (values of any type), else None. v1's
    is_uniform_array_of_objects additionally demands all-primitive
    values; v2 exists precisely for the arrays that fails on."""
    if not arr or not all(isinstance(item, dict) for item in arr):
        return None
    fields = list(arr[0].keys())
    if not fields:
        return None
    field_set = set(fields)
    for obj in arr[1:]:
        if set(obj.keys()) != field_set:
            return None
    return fields


def _strict_equal(a, b):
    """Type-aware deep equality mirroring app_engine.strict_equal and
    the JS port's strictEqual: bool only equals bool (Python's
    True == 1 trap excluded on purpose); int/float cross-compare by
    value (JSON has one number type); containers element-wise with
    equal key sets. The v2 decision simulation compares with this so
    its notion of "v1 was lossless" matches the pipeline gate's."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        # -0.0 == 0 in Python: without the sign check the gate is
        # provably blind to a dropped sign bit (DeepSeek, Dec 18).
        import math
        if a == 0 and b == 0:
            return (math.copysign(1.0, a) < 0) == (math.copysign(1.0, b) < 0)
        return a == b
    if isinstance(a, (int, float)) or isinstance(b, (int, float)):
        return False
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a.keys()) != set(b.keys()):
            return False
        return all(_strict_equal(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(
            _strict_equal(x, y) for x, y in zip(a, b))
    if type(a) is not type(b):
        return False
    return a == b


def _v1_string_cell_safe(s):
    """Would this string survive a v1 tabular cell exactly? Simulated
    against the real cell writer, row splitter and value parser —
    simulating (instead of re-deriving quoting rules) keeps the v2
    trigger honest as the v1 dialect's quirks accumulate.

    FIX-070: memoized per encode. This simulation was the single
    hottest leaf in the profile (~100k calls for a 50k table, each a
    render + split + parse) and it is a pure function of the string,
    so remembering it for one encode changes time, never bytes."""
    return cached_string_result(
        CACHE_V1_CELL_SAFE, s, _v1_string_cell_safe_uncached)


def _v1_string_cell_safe_uncached(s):
    # FIX-053: FEFF-edge, as in _encode_primitive_array_checked — safe
    # through this decoder, eaten by JS trim() after the splitter
    # unquotes it. Tagged (JSON string literal) instead, both sides.
    if s and (s[0] == '\ufeff' or s[-1] == '\ufeff'):
        return False
    cell = _encode_primitive_value(s)
    parts = _sim_split_row(cell, COMMA)
    if len(parts) != 1:
        return False
    try:
        back = _sim_parse_value(parts[0], _SimDecoderOptions())
    except ValueError:
        return False  # 0468/0469: a refused cell is unsafe, not a crash
    return isinstance(back, str) and back == s


def _reject_json_constant(name):
    # json.loads accepts NaN/Infinity by default; the compressor's
    # JSON dialect does not (app_engine rejects them at parse), so a
    # string like "NaN" must not classify as JSON-looking.
    raise ValueError(f'non-JSON constant {name}')


def _string_parses_as_json(s):
    """True when the string's own text parses as one complete JSON
    value — the type-confusion class the tags disambiguate."""
    try:
        json.loads(s, parse_constant=_reject_json_constant)
        return True
    except Exception:
        return False


def _tag_for_value(v):
    """The v2 tag for one value in a tagged column. bool is checked
    before int because Python bool is an int subclass and the tag
    must record the JSON type, not the Python one. datetime/date are
    primitives in this dialect (rendered as ISO strings), so they
    classify through their rendered string form."""
    if isinstance(v, dict):
        return 1
    if isinstance(v, list):
        return 2
    if isinstance(v, bool):
        return 4
    if isinstance(v, (int, float)):
        return 3
    if v is None:
        return 5
    if isinstance(v, (datetime, date)):
        v = v.isoformat()
    # Remaining domain type is str: JSON-looking strings get their
    # own tag (7); a string that round-trips through a plain v1 cell
    # stays raw (0); anything else is carried as a JSON string
    # literal (6) so quotes, backslashes and control characters
    # survive the row format exactly.
    if _string_parses_as_json(v):
        return 7
    return 0 if _v1_string_cell_safe(v) else 6


def _plan_tabular_v2(arr, fields):
    """Per-column tag arrays for the columns that need them, or None
    when plain v1 is lossless for this array (the homogeneity fast
    path). A column needs tags when it holds a non-primitive value or
    a string a v1 cell cannot carry exactly; untagged columns in a v2
    table keep their v1 cells untouched."""
    plan = {}
    for f in fields:
        values = [obj.get(f) for obj in arr]
        needs_tags = (
            any(not is_primitive(v) for v in values)
            or any(isinstance(v, str) and not _v1_string_cell_safe(v)
                   for v in values)
        )
        if needs_tags:
            plan[f] = [_tag_for_value(v) for v in values]
    if not plan:
        # A field literally named like a version marker would make a
        # v1 header ambiguous to the v2 decoder, so such a table is
        # forced into v2 form with the reserved-name column tagged.
        reserved = next((f for f in fields if _V2_MARKER_RE.match(f)), None)
        if reserved is None:
            return None
        plan[reserved] = [_tag_for_value(obj.get(reserved)) for obj in arr]
    return plan


def _tabular_v2_outcome(arr, fields, v1_fields, opts):
    """The v2 gatekeeper: returns the v2 encoding of the array, or
    None when v1 must be used. The trigger is a SIMULATION, not just
    the column classifier: the array is encoded the way v1 would
    encode it (tabular when v1_fields is given, list form otherwise)
    and decoded back with the real decoder; only a proven v1 loss
    justifies leaving the released format. Simulating with the real
    v1 pair — quirks included — is what keeps the homogeneity fast
    path honest: any array v1 already carries losslessly stays
    byte-identical v1, by construction, and any loss the classifier
    did not model is still caught here (the fallback then tags every
    column with its natural tag, a safe superset). The one non-loss
    trigger is a reserved "@v<digits>" field name, which forces v2 so
    its header can never be misread as a version marker."""
    plan = _plan_tabular_v2(arr, fields)
    forced = any(_V2_MARKER_RE.match(f) for f in fields)
    _qk = opts._qk_used
    if v1_fields is not None:
        v1_text = _encode_tabular_array(arr, v1_fields, 0, opts, key=None)
    else:
        v1_text = _encode_list_array(arr, 0, opts, key=None)
    try:
        v1_lossless = _strict_equal(_simulated_decode(v1_text, opts, _qk), arr)
    except Exception:
        v1_lossless = False
    if v1_lossless and v1_fields is not None and any(
            isinstance(obj.get(f), str) and obj.get(f)
            and (obj[f][0] == '\ufeff' or obj[f][-1] == '\ufeff')
            for obj in arr for f in v1_fields):
        # FIX-053: a v1 TABLE cell with a FEFF edge round-trips here
        # and loses the FEFF in JS (splitter unquotes, trim() eats).
        # Only the tabular case: list-form values are quoted lines and
        # nested arrays decline their own compact forms, so forcing
        # v2 there would change bytes JS keeps. Mirrored in the port.
        v1_lossless = False
    if v1_lossless and not forced:
        # FIX-049 consequence, handled here rather than accepted as a
        # compression regression: quoting numeric strings made the
        # LIST form lossless for mixed-type tables that used to reach
        # v2 only because the list lost data — and the list repeats
        # every key on every row (the golden rows-mixed-types record
        # went 3,036 chars of v2 to 5,856 of list, i.e. NO-GAIN).
        # So when v1's form is the list (non-primitive columns, no
        # v1 table exists) and a tagged table is plannable, both
        # proven-lossless forms are measured and the smaller wins.
        # The v1 TABLE case is untouched: a lossless v1 table is
        # always smaller than the same table plus tags, and keeping
        # it is the byte-parity fast path. Lengths are code points
        # (len() here, [...s].length in the port) so an astral
        # character cannot flip the decision between engines, and
        # the v2 candidate is itself simulation-verified before it
        # may win — a smaller form that does not round-trip is not
        # a candidate at all. The margin is 15%, not any win at all:
        # this encoder has no token counter, characters are only a
        # proxy, and @tags/quote-doubling tokenize expensively — a
        # 9%-shorter v2 table in the golden corpus cost MORE tokens
        # than the list it replaced (130 vs 126). A table worth
        # tagging (many rows, repeated keys) clears 15% easily;
        # anything closer keeps the released list bytes. Integer
        # arithmetic so both engines round identically.
        if v1_fields is None and plan:
            v2_text = _encode_tabular_array_v2(
                arr, fields, plan, 0, opts, key=None)
            try:
                v2_lossless = _strict_equal(
                    _decode_for_simulation(v2_text), arr)
            except Exception:
                v2_lossless = False
            if v2_lossless and len(v2_text) * 100 <= len(v1_text) * 85:
                return plan
        return None
    if plan:
        return plan
    if not v1_lossless:
        return {f: [_tag_for_value(obj.get(f)) for obj in arr] for f in fields}
    return None


def _encode_tabular_v2_decision(arr, fields, v1_fields, level, opts, key):
    """_tabular_v2_outcome, memoized per encode, then rendered at this
    call's level/key (FIX-053).

    Why: the outcome simulation encodes the array's v1 form, which
    recurses into every nested array — and on a decline the caller
    then encodes the same array for real, recursing again. Nested
    uniform arrays therefore doubled per level: depth 18 of
    [{"x": <inner>, "s": "42"}] took 7.95 s for 381 chars of JSON,
    depth ~24 would be minutes, under a 512 depth cap — odd or hostile
    nested JSON could hang the app/Operator compress. The OUTCOME
    (which plan, or v1) depends only on the array, its fields and the
    options — the simulation always runs at level 0 with no key — so
    it is computed once per array per encode and only the cheap
    rendering repeats. Returning the simulated v1 text instead was
    rejected: its header and indentation are level-0/keyless, and
    re-indenting it into place is exactly the kind of text surgery
    that breaks byte parity on an edge nobody tested. Same decisions,
    same bytes, linear-ish time; the JS port mirrors this."""
    cache = opts._v2_decision_cache
    cache_key = (id(arr), tuple(fields),
                 tuple(v1_fields) if v1_fields is not None else None)
    if cache_key not in cache:
        cache[cache_key] = _outcome_without_qk_leak(
            lambda: _tabular_v2_outcome(arr, fields, v1_fields, opts), opts)
    plan = cache[cache_key]
    if plan is None:
        return None
    return _encode_tabular_array_v2(arr, fields, plan, level, opts, key)


def _encode_json_cell(json_text):
    """A JSON-carrying v2 cell: the JSON text with every quote
    doubled, wrapped in one pair of quotes. The doubling is what the
    row splitter's CSV-style quote rule inverts (a plain
    backslash-escaped cell — the v1 string form — is NOT
    splitter-safe, which is one of the losses v2 exists to fix)."""
    return '"' + json_text.replace('"', '""') + '"'


def _encode_tagged_cell(value, tag):
    if tag == 8:
        # FIX-063 absent: the cell is EMPTY and the tag carries the
        # whole meaning. Empty (not "null", not a sentinel string) is
        # what keeps absent, null and "" three different things in one
        # column, and the decoder refuses a non-empty tag-8 cell, so
        # phantom data cannot hide in an absent slot.
        return ''
    if tag in (1, 2):
        # json.dumps defaults (ensure_ascii, ', ' / ': ' separators)
        # match the JS port's pyJsonDumps(value, sortKeys=false):
        # insertion key order, ASCII-escaped — byte-identical cells.
        return _encode_json_cell(json.dumps(value, ensure_ascii=True))
    if tag in (6, 7):
        return _encode_json_cell(json.dumps(value, ensure_ascii=True))
    # 0 (raw string), 3 (number), 4 (bool), 5 (null) use the ordinary
    # v1 cell forms — tag 0 strings were proven v1-safe by the
    # planner's simulation before the tag was assigned.
    return _encode_primitive_value(value)


def _encode_tabular_array_v2(arr, fields, plan, level, opts, key=None):
    """Encode a uniform-key array of objects in tabular format v2."""
    indent = get_indent(level, opts.indent)

    delimiter_indicator = ''
    if opts.delimiter == TAB:
        delimiter_indicator = '\t'
    elif opts.delimiter == PIPE:
        delimiter_indicator = '|'

    header_fields = COMMA.join(list(fields) + ['@v2'])
    if key is not None:  # 0519: empty key is a key
        header = f'{indent}{_render_key(key, opts, header=True)}[{len(arr)}{delimiter_indicator}]{{' \
                 f'{header_fields}}}{COLON}'
    else:
        header = f'[{len(arr)}{delimiter_indicator}]{{{header_fields}}}{COLON}'

    # Compact separators for the metadata line: it is machine-read
    # only, and one tag per row per tagged column adds up on wide
    # tables. Key order follows the header's field order (dicts keep
    # insertion order), matching the JS port's hand-built line.
    tags_obj = {f: plan[f] for f in fields if f in plan}
    tags_line = '@tags ' + json.dumps(
        tags_obj, ensure_ascii=True, separators=(',', ':'))

    lines = [header, f'{indent}  {tags_line}']
    for row_idx, obj in enumerate(arr):
        row_values = []
        for field in fields:
            value = obj.get(field)
            tags = plan.get(field)
            if tags is None:
                row_values.append(_encode_primitive_value(value))
            else:
                row_values.append(_encode_tagged_cell(value, tags[row_idx]))
        lines.append(f'{indent}  {opts.delimiter.join(row_values)}')

    return NEWLINE.join(lines)


# ---------------------------------------------------------------------------
# FIX-063 (Dec 17, 2026) — heterogeneous/sparse tables: v2 tag 8,
# "absent". A WIRE-FORMAT EXTENSION (one new tag value; no new syntax,
# no version-marker change). the author gave the explicit confirmation
# Dec 17, 2026 20:44 CST ("Ship tag-8 in the next build"), and it
# ships in v1.21 / fix001.4. Kotlin was assessed for that build:
# there is no Kotlin TOON decoder and the stock-v1 Kotlin encoder
# runs only inside its own parity gate, which now carries proven
# tag-8 cases, so it stays unadmitted and this engine does every
# encode -- a Kotlin port is still owed before that encoder is ever
# trusted, not before this format ships. Evidence and prototype:
# audit-evidence/2026-12-17-1304/f-tokencrunch.md.
#
# Why: table eligibility was exact key-set match, so ONE optional
# field in 200 rows (an occasional "error", a missing "city" -- the
# most common real API/log shape there is) threw the whole table into
# list form, repeating every key on every row: 5,479 -> 15,265 chars,
# and minified input went NO-GAIN. Value outliers were already handled
# by v2 tags; shape outliers were not. The fix reuses the v2 machinery
# whole: columns are the UNION of keys in first-seen order (first-seen,
# not sorted, so the header reads like the data and both engines --
# Python dicts and JS Maps both keep insertion order -- choose the
# identical column order), a column with any absent cell is tagged,
# absent is tag 8 with an empty cell, and the decoder omits the key.
#
# Fail-closed contract, the condition this was allowed to land under:
#   * An OLD decoder (tags 0-7) raises unknown_tag on tag 8 -- it
#     refuses the document, it can never misread an absent field as
#     null or anything else. Proven in test_fix063.py against a
#     tags-0-7 decoder, both engines.
#   * Uniform arrays are refused by _sparse_key_fields itself, so
#     every previously-tabular input keeps byte-identical output by
#     construction, not by a gate that could be argued with.
#   * The candidate is simulation-verified with the real decoder
#     before it may win, exactly like FIX-001/049, and it must clear
#     the same 15% economy margin over a lossless list form (a
#     disjoint-keys array, where the union table is mostly empty
#     cells plus tags, correctly stays a list). When the list form is
#     itself LOSSY (colon keys are the live example: the header
#     carries them, a "- a:b: 1" line does not), a proven-lossless
#     table wins without the margin -- the same rule the uniform
#     path has always used, and the pipeline's NO-GAIN gate still
#     decides whether the result is worth writing.
#   * Shapes the empty cell cannot carry decline through that same
#     simulation: a one-column sparse table renders its absent row as
#     a blank line, the decoder refuses a missing tag-8 cell, and the
#     list form stands. No special case is coded for it on purpose --
#     the simulation is the special case, in both engines.
# Known costs, on record: tagged absent columns pay ~2 chars/row in
# @tags (a sparse present-mask could shave this later), an LLM reader
# must consult @tags to tell absent from null (the readability
# question v2 already carries), per-row key ORDER is normalized to
# header order (JSON objects are unordered; strict equality compares
# key sets), and a stray non-object row still disqualifies the array
# (row-level tags are a separate, bigger design).
# ---------------------------------------------------------------------------


def _sparse_key_fields(arr):
    """Union field list when every item is a dict and the key sets
    genuinely DIFFER, else None. Refusing uniform arrays here (rather
    than relying on call order) is what makes FIX-063 incapable of
    moving a uniform byte even if a future caller reorders the
    dispatch. An all-empty-dicts array has no columns to table."""
    if not arr or not all(isinstance(item, dict) for item in arr):
        return None
    fields = []
    seen = set()
    for obj in arr:
        for key in obj:
            if key not in seen:
                seen.add(key)
                fields.append(key)
    if not fields:
        return None
    if all(set(obj.keys()) == seen for obj in arr):
        return None  # uniform: the released paths own this array
    return fields


def _plan_sparse_v2(arr, fields):
    """Per-column tags for a sparse table. A column is tagged when it
    has any absent cell (tag 8 must be recorded somewhere) or when
    the uniform planner would tag it anyway (non-primitive values, a
    string a v1 cell cannot carry); a column present in every row
    with v1-safe primitives keeps its plain v1 cells, so the tags
    line only pays for columns that need it. Always non-empty: a
    sparse array has an absent cell by definition."""
    plan = {}
    for f in fields:
        present = [obj[f] for obj in arr if f in obj]
        if (len(present) != len(arr)
                or any(not is_primitive(v) for v in present)
                or any(isinstance(v, str) and not _v1_string_cell_safe(v)
                       for v in present)):
            plan[f] = [8 if f not in obj else _tag_for_value(obj[f])
                       for obj in arr]
    return plan


def _sparse_v2_outcome(arr, fields, opts):
    """The sparse gatekeeper, mirroring _tabular_v2_outcome's list
    branch: simulate the released list form, simulate the tagged
    union table, and let the table win only when it is proven
    lossless and either the list lost data or the table clears the
    15% margin (characters proxy tokens and @tags tokenize
    expensively -- the golden-corpus lesson recorded there). Code
    points and integer arithmetic, so the JS port rounds identically.
    """
    # Sparse hard guardrail (panel Dec 18, 2026), BEFORE any
    # simulation: the provable lower bound below only runs when the
    # list form is lossless, so a lossy-plain-list monster (probed:
    # 500 disjoint colon keys rendered a 762 KB mostly-empty table)
    # walked straight past it. Width / cells / density caps decline
    # the expensive TABLE only -- never the job: the list form (quoted
    # keys included) or the original always remains, and NO-GAIN
    # still arbitrates. Thresholds are generous over real shapes
    # (20k rows x a handful of columns is untouched; 512 columns or
    # 2M cells is a grid no LLM prompt wants) and are integer-only so
    # the JS port decides identically.
    rows, cols = len(arr), len(fields)
    cells = rows * cols
    present = sum(len(obj) for obj in arr)
    if (cols > 512 or cells > 2_000_000
            or (cells > 100_000 and present * 10 < cells)):
        return None
    _qk = opts._qk_used
    v1_text = _encode_list_array(arr, 0, opts, key=None)
    try:
        v1_lossless = _strict_equal(_simulated_decode(v1_text, opts, _qk), arr)
    except Exception:
        v1_lossless = False
    if v1_lossless:
        # Cheap PROVABLE lower bound before planning or rendering: a
        # disjoint-keys monster (hundreds of union columns, mostly
        # absent) must not cost a tags array and an empty-cell grid
        # the size of rows x columns just to lose the economy gate.
        # Every row line carries its 2-space indent and one delimiter
        # between columns; every absent column is tagged, and its tag
        # array alone is one digit per row plus commas. Header, tags
        # keys, newlines and all cell text are omitted, so this can
        # only UNDERSTATE the v2 length -- declining on it preserves
        # the exact gate's decision while bounding the work. Mirrored
        # integer-for-integer in the JS port.
        rows = len(arr)
        present_counts = {f: 0 for f in fields}
        for obj in arr:
            for key in obj:
                present_counts[key] += 1
        absent_columns = sum(
            1 for f in fields if present_counts[f] != rows)
        lower_bound = (rows * (2 + len(fields) - 1)
                       + absent_columns * (2 * rows - 1))
        if lower_bound * 100 > len(v1_text) * 85:
            return None
    plan = _plan_sparse_v2(arr, fields)
    try:
        v2_text = _encode_tabular_array_v2(arr, fields, plan, 0, opts,
                                           key=None)
        v2_lossless = _strict_equal(_decode_for_simulation(v2_text), arr)
    except Exception:
        # A candidate that cannot even render or read back (the blank
        # one-column absent row, an un-JSON-able tagged value) is not
        # a candidate; the released list form and the pipeline gate
        # keep the final say, fail-closed.
        return None
    if not v2_lossless:
        return None
    if not v1_lossless or len(v2_text) * 100 <= len(v1_text) * 85:
        return plan
    return None


def _encode_sparse_v2_decision(arr, fields, level, opts, key):
    """_sparse_v2_outcome, memoized per encode like the uniform
    decision (FIX-053's lesson: the simulation recurses, and a
    decline re-encodes for real, so an unmemoized outcome doubles
    per nesting level), then rendered at this call's level/key. The
    cache key carries "sparse" so it can never collide with a uniform
    decision for the same array object."""
    cache = opts._v2_decision_cache
    cache_key = (id(arr), tuple(fields), 'sparse')
    if cache_key not in cache:
        cache[cache_key] = _outcome_without_qk_leak(
            lambda: _sparse_v2_outcome(arr, fields, opts), opts)
    plan = cache[cache_key]
    if plan is None:
        return None
    return _encode_tabular_array_v2(arr, fields, plan, level, opts, key)
