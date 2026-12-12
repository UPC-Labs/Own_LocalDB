"""Parses NoSQL document literals such as [{name: 'Ram', age: 20}, ...]."""
from ..errors import XdbError
from .cursor import describe


def parse_documents(c):
    """Accepts [ {...}, {...} ] or a single {...}. Returns a list of dicts."""
    if c.accept_sym("["):
        docs = []
        if c.accept_sym("]"):
            return docs
        while True:
            docs.append(_object(c))
            if c.accept_sym(","):
                if c.accept_sym("]"):
                    break
                continue
            c.expect_sym("]")
            break
        return docs
    return [_object(c)]


def _object(c):
    c.expect_sym("{")
    obj = {}
    if c.accept_sym("}"):
        return obj
    while True:
        ktok = c.next()
        if ktok.kind not in ("WORD", "STRING", "NUMBER"):
            raise XdbError(f"Expected a field name but found {describe(ktok)}.")
        key = ktok.value if ktok.kind != "NUMBER" else ktok.text
        if key in obj:
            raise XdbError(f"Error: Duplicate key '{key}' found within a JSON object.")
        c.expect_sym(":")
        obj[key] = _value(c)
        if c.accept_sym(","):
            if c.accept_sym("}"):
                break
            continue
        c.expect_sym("}")
        break
    return obj


def _array(c):
    c.expect_sym("[")
    items = []
    if c.accept_sym("]"):
        return items
    while True:
        items.append(_value(c))
        if c.accept_sym(","):
            if c.accept_sym("]"):
                break
            continue
        c.expect_sym("]")
        break
    return items


def _value(c):
    if c.is_sym("{"):
        return _object(c)
    if c.is_sym("["):
        return _array(c)
    return c.literal().json_value()
