"""Text in, Command objects out."""
from .statements import StatementParser
from .tokenizer import tokenize


def parse_script(text, mode):
    """Parse one or more ';'-separated statements. Returns a list of Commands."""
    statements, current = [], []
    for tok in tokenize(text):
        if tok.kind == "SYMBOL" and tok.value == ";":
            if current:
                statements.append(current)
            current = []
        else:
            current.append(tok)
    if current:
        statements.append(current)
    return [StatementParser(chunk, mode).parse() for chunk in statements]


__all__ = ["parse_script"]
