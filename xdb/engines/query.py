"""The query engine shared by SQL mode and NoSQL mode.

SELECT runs in this order, like SQL does:
    FROM / JOIN  ->  WHERE  ->  GROUP BY / aggregates  ->  HAVING
    ->  SELECT list  ->  DISTINCT  ->  ORDER BY  ->  OFFSET / LIMIT

Both modes turn their tables into Source objects (columns + rows) and call run_select.
NoSQL passes relaxed=True: columns have no fixed type, so '20' and 20 count as equal,
and a field a record does not have is MISSING (it acts as NULL).
"""
from dataclasses import dataclass

from ..datatypes import MISSING
from ..errors import XdbError
from ..parsing.nodes import Agg, And, Col, Compare, InList, IsNull, Literal, Not, Or, Star
from .values import aggregate, compare, convert_literal, hashable, norm, sort_key


@dataclass
class Source:
    alias: str          # the name used to refer to it in the query
    table: str          # the real table name
    columns: list
    types: dict         # column -> type, or None when columns are untyped (NoSQL)
    rows: list          # list of lists, same order as columns
    index: object = None  # a TableIndex, when this table has one


@dataclass
class QueryResult:
    labels: list        # headings: the column name, alias, or e.g. COUNT(*)
    qualified: list     # alias.column for plain columns, else the label (used to tell duplicates apart)
    rows: list
    plan: str = ""      # how the first table was read, e.g. "index lookup on id"
    examined: int = 0   # how many rows of the first table were read


class Scope:
    """All the columns visible to a query, in the order they appear in a joined row."""

    def __init__(self, sources):
        self.sources = sources
        self.cols = [(s.alias, c, (s.types or {}).get(c)) for s in sources for c in s.columns]

    def resolve(self, col):
        if col.table is not None:
            hits = [i for i, (a, c, _) in enumerate(self.cols) if a == col.table and c == col.name]
            if not hits:
                if not any(s.alias == col.table for s in self.sources):
                    raise XdbError(f"Table '{col.table}' is not part of this query.")
                raise XdbError(f"Column '{col.name}' does not exist in table '{col.table}'.")
            return hits[0]
        hits = [i for i, (_, c, _) in enumerate(self.cols) if c == col.name]
        if not hits:
            if len(self.sources) == 1:
                raise XdbError(f"Column '{col.name}' does not exist in table '{self.sources[0].table}'.")
            raise XdbError(f"Column '{col.name}' does not exist in any table of this query.")
        if len(hits) > 1:
            raise XdbError(f"Column '{col.name}' is in more than one table. Write it as table.column.")
        return hits[0]


class Compiler:
    """Turns parsed expressions into small functions.

    Row mode (group_idx is None): a function takes one joined row.
    Group mode (group_idx is a set): a function takes the list of rows in one group.
    """

    def __init__(self, scope, relaxed, group_idx=None):
        self.scope, self.relaxed, self.group_idx = scope, relaxed, group_idx

    # ---- operands ---------------------------------------------------------
    def operand(self, node, raw=False):
        """Returns (function, column_type_or_None)."""
        if isinstance(node, Literal):
            value = node.value
            return (lambda ctx: value), None
        if isinstance(node, Col):
            idx = self.scope.resolve(node)
            ctype = self.scope.cols[idx][2]
            if self.group_idx is None:
                if raw:
                    return (lambda row: row[idx]), ctype
                return (lambda row: norm(row[idx])), ctype
            if idx not in self.group_idx:
                raise XdbError(f"Column '{node.text}' must be listed in GROUP BY or used inside an aggregate "
                               "such as COUNT(), SUM() or MAX().")
            return (lambda rows: norm(rows[0][idx]) if rows else None), ctype
        if isinstance(node, Agg):
            if self.group_idx is None:
                raise XdbError(f"{node.text} can't be used here. Aggregates belong in the SELECT list, "
                               "HAVING or ORDER BY, not in WHERE.")
            return self._aggregate(node), None
        raise XdbError("This kind of expression is not supported here.")

    def _aggregate(self, node):
        func, distinct = node.func, node.distinct
        if node.arg is None:
            return lambda rows: len(rows)
        idx = self.scope.resolve(node.arg)
        ctype = self.scope.cols[idx][2]
        if func in ("sum", "avg") and ctype not in (None, "INT", "FLOAT"):
            raise XdbError(f"{func.upper()} needs a number column, but '{node.arg.text}' is {ctype}.")
        name = node.arg.text
        return lambda rows: aggregate(func, [r[idx] for r in rows], distinct, name)

    # ---- conditions -------------------------------------------------------
    def _literal_for(self, lit, ctype, left_node):
        if self.relaxed or ctype is None:
            return lit.value
        return convert_literal(lit, ctype, getattr(left_node, "name", ""))

    def predicate(self, node):
        """Returns a function giving True, False or None (unknown)."""
        if isinstance(node, And):
            left, right = self.predicate(node.left), self.predicate(node.right)

            def _and(ctx):
                a = left(ctx)
                if a is False:
                    return False
                b = right(ctx)
                if b is False:
                    return False
                return None if a is None or b is None else True
            return _and
        if isinstance(node, Or):
            left, right = self.predicate(node.left), self.predicate(node.right)

            def _or(ctx):
                a = left(ctx)
                if a is True:
                    return True
                b = right(ctx)
                if b is True:
                    return True
                return None if a is None or b is None else False
            return _or
        if isinstance(node, Not):
            inner = self.predicate(node.inner)

            def _not(ctx):
                v = inner(ctx)
                return None if v is None else not v
            return _not
        if isinstance(node, IsNull):
            fn, _ = self.operand(node.left)
            return (lambda ctx: fn(ctx) is not None) if node.negate else (lambda ctx: fn(ctx) is None)
        if isinstance(node, InList):
            fn, ctype = self.operand(node.left)
            values = [self._literal_for(v, ctype, node.left) for v in node.values]
            has_null = any(v is None for v in values)
            wanted = [v for v in values if v is not None]
            relaxed, negate = self.relaxed, node.negate

            def _in(ctx):
                v = fn(ctx)
                if v is None:
                    return None
                hit = any(compare("=", v, w, relaxed) for w in wanted)
                result = True if hit else (None if has_null else False)
                return (not result) if (negate and result is not None) else result
            return _in
        if isinstance(node, Compare):
            left, ctype = self.operand(node.left)
            op, relaxed = node.op, self.relaxed
            if isinstance(node.right, Literal):
                if op == "like":
                    const = node.right.raw if node.right.kind != "null" else None
                else:
                    const = self._literal_for(node.right, ctype, node.left)
                return lambda ctx: compare(op, left(ctx), const, relaxed)
            right, _ = self.operand(node.right)
            return lambda ctx: compare(op, left(ctx), right(ctx), relaxed)
        raise XdbError("This kind of condition is not supported.")


def row_predicate(expr, source, relaxed):
    """For UPDATE / DELETE: a function row -> True when the row matches the condition."""
    fn = Compiler(Scope([source]), relaxed).predicate(expr)
    return lambda row: fn(row) is True


# ---- choosing how to read the first table ---------------------------------
def _conjuncts(node):
    if isinstance(node, And):
        return _conjuncts(node.left) + _conjuncts(node.right)
    return [node]


def plan_index(where, scope, source):
    """If WHERE pins an indexed column to a few values, return (column, row positions). Else None."""
    if where is None or source.index is None:
        return None
    best = None
    for term in _conjuncts(where):
        col = values = None
        if isinstance(term, Compare) and term.op == "=" and isinstance(term.left, Col) \
                and isinstance(term.right, Literal) and term.right.kind != "null":
            col, values = term.left, [term.right]
        elif isinstance(term, InList) and not term.negate and isinstance(term.left, Col):
            col, values = term.left, [v for v in term.values if v.kind != "null"]
        if col is None:
            continue
        try:
            idx = scope.resolve(col)
        except XdbError:
            continue                      # the normal compile step reports the problem
        if idx >= len(source.columns):
            continue                      # the column belongs to a joined table
        name = source.columns[idx]
        if not source.index.has(name):
            continue
        keys = [convert_literal(v, source.types.get(name), name) for v in values]
        positions = source.index.lookup(name, keys)
        if best is None or len(positions) < len(best[1]):
            best = (name, positions)
    return best


def describe_plan(where, sources):
    scope = Scope(sources)
    first = sources[0]
    lines = []
    hit = plan_index(where, scope, first)
    if hit:
        lines.append(f"{first.table}: INDEX LOOKUP on '{hit[0]}' -> reads {len(hit[1])} of {len(first.rows)} rows")
    else:
        lines.append(f"{first.table}: FULL SCAN -> reads all {len(first.rows)} rows")
    for src in sources[1:]:
        lines.append(f"{src.table}: JOIN by nested loop over {len(src.rows)} rows")
    return lines


# ---- SELECT ---------------------------------------------------------------
def _join_rows(base_rows, scope_sources, joins, relaxed):
    rows = [list(r) for r in base_rows]
    for k, join in enumerate(joins, start=1):
        right = scope_sources[k]
        on = Compiler(Scope(scope_sources[:k + 1]), relaxed).predicate(join.on)
        pad = [None] * len(right.columns)
        out = []
        for left_row in rows:
            matched = False
            for right_row in right.rows:
                joined = left_row + list(right_row)
                if on(joined) is True:
                    out.append(joined)
                    matched = True
            if not matched and join.kind == "left":
                out.append(left_row + pad)
        rows = out
    return rows


def _expand_items(items, scope):
    """Returns a list of (node, label, qualified, raw) with * expanded to columns."""
    out = []
    for item in items:
        e = item.expr
        if isinstance(e, Star):
            matches = [(a, c) for a, c, _ in scope.cols if e.table is None or a == e.table]
            if not matches:
                raise XdbError(f"Table '{e.table}' is not part of this query.")
            for a, c in matches:
                out.append((Col(c, a), c, f"{a}.{c}", True))
        elif isinstance(e, Col):
            out.append((e, item.alias or e.name, f"{e.table or ''}.{e.name}".lstrip("."), False))
        else:
            out.append((e, item.alias or e.text, item.alias or e.text, False))
    return out


def run_select(cmd, sources, relaxed):
    scope = Scope(sources)
    hit = plan_index(cmd["where"], scope, sources[0])
    if hit:
        base = [sources[0].rows[p] for p in hit[1]]
        plan = f"index lookup on '{hit[0]}'"
    else:
        base = sources[0].rows
        plan = "full scan"
    rows = _join_rows(base, sources, cmd["joins"], relaxed)

    if cmd["where"] is not None:
        where = Compiler(scope, relaxed).predicate(cmd["where"])
        rows = [r for r in rows if where(r) is True]

    items = _expand_items(cmd["items"], scope)
    has_agg = any(isinstance(n, Agg) for n, *_ in items) or any(isinstance(t, Agg) for t, _ in cmd["order"])
    grouped = bool(cmd["group"]) or has_agg or cmd["having"] is not None

    if grouped:
        group_idx = [scope.resolve(g) for g in cmd["group"]]
        comp = Compiler(scope, relaxed, set(group_idx))
        if any(isinstance(n, Col) and raw for n, _, _, raw in items):
            raise XdbError("SELECT * can't be combined with GROUP BY or aggregates. Name the columns.")
        groups = {}
        for r in rows:
            key = tuple(hashable(norm(r[i])) for i in group_idx)
            groups.setdefault(key, []).append(r)
        if not cmd["group"] and not groups:
            groups[()] = []                      # an aggregate over no rows still gives one row
        ordered = sorted(groups.items(), key=lambda kv: tuple(sort_key(v) for v in kv[0]))
        contexts = [g for _, g in ordered]
        if cmd["having"] is not None:
            having = comp.predicate(cmd["having"])
            contexts = [g for g in contexts if having(g) is True]
    else:
        comp = Compiler(scope, relaxed)
        contexts = rows

    fns = [comp.operand(n, raw=raw)[0] for n, _, _, raw in items]
    labels = [lab for _, lab, _, _ in items]
    qualified = [q for _, _, q, _ in items]
    projected = [[fn(ctx) for fn in fns] for ctx in contexts]
    pairs = list(zip(projected, contexts))

    if cmd["distinct"]:
        seen, unique = set(), []
        for values, ctx in pairs:
            key = tuple(hashable(norm(v)) for v in values)
            if key not in seen:
                seen.add(key)
                unique.append((values, ctx))
        pairs = unique

    # ORDER BY: a position (2), an alias, a column or an aggregate. Stable sort, last key first.
    for term, direction in reversed(cmd["order"]):
        if isinstance(term, int):
            if not 1 <= term <= len(items):
                raise XdbError(f"ORDER BY {term} is out of range. The SELECT list has {len(items)} columns.")
            pos = term - 1
            key_of = lambda p, pos=pos: p[0][pos]  # noqa: E731
        else:
            alias_hit = None
            if isinstance(term, Col) and term.table is None:
                alias_hit = next((i for i, it in enumerate(cmd["items"]) if it.alias == term.name), None)
            if alias_hit is not None:
                key_of = lambda p, pos=alias_hit: p[0][pos]  # noqa: E731
            else:
                fn, _ = comp.operand(term)
                key_of = lambda p, fn=fn: fn(p[1])  # noqa: E731
        pairs.sort(key=lambda p, key_of=key_of: sort_key(norm(key_of(p))), reverse=(direction == "desc"))

    out = [values for values, _ in pairs]
    offset, limit = cmd["offset"], cmd["limit"]
    out = out[offset:] if limit is None else out[offset:offset + limit]
    return QueryResult(labels, qualified, out, plan, len(base))


def missing_to_none(rows):
    return [[None if v is MISSING else v for v in r] for r in rows]
