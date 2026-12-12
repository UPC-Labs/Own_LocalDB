"""SQL script import: reads CREATE TABLE and INSERT statements.

Works with the scripts xdb exports and with typical mysqldump, sqlite3 .dump and
pg_dump --inserts files. Everything that is not table data (SET, BEGIN, COMMIT,
CREATE INDEX, ...) is skipped. PostgreSQL 'COPY ... FROM stdin' data is refused.
"""
import re

from ..errors import XdbError
from .common import ImportTable

_NUM = re.compile(r"\d+\.?\d*([eE][+-]?\d+)?|\.\d+([eE][+-]?\d+)?")
_WORD = re.compile(r"[A-Za-z_][\w$]*")


def _statements(text):
    """Split a script on ';' while respecting quotes and comments."""
    backslash = "`" in text or "ENGINE=" in text.upper()
    out, buf, i, n = [], [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch in "'\"`":
            j = i + 1
            while j < n:
                if backslash and ch == "'" and text[j] == "\\":
                    j += 2
                    continue
                if text[j] == ch:
                    if j + 1 < n and text[j + 1] == ch:
                        j += 2
                        continue
                    break
                j += 1
            if j >= n:
                raise XdbError("The SQL file has a quote that is never closed.")
            buf.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("--", i):
            j = text.find("\n", i)
            i = n if j == -1 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j == -1 else j + 2
            buf.append(" ")
        elif ch == ";":
            out.append("".join(buf))
            buf = []
            i += 1
        else:
            buf.append(ch)
            i += 1
    out.append("".join(buf))
    return [s.strip() for s in out if s.strip()], backslash


def _tokens(stmt, backslash):
    toks, i, n = [], 0, len(stmt)
    while i < n:
        ch = stmt[i]
        if ch.isspace():
            i += 1
        elif ch in "'\"`":
            j = i + 1
            parts = []
            while j < n:
                if backslash and ch == "'" and stmt[j] == "\\" and j + 1 < n:
                    esc = stmt[j + 1]
                    parts.append({"n": "\n", "t": "\t", "r": "\r", "0": "\0"}.get(esc, esc))
                    j += 2
                    continue
                if stmt[j] == ch:
                    if j + 1 < n and stmt[j + 1] == ch:
                        parts.append(ch)
                        j += 2
                        continue
                    break
                parts.append(stmt[j])
                j += 1
            toks.append(("str" if ch == "'" else "qid", "".join(parts)))
            i = j + 1
        else:
            m = _NUM.match(stmt, i) if (ch.isdigit() or ch == ".") else None
            if m:
                toks.append(("num", m.group()))
                i = m.end()
                continue
            m = _WORD.match(stmt, i)
            if m:
                toks.append(("word", m.group()))
                i = m.end()
                continue
            toks.append(("sym", ch))
            i += 1
    return toks


def _is_word(tok, *words):
    return tok is not None and tok[0] == "word" and tok[1].upper() in words


def _map_type(words):
    first = words[0].upper() if words else ""
    if first in {"INT", "INTEGER", "BIGINT", "SMALLINT", "TINYINT", "MEDIUMINT", "SERIAL", "BIGSERIAL",
                 "SMALLSERIAL", "INT2", "INT4", "INT8", "BOOL", "BOOLEAN", "BIT"}:
        return "INT"
    if first in {"FLOAT", "DOUBLE", "REAL", "DECIMAL", "NUMERIC", "NUMBER", "FLOAT4", "FLOAT8"}:
        return "FLOAT"
    if first in {"TIMESTAMP", "DATETIME", "DATE", "TIME", "TIMESTAMPTZ", "YEAR"}:
        return "TIMESTAMP"
    return "TEXT"


_TABLE_CONSTRAINTS = {"PRIMARY", "KEY", "UNIQUE", "CONSTRAINT", "FOREIGN", "CHECK", "INDEX", "FULLTEXT",
                      "SPATIAL", "EXCLUDE", "LIKE"}
_COLUMN_MODIFIERS = {"NOT", "NULL", "DEFAULT", "PRIMARY", "UNIQUE", "REFERENCES", "CHECK", "COLLATE",
                     "AUTO_INCREMENT", "AUTOINCREMENT", "GENERATED", "COMMENT", "CHARACTER", "ON",
                     "UNSIGNED", "ZEROFILL", "IDENTITY", "CONSTRAINT"}


def _table_name(toks, i):
    """Read a possibly qualified name (schema.table). Returns (name, next_index)."""
    if i >= len(toks) or toks[i][0] not in ("word", "qid"):
        raise XdbError("The SQL file has a statement with a missing table name.")
    name = toks[i][1]
    i += 1
    while i + 1 < len(toks) and toks[i] == ("sym", ".") and toks[i + 1][0] in ("word", "qid"):
        name = toks[i + 1][1]
        i += 2
    return name, i


def _split_top_level(toks):
    parts, depth, cur = [], 0, []
    for t in toks:
        if t == ("sym", "("):
            depth += 1
        elif t == ("sym", ")"):
            depth -= 1
        if t == ("sym", ",") and depth == 0:
            parts.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        parts.append(cur)
    return parts


def _create_table(toks, tables):
    i = 1
    while i < len(toks) and not _is_word(toks[i], "TABLE"):
        i += 1
    i += 1
    if _is_word(toks[i] if i < len(toks) else None, "IF"):
        i += 3  # IF NOT EXISTS
    name, i = _table_name(toks, i)
    if i >= len(toks) or toks[i] != ("sym", "("):
        return  # e.g. CREATE TABLE x AS SELECT ...
    depth, j = 0, i
    while j < len(toks):
        if toks[j] == ("sym", "("):
            depth += 1
        elif toks[j] == ("sym", ")"):
            depth -= 1
            if depth == 0:
                break
        j += 1
    columns, types = [], {}
    for part in _split_top_level(toks[i + 1:j]):
        if not part:
            continue
        if part[0][0] == "word" and part[0][1].upper() in _TABLE_CONSTRAINTS:
            continue
        col = part[0][1]
        type_words = []
        for t in part[1:]:
            if t[0] == "word" and t[1].upper() in _COLUMN_MODIFIERS:
                break
            if t[0] == "word":
                type_words.append(t[1])
            elif t == ("sym", "("):
                break
        columns.append(col)
        types[col] = _map_type(type_words)
    tables[name] = ImportTable(name, columns, [], types)


def _value(toks, i):
    t = toks[i] if i < len(toks) else None
    if t is None:
        raise XdbError("An INSERT statement ended too early.")
    sign = 1
    if t == ("sym", "-") or t == ("sym", "+"):
        sign = -1 if t[1] == "-" else 1
        i += 1
        t = toks[i] if i < len(toks) else None
        if t is None or t[0] != "num":
            raise XdbError("An INSERT statement has a stray '-' or '+'.")
    if t[0] == "num":
        text = t[1]
        value = float(text) if any(c in text for c in ".eE") else int(text)
        return sign * value, i + 1
    if t[0] == "str":
        return t[1], i + 1
    if t[0] == "word":
        up = t[1].upper()
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        if nxt == ("sym", "(") or up not in ("NULL", "TRUE", "FALSE"):
            raise XdbError(f"Cannot import the value '{t[1]}': functions and expressions inside INSERT are not supported.")
        return (None if up == "NULL" else up == "TRUE"), i + 1
    raise XdbError("An INSERT statement has a value xdb cannot read.")


def _insert(toks, tables):
    i = 1
    while i < len(toks) and not _is_word(toks[i], "INTO"):
        i += 1
    i += 1
    name, i = _table_name(toks, i)
    cols = None
    if i < len(toks) and toks[i] == ("sym", "("):
        cols, i = [], i + 1
        while i < len(toks) and toks[i] != ("sym", ")"):
            if toks[i][0] in ("word", "qid"):
                cols.append(toks[i][1])
            i += 1
        i += 1
    if not _is_word(toks[i] if i < len(toks) else None, "VALUES", "VALUE"):
        raise XdbError(f"The INSERT into '{name}' is not a VALUES list (INSERT ... SELECT is not supported).")
    i += 1
    table = tables.get(name)
    if table is None:
        if cols is None:
            raise XdbError(f"INSERT into '{name}' has no column list and no CREATE TABLE came before it.")
        table = tables[name] = ImportTable(name, list(cols), [], None)
    if cols is None:
        cols = table.columns
    for c in cols:
        if c not in table.columns:
            raise XdbError(f"INSERT into '{name}' uses column '{c}' which the table does not have.")
    while i < len(toks):
        if toks[i] != ("sym", "("):
            break
        i += 1
        values = []
        while True:
            v, i = _value(toks, i)
            values.append(v)
            if i < len(toks) and toks[i] == ("sym", ","):
                i += 1
                continue
            break
        if i >= len(toks) or toks[i] != ("sym", ")"):
            raise XdbError(f"A row in the INSERT into '{name}' is missing a closing bracket.")
        i += 1
        if len(values) != len(cols):
            raise XdbError(f"A row in the INSERT into '{name}' has {len(values)} values for {len(cols)} columns.")
        by_name = dict(zip(cols, values))
        table.rows.append([by_name.get(c) for c in table.columns])
        if i < len(toks) and toks[i] == ("sym", ","):
            i += 1


def read(text):
    stmts, backslash = _statements(text)
    tables = {}
    skipped = 0
    for stmt in stmts:
        toks = _tokens(stmt, backslash)
        if not toks or toks[0][0] != "word":
            skipped += 1
            continue
        head = toks[0][1].upper()
        if head == "CREATE" and any(_is_word(t, "TABLE") for t in toks[:5]) and not any(
                _is_word(t, "INDEX", "VIEW") for t in toks[1:3]):
            _create_table(toks, tables)
        elif head in ("INSERT", "REPLACE"):
            _insert(toks, tables)
        elif head == "COPY":
            raise XdbError("This looks like a PostgreSQL 'COPY ... FROM stdin' dump. "
                           "Create it again with 'pg_dump --inserts' so it contains INSERT statements.")
        else:
            skipped += 1
    if not tables:
        raise XdbError("No CREATE TABLE or INSERT statements were found in the SQL file.")
    return list(tables.values())
