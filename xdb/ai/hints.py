"""Offline 'Did you mean ...?' help for common mistakes. Needs no AI and no internet."""
import difflib
import re

_COLUMN = re.compile(r"Column '([^']+)' does not exist")
_TABLE = re.compile(r"Table '([^']+)' (?:does not exist|not found)")


def _names(session):
    db = session.db or {}
    tables = list(db.keys())
    columns = []
    for t in db.values():
        cols = t["columns"] if isinstance(t, dict) else [k for rec in t for k in rec]
        for c in cols:
            if c not in columns:
                columns.append(c)
    return tables, columns


def add_hint(session, message):
    """Return the message with a suggestion appended when a close name exists."""
    if session.db is None:
        return message
    tables, columns = _names(session)
    for pattern, pool, label in ((_COLUMN, columns, "column"), (_TABLE, tables, "table")):
        m = pattern.search(message)
        if m:
            wanted = m.group(1).split(".")[-1]
            close = difflib.get_close_matches(wanted, pool, n=1, cutoff=0.6) or \
                difflib.get_close_matches(wanted.lower(), [p.lower() for p in pool], n=1, cutoff=0.6)
            if close:
                real = next(p for p in pool if p.lower() == close[0].lower())
                return f"{message}\nDid you mean {label} '{real}'?"
            return message
    return message
