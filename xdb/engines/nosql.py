"""Runs parsed commands against a NoSQL-style (document) database.

Layout inside the .json file (unchanged from before):
    {"table_name": [ {record}, {record}, ... ]}
"""
import json

from ..errors import XdbError
from ..exporters import export
from ..importers import do_import
from ..datatypes import MISSING
from .query import Source, row_predicate, run_select


def _table(s, name):
    db = s.require_db()
    if name not in db:
        raise XdbError(f"Table '{name}' does not exist.")
    return db[name]


def _source(s, name, alias=None):
    """Show a collection of documents as columns and rows. A field a record lacks is MISSING."""
    records = _table(s, name)
    columns = []
    for rec in records:
        for key in rec:
            if key not in columns:
                columns.append(key)
    rows = [[rec.get(c, MISSING) for c in columns] for rec in records]
    return Source(alias or name, name, columns, None, rows)


def _matcher(s, name, expr):
    """A function record -> True when the record matches the condition."""
    source = _source(s, name)
    predicate = row_predicate(expr, source, relaxed=True)
    columns = source.columns
    return lambda rec: predicate([rec.get(c, MISSING) for c in columns])


def _make(s, cmd):
    db = s.require_db()
    name = cmd["table"]
    if name in db:
        return f"Table '{name}' already exists."
    db[name] = []
    s.save()
    return f"Table '{name}' created successfully."


def _include(s, cmd):
    name = cmd["table"]
    records = _table(s, name)
    docs = cmd["docs"]
    if not docs:
        return "Empty data provided."
    next_id = max((r["id"] for r in records if isinstance(r.get("id"), int)), default=0)
    ids = []
    for doc in docs:
        next_id += 1
        doc["id"] = next_id
        records.append(doc)
        ids.append(next_id)
    s.save()
    return f"{len(ids)} records included into '{name}' with IDs {ids}."


def select_docs(s, cmd):
    """Run a parsed SELECT and return (labels, list of dicts)."""
    refs = [cmd["table"]] + [j.table for j in cmd["joins"]]
    sources = [_source(s, r.name, r.alias) for r in refs]
    keys = [src.alias for src in sources]
    if len(set(keys)) != len(keys):
        raise XdbError("Two tables in this query have the same name. Give one of them an alias.")
    result = run_select(cmd, sources, relaxed=True)
    # If two columns share a name (a JOIN), show them as alias.column so none is lost.
    dupes = {lab for lab in result.labels if result.labels.count(lab) > 1}
    names = [q if lab in dupes else lab for lab, q in zip(result.labels, result.qualified)]
    return names, [{n: v for n, v in zip(names, row) if v is not MISSING} for row in result.rows]


def _select(s, cmd):
    _, docs = select_docs(s, cmd)
    if not docs:
        return "No records matched."
    return json.dumps(docs, indent=4, default=str)


def _update(s, cmd):
    name = cmd["table"]
    records = _table(s, name)
    match = _matcher(s, name, cmd["where"])
    count = 0
    for rec in records:
        if match(rec):
            for col, lit in cmd["assigns"]:
                rec[col] = lit.json_value()
            count += 1
    if not count:
        return "No records matched the condition."
    s.save()
    return f"{count} record(s) updated in '{name}'."


def _exclude(s, cmd):
    name, mode = cmd["table"], cmd["mode"]
    db = s.require_db()
    if name not in db:
        return f"Table '{name}' does not exist."
    if mode == "drop":
        del db[name]
        s.save()
        return f"Table '{name}' has been excluded."
    if mode == "truncate":
        db[name] = []
        s.save()
        return f"All records excluded from '{name}'."
    match = _matcher(s, name, cmd["where"])
    before = len(db[name])
    db[name] = [r for r in db[name] if not match(r)]
    if len(db[name]) == before:
        return "No matching records found."
    s.save()
    return f"Excluded {before - len(db[name])} record(s) from '{name}'."


def _delete(s, cmd):
    name, field = cmd["table"], cmd["field"]
    db = s.require_db()
    if name not in db:
        return f"Table '{name}' not found."
    match = _matcher(s, name, cmd["where"])
    if field:
        count = 0
        for rec in db[name]:
            if match(rec):
                rec[field] = None
                count += 1
        s.save()
        return f"{count} record(s) updated in '{name}' with field '{field}' set to null."
    before = len(db[name])
    db[name] = [r for r in db[name] if not match(r)]  # safe: builds a new list
    s.save()
    return f"{before - len(db[name])} record(s) deleted from '{name}'."


def _count(s, cmd):
    name = cmd["table"]
    return f"Table '{name}' contains {len(_table(s, name))} record(s)."


def _describe(s, cmd):
    name = cmd["table"]
    records = _table(s, name)
    fields = []
    for rec in records:
        for key in rec:
            if key not in fields:
                fields.append(key)
    return f"Collection '{name}': {len(records)} record(s). Fields seen: {', '.join(fields) or 'none yet'}."


def _sql_only(s, cmd):
    raise XdbError("Indexes, constraints and EXPLAIN are available in SQL mode. NoSQL collections are schema-free.")


_HANDLERS = {"describe": _describe, "create_index": _sql_only, "drop_index": _sql_only,
             "show_indexes": _sql_only, "explain": _sql_only, "make": _make, "include": _include, "select": _select,
             "update": _update, "exclude": _exclude, "delete": _delete,
             "count": _count, "export": export, "import": do_import}


def execute(s, cmd):
    return _HANDLERS[cmd.kind](s, cmd)


def affected_rows(s, cmd):
    """(records the command would change, records in the collection) - without changing anything."""
    records = _table(s, cmd["table"])
    total = len(records)
    if cmd.kind == "exclude" and cmd["mode"] in ("drop", "truncate"):
        return total, total
    match = _matcher(s, cmd["table"], cmd["where"])
    return sum(1 for r in records if match(r)), total
