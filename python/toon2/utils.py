"""Utility functions for the TOON library.

TokenCrunch note (FIX-001, engine v1.19): vendored Toonify 1.6.0.
Several helpers here are exactly the v1 dialect quirks the FIX-001
planner in encoder.py simulates against (needs_quoting /
escape_string define what a v1 cell can carry), so their edge cases
are load-bearing for v2's trigger, not trivia.

FIX-049 / FIX-051 (Dec 17, 2026): needs_quoting now also quotes
strings the DECODER would read back as numbers ("42", "01", "+1",
"1e999", "1.", "1_000" — the common string-ID shape that used to
lose TOON entirely) and strings carrying CR or other control
characters, and escape_string writes controls other than \\n/\\t/\\r
as \\uXXXX (which unescape_string now reads). Why this is safe
rather than a casual format change: quoted strings were already
in the dialect and both decoders (this one and The Operator's
toon.mjs) already read them, so no new wire form is introduced
for numeric strings; the only new escape is \\uXXXX, the JSON
spelling, emitted solely for controls that previously went out
raw (raw CR then failed the app's written-bytes verification,
raw NULs landed in output files). An old decoder meeting \\uXXXX
keeps the backslash (its unknown-escape rule), so it decodes to
different data and a verifying pipeline refuses it — fail
closed, never silently wrong. The JS port carries the identical
rules; the two are gated byte-for-byte.
"""
import re
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Optional
from datetime import datetime, date
from .constants import (
    QUOTE, BACKSLASH, NEWLINE, COMMA, TAB, PIPE,
    TRUE_LITERAL, FALSE_LITERAL, NULL_LITERAL,
    SPACE, COLON
)

# FIX-049: the exact set of strings this dialect's decoder reads back
# as a NUMBER (utils.parse_number: int() when there is no '.'/'e',
# float() otherwise), spelled as one shared grammar instead of by
# calling float() here. Three reasons for a grammar over a probe:
# (1) float() also accepts 'nan'/'inf'/'infinity', but parse_number
# does NOT turn those into numbers (they have no '.'/'e', int()
# raises, the string comes back) — quoting them would change bytes
# for inputs that already round-tripped; (2) the JavaScript port
# cannot call Python's float(), so a probe here and a regex there
# would drift — both sides carry THIS grammar character for
# character (JS \\p{Nd} is Python \\d, so Unicode decimal digits,
# which Python's int()/float() accept, quote on both sides);
# (3) the grammar covers the shapes a casual regex misses and the
# decoder really does convert: '1.', '1.e3', '.5', '+1', '01',
# '1_000' (single underscores between digits), '1e999'.
# Surrounding whitespace is not in the grammar because needs_quoting
# has already returned True for edge whitespace before this is
# consulted.
_NUMERIC_STRING_RE = re.compile(
    r'[+-]?(?:\d(?:_?\d)*(?:\.(?:\d(?:_?\d)*)?)?|\.\d(?:_?\d)*)'
    r'(?:[eE][+-]?\d(?:_?\d)*)?'
)


def is_control_char(char: str) -> bool:
    """True for C0 controls, DEL, and C1 controls (FIX-051).

    The range is deliberately wider than "what breaks a line"
    (\\n/\\r): raw NUL and friends in a compressed text file are
    hostile to every downstream reader (editors, token counters,
    LLM ingestion) even when this decoder happens to survive them,
    and C1 \\x85 is whitespace to Python's str.strip() but not to
    JavaScript's trim() — quoting the whole C0/DEL/C1 set on both
    sides also closes that parity gap instead of documenting it.
    """
    code = ord(char)
    return code < 0x20 or 0x7F <= code <= 0x9F


# ---------------------------------------------------------------------------
# FIX-070 (Dec 17, 2026) — byte-identical encode speedup. Profiling
# (audit-evidence/2026-12-17-1504) showed the uniform table, the
# app's best case, encoding ~7x slower than a messy one, because the
# simulation doctrine interrogates every string three times (plan,
# simulated render, real render) and needs_quoting itself made ~15
# passes per string (strip copy, lower() copy, 11 full `in` scans, a
# per-character Python control loop). Two changes, neither of which
# may move a byte -- test_fix070.py pins that with before-patch hashes
# over the golden corpus, the 67 fixtures and a seeded fuzz corpus,
# plus a direct equivalence proof against the old algorithm:
#   (a) needs_quoting is one compiled-regex scan for specials+controls,
#       edge-whitespace by isspace() on the two edge characters
#       (str.strip() removes exactly the isspace() set, so "an edge is
#       whitespace" and "value != value.strip()" are the same test
#       without the copy), and lower() only for lengths that can BE a
#       literal (lowercasing never contracts a string, so nothing
#       longer than "false" can lower to it).
#   (b) the two pure string helpers (needs_quoting here, the encoder's
#       v1-cell simulation) are memoized for the duration of ONE
#       encode() call, so the three interrogations become one.
#
# Why per-encode rather than functools.lru_cache: a module-level cache
# would retain the user's strings across files in a long-lived worker
# (a privacy/memory smell for zero benefit -- the repeats FIX-070
# removes all happen inside one encode), and a ContextVar also keeps
# concurrent encodes in threads/tasks from sharing state. Why bounded
# and length-capped even so: a hostile or merely huge document must
# not turn the cache into a second copy of itself; past the cap the
# helpers simply compute, exactly as before the fix, and strings over
# 256 chars are never stored (the regex already answers them in one
# native scan, and they are the ones worth not retaining). What is
# NEVER cached, on purpose: _encode_primitive_value -- True == 1 ==
# 1.0 hash-collide in Python, so a value-keyed cache there would swap
# rendered types. Only str -> bool helpers ride this machinery.
# ---------------------------------------------------------------------------

_STRING_CACHES = ContextVar("toon2_string_caches", default=None)
_STRING_CACHE_MAX_ENTRIES = 262144
_STRING_CACHE_MAX_LEN = 256
# Cache slots, named so the encoder does not carry a magic index.
CACHE_NEEDS_QUOTING = 0
CACHE_V1_CELL_SAFE = 1


@contextmanager
def encode_string_caches():
    """Establish the FIX-070 string-helper caches for one encode().

    Re-entrant by design: a nested encode() (none in this engine
    today, but the simulation doctrine makes one plausible) shares
    the outer caches -- the helpers are pure functions of the string,
    so sharing can never serve a stale answer, while resetting
    mid-encode would just throw the win away. The caches die with
    the outermost call; nothing user-shaped outlives the document.
    """
    if _STRING_CACHES.get() is not None:
        yield
        return
    token = _STRING_CACHES.set(({}, {}))
    try:
        yield
    finally:
        _STRING_CACHES.reset(token)


def cached_string_result(slot, value, compute):
    """One bounded per-encode memo lookup for a pure str -> bool helper.

    Outside an encode() (direct calls, tests) there is no cache and
    the helper just computes -- correctness never depends on the
    cache existing. A full cache stops ADMITTING rather than evicting:
    the encode phases walk the same strings in the same order, so the
    entries admitted first are the ones re-asked first, and eviction
    churn on a huge table would cost more than it saves.
    """
    caches = _STRING_CACHES.get()
    if caches is None or len(value) > _STRING_CACHE_MAX_LEN:
        return compute(value)
    cache = caches[slot]
    result = cache.get(value)
    if result is not None:
        return result
    result = compute(value)
    if len(cache) < _STRING_CACHE_MAX_ENTRIES:
        cache[value] = result
    return result


# FIX-070: the stock special set (comma, colon, quote, pipe, backslash,
# brackets, braces) plus every control is_control_char names -- C0
# (which already contains newline and tab), DEL and C1 -- as ONE
# character class, so one native scan replaces 11 `in` scans and a
# per-character Python loop. The class must stay the exact union of
# the two old tests; test_fix070.py sweeps every codepoint 0x0-0x2FFF
# (plus FEFF/FFFE/astral) in three positions against the old algorithm
# so an edit here that drops a character fails a test, not a user.
_QUOTING_SPECIAL_RE = re.compile(r'[,:"|\\\[\]{}\x00-\x1f\x7f-\x9f]')
# Controls alone, for escape_string's fast path (FIX-070).
_CONTROL_RE = re.compile(r'[\x00-\x1f\x7f-\x9f]')


def needs_quoting(value: str) -> bool:
    """
    Check if a string value needs to be quoted.

    Quoting is needed when:
    - Value contains special characters (comma, colon, newline, quotes)
    - Value has leading or trailing whitespace
    - Value looks like a boolean or null literal
    - Value is empty

    Args:
        value: String to check

    Returns:
        True if quoting is needed, False otherwise
    """
    # FIX-070: memoized per encode (see the section header); the rules
    # themselves live in _needs_quoting_uncached, unchanged in meaning.
    return cached_string_result(
        CACHE_NEEDS_QUOTING, value, _needs_quoting_uncached)


def _needs_quoting_uncached(value: str) -> bool:
    if not value:
        return True

    # Leading/trailing whitespace. FIX-070: isspace() on the edges
    # instead of comparing against a strip() copy -- strip() removes
    # exactly the isspace() set, so the tests are identical and this
    # one copies nothing (a 2 MB clean string used to pay for copies
    # and ~15 scans; it now pays one regex scan).
    if value[0].isspace() or value[-1].isspace():
        return True

    # FIX-053 (Dec 17, 2026): U+FEFF at an edge. Python strip() does
    # not remove it, JavaScript trim() does — so this encoder emitted
    # 'a: \ufeffx' bare, its own gate passed, and the JS decoder
    # silently read "x" (and raised outright on a FEFF table). The
    # header code already carried the strip/trim union; values were
    # the gap. Quoting is the whole fix: a quoted FEFF is inside the
    # quotes where neither decoder trims, and the JS encoder already
    # quoted it, so the engines now choose identical bytes. Interior
    # FEFF is untouched — no decoder trims there.
    if value[0] == '\ufeff' or value[-1] == '\ufeff':
        return True

    # A literal lookalike. FIX-070: lower() only when the length can
    # be one ("true"/"null" 4, "false" 5; lowercasing never contracts
    # a string, so a longer value cannot lower into the set) instead
    # of copying every string in the document to find out.
    if len(value) <= 5 and value.lower() in (
            TRUE_LITERAL, FALSE_LITERAL, NULL_LITERAL):
        return True

    # Special characters and controls in one scan (FIX-070). The
    # control half is FIX-051: the stock set had \n and \t but not
    # \r, so "a\rb" went out raw — the in-memory round-trip passed,
    # then the app's text-mode read-back translated the CR and the
    # written-bytes gate failed the whole file (FAILED-VERIFY-TOON),
    # with the recorded SHA describing translated bytes. escape_string
    # already knew \r; it was simply never reached because nothing
    # asked for quoting.
    if _QUOTING_SPECIAL_RE.search(value):
        return True

    # FIX-049: a string the decoder would read back as a number must
    # be quoted, or its type is lost ("42" the string ID decoded as
    # 42 and the pipeline discarded TOON for the whole document).
    # The stock code probed float() here and returned False on BOTH
    # paths — dead code that left numeric strings bare. Quoting them
    # does not disturb the FIX-001 v2 trigger: a tabular cell is run
    # through the CSV-style row splitter, which strips the quotes
    # again, so encoder.py's _v1_string_cell_safe simulation still
    # (correctly) routes numeric-string columns to tagged v2 cells,
    # and inputs that already round-tripped keep identical bytes
    # because no string that round-tripped bare matches this grammar.
    if _NUMERIC_STRING_RE.fullmatch(value):
        return True

    return False

def escape_string(value: str) -> str:
    """
    Escape special characters in a string for TOON encoding.
    
    Args:
        value: String to escape
        
    Returns:
        Escaped string
    """
    # Escape backslashes first
    value = value.replace(BACKSLASH, BACKSLASH + BACKSLASH)
    # Escape quotes
    value = value.replace(QUOTE, BACKSLASH + QUOTE)
    # Escape newlines
    value = value.replace(NEWLINE, BACKSLASH + 'n')
    # Escape tabs
    value = value.replace('\t', BACKSLASH + 't')
    # Escape carriage returns
    value = value.replace('\r', BACKSLASH + 'r')
    # FIX-051: any control still present (\n/\t/\r are gone by now)
    # becomes \uXXXX, the JSON spelling — never a raw byte in the
    # output. This runs LAST on purpose: the backslashes introduced
    # above must not be re-examined, and a literal backslash-u in the
    # input was already doubled to \\u by the first replacement, so
    # the decoder's sequential unescape can tell the two apart
    # (\\ -> \, then uXXXX is plain text; \uXXXX is one control).
    # FIX-070: one native scan first -- almost every quoted string has
    # no control left at this point, and the per-character Python
    # rewrite below was the whole cost of quoting a long string. The
    # rewrite itself is unchanged, so bytes cannot move.
    if not _CONTROL_RE.search(value):
        return value
    return ''.join(
        f'\\u{ord(char):04x}' if is_control_char(char) else char
        for char in value
    )


def unescape_string(value: str) -> str:
    """
    Unescape special characters in a TOON string.
    
    Args:
        value: Escaped string
        
    Returns:
        Unescaped string
    """
    result = []
    i = 0
    while i < len(value):
        if value[i] == BACKSLASH and i + 1 < len(value):
            next_char = value[i + 1]
            if next_char == 'n':
                result.append(NEWLINE)
                i += 2
            elif next_char == 't':
                result.append('\t')
                i += 2
            elif next_char == 'r':
                result.append('\r')
                i += 2
            elif next_char == QUOTE:
                result.append(QUOTE)
                i += 2
            elif next_char == BACKSLASH:
                result.append(BACKSLASH)
                i += 2
            elif next_char == 'u' and re.fullmatch(
                    r'[0-9a-fA-F]{4}', value[i + 2:i + 6] or ''):
                # FIX-051: the \uXXXX escape_string writes for
                # controls. Only a well-formed four-hex-digit form
                # is consumed; a truncated or non-hex \u falls to
                # the unknown-escape branch below and keeps its
                # backslash, so hand-written text is never eaten.
                code = int(value[i + 2:i + 6], 16)
                # 0470-0001: an escaped surrogate PAIR is one astral
                # character (JS reads it so); Python kept two lone
                # halves and refused. Combine only a well-formed
                # high+low escape pair; lone halves stay lone and
                # the tree validator still refuses them by name.
                nxt = value[i + 6:i + 12]
                if (0xD800 <= code <= 0xDBFF and len(nxt) == 6
                        and nxt[:2] == '\\u'
                        and re.fullmatch(r'[0-9a-fA-F]{4}', nxt[2:])
                        and 0xDC00 <= int(nxt[2:], 16) <= 0xDFFF):
                    code = 0x10000 + ((code - 0xD800) << 10) + int(nxt[2:], 16) - 0xDC00
                    i += 6
                result.append(chr(code))
                i += 6
            else:
                # Unknown escape: keep the backslash itself and let the
                # next character be processed normally on the next pass,
                # rather than dropping either character — unescaping
                # must never silently eat input characters.
                result.append(value[i])
                i += 1
        else:
            result.append(value[i])
            i += 1
    return ''.join(result)


def quote_string(value: str) -> str:
    """
    Quote and escape a string for TOON encoding.
    
    Args:
        value: String to quote
        
    Returns:
        Quoted and escaped string
    """
    escaped = escape_string(value)
    return f'{QUOTE}{escaped}{QUOTE}'


def is_primitive(value: Any) -> bool:
    """
    Check if a value is a primitive type (str, int, float, bool, None, datetime, date).

    Args:
        value: Value to check

    Returns:
        True if primitive, False otherwise
    """
    return isinstance(value, (str, int, float, bool, type(None), datetime, date))


def is_array_of_objects(value: Any) -> bool:
    """
    Check if a value is an array of objects (list of dicts).
    
    Args:
        value: Value to check
        
    Returns:
        True if array of objects, False otherwise
    """
    if not isinstance(value, list) or not value:
        return False
    return all(isinstance(item, dict) for item in value)


def is_uniform_array_of_objects(value: list) -> Optional[list]:
    """
    Check if an array contains objects with identical primitive-only fields.
    
    This function determines if an array of objects can use the compact tabular format.
    Tabular format is only used when ALL fields in ALL objects are primitive types.
    If any object contains non-primitive fields (arrays, nested objects), the function
    returns None, and the encoder will use list array format instead to preserve all data.
    
    Args:
        value: Array to check
        
    Returns:
        List of field names if uniform and all primitive, None otherwise
    """
    if not value or not all(isinstance(item, dict) for item in value):
        return None
    
    # Get all fields from first object and check if they're primitive
    first_obj = value[0]
    fields = []
    
    for key, val in first_obj.items():
        if not is_primitive(val):
            # Object contains non-primitive field (array or nested object)
            # Cannot use tabular format - must use list format to preserve all data
            return None
        fields.append(key)
    
    if not fields:
        return None
    
    # Check all objects have the exact same fields, all primitive
    for obj in value[1:]:
        # Check that this object has exactly the same fields
        if set(obj.keys()) != set(fields):
            return None
        
        # Check that all values in this object are primitive
        for key, val in obj.items():
            if not is_primitive(val):
                # Found non-primitive field - cannot use tabular format
                return None
    
    return fields


def get_indent(level: int, indent_size: int = 2) -> str:
    """
    Get indentation string for a given level.
    
    Args:
        level: Indentation level
        indent_size: Number of spaces per level
        
    Returns:
        Indentation string
    """
    return SPACE * (level * indent_size)


def parse_number(value: str) -> Any:
    """
    Parse a string as a number (int or float).
    
    Args:
        value: String to parse
        
    Returns:
        Parsed number or original string if not a number
    """
    try:
        # Try integer first: a bare "42" must come back as the int 42,
        # not 42.0 — trying float first would drift every integer in a
        # decoded document to a float (the type drift strict gates
        # downstream exist to catch, so the parser must not create it).
        if '.' not in value and 'e' not in value.lower():
            return int(value)
        # Try float
        number = float(value)
    except ValueError:
        return value
    # 0468-0001: bare 1e999 decoded to inf, restore emitted invalid
    # JSON Infinity, re-encode silently null. The own encoder never
    # writes it (non-finite input is refused at admission), so a
    # non-finite bare literal is corruption, refused by name.
    import math
    if not math.isfinite(number):
        raise ValueError('non_finite detail=bare number overflows to infinity')
    return number


def parse_literal(value: str) -> Any:
    """
    Parse a string as a boolean, null, or number literal.

    Args:
        value: String to parse

    Returns:
        Parsed value or original string if not a literal
    """
    lower_value = value.lower()
    if lower_value == TRUE_LITERAL:
        return True
    elif lower_value == FALSE_LITERAL:
        return False
    elif lower_value == NULL_LITERAL:
        return None
    else:
        return parse_number(value)


def format_float(value: float) -> str:
    """
    Format a float without unnecessary scientific notation.

    Suppresses scientific notation for numbers in a reasonable range,
    making the output more human-readable.

    Args:
        value: Float value to format

    Returns:
        Formatted string representation
    """
    if value == 0:
        # Panel Dec 18, 2026: -0.0 is data, not a spelling of 0.
        # Both shipped decoders already read '-0.0' back as a float
        # with the sign bit set (probed before this change), so this
        # needs no new syntax and breaks no old reader -- the old
        # '0' was the silent loss, and equality is now sign-aware
        # so any other path that drops the sign fails its gate.
        import math
        return '-0.0' if math.copysign(1.0, value) < 0 else '0'

    # Check if value would use scientific notation
    str_repr = str(value)
    if 'e' not in str_repr.lower():
        # Already in decimal format, but strip unnecessary trailing zeros
        if '.' in str_repr:
            return str_repr.rstrip('0').rstrip('.')
        return str_repr

    abs_val = abs(value)

    # Only suppress scientific notation for reasonable ranges
    # Keep scientific notation for very large or very small numbers
    if abs_val < 1e-100 or abs_val >= 1e100:
        return str_repr

    # Format with fixed-point notation
    # Use enough precision to preserve the value
    if abs_val >= 1:
        # For numbers >= 1, use minimal decimal places
        formatted = f'{value:.10f}'
    else:
        # For numbers < 1, use more precision
        formatted = f'{value:.15f}'

    # Strip trailing zeros and unnecessary decimal point
    formatted = formatted.rstrip('0').rstrip('.')

    # FIX-053 (Dec 17, 2026), paired with the JS formatFloat: fixed
    # point only when it ROUND-TRIPS. :.15f cannot carry a small float
    # (200/200 random mantissas lossy at every exponent 1e-100..1e-5;
    # 1e-100 rendered "0"), so one probability like 1.23e-7 made the
    # pipeline gate discard TOON for the whole document — fail-closed,
    # but a whole class of real data (probabilities, measurements,
    # lat/long deltas) got no compression at all. str(value) is
    # shortest-round-trip by construction and both decoders read
    # scientific notation, so keeping the repr when fixed point loses
    # data is not a format change. Values whose fixed form was exact
    # keep identical bytes; only previously-lossy ones change, which
    # is why the golden corpus can stay byte-identical.
    return formatted if float(formatted) == value else str_repr


# ---------------------------------------------------------------------------
# Panel guardrails (Dec 18, 2026): one explicit nesting cap and one
# lone-surrogate refusal, shared by encode and decode.
#
# Why 200 (root = 1, a leaf counts, matching app_engine.measure_depth):
# every golden/fixture/legitimate document in the records is under 50
# (the deepest deliberate tests are 40), both engines round-trip 200
# cleanly with stack to spare, and Python's encoder died with a raw
# RecursionError around 400 -- an engine error leaking as a verdict.
# 200 is therefore measured headroom over real data, not a seat's
# round number adopted blindly, and it is an APPLICATION cap: the
# recursion limit is never raised, because a deeper stack on a phone
# worker is a crash risk, not a feature.
# Lone surrogates: JSON text can spell "\ud800", Python keeps it, and
# the UTF-8 write then crashes (JS TextEncoder would silently
# substitute U+FFFD -- worse). Refusing by name here means no engine
# can emit, or accept back, a value UTF-8 cannot carry. Proper pairs
# are one astral code point in Python and never trip this.
# ---------------------------------------------------------------------------
TOON_MAX_DEPTH = 200


def validate_toon_tree(data) -> None:
    """Iterative (the check itself must survive hostile nesting)
    depth + surrogate validation. Raises ValueError naming the class;
    callers turn that into their clean refusal, never a traceback."""
    stack = [(data, 1)]
    while stack:
        node, depth = stack.pop()
        if depth > TOON_MAX_DEPTH:
            raise ValueError(
                f"too_deep detail=nesting exceeds the {TOON_MAX_DEPTH}-level "
                f"application cap")
        if isinstance(node, str):
            if any(0xD800 <= ord(c) <= 0xDFFF for c in node):
                raise ValueError(
                    "lone_surrogate detail=a string carries an unpaired "
                    "surrogate, which UTF-8 cannot represent")
        elif isinstance(node, dict):
            for k, v in node.items():
                stack.append((k, depth))      # a key is not a level
                stack.append((v, depth + 1))
        elif isinstance(node, (list, tuple)):
            stack.extend((v, depth + 1) for v in node)
