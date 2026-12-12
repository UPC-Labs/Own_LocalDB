"""Importing CSV, JSON and SQL files into the open database.

    import <file> [into <table>]

The file is looked for in the project folder, then its Downloads folder. Nothing is
changed unless the whole file is valid, and existing tables are never replaced.
"""
import json
import re

from ..datatypes import infer_type, text_to_number
from ..errors import XdbError
from . import csv_reader, json_reader, sql_reader
from .common import MISSING, clean_name, default_table_name, file_kind, find_file

_READERS = {"csv": csv_reader, "json": json_reader, "sql": sql_reader}


def _read_text(path):
    try:
        with open(path, "r", encoding="utf-8-sig", newline="") as f:
            return f.read()
    except UnicodeDecodeError:
        raise XdbError("The file is not UTF-8 text. Save it as UTF-8 and try again.")


def _clean_table(t, into, single, path):
    """Give the table a valid name and valid, unique column names."""
    if into and single:
        t.name = into
    elif not t.name:
        t.name = default_table_name(path)
    else:
        t.name = clean_name(t.name, "table")
    cleaned = [clean_name(c, "column") for c in t.columns]
    if len(set(cleaned)) != len(cleaned):
        raise XdbError(f"Table '{t.name}' has column names that become the same after cleaning: {t.columns}.")
    if t.types:
        t.types = {clean_name(c, "column"): ty for c, ty in t.types.items()}
    t.columns = cleaned


def _sql_value(v, ctype, table, col, row_no):
    if v is None:
        return None
    bad = XdbError(f"Table '{table}', row {row_no}: column '{col}' expects {ctype} but the file has {v!r}.")
    if ctype == "INT":
        if isinstance(v, bool):
            return int(v)
        if isinstance(v, int):
            return v
        if isinstance(v, float) and v == int(v):
            return int(v)
        if isinstance(v, str) and isinstance(text_to_number(v), int):
            return int(v)
        raise bad
    if ctype == "FLOAT":
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
        if isinstance(v, str) and text_to_number(v) is not None:
            return float(v)
        raise bad
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def _build_sql_table(t):
    types = dict(t.types) if t.types else {}
    t.rows = [[None if v is MISSING else v for v in row] for row in t.rows]
    for i, col in enumerate(t.columns):
        if col not in types:
            guessed = infer_type([r[i] for r in t.rows])
            types[col] = {"BOOL": "INT", "JSON": "TEXT"}.get(guessed, guessed)
    data = [[_sql_value(v, types[c], t.name, c, n) for v, c in zip(row, t.columns)]
            for n, row in enumerate(t.rows, start=1)]
    return {"columns": list(t.columns), "types": {c: types[c] for c in t.columns}, "data": data}


def _build_docs(t):
    docs = []
    for row in t.rows:
        doc = {c: v for c, v in zip(t.columns, row) if v is not MISSING and not (t.drop_empty and v is None)}
        docs.append(doc)
    next_id = max((d["id"] for d in docs if isinstance(d.get("id"), int) and not isinstance(d.get("id"), bool)),
                  default=0)
    for d in docs:
        if "id" not in d:
            next_id += 1
            d["id"] = next_id
    return docs


def do_import(s, cmd):
    db = s.require_db()
    path = find_file(cmd["file"], s.import_folders())
    kind = file_kind(path)
    tables = _READERS[kind].read(_read_text(path))
    into = cmd.get("into")
    if into and len(tables) > 1:
        raise XdbError("INTO can only be used with a file that holds one table.")
    for t in tables:
        _clean_table(t, into, len(tables) == 1, path)
    names = [t.name for t in tables]
    if len(set(names)) != len(names):
        raise XdbError("The file has two tables with the same name.")
    clash = [n for n in names if n in db]
    if clash:
        raise XdbError(f"Table(s) already exist: {', '.join(clash)}. Nothing was imported. "
                       "Remove them first (EXCLUDE table_name) or use INTO with another name.")

    # Build everything first, so a bad row can never leave a half-finished import.
    built = {t.name: (_build_sql_table(t) if s.mode == "sql" else _build_docs(t)) for t in tables}
    db.update(built)
    s.save()
    parts = [f"'{n}' ({len(b['data']) if s.mode == 'sql' else len(b)} records)" for n, b in built.items()]
    return f"Imported {len(built)} table(s) from {cmd['file']}: " + ", ".join(parts)


__all__ = ["do_import"]
