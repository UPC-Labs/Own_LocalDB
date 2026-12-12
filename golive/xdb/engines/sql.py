"""Runs parsed commands against a SQL-style database.

Layout of a table inside the .json file (the first three keys are unchanged from before):
    {"columns": [...], "types": {col: TYPE}, "data": [[...], ...],
     "rules": {...}, "indexes": [...]}          # rules and indexes are optional, see rules.py
"""
from ..errors import XdbError
from ..exporters import export
from ..importers import do_import
from . import rules as R
from .query import Scope, Source, describe_plan, plan_index, row_predicate, run_select
from .values import cmp_key, convert_literal

_convert = convert_literal


def _table(s, name):
    db = s.require_db()
    if name not in db:
        raise XdbError(f"Table '{name}' does not exist.")
    return db[name]


def _col_index(table, col, table_name):
    if col not in table["columns"]:
        raise XdbError(f"Column '{col}' does not exist in table '{table_name}'.")
    return table["columns"].index(col)


def render_table(labels, rows):
    cells = [["NULL" if v is None else str(v) for v in row] for row in rows]
    widths = [max([len(h)] + [len(r[i]) for r in cells]) for i, h in enumerate(labels)]
    border = "+" + "+".join("-" * (w + 2) for w in widths) + "+"

    def line(values):
        return "|" + "|".join(f" {v.ljust(w)} " for v, w in zip(values, widths)) + "|"

    return "\n".join([border, line(labels), border] + [line(r) for r in cells] + [border])


# ---- MAKE ------------------------------------------------------------------
def _make(s, cmd):
    db = s.require_db()
    name = cmd["table"]
    if name in db:
        return f"Table '{name}' already exists."
    columns = [c for c, _ in cmd["columns"]]
    types = dict(cmd["columns"])
    raw = cmd["rules"]
    rules = {"primary_key": raw["primary_key"], "unique": list(raw["unique"]),
             "not_null": list(raw["not_null"]), "defaults": {}, "default_now": [], "auto": raw["auto"]}
    if raw["auto"] is not None and (types[raw["auto"]] != "INT" or raw["auto"] != raw["primary_key"]):
        raise XdbError("AUTO_INCREMENT works only on an INT PRIMARY KEY column.")
    for col, lit in raw["defaults"].items():
        if lit == "now":
            rules["default_now"].append(col)
            continue
        value = _convert(lit, types[col], col)
        if value is None and (col in rules["not_null"] or col == rules["primary_key"]):
            raise XdbError(f"Column '{col}' is NOT NULL, so its DEFAULT cannot be NULL.")
        rules["defaults"][col] = value
    table = {"columns": columns, "types": types, "data": []}
    if any(rules.values()):
        table["rules"] = rules
    db[name] = table
    s.save()
    notes = [f"{c} {R.describe_rules(table, c)}" for c in columns if R.describe_rules(table, c)]
    msg = f"Table '{name}' created with columns {columns} and types {types}."
    return msg + (f" Rules: {'; '.join(notes)}." if notes else "")


# ---- INCLUDE ---------------------------------------------------------------
def _include(s, cmd):
    name = cmd["table"]
    table = _table(s, name)
    columns, types = table["columns"], table["types"]
    given = cmd.get("columns")
    if given:
        for c in given:
            _col_index(table, c, name)
    rules = R.rules_of(table)
    auto_idx = columns.index(rules["auto"]) if rules["auto"] else None
    next_auto = 1
    if auto_idx is not None:
        next_auto = max([r[auto_idx] for r in table["data"] if r[auto_idx] is not None], default=0) + 1

    new_rows = []
    for values in cmd["rows"]:
        if given:
            if len(values) != len(given):
                return f"Column mismatch. Expected {len(given)} values but got {len(values)}."
            supplied = {c: _convert(v, types[c], c) for c, v in zip(given, values)}
            row = [supplied[c] if c in supplied else R.default_value(table, c) for c in columns]
        else:
            if len(values) != len(columns):
                return f"Column mismatch. Expected {len(columns)} values but got {len(values)}."
            row = [_convert(v, types[c], c) for v, c in zip(values, columns)]
        if auto_idx is not None:
            if row[auto_idx] is None:
                row[auto_idx] = next_auto
            next_auto = max(next_auto, row[auto_idx] + 1)
        R.check_not_null(table, row)
        new_rows.append(row)

    # UNIQUE / PRIMARY KEY: against rows already stored (through the index) and within this batch.
    index = s.index_of(name)
    for col in R.unique_columns(table):
        idx = columns.index(col)
        seen = set()
        for row in new_rows:
            v = row[idx]
            if v is None:
                continue
            if cmp_key(v) in seen or index.contains(col, v):
                raise R.duplicate_error(table, col, v)
            seen.add(cmp_key(v))

    # Everything is validated first, so a bad row never leaves a half-done insert.
    start = len(table["data"])
    table["data"].extend(new_rows)
    index.rows_appended(start)
    s.save()
    return f"{len(new_rows)} record(s) inserted into '{name}'."


# ---- SELECT ----------------------------------------------------------------
def _source(s, name, alias=None):
    t = _table(s, name)
    return Source(alias or name, name, t["columns"], t["types"], t["data"], s.index_of(name))


def _sources_for(s, cmd):
    refs = [cmd["table"]] + [j.table for j in cmd["joins"]]
    sources = [_source(s, r.name, r.alias) for r in refs]
    keys = [src.alias for src in sources]
    if len(set(keys)) != len(keys):
        raise XdbError("Two tables in this query have the same name. Give one of them an alias, e.g. FROM a x JOIN a y ON ...")
    return sources


def select_rows(s, cmd):
    """Run a parsed SELECT and return a QueryResult (labels + rows)."""
    return run_select(cmd, _sources_for(s, cmd), relaxed=False)


def _select(s, cmd):
    result = select_rows(s, cmd)
    if not result.rows:
        return "No records found."
    return render_table(result.labels, result.rows)


def _explain(s, cmd):
    select = cmd["select"]
    sources = _sources_for(s, select)
    return "\n".join(["Plan:"] + ["  " + line for line in describe_plan(select["where"], sources)])


# ---- UPDATE / EXCLUDE ------------------------------------------------------
def _matching_positions(s, name, expr):
    """Row positions that match, reading only the indexed rows when an index can be used."""
    source = _source(s, name)
    match = row_predicate(expr, source, relaxed=False)
    hit = plan_index(expr, Scope([source]), source)
    candidates = hit[1] if hit else range(len(source.rows))
    return [p for p in candidates if match(source.rows[p])]


def _update(s, cmd):
    name = cmd["table"]
    table = _table(s, name)
    changes = []
    for col, lit in cmd["assigns"]:
        idx = _col_index(table, col, name)
        changes.append((idx, col, _convert(lit, table["types"][col], col)))
    positions = _matching_positions(s, name, cmd["where"])
    if not positions:
        return "No records matched the condition."
    updates = {}
    for pos in positions:
        row = list(table["data"][pos])
        for idx, _, value in changes:
            row[idx] = value
        R.check_not_null(table, row)
        updates[pos] = row
    R.check_unique_after_update(table, updates, [c for _, c, _ in changes])
    for pos, row in updates.items():            # validated, so now apply
        table["data"][pos] = row
    s.touch(name)
    s.save()
    return f"{len(positions)} record(s) updated in '{name}'."


def _exclude(s, cmd):
    name, mode = cmd["table"], cmd["mode"]
    db = s.require_db()
    if name not in db:
        return f"Table '{name}' not found."
    if mode == "drop":
        del db[name]
        s.touch(name)
        s.save()
        return f"Table '{name}' has been dropped."
    table = db[name]
    if mode == "truncate":
        table["data"] = []
        s.touch(name)
        s.save()
        return f"All records from '{name}' have been deleted."
    doomed = set(_matching_positions(s, name, cmd["where"]))
    table["data"] = [r for i, r in enumerate(table["data"]) if i not in doomed]
    s.touch(name)
    s.save()
    return f"Excluded {len(doomed)} record(s) from '{name}'."


# ---- DESCRIBE / INDEX ------------------------------------------------------
def _describe(s, cmd):
    name = cmd["table"]
    table = _table(s, name)
    rows = [[c, table["types"][c], R.describe_rules(table, c) or "-"] for c in table["columns"]]
    head = f"Table '{name}': {len(table['data'])} record(s)"
    idx = s.index_of(name).columns()
    tail = f"Indexes: {', '.join(idx)}" if idx else "Indexes: none"
    return "\n".join([head, render_table(["column", "type", "rules"], rows), tail])


def _create_index(s, cmd):
    name, col = cmd["table"], cmd["column"]
    table = _table(s, name)
    _col_index(table, col, name)
    if s.index_of(name).has(col):
        return f"'{name}.{col}' is already indexed."
    table.setdefault("indexes", []).append(col)
    s.touch(name)
    s.save()
    return f"Index created on {name}({col}). Queries like WHERE {col} = value now skip the full scan."


def _drop_index(s, cmd):
    name, col = cmd["table"], cmd["column"]
    table = _table(s, name)
    if col in R.unique_columns(table):
        raise XdbError(f"'{col}' is indexed automatically because of its PRIMARY KEY/UNIQUE rule, so it cannot be removed.")
    if col not in table.get("indexes", []):
        return f"'{name}.{col}' has no index."
    table["indexes"].remove(col)
    if not table["indexes"]:
        del table["indexes"]
    s.touch(name)
    s.save()
    return f"Index on {name}({col}) removed."


def _show_indexes(s, cmd):
    name = cmd["table"]
    table = _table(s, name)
    auto = {c: ("PRIMARY KEY" if R.rules_of(table)["primary_key"] == c else "UNIQUE") for c in R.unique_columns(table)}
    rows = [[c, f"automatic ({why})"] for c, why in auto.items()]
    rows += [[c, "created with INDEX"] for c in table.get("indexes", []) if c not in auto]
    if not rows:
        return f"Table '{name}' has no indexes."
    return render_table(["column", "kind"], rows)


_HANDLERS = {"make": _make, "include": _include, "select": _select,
             "update": _update, "exclude": _exclude,
             "export": export, "import": do_import,
             "describe": _describe, "create_index": _create_index, "drop_index": _drop_index,
             "show_indexes": _show_indexes, "explain": _explain}


def execute(s, cmd):
    return _HANDLERS[cmd.kind](s, cmd)


def affected_rows(s, cmd):
    """(rows the command would change, rows in the table) - without changing anything. Used by the AI preview."""
    table = _table(s, cmd["table"])
    total = len(table["data"])
    if cmd.kind == "exclude" and cmd["mode"] in ("drop", "truncate"):
        return total, total
    return len(_matching_positions(s, cmd["table"], cmd["where"])), total
