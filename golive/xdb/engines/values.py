"""How values compare, match and add up. Follows SQLite's rules so results agree.

  * NULL is "unknown": comparing anything with NULL gives unknown, and WHERE drops it.
  * numbers sort before text; NULL sorts first in ASC order and last in DESC order.
  * LIKE ignores upper/lower case for English letters; % is any text, _ is one character.
"""
import json
import math
import re
import string
from functools import lru_cache

from ..datatypes import MISSING
from ..errors import XdbError


def norm(v):
    return None if v is MISSING else v


def cmp_key(v):
    """A sortable key for one non-NULL value."""
    if isinstance(v, bool):
        return (0, int(v))
    if isinstance(v, (int, float)):
        return (0, v)
    if isinstance(v, str):
        return (1, v)
    return (2, json.dumps(v, sort_keys=True, default=str))


def sort_key(v):
    return (v is not None, cmp_key(v) if v is not None else (0, 0))


def hashable(v):
    return json.dumps(v, sort_keys=True, default=str) if isinstance(v, (dict, list)) else v


def equal(a, b, relaxed):
    if cmp_key(a) == cmp_key(b):
        return True
    return relaxed and str(a) == str(b)   # NoSQL: age = '20' matches 20


_ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


@lru_cache(maxsize=256)
def _like_regex(pattern):
    out = []
    for ch in pattern.translate(_ASCII_LOWER):
        out.append(".*" if ch == "%" else "." if ch == "_" else re.escape(ch))
    return re.compile("".join(out), re.DOTALL)


def like(value, pattern):
    if value is None or pattern is None:
        return None
    return _like_regex(str(pattern)).fullmatch(str(value).translate(_ASCII_LOWER)) is not None


def compare(op, a, b, relaxed):
    """Returns True, False or None (unknown)."""
    if a is None or b is None:
        return None
    if op == "like":
        return like(a, b)
    if op == "=":
        return equal(a, b, relaxed)
    if op == "!=":
        return not equal(a, b, relaxed)
    ka, kb = cmp_key(a), cmp_key(b)
    return {"<": ka < kb, ">": ka > kb, "<=": ka <= kb, ">=": ka >= kb}[op]


def convert_literal(lit, col_type, col):
    """Convert a typed-in value to the column's type, or raise a clear error."""
    if lit.kind == "null":
        return None
    try:
        if col_type == "INT":
            return int(lit.raw)
        if col_type == "FLOAT":
            value = float(lit.raw)
            if not math.isfinite(value):
                raise ValueError
            return value
    except ValueError:
        raise XdbError(f"Type mismatch for column '{col}'. Expected {col_type} but got '{lit.raw}'.")
    return lit.raw  # TEXT and TIMESTAMP are stored as text


def aggregate(func, values, distinct, what):
    """COUNT / SUM / AVG / MIN / MAX over a list of values. NULLs are ignored."""
    vals = [v for v in map(norm, values) if v is not None]
    if distinct:
        seen, unique = set(), []
        for v in vals:
            key = cmp_key(v)
            if key not in seen:
                seen.add(key)
                unique.append(v)
        vals = unique
    if func == "count":
        return len(vals)
    if not vals:
        return None
    if func in ("min", "max"):
        pick = min if func == "min" else max
        return pick(vals, key=cmp_key)
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
        raise XdbError(f"{func.upper()} needs numbers, but '{what}' has values that are not numbers.")
    total = sum(vals) if all(isinstance(v, int) for v in vals) else math.fsum(vals)
    return total if func == "sum" else total / len(vals)
