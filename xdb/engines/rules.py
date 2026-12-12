"""A table's rules (PRIMARY KEY, UNIQUE, NOT NULL, DEFAULT, AUTO_INCREMENT) and its indexes.

Stored inside the table in the .json file. Old files without these keys keep working:

    "rules":   {"primary_key": col|None, "unique": [cols], "not_null": [cols],
                "defaults": {col: value}, "default_now": [cols], "auto": col|None}
    "indexes": [cols you asked for with INDEX table (col)]
"""
from datetime import datetime

from ..errors import XdbError
from .values import cmp_key


def rules_of(table):
    r = table.get("rules") or {}
    return {"primary_key": r.get("primary_key"), "unique": list(r.get("unique", [])),
            "not_null": list(r.get("not_null", [])), "defaults": dict(r.get("defaults", {})),
            "default_now": list(r.get("default_now", [])), "auto": r.get("auto")}


def describe_rules(table, col):
    r = rules_of(table)
    parts = []
    if r["primary_key"] == col:
        parts.append("PRIMARY KEY")
    if col in r["not_null"]:
        parts.append("NOT NULL")
    if col in r["unique"]:
        parts.append("UNIQUE")
    if r["auto"] == col:
        parts.append("AUTO_INCREMENT")
    if col in r["default_now"]:
        parts.append("DEFAULT CURRENT_TIMESTAMP")
    elif col in r["defaults"]:
        v = r["defaults"][col]
        parts.append("DEFAULT NULL" if v is None else f"DEFAULT {v!r}")
    return ", ".join(parts)


def unique_columns(table):
    r = rules_of(table)
    cols = list(r["unique"])
    if r["primary_key"] and r["primary_key"] not in cols:
        cols.insert(0, r["primary_key"])
    return cols


def required_columns(table):
    r = rules_of(table)
    cols = list(r["not_null"])
    if r["primary_key"] and r["primary_key"] not in cols:
        cols.insert(0, r["primary_key"])
    return cols


def default_value(table, col):
    r = rules_of(table)
    if col in r["default_now"]:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return r["defaults"].get(col)


def check_not_null(table, row):
    for col in required_columns(table):
        if row[table["columns"].index(col)] is None:
            raise XdbError(f"NOT NULL constraint failed: column '{col}' cannot be empty (NULL).")


def duplicate_error(table, col, value):
    kind = "PRIMARY KEY" if rules_of(table)["primary_key"] == col else "UNIQUE"
    return XdbError(f"{kind} constraint failed: '{col}' already has the value {value!r}.")


def check_unique_after_update(table, updates, changed_cols):
    """updates: {row position: new row}. Make sure no unique column ends up with a repeated value."""
    for col in changed_cols:
        if col not in unique_columns(table):
            continue
        idx = table["columns"].index(col)
        seen = set()
        for pos, row in enumerate(table["data"]):
            v = updates.get(pos, row)[idx]
            if v is None:
                continue
            key = cmp_key(v)
            if key in seen:
                raise duplicate_error(table, col, v)
            seen.add(key)
