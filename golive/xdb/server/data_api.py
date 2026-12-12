"""REST API for apps (React, Flutter, ...): list databases and tables, read / add / change / remove rows.

Every request is checked with the login token and works only on that user's private databases.
Each request opens the database fresh from disk, so it always sees what the console changed.
Whatever the API does goes through the same engine as the console, so all rules (types, NOT NULL,
UNIQUE, roles) apply exactly the same.
"""
import json
import os
import threading

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from ..constants import DB_RE, NAME_RE
from ..core import permissions, storage
from ..core.session import Session
from ..engines import get_engine
from ..errors import PermissionDenied, XdbError
from ..parsing import parse_script
from .routes import principal

router = APIRouter(prefix="/api")

LOCK = threading.RLock()     # one command at a time: files are small and this keeps writes safe
MAX_LIMIT = 1000

# What /execute may run. No transactions (each request is its own), no switching databases, no export/import.
EXECUTE_KINDS = {"select", "count", "show_tables", "show_indexes", "describe", "explain",
                 "make", "include", "update", "exclude", "delete", "create_index", "drop_index"}


# ---- helpers -----------------------------------------------------------------------------
def fail(e):
    """Turn an engine error into an HTTP error."""
    if isinstance(e, PermissionDenied):
        return HTTPException(status_code=403, detail=str(e))
    return HTTPException(status_code=400, detail=str(e))


def no_key(user):
    if user.key_db is not None:
        raise HTTPException(status_code=403, detail="A project key cannot create or delete databases. Log in instead.")


def check_db_name(name):
    if not isinstance(name, str) or not DB_RE.match(name):
        raise HTTPException(status_code=400, detail="Database names may use letters, digits, _ and - only.")
    return name


def check_table_name(name):
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise HTTPException(status_code=400, detail="Table and column names may use letters, digits and _ only.")
    return name


def open_session(user, db_name, mode=None):
    """A session for this user with the database open. The mode (sql / nosql) comes from the file itself."""
    check_db_name(db_name)
    if user.key_db is not None and user.key_db != db_name:
        raise HTTPException(status_code=403, detail="This project key cannot use that database.")
    probe = Session.for_user("sql", user.username, user.role)
    path = probe.db_file(db_name)
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail=f"Database '{db_name}' does not exist.")
    try:
        kind = storage.detect_type(storage.load(path))
    except XdbError as e:
        raise fail(e)
    final = kind if kind in ("sql", "nosql") else (mode if mode in ("sql", "nosql") else "sql")
    s = Session.for_user(final, user.username, user.role)
    try:
        s._run(parse_script(f"use {db_name}", final)[0])
    except XdbError as e:
        raise fail(e)
    return s


def require_table(s, table):
    check_table_name(table)
    if table not in s.db:
        raise HTTPException(status_code=404, detail=f"Table '{table}' does not exist.")


def literal(value, mode):
    """A value as command text. Strings are quoted, with ' doubled, so they can never end the string early."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if mode == "nosql" else ("1" if value else "0")
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    raise HTTPException(status_code=400, detail="Values must be text, numbers, true/false or null.")


def parse_one(s, text, kind):
    try:
        commands = parse_script(text, s.mode)
    except XdbError as e:
        raise fail(e)
    if len(commands) != 1 or commands[0].kind != kind:
        raise HTTPException(status_code=400, detail="That condition is not valid. Use one simple condition, e.g. age > 18 and city = 'Chennai'.")
    return commands[0]


def clean_where(where):
    """A WHERE text is later parsed inside one command; parse_one rejects anything that turns into two."""
    if where is None or not where.strip():
        return None
    return where.strip()


def run(s, cmd):
    try:
        return s._run(cmd)
    except XdbError as e:
        raise fail(e)


def rows_as_dicts(s, cmd):
    """(column names, list of {column: value}) for a parsed SELECT, in either mode."""
    permissions_ok(s, "select")
    try:
        if s.mode == "sql":
            result = get_engine("sql").select_rows(s, cmd)
            return result.labels, [dict(zip(result.labels, row)) for row in result.rows]
        return get_engine("nosql").select_docs(s, cmd)
    except XdbError as e:
        raise fail(e)


def permissions_ok(s, kind):
    try:
        permissions.check(s.role, kind)
    except XdbError as e:
        raise fail(e)


# ---- databases ---------------------------------------------------------------------------
class NewDatabase(BaseModel):
    name: str


@router.get("/databases")
def list_databases(mode: str = Query(None), user=Depends(principal)):
    s = Session.for_user("sql", user.username, user.role)
    with LOCK:
        found = s.list_databases()
    if user.key_db is not None:
        found = [(n, k) for n, k in found if n == user.key_db]
    return [{"name": n, "type": k} for n, k in found if mode is None or k in (mode, "empty")]


@router.post("/databases", status_code=201)
def create_database(body: NewDatabase, user=Depends(principal)):
    no_key(user)
    check_db_name(body.name)
    s = Session.for_user("sql", user.username, user.role)
    with LOCK:
        if os.path.exists(s.db_file(body.name)):
            raise HTTPException(status_code=409, detail=f"Database '{body.name}' already exists.")
        run(s, parse_script(f"create database {body.name}", "sql")[0])
    return {"name": body.name, "message": f"Database '{body.name}' created successfully."}


@router.delete("/databases/{db}")
def delete_database(db: str, user=Depends(principal)):
    no_key(user)
    check_db_name(db)
    s = Session.for_user("sql", user.username, user.role)
    with LOCK:
        if not os.path.exists(s.db_file(db)):
            raise HTTPException(status_code=404, detail=f"Database '{db}' does not exist.")
        return {"message": run(s, parse_script(f"remove {db}", "sql")[0])}


# ---- tables ------------------------------------------------------------------------------
def table_info(s, name):
    t = s.db[name]
    if s.mode == "sql":
        from ..engines import rules as R
        cols = [{"name": c, "type": t["types"][c], "rules": R.describe_rules(t, c)} for c in t["columns"]]
        return {"name": name, "columns": cols, "rows": len(t["data"])}
    fields = []
    for rec in t:
        for k in rec:
            if k not in fields:
                fields.append(k)
    return {"name": name, "fields": fields, "rows": len(t)}


@router.get("/db/{db}/tables")
def list_tables(db: str, user=Depends(principal)):
    with LOCK:
        s = open_session(user, db)
        return {"database": db, "mode": s.mode, "tables": [table_info(s, n) for n in s.db]}


@router.get("/db/{db}/tables/{table}")
def table_schema(db: str, table: str, user=Depends(principal)):
    with LOCK:
        s = open_session(user, db)
        require_table(s, table)
        return table_info(s, table)


# ---- rows --------------------------------------------------------------------------------
@router.get("/db/{db}/tables/{table}/rows")
def get_rows(db: str, table: str, where: str = None, order: str = None, columns: str = None,
             limit: int = Query(100, ge=1, le=MAX_LIMIT), offset: int = Query(0, ge=0),
             user=Depends(principal)):
    """order=name or order=-age (descending), several separated by commas; columns=id,name; where=age > 18"""
    with LOCK:
        s = open_session(user, db)
        require_table(s, table)
        where = clean_where(where)
        cols = "*"
        if columns:
            cols = ", ".join(check_table_name(c.strip()) for c in columns.split(","))
        text = f"select {cols} from {table}"
        count_text = f"select count(*) as total from {table}"
        if where:
            text += f" where {where}"
            count_text += f" where {where}"
        if order:
            parts = []
            for item in order.split(","):
                item = item.strip()
                parts.append(f"{check_table_name(item[1:])} desc" if item.startswith("-") else check_table_name(item))
            text += " order by " + ", ".join(parts)
        text += f" limit {int(limit)} offset {int(offset)}"
        labels, rows = rows_as_dicts(s, parse_one(s, text, "select"))
        _, total = rows_as_dicts(s, parse_one(s, count_text, "select"))
        return {"columns": labels, "rows": rows, "count": len(rows), "total": total[0]["total"] if total else 0,
                "limit": limit, "offset": offset}


class NewRows(BaseModel):
    values: dict = None      # one row ...
    rows: list = None        # ... or several


@router.post("/db/{db}/tables/{table}/rows", status_code=201)
def add_rows(db: str, table: str, body: NewRows, user=Depends(principal)):
    batch = body.rows if body.rows is not None else ([body.values] if body.values is not None else None)
    if not batch or not all(isinstance(r, dict) and r for r in batch):
        raise HTTPException(status_code=400, detail='Send {"values": {...}} or {"rows": [{...}, ...]} with at least one field.')
    with LOCK:
        s = open_session(user, db)
        require_table(s, table)
        if s.mode == "nosql":
            for r in batch:
                for k in r:
                    check_table_name(k)
            text = f"include {table} {json.dumps(batch)}"
        else:
            keys = list(batch[0].keys())
            for k in keys:
                check_table_name(k)
            if any(list(r.keys()) != keys for r in batch):
                raise HTTPException(status_code=400, detail="Every row must have the same fields in the same order.")
            groups = ", ".join("(" + ", ".join(literal(r[k], "sql") for k in keys) + ")" for r in batch)
            text = f"include {table} ({', '.join(keys)}) values {groups}"
        return {"message": run(s, parse_one(s, text, "include"))}


class Changes(BaseModel):
    set: dict


@router.patch("/db/{db}/tables/{table}/rows")
def change_rows(db: str, table: str, body: Changes, where: str = None, user=Depends(principal)):
    where = clean_where(where)
    if not where:
        raise HTTPException(status_code=400, detail="A 'where' condition is required, e.g. ?where=id = 1")
    if not body.set:
        raise HTTPException(status_code=400, detail='Send {"set": {"field": value}}.')
    with LOCK:
        s = open_session(user, db)
        require_table(s, table)
        sets = ", ".join(f"{check_table_name(k)} = {literal(v, s.mode)}" for k, v in body.set.items())
        return {"message": run(s, parse_one(s, f"update {table} set {sets} where {where}", "update"))}


@router.delete("/db/{db}/tables/{table}/rows")
def remove_rows(db: str, table: str, where: str = None, user=Depends(principal)):
    where = clean_where(where)
    if not where:
        raise HTTPException(status_code=400, detail="A 'where' condition is required, e.g. ?where=id = 1. "
                                                    "To empty a table, use /execute.")
    with LOCK:
        s = open_session(user, db)
        require_table(s, table)
        verb = "exclude from" if s.mode == "sql" else "delete from"
        kind = "exclude" if s.mode == "sql" else "delete"
        return {"message": run(s, parse_one(s, f"{verb} {table} where {where}", kind))}


# ---- any command -------------------------------------------------------------------------
class Command(BaseModel):
    command: str


@router.post("/db/{db}/execute")
def execute(db: str, body: Command, mode: str = None, user=Depends(principal)):
    """Run one xdb command (see the command guide). A single SELECT also returns columns and rows as JSON."""
    with LOCK:
        s = open_session(user, db, mode)
        try:
            commands = parse_script(body.command, s.mode)
        except XdbError as e:
            raise fail(e)
        if not commands:
            raise HTTPException(status_code=400, detail="No command given.")
        for cmd in commands:
            if cmd.kind not in EXECUTE_KINDS:
                raise HTTPException(status_code=400, detail=f"'{cmd.kind.replace('_', ' ')}' is not available over the API. "
                                                            "Use the console or the web app for that.")
            permissions_ok(s, cmd.kind)
        outputs, result = [], {}
        for cmd in commands:
            outputs.append(run(s, cmd))
        if len(commands) == 1 and commands[0].kind == "select":
            labels, rows = rows_as_dicts(s, commands[0])
            result = {"columns": labels, "rows": rows}
        return {"output": "\n".join(outputs), **result}


# ---- semantic search (see xdb/ai/semantic.py) ------------------------------------------------------
@router.get("/db/{db}/tables/{table}/search")
def semantic_search(db: str, table: str, column: str, q: str, limit: int = Query(5, ge=1, le=50),
                    user=Depends(principal)):
    """Rows whose `column` text is most similar to q, best first. The column must be indexed first."""
    from ..ai import semantic
    with LOCK:
        s = open_session(user, db)
        require_table(s, table)
        check_table_name(column)
        try:
            results, info = semantic.search(s, table, column, q, limit)
        except XdbError as e:
            raise fail(e)
        return {"results": [{"score": score, "row": row} for score, row in results], **info}


class IndexRequest(BaseModel):
    column: str


@router.post("/db/{db}/tables/{table}/semantic-index")
def semantic_index(db: str, table: str, body: IndexRequest, user=Depends(principal)):
    """Build or refresh the search index of one text column (only new and changed rows are processed)."""
    from ..ai import semantic
    with LOCK:
        s = open_session(user, db)
        require_table(s, table)
        check_table_name(body.column)
        try:
            return semantic.build_index(s, table, body.column)
        except XdbError as e:
            raise fail(e)
