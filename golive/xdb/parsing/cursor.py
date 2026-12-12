"""A cursor over a token list, with the helpers every statement parser needs."""
from ..constants import NAME_RE
from ..errors import XdbError
from .nodes import Col, Literal
from .tanglish import canonical


def describe(tok):
    if tok is None:
        return "the end of the command"
    if tok.kind == "STRING":
        return f"the text {tok.text}"
    return f"'{tok.text}'"


class TokenCursor:
    def __init__(self, tokens):
        self.toks = tokens
        self.i = 0
        self.last_was_bare = False

    def peek(self, k=0):
        idx = self.i + k
        return self.toks[idx] if idx < len(self.toks) else None

    def next(self):
        tok = self.peek()
        if tok is None:
            raise XdbError("The command ended too early. Check for a missing value, bracket or keyword.")
        self.i += 1
        return tok

    def at_end(self):
        return self.i >= len(self.toks)

    def is_word(self, *words, k=0):
        tok = self.peek(k)
        return tok is not None and tok.kind == "WORD" and canonical(tok.value) in words

    def accept_word(self, *words):
        if self.is_word(*words):
            return canonical(self.next().value)
        return None

    def expect_word(self, word):
        if not self.accept_word(word):
            raise XdbError(f"Expected {word.upper()} but found {describe(self.peek())}.")

    def is_sym(self, sym, k=0):
        tok = self.peek(k)
        return tok is not None and tok.kind == "SYMBOL" and tok.value == sym

    def accept_sym(self, sym):
        if self.is_sym(sym):
            self.i += 1
            return True
        return False

    def expect_sym(self, sym):
        if not self.accept_sym(sym):
            raise XdbError(f"Expected '{sym}' but found {describe(self.peek())}.")

    def ident(self, what, regex=NAME_RE):
        tok = self.peek()
        if tok is None or tok.kind not in ("WORD", "NUMBER"):
            raise XdbError(f"Expected {what} but found {describe(tok)}.")
        if not regex.match(tok.text):
            raise XdbError(f"'{tok.text}' is not a valid name. Use letters, numbers and underscores only.")
        self.i += 1
        return tok.text

    def literal(self):
        tok = self.next()
        self.last_was_bare = False
        if tok.kind == "NUMBER":
            return Literal("number", tok.text, tok.value)
        if tok.kind == "STRING":
            return Literal("string", tok.value, tok.value)
        if tok.kind == "WORD":
            low = tok.value.lower()
            if low == "null":
                return Literal("null", "null", None)
            if low in ("true", "false"):
                return Literal("bool", tok.value, low == "true")
            self.last_was_bare = True
            return Literal("bare", tok.value, tok.value)
        raise XdbError(f"Expected a value but found {describe(tok)}.")

    def column_ref(self, what="a column name"):
        """A column, optionally written as table.column."""
        tok = self.peek()
        if tok is None or tok.kind not in ("WORD", "NUMBER"):
            raise XdbError(f"Expected {what} but found {describe(tok)}.")
        parts = tok.text.split(".")
        if len(parts) > 2 or not all(NAME_RE.match(p) for p in parts):
            raise XdbError(f"'{tok.text}' is not a valid name. Use letters, numbers and underscores only.")
        self.i += 1
        return Col(parts[1], parts[0]) if len(parts) == 2 else Col(parts[0])

    def finish(self):
        """Raise a helpful error if anything is left over after a statement."""
        if self.at_end():
            return
        msg = f"Unexpected {describe(self.peek())}."
        if self.last_was_bare:
            msg += " If it is part of a text value, put the whole value in quotes, e.g. name = 'Ram Kumar'."
        raise XdbError(msg)
