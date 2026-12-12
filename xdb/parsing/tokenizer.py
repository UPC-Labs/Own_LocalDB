"""Turns a command string into tokens.

Why this exists: the old code split commands on spaces and commas, so a value
like 'Chennai, India' broke INCLUDE. A tokenizer reads quoted strings as one
unit, so commas, spaces and semicolons inside quotes are safe.
"""
import re
from dataclasses import dataclass

from ..errors import XdbError


@dataclass(frozen=True)
class Token:
    kind: str     # WORD, NUMBER, STRING or SYMBOL
    value: object  # the parsed value (number, unquoted string, symbol text)
    text: str     # the original text, used in error messages


_NUMBER = re.compile(r"^-?\d+(\.\d+)?$")
_BARE_STOP = set(" \t\r\n(),;=!<>[]{}:'\"")
_TWO_CHAR_SYMBOLS = {"!=", "<=", ">=", "<>"}
_ONE_CHAR_SYMBOLS = set("(),;=<>[]{}:!")


def _read_string(text, start):
    """Read a quoted string starting at text[start]. Returns (value, next_index).

    A quote can be written twice ('') or escaped (\\') to include it inside.
    """
    quote = text[start]
    i = start + 1
    out = []
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text) and text[i + 1] in (quote, "\\"):
            out.append(text[i + 1])
            i += 2
        elif ch == quote:
            if i + 1 < len(text) and text[i + 1] == quote:
                out.append(quote)
                i += 2
            else:
                return "".join(out), i + 1
        else:
            out.append(ch)
            i += 1
    raise XdbError(f"Unterminated text: the quote opened at position {start + 1} is never closed.")


def tokenize(text):
    tokens = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
        elif ch in "'\"":
            value, end = _read_string(text, i)
            tokens.append(Token("STRING", value, text[i:end]))
            i = end
        elif text[i:i + 2] in _TWO_CHAR_SYMBOLS:
            tokens.append(Token("SYMBOL", text[i:i + 2], text[i:i + 2]))
            i += 2
        elif ch in _ONE_CHAR_SYMBOLS:
            tokens.append(Token("SYMBOL", ch, ch))
            i += 1
        else:
            j = i
            while j < n and text[j] not in _BARE_STOP:
                j += 1
            word = text[i:j]
            if _NUMBER.match(word):
                value = float(word) if "." in word else int(word)
                tokens.append(Token("NUMBER", value, word))
            else:
                tokens.append(Token("WORD", word, word))
            i = j
    return tokens
