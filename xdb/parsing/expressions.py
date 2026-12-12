"""Parses WHERE / HAVING / ON conditions and the pieces of a SELECT list.

    expr    := or
    or      := and (OR and)*
    and     := not (AND not)*
    not     := NOT not | predicate
    predicate := ( expr ) | operand cmp operand | operand [NOT] LIKE operand
               | operand [NOT] IN (v, ...) | operand IS [NOT] NULL
               | operand [NOT] BETWEEN v AND v
"""
from ..errors import XdbError
from .cursor import describe
from .nodes import Agg, And, Compare, InList, IsNull, Literal, Not, Or
from .tanglish import canonical

AGG_FUNCS = ("count", "sum", "avg", "min", "max")
COMPARE_SYMBOLS = ("=", "!=", "<>", "<", ">", "<=", ">=")


def parse_aggregate(c):
    func = canonical(c.next().value)
    c.expect_sym("(")
    distinct = bool(c.accept_word("distinct"))
    tok = c.peek()
    if tok is not None and tok.kind == "WORD" and tok.text == "*":
        c.i += 1
        if func != "count":
            raise XdbError(f"{func.upper()}(*) is not allowed. Only COUNT can use *.")
        arg = None
    else:
        arg = c.column_ref()
    c.expect_sym(")")
    return Agg(func, arg, distinct)


def is_aggregate_next(c):
    tok = c.peek()
    return (tok is not None and tok.kind == "WORD" and canonical(tok.value) in AGG_FUNCS
            and c.is_sym("(", k=1))


class ExprParser:
    def __init__(self, c, bare_is_column=False):
        self.c = c
        self.bare_is_column = bare_is_column   # in JOIN ... ON, a bare word is a column, not text

    def parse(self):
        return self._or()

    def _or(self):
        left = self._and()
        while self.c.accept_word("or"):
            left = Or(left, self._and())
        return left

    def _and(self):
        left = self._not()
        while self.c.accept_word("and"):
            left = And(left, self._not())
        return left

    def _not(self):
        if self.c.accept_word("not"):
            return Not(self._not())
        return self._predicate()

    def _operand(self, left_side):
        c = self.c
        tok = c.peek()
        if tok is None:
            c.next()  # raises "command ended too early"
        if is_aggregate_next(c):
            return parse_aggregate(c)
        if tok.kind in ("NUMBER", "STRING"):
            return c.literal()
        if tok.kind == "WORD":
            low = tok.value.lower()
            if low in ("null", "true", "false"):
                return c.literal()
            if left_side or self.bare_is_column or "." in tok.text:
                return c.column_ref()
            return c.literal()          # an unquoted text value, e.g. name = Ram
        raise XdbError(f"Expected a column or value but found {describe(tok)}.")

    def _predicate(self):
        c = self.c
        if c.accept_sym("("):
            inner = self._or()
            c.expect_sym(")")
            return inner
        left = self._operand(True)
        if isinstance(left, Literal):
            raise XdbError("A condition must start with a column name, e.g. age > 18.")
        negate = False
        if c.is_word("not") and c.is_word("like", "in", "between", k=1):
            c.i += 1
            negate = True
        if c.accept_word("like"):
            node = Compare(left, "like", self._operand(False))
        elif c.accept_word("in"):
            c.expect_sym("(")
            values = [c.literal()]
            while c.accept_sym(","):
                values.append(c.literal())
            c.expect_sym(")")
            node = InList(left, values)
        elif c.accept_word("between"):
            low = self._operand(False)
            c.expect_word("and")
            high = self._operand(False)
            node = And(Compare(left, ">=", low), Compare(left, "<=", high))
        elif c.accept_word("is"):
            is_not = bool(c.accept_word("not"))
            c.expect_word("null")
            return IsNull(left, is_not)
        else:
            tok = c.next()
            if tok.kind != "SYMBOL" or tok.value not in COMPARE_SYMBOLS:
                name = getattr(left, "text", "the column")
                raise XdbError(f"Expected a comparison like '=' after '{name}' but found {describe(tok)}.")
            op = "!=" if tok.value == "<>" else tok.value
            right = self._operand(False)
            if isinstance(right, Literal) and right.kind == "null" and op in ("=", "!="):
                raise XdbError("To test for NULL use: column IS NULL  (or  IS NOT NULL).")
            return Compare(left, op, right)
        return Not(node) if negate else node


def parse_expr(c, bare_is_column=False):
    return ExprParser(c, bare_is_column).parse()
