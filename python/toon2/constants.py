"""Constants used throughout the TOON library.

TokenCrunch note (FIX-001, engine v1.19): this file is the vendored
Toonify 1.6.0 original, deliberately UNCHANGED. The v2 extension needs
no new shared constants — its version marker is a header token parsed
in decoder.py and its type tags are plain integers defined at the
encoder/decoder sites — so keeping this file byte-identical to
upstream keeps the vendored copy auditable against the stock package
(the fail-safe reference) and confines the FIX-001 diff to the two
files that actually implement it.
"""

# Delimiters
COMMA = ','
TAB = '\t'
PIPE = '|'
DEFAULT_DELIMITER = COMMA

# Special characters
COLON = ':'
QUOTE = '"'
BACKSLASH = '\\'
NEWLINE = '\n'
SPACE = ' '
LEFT_BRACKET = '['
RIGHT_BRACKET = ']'
LEFT_BRACE = '{'
RIGHT_BRACE = '}'

# Literals
TRUE_LITERAL = 'true'
FALSE_LITERAL = 'false'
NULL_LITERAL = 'null'

# Default options
DEFAULT_INDENT = 2
DEFAULT_KEY_FOLDING = 'off'
DEFAULT_EXPAND_PATHS = 'off'
DEFAULT_STRICT = True

# Key folding modes
KEY_FOLDING_OFF = 'off'
KEY_FOLDING_SAFE = 'safe'

# Path expansion modes
EXPAND_PATHS_OFF = 'off'
EXPAND_PATHS_SAFE = 'safe'

# Special delimiter names
DELIMITER_TAB = 'tab'
DELIMITER_PIPE = 'pipe'
DELIMITER_COMMA = 'comma'
