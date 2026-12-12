"""Workbench data: tables, columns, guessed relationships, and text exports (Mermaid ER diagram, schema as xdb commands).

xdb has no foreign keys, so relationships are GUESSED from names, and shown as guesses:
a column named  student_id  (or  studentid) that is a whole number, in a table that is not 'students', links to the primary key of a
table called student / students / studentes / (y -> ies). Nothing here changes the database.
"""
import re

from .engines import rules as R

ID_RE = re.compile(r"^(?P<stem>[A-Za-z][A-Za-z0-9_]*?)_?id$", re.I)


def _plurals(stem):
    s = stem.lower()
    out = {s, s + "s", s + "es"}
    if s.endswith("y"):
        out.add(s[:-1] + "ies")
    if s.endswith("s"):
        out.add(s[:-1])
    return out


def _kind(v):
    if isinstance(v, bool):
        return "BOOL"
    if isinstance(v, int):
        return "INT"
    if isinstance(v, float):
        return "FLOAT"
    if isinstance(v, list):
        return "LIST"
    if isinstance(v, dict):
        return "OBJECT"
    return "TEXT"


def tables_of(session):
    """[{name, rows, columns: [{name, type, pk, unique, not_null, auto}], indexes}] for a SQL or NoSQL database."""
    out = []
    db = session.db or {}
    for name, t in db.items():
        if session.mode == "sql":
            r = R.rules_of(t)
            cols = [{"name": c, "type": t["types"].get(c, "TEXT"), "pk": r["primary_key"] == c, "unique": c in r["unique"],
                     "not_null": c in r["not_null"], "auto": r["auto"] == c} for c in t["columns"]]
            out.append({"name": name, "rows": len(t["data"]), "columns": cols, "indexes": list(t.get("indexes", []))})
        else:
            fields, types = [], {}
            for doc in t:
                for k, v in doc.items():
                    if k not in types or (types[k] == "TEXT" and v is not None and _kind(v) != "TEXT"):
                        if k not in fields:
                            fields.append(k)
                        if v is not None or k not in types:
                            types[k] = _kind(v) if v is not None else "TEXT"
            cols = [{"name": k, "type": types[k], "pk": k == "id", "unique": k == "id", "not_null": False, "auto": k == "id"} for k in fields]
            out.append({"name": name, "rows": len(t), "columns": cols, "indexes": []})
    return out


def relations(tables):
    """Guess links. -> [{from_table, from_column, to_table, to_column, kind}]"""
    by_name = {t["name"].lower(): t for t in tables}
    found, seen = [], set()
    for t in tables:
        for c in t["columns"]:
            if c["pk"] or c["type"] not in ("INT", "TEXT") or c["name"].lower() == "id":
                continue
            m = ID_RE.match(c["name"])
            if not m:
                continue
            for cand in sorted(_plurals(m.group("stem"))):
                target = by_name.get(cand)
                if target is None or target["name"] == t["name"]:
                    continue
                key = next((x for x in target["columns"] if x["pk"]), None) or next((x for x in target["columns"] if x["name"].lower() == "id"), None)
                if key is None or key["type"] != c["type"]:
                    continue
                if (t["name"], c["name"]) in seen:
                    break
                seen.add((t["name"], c["name"]))
                found.append({"from_table": t["name"], "from_column": c["name"], "to_table": target["name"], "to_column": key["name"],
                              "kind": "one-to-one" if c["unique"] else "many-to-one"})
                break
    return found


def mermaid(tables, rels):
    """Text for a Mermaid ER diagram (paste into any Mermaid viewer, GitHub or Notion)."""
    lines = ["erDiagram"]
    for t in tables:
        lines.append(f"  {t['name']} {{")
        for c in t["columns"]:
            flag = " PK" if c["pk"] else (" FK" if any(r["from_table"] == t["name"] and r["from_column"] == c["name"] for r in rels) else "")
            lines.append(f"    {c['type']} {c['name']}{flag}")
        lines.append("  }")
    for r in rels:
        arrow = "||--||" if r["kind"] == "one-to-one" else "}o--||"
        lines.append(f"  {r['from_table']} {arrow} {r['to_table']} : \"{r['from_column']}\"")
    return "\n".join(lines)


def schema_commands(session):
    """The database's structure as xdb commands (no rows), so it can be recreated elsewhere."""
    lines = []
    for name, t in (session.db or {}).items():
        if session.mode != "sql":
            lines.append(f"make {name}")
            continue
        r = R.rules_of(t)
        parts = []
        for c in t["columns"]:
            bits = [c, t["types"].get(c, "TEXT")]
            if r["primary_key"] == c:
                bits.append("PRIMARY KEY")
            if r["auto"] == c:
                bits.append("AUTO_INCREMENT")
            if c in r["not_null"] and r["primary_key"] != c:
                bits.append("NOT NULL")
            if c in r["unique"] and r["primary_key"] != c:
                bits.append("UNIQUE")
            if c in r["default_now"]:
                bits.append("DEFAULT NOW")
            elif c in r["defaults"] and r["defaults"][c] is not None:
                v = r["defaults"][c]
                bits.append("DEFAULT " + ("'" + v.replace("'", "''") + "'" if isinstance(v, str) else repr(v)))
            parts.append(" ".join(bits))
        lines.append(f"make {name} ({', '.join(parts)})")
        auto = set(R.unique_columns(t))
        lines += [f"index {name} ({c})" for c in t.get("indexes", []) if c not in auto]
    return "\n".join(lines)


def build(session):
    tables = tables_of(session)
    rels = relations(tables)
    return {"mode": session.mode, "tables": tables, "relations": rels, "mermaid": mermaid(tables, rels), "schema": schema_commands(session)}


# ---- forward engineering: real SQL for other databases ------------------------------------------------------------------
DIALECTS = ("postgres", "mysql", "sqlite")
_TYPES = {
    "postgres": {"INT": "INTEGER", "FLOAT": "DOUBLE PRECISION", "TEXT": "TEXT", "TIMESTAMP": "TIMESTAMP"},
    "mysql": {"INT": "INT", "FLOAT": "DOUBLE", "TEXT": "TEXT", "TIMESTAMP": "TIMESTAMP NULL"},
    "sqlite": {"INT": "INTEGER", "FLOAT": "REAL", "TEXT": "TEXT", "TIMESTAMP": "TIMESTAMP"},
}


def _q(name, dialect):
    return f"`{name}`" if dialect == "mysql" else f'"{name}"'


def _order(tables, rels):
    """Tables that others point to come first, so FOREIGN KEY lines work in PostgreSQL and MySQL. Cycles keep their original order."""
    deps = {t["name"]: {r["to_table"] for r in rels if r["from_table"] == t["name"]} for t in tables}
    done, out = set(), []
    for _ in range(len(tables) + 1):
        for t in tables:
            n = t["name"]
            if n not in done and deps[n] <= done:
                done.add(n)
                out.append(t)
    return out + [t for t in tables if t["name"] not in done]


def ddl(session, dialect="postgres", foreign_keys=False):
    """CREATE TABLE / CREATE INDEX text for PostgreSQL, MySQL or SQLite. SQL databases only. Nothing is changed in xdb."""
    if dialect not in DIALECTS:
        raise ValueError("dialect must be one of: " + ", ".join(DIALECTS))
    if session.mode != "sql":
        raise ValueError("SQL output needs a SQL database. NoSQL collections have no fixed columns.")
    tables = tables_of(session)
    rels = relations(tables) if foreign_keys else []
    by = {t["name"]: t for t in tables}
    out = []
    for t in _order(tables, rels):
        raw = session.db[t["name"]]
        r = R.rules_of(raw)
        keyed = {c for c in r["unique"]} | ({r["primary_key"]} if r["primary_key"] else set()) | set(raw.get("indexes", []))
        lines = []
        for c in t["columns"]:
            n, ty = c["name"], c["type"]
            if c["pk"] and c["auto"] and ty == "INT":
                sql = {"postgres": "SERIAL PRIMARY KEY", "mysql": "INT AUTO_INCREMENT PRIMARY KEY", "sqlite": "INTEGER PRIMARY KEY AUTOINCREMENT"}[dialect]
                lines.append(f"  {_q(n, dialect)} {sql}")
                continue
            sql = _TYPES[dialect].get(ty, "TEXT")
            if dialect == "mysql" and ty == "TEXT" and n in keyed:
                sql = "VARCHAR(255)"
            if ty == "TIMESTAMP" and dialect == "mysql" and n in r["default_now"]:
                sql = "TIMESTAMP"
            bits = [_q(n, dialect), sql]
            if c["pk"]:
                bits.append("PRIMARY KEY")
            else:
                if c["not_null"]:
                    bits.append("NOT NULL")
                if c["unique"]:
                    bits.append("UNIQUE")
            if n in r["default_now"]:
                bits.append("DEFAULT CURRENT_TIMESTAMP")
            elif n in r["defaults"] and r["defaults"][n] is not None:
                v = r["defaults"][n]
                bits.append("DEFAULT " + ("'" + v.replace("'", "''") + "'" if isinstance(v, str) else repr(v)))
            lines.append("  " + " ".join(bits))
        for rel in rels:
            if rel["from_table"] == t["name"]:
                to = by[rel["to_table"]]
                lines.append(f"  FOREIGN KEY ({_q(rel['from_column'], dialect)}) REFERENCES {_q(to['name'], dialect)} ({_q(rel['to_column'], dialect)})")
        out.append(f"CREATE TABLE {_q(t['name'], dialect)} (\n" + ",\n".join(lines) + "\n);")
        auto = set(R.unique_columns(raw))
        for c in raw.get("indexes", []):
            if c not in auto:
                out.append(f"CREATE INDEX {_q('idx_' + t['name'] + '_' + c, dialect)} ON {_q(t['name'], dialect)} ({_q(c, dialect)});")
    return "\n\n".join(out) + ("\n" if out else "")
