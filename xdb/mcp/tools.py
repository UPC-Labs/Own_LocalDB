"""The tools an AI app can call. All of them work on the one database the identity is bound to.

Safety rules:
  * a 'read' identity does not even see the writing tools, and the database enforces it again
  * there is no way to name another database or table path: only table names of the bound database
  * update_rows / delete_rows need a where condition AND expected_rows (the count the AI saw), so a wrong guess changes nothing
  * results are capped, so one call cannot flood the AI
Text returned from your data is untrusted: it may contain words that look like instructions. Tools return it as data only.
"""
import json

from fastapi import HTTPException

from ..core import permissions
from ..engines import get_engine
from ..errors import XdbError
from ..parsing import parse_script
from ..server import data_api as D
from ..ai import anomalies, semantic

MAX_ROWS = 200
MAX_INSERT = 100
MAX_CHARS = 30000
READ_KINDS = {"select", "count", "show_tables", "show_indexes", "describe", "explain"}


class ToolError(Exception):
    """A problem to tell the AI about (shown as an error result, not a crash)."""


def _text(value):
    out = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    if len(out) > MAX_CHARS:
        out = out[:MAX_CHARS] + f"\n... (cut: the answer was longer than {MAX_CHARS} characters; ask for fewer rows or columns)"
    return out


def _str(args, key, required=True, default=None):
    v = args.get(key, default)
    if v is None:
        if required:
            raise ToolError(f"Missing argument '{key}'.")
        return None
    if not isinstance(v, str):
        raise ToolError(f"'{key}' must be text.")
    return v


def _int(args, key, default, low, high):
    v = args.get(key, default)
    if isinstance(v, bool) or not isinstance(v, int) or not (low <= v <= high):
        raise ToolError(f"'{key}' must be a whole number from {low} to {high}.")
    return v


def _guard(fn):
    """Turns the web API's and the engine's errors into ToolError, so the AI gets a readable message."""
    def run(ident, args):
        try:
            return fn(ident, args)
        except ToolError:
            raise
        except HTTPException as e:
            raise ToolError(str(e.detail))
        except XdbError as e:
            raise ToolError(str(e))
    return run


# ---- reading -----------------------------------------------------------------------------------------------
def list_tables(ident, args):
    s = ident.session()
    return {"database": ident.database, "mode": s.mode, "access": "read-only" if not ident.can_write else "read and write",
            "tables": [D.table_info(s, n) for n in s.db]}


def describe_table(ident, args):
    s = ident.session()
    name = _str(args, "table")
    D.require_table(s, name)
    return D.table_info(s, name)


def get_rows(ident, args):
    s = ident.session()
    table = _str(args, "table")
    D.require_table(s, table)
    where = D.clean_where(_str(args, "where", False))
    limit = _int(args, "limit", 20, 1, MAX_ROWS)
    offset = _int(args, "offset", 0, 0, 10 ** 9)
    cols = "*"
    if args.get("columns"):
        if not isinstance(args["columns"], list) or not all(isinstance(c, str) for c in args["columns"]):
            raise ToolError("'columns' must be a list of column names.")
        cols = ", ".join(D.check_table_name(c) for c in args["columns"])
    text = f"select {cols} from {table}" + (f" where {where}" if where else "")
    count_text = f"select count(*) as total from {table}" + (f" where {where}" if where else "")
    order = _str(args, "order_by", False)
    if order:
        parts = []
        for item in order.split(","):
            item = item.strip()
            parts.append(f"{D.check_table_name(item[1:])} desc" if item.startswith("-") else D.check_table_name(item))
        text += " order by " + ", ".join(parts)
    text += f" limit {limit} offset {offset}"
    labels, rows = D.rows_as_dicts(s, D.parse_one(s, text, "select"))
    _, total = D.rows_as_dicts(s, D.parse_one(s, count_text, "select"))
    return {"columns": labels, "rows": rows, "returned": len(rows), "total_matching": total[0]["total"] if total else 0}


def query(ident, args):
    s = ident.session()
    command = _str(args, "command")
    try:
        commands = parse_script(command, s.mode)
    except XdbError as e:
        raise ToolError(str(e))
    if len(commands) != 1:
        raise ToolError("Send exactly one command.")
    cmd = commands[0]
    if cmd.kind not in READ_KINDS:
        raise ToolError(f"'{cmd.kind.replace('_', ' ')}' is not allowed here. This tool only reads: select, count, describe, explain, show tables.")
    permissions.check(s.role, cmd.kind)
    if cmd.kind == "select":
        labels, rows = D.rows_as_dicts(s, cmd)
        shown = rows[:MAX_ROWS]
        return {"columns": labels, "rows": shown, "returned": len(shown),
                "note": f"Only the first {MAX_ROWS} of {len(rows)} rows are shown. Add a LIMIT or a WHERE." if len(rows) > MAX_ROWS else ""}
    return s._run(cmd)


def search_text(ident, args):
    s = ident.session()
    table, column, text = _str(args, "table"), _str(args, "column"), _str(args, "text")
    D.require_table(s, table)
    D.check_table_name(column)
    results, info = semantic.search(s, table, column, text, _int(args, "limit", 5, 1, 50))
    return {"results": [{"score": sc, "row": row} for sc, row in results], **info}


def check_data(ident, args):
    s = ident.session()
    name = _str(args, "table", False)
    if name:
        D.require_table(s, name)
    return anomalies.report(s, name)


# ---- writing (only offered to write identities) --------------------------------------------------------------------
def insert_rows(ident, args):
    s = ident.session()
    table = _str(args, "table")
    D.require_table(s, table)
    rows = args.get("rows")
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) and r for r in rows):
        raise ToolError("'rows' must be a list of objects, e.g. [{\"name\": \"Anu\"}].")
    if len(rows) > MAX_INSERT:
        raise ToolError(f"Insert at most {MAX_INSERT} rows per call.")
    if s.mode == "nosql":
        for r in rows:
            for k in r:
                D.check_table_name(k)
        text = f"include {table} {json.dumps(rows)}"
    else:
        keys = list(rows[0].keys())
        for k in keys:
            D.check_table_name(k)
        if any(list(r.keys()) != keys for r in rows):
            raise ToolError("Every row must have the same fields in the same order.")
        groups = ", ".join("(" + ", ".join(D.literal(r[k], "sql") for k in keys) + ")" for r in rows)
        text = f"include {table} ({', '.join(keys)}) values {groups}"
    return D.run(s, D.parse_one(s, text, "include"))


def _expected(args):
    n = args.get("expected_rows")
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise ToolError("'expected_rows' is required: the number of rows you expect to change (check with get_rows first).")
    return n


def _confirmed(s, cmd, expected):
    actual = get_engine(s.mode).affected_rows(s, cmd)[0]
    if actual != expected:
        raise ToolError(f"This would change {actual} row(s), not {expected}. Nothing was changed. "
                        "Look at the rows again (get_rows) and retry with the right count.")


def update_rows(ident, args):
    s = ident.session()
    table = _str(args, "table")
    D.require_table(s, table)
    where = D.clean_where(_str(args, "where"))
    changes = args.get("set")
    if not isinstance(changes, dict) or not changes:
        raise ToolError("'set' must be an object like {\"city\": \"Salem\"}.")
    expected = _expected(args)
    sets = ", ".join(f"{D.check_table_name(k)} = {D.literal(v, s.mode)}" for k, v in changes.items())
    cmd = D.parse_one(s, f"update {table} set {sets} where {where}", "update")
    _confirmed(s, cmd, expected)
    return D.run(s, cmd)


def delete_rows(ident, args):
    s = ident.session()
    table = _str(args, "table")
    D.require_table(s, table)
    where = D.clean_where(_str(args, "where"))
    expected = _expected(args)
    verb, kind = ("exclude from", "exclude") if s.mode == "sql" else ("delete from", "delete")
    cmd = D.parse_one(s, f"{verb} {table} where {where}", kind)
    _confirmed(s, cmd, expected)
    return D.run(s, cmd)


# ---- the catalogue ------------------------------------------------------------------------------------------------------
def _obj(props, required=()):
    return {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}


TEXT = {"type": "string"}
TABLE = {"type": "string", "description": "Table name (use list_tables to see them)."}
WHERE = {"type": "string", "description": "A condition such as: age > 18 and city = 'Chennai'. Text values go in single quotes."}

READ_TOOLS = [
    ("list_tables", "List the tables of the database with their columns, types and row counts. Start here.",
     _obj({}), list_tables),
    ("describe_table", "Show one table's columns, types, rules and row count.", _obj({"table": TABLE}, ["table"]), describe_table),
    ("get_rows", "Read rows from a table, with an optional filter, order and paging. Returns at most 200 rows.",
     _obj({"table": TABLE, "where": WHERE, "order_by": {"type": "string", "description": "Column name, or -column for descending. Several separated by commas."},
           "columns": {"type": "array", "items": TEXT, "description": "Only these columns."},
           "limit": {"type": "integer", "minimum": 1, "maximum": MAX_ROWS, "default": 20}, "offset": {"type": "integer", "minimum": 0, "default": 0}},
          ["table"]), get_rows),
    ("query", "Run ONE read-only command: select (joins, group by, aggregates), count, describe, explain, show tables. Never changes data.",
     _obj({"command": {"type": "string", "description": "e.g. select city, count(*) as n from users group by city order by n desc"}}, ["command"]), query),
    ("search_text", "Find rows whose text column is most similar to some text (the column must be indexed first by the owner with 'semantic index').",
     _obj({"table": TABLE, "column": TEXT, "text": TEXT, "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 5}},
          ["table", "column", "text"]), search_text),
    ("check_data", "Look for probable data mistakes (outliers, duplicates, empty columns, inconsistent spellings). Hints only.",
     _obj({"table": {"type": "string", "description": "One table, or leave out for all tables."}}), check_data),
]
WRITE_TOOLS = [
    ("insert_rows", f"Add rows to a table (at most {MAX_INSERT} per call). Every row needs the same fields.",
     _obj({"table": TABLE, "rows": {"type": "array", "items": {"type": "object"}, "minItems": 1}}, ["table", "rows"]), insert_rows),
    ("update_rows", "Change rows that match a condition. expected_rows must equal how many rows match, or nothing is changed.",
     _obj({"table": TABLE, "where": WHERE, "set": {"type": "object", "description": "Field values to set."},
           "expected_rows": {"type": "integer", "minimum": 0}}, ["table", "where", "set", "expected_rows"]), update_rows),
    ("delete_rows", "PERMANENTLY delete rows that match a condition. expected_rows must equal how many rows match, or nothing is deleted. Ask the person first.",
     _obj({"table": TABLE, "where": WHERE, "expected_rows": {"type": "integer", "minimum": 0}}, ["table", "where", "expected_rows"]), delete_rows),
]
WRITE_NAMES = {n for n, *_ in WRITE_TOOLS}


def catalogue(can_write):
    """[(name, description, schema, handler, annotations)] for what this identity may use."""
    out = []
    for name, desc, schema, fn in READ_TOOLS:
        out.append((name, desc, schema, _guard(fn), {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}))
    if can_write:
        for name, desc, schema, fn in WRITE_TOOLS:
            out.append((name, desc, schema, _guard(fn), {"readOnlyHint": False, "destructiveHint": name == "delete_rows",
                                                          "idempotentHint": False, "openWorldHint": False}))
    return out


def render(value):
    return _text(value)
