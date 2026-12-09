"""Lexical analysis for ASC v0.2 (sections 4.2–4.6 and Appendix C.1)."""

import re
from typing import NamedTuple


class Token(NamedTuple):
    kind: str
    value: int | float | str
    pos: int


KEYWORDS = frozenset("""
    allocate any associate defint deflog defreal defstr do downto during
    else elsenany end endany endallocate endfor endfunction endget endif
    endifany endloop endnext endprocedure endsetscope endstack endwhile
    for from function get if ifany in index loop main nany next parallel
    procedure release return returns scalar setscope stack stop then to
    until var while with
""".split())

# Longer operators must precede their single-character prefixes.
OPERATORS = {
    "<=": "LE", ">=": "GE", "==": "EQ", "!=": "NE",
    "&&": "LOGICAL_AND", "||": "LOGICAL_OR", "^^": "LOGICAL_XOR",
    "=": "ASSIGN", "<": "LT", ">": "GT", "!": "LOGICAL_NOT",
    "+": "PLUS", "-": "MINUS", "*": "MUL", "/": "DIV", "%": "MOD",
    "~": "BITWISE_NOT", "&": "BITWISE_AND", "|": "BITWISE_OR", "^": "BITWISE_XOR",
    "(": "LPAREN", ")": "RPAREN", "[": "LBRACKET", "]": "RBRACKET",
    ",": "COMMA", ";": "SEMICOLON", "$": "DOLLAR",
}

EXPONENT = r"[eE][+-]?[0-9]+"
TOKEN_PATTERN = re.compile("|".join((
    r"(?P<SPACE>[ \t\f\r\n]+)",
    r"(?P<IDENT>[A-Za-z][A-Za-z0-9_]*)",
    rf"(?P<REAL>(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:{EXPONENT})?|[0-9]+{EXPONENT})",
    r"(?P<INT>0b[01]+|0o[0-7]+|0x[0-9A-Fa-f]+|[0-9]+)",
    "(?P<OPERATOR>" + "|".join(map(re.escape, OPERATORS)) + ")",
)))
NUMBER_SUFFIX = re.compile(r"[A-Za-z0-9_]")
UNICODE_ESCAPE = re.compile(r"\{([0-9A-Fa-f]{1,6})\}")
COMMENT_DELIMITER = re.compile(r"/\*|\*/")
SURROGATE = re.compile(r"[\ud800-\udfff]")
SIMPLE_ESCAPES = {'"': '"', "\\": "\\", "n": "\n", "r": "\r", "t": "\t", "0": "\0"}


def _skip_comment(source: str, start: int) -> int:
    depth = 1
    for delimiter in COMMENT_DELIMITER.finditer(source, start + 2):
        depth += 1 if delimiter.group() == "/*" else -1
        if depth == 0:
            return delimiter.end()
    raise SyntaxError(f"Unterminated comment at index {start}")


def _read_string(source: str, start: int) -> tuple[str, int]:
    characters: list[str] = []
    index = start + 1
    while index < len(source):
        character = source[index]
        index += 1
        if character == '"':
            return "".join(characters), index
        if character in "\r\n":
            raise SyntaxError(f"Line break in string literal at index {index - 1}")
        if character != "\\":
            characters.append(character)
            continue

        escape_pos = index - 1
        escape = source[index:index + 1]
        index += 1
        if escape in SIMPLE_ESCAPES:
            characters.append(SIMPLE_ESCAPES[escape])
        elif escape == "u":
            match = UNICODE_ESCAPE.match(source, index)
            if match is None:
                raise SyntaxError(f"Malformed Unicode escape at index {escape_pos}")
            codepoint = int(match[1], 16)
            if codepoint > 0x10FFFF or 0xD800 <= codepoint <= 0xDFFF:
                raise SyntaxError(f"Invalid Unicode scalar escape at index {escape_pos}")
            characters.append(chr(codepoint))
            index = match.end()
        else:
            raise SyntaxError(f"Invalid string escape at index {escape_pos}")

    raise SyntaxError(f"Unterminated string literal at index {start}")


def tokenize(code: str | bytes) -> list[Token]:
    """Return tokens with zero-based character offsets in the decoded source."""
    if isinstance(code, bytes):
        try:
            code = code.decode("utf-8")
        except UnicodeDecodeError as error:
            raise SyntaxError(f"Invalid UTF-8 at byte offset {error.start}") from None
    surrogate = SURROGATE.search(code)
    if surrogate is not None:
        raise SyntaxError(f"Invalid Unicode scalar at index {surrogate.start()}")

    tokens: list[Token] = []
    index = 0
    while index < len(code):
        start = index
        if code.startswith("/*", start):
            index = _skip_comment(code, start)
            continue
        if code[start] == '"':
            value, index = _read_string(code, start)
            tokens.append(Token("STRING", value, start))
            continue

        match = TOKEN_PATTERN.match(code, start)
        if match is None:
            raise SyntaxError(f"Unexpected character {code[start]!r} at index {start}")
        spelling = match.group()
        kind = match.lastgroup
        assert kind is not None
        index = match.end()
        if kind == "SPACE":
            continue

        value: int | float | str = spelling
        if kind == "IDENT" and spelling in KEYWORDS:
            kind = spelling.upper()
        elif kind == "OPERATOR":
            kind = OPERATORS[spelling]
        elif kind in ("INT", "REAL"):
            if NUMBER_SUFFIX.match(code, index):
                raise SyntaxError(f"Malformed numeric literal at index {start}")
            if kind == "REAL":
                value = float(spelling)
            else:
                base = {"0b": 2, "0o": 8, "0x": 16}.get(spelling[:2], 10)
                if base == 10 and len(spelling) > 1 and spelling.startswith("0"):
                    raise SyntaxError(f"Leading zero in decimal integer at index {start}")
                try:
                    value = int(spelling, base)
                except ValueError:
                    raise SyntaxError(f"Integer literal out of range at index {start}") from None
                # The parser applies the sign. This magnitude is valid only with minus.
                if value > 1 << 63:
                    raise SyntaxError(f"Integer literal out of range at index {start}")

        tokens.append(Token(kind, value, start))

    return tokens
