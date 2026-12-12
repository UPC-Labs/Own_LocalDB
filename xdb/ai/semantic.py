"""Semantic search: find rows by meaning (or at least by similarity), not by exact words.

The vectors live in a side file next to the database (shop.vectors), never inside the database itself,
so exports, imports and every existing command are unaffected. Each vector remembers a hash of the text
it came from, so an edited row is noticed (and not silently matched on old text).

    semantic index  TABLE COLUMN                   build or refresh (only changed rows are embedded again)
    semantic search TABLE COLUMN for TEXT [limit N]
    semantic status
    semantic drop   TABLE COLUMN
"""
import hashlib
import json
import os
import re

from ..core import permissions, storage
from ..datatypes import MISSING
from ..errors import XdbError
from . import embedding

MAX_ROWS = 5000          # keeps indexing quick on a laptop CPU
MAX_TEXT = 2000          # characters of one cell that are embedded
DEFAULT_LIMIT, MAX_LIMIT = 5, 50
NAME = re.compile(r"^\w+$")


# ---- the side file ------------------------------------------------------------------------------
def sidecar_path(session):
    return session.path[:-len(".json")] + ".vectors" if session.path.endswith(".json") else session.path + ".vectors"


def load_store(session):
    path = sidecar_path(session)
    if not os.path.exists(path):
        return {"version": 1, "indexes": {}}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or not isinstance(data.get("indexes"), dict):
            raise ValueError
        return data
    except (ValueError, OSError):
        raise XdbError(f"The search index file '{os.path.basename(path)}' is damaged. Delete it and run 'semantic index' again.")


def save_store(session, store):
    storage.save(sidecar_path(session), store)


def remove_sidecar(db_path):
    path = db_path[:-len(".json")] + ".vectors" if db_path.endswith(".json") else db_path + ".vectors"
    for p in (path, path + ".tmp"):
        try:
            os.remove(p)
        except OSError:
            pass


# ---- reading rows in either mode ---------------------------------------------------------------------
def _table_rows(session, table, column):
    """(key -> row dict) for every row that has text in `column`. Keys are the primary key / document id."""
    session.require_db()
    if not NAME.match(table or "") or not NAME.match(column or ""):
        raise XdbError("Table and column names may use letters, digits and _ only.")
    if table not in session.db:
        raise XdbError(f"Table '{table}' does not exist.")
    t = session.db[table]
    rows = {}
    if session.mode == "sql":
        cols = t["columns"]
        if column not in cols:
            raise XdbError(f"Column '{column}' does not exist in table '{table}'.")
        pk = (t.get("rules") or {}).get("primary_key")
        if not pk:
            raise XdbError(f"Table '{table}' has no PRIMARY KEY. Semantic search needs one so results stay linked to rows.")
        pi = cols.index(pk)
        for r in t["data"]:
            rows[str(r[pi])] = dict(zip(cols, r))
        return rows
    for rec in t:
        if isinstance(rec.get("id"), (int, str)):
            rows[str(rec["id"])] = rec
    return rows


def _text_of(row, column):
    v = row.get(column, None) if isinstance(row, dict) else None
    if v is None or v is MISSING:
        return None
    text = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)
    text = text.strip()
    return text[:MAX_TEXT] if text else None


def _hash(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


# ---- building -----------------------------------------------------------------------------------------------
def build_index(session, table, column):
    """Embed new and changed rows. All or nothing: the side file is written only when every embedding worked."""
    permissions.check(session.role, "semantic_index")
    session._refuse_in_tx()
    rows = _table_rows(session, table, column)
    wanted = {k: t for k, t in ((k, _text_of(r, column)) for k, r in rows.items()) if t}
    if len(wanted) > MAX_ROWS:
        raise XdbError(f"Too many rows to index ({len(wanted)}). The limit is {MAX_ROWS} per column to keep it fast.")
    first, fallback = embedding.choose()
    store = load_store(session)
    key = f"{table}.{column}"
    old = store["indexes"].get(key) or {}
    notice = ""
    for emb in (first, fallback):
        if emb is None:
            continue
        keep = old.get("rows", {}) if old.get("model") == emb.id else {}
        todo = [k for k, t in wanted.items() if keep.get(k, {}).get("h") != _hash(t)]
        try:
            vectors = emb.embed([wanted[k] for k in todo], role="document") if todo else []
        except embedding.EmbedUnavailable as e:
            if fallback is not None and emb is first:
                notice = (f"Note: {e}\nUsing the built-in matcher instead (finds similar words and typos, not meanings). "
                          "For real semantic search: install Ollama and run  ollama pull nomic-embed-text")
                continue
            raise
        new_rows = {k: keep[k] for k in wanted if k in keep and keep[k].get("h") == _hash(wanted[k])}
        for k, vec in zip(todo, vectors):
            new_rows[k] = {"h": _hash(wanted[k]), "v": vec}
        dim = len(next(iter(new_rows.values()))["v"]) if new_rows else (emb.dim or 0)
        store["indexes"][key] = {"model": emb.id, "dim": dim, "rows": new_rows}
        save_store(session, store)
        return {"table": table, "column": column, "model": emb.id, "indexed": len(new_rows),
                "embedded_now": len(todo), "removed": len([k for k in keep if k not in wanted]), "notice": notice}
    raise XdbError("No embedding method is available.")


# ---- searching -------------------------------------------------------------------------------------------------
def search(session, table, column, text, limit=DEFAULT_LIMIT):
    """Returns (results, info). results = [(score, row dict)], best first."""
    permissions.check(session.role, "select")
    text = (text or "").strip()
    if not text:
        raise XdbError("Give some text to search for.")
    if len(text) > MAX_TEXT:
        raise XdbError(f"The search text is too long ({MAX_TEXT} characters at most).")
    limit = max(1, min(int(limit), MAX_LIMIT))
    rows = _table_rows(session, table, column)
    store = load_store(session)
    idx = store["indexes"].get(f"{table}.{column}")
    if not idx:
        raise XdbError(f"'{table}.{column}' is not indexed yet. Run:  semantic index {table} {column}")
    emb = embedding.embedder_for(idx["model"])
    query = emb.embed([text], role="query")[0]
    scored, stale, unindexed = [], 0, 0
    for key, row in rows.items():
        t = _text_of(row, column)
        if not t:
            continue
        entry = idx["rows"].get(key)
        if entry is None:
            unindexed += 1
        elif entry["h"] != _hash(t):
            stale += 1               # edited since indexing: its old vector would describe old text, so skip it
        else:
            scored.append((embedding.cosine(query, entry["v"]), key))
    scored.sort(key=lambda p: (-p[0], p[1]))
    results = [(round(s, 4), rows[k]) for s, k in scored[:limit]]
    return results, {"model": idx["model"], "searched": len(scored), "unindexed": unindexed, "changed_since_index": stale,
                     "approximate": idx["model"] == embedding.BUILTIN_ID}


def status(session):
    session.require_db()
    store = load_store(session)
    return [{"index": k, "model": v["model"], "rows": len(v["rows"])} for k, v in sorted(store["indexes"].items())]


def drop(session, table, column):
    permissions.check(session.role, "semantic_index")
    store = load_store(session)
    if store["indexes"].pop(f"{table}.{column}", None) is None:
        raise XdbError(f"'{table}.{column}' has no search index.")
    save_store(session, store)


# ---- the console command ---------------------------------------------------------------------------------------------
USAGE = ("Semantic search:\n"
         "  semantic index  TABLE COLUMN                      (build or refresh; run again after adding rows)\n"
         "  semantic search TABLE COLUMN for YOUR TEXT [limit N]\n"
         "  semantic status\n"
         "  semantic drop   TABLE COLUMN")
_SEARCH = re.compile(r"^search\s+(\w+)\s+\(?(\w+)\)?\s+(?:for\s+)?(.+?)(?:\s+limit\s+(\d+))?$", re.I | re.S)
_TWO = re.compile(r"^(index|drop)\s+(\w+)\s+\(?(\w+)\)?$", re.I)


def run_command(session, rest):
    from ..engines.sql import render_table
    rest = rest.strip()
    if rest.lower() == "status":
        info = status(session)
        return "\n".join(f"{i['index']}: {i['rows']} rows, model {i['model']}" for i in info) if info else "No search indexes yet."
    m = _TWO.match(rest)
    if m:
        verb, table, column = m.group(1).lower(), m.group(2), m.group(3)
        if verb == "drop":
            drop(session, table, column)
            return f"Search index for '{table}.{column}' removed."
        r = build_index(session, table, column)
        msg = (f"Indexed {r['indexed']} row(s) of {table}.{column} ({r['embedded_now']} embedded now) with {r['model']}."
               + (f" {r['removed']} vector(s) for deleted rows removed." if r["removed"] else ""))
        return (r["notice"] + "\n" if r["notice"] else "") + msg
    m = _SEARCH.match(rest)
    if m:
        table, column, text, limit = m.group(1), m.group(2), m.group(3), m.group(4)
        results, info = search(session, table, column, text, int(limit) if limit else DEFAULT_LIMIT)
        notes = []
        if info["approximate"]:
            notes.append("(built-in matcher: matches similar words and typos, not meanings)")
        if info["unindexed"] or info["changed_since_index"]:
            notes.append(f"{info['unindexed']} new and {info['changed_since_index']} edited row(s) are not searchable yet: "
                         f"run  semantic index {table} {column}")
        if not results:
            return "No indexed rows to search." + ("\n" + "\n".join(notes) if notes else "")
        labels = ["score"] + _labels(session, table, results)
        body = render_table(labels, [[s] + [row.get(c, None) for c in labels[1:]] for s, row in results])
        return body + ("\n" + "\n".join(notes) if notes else "")
    return USAGE


def _labels(session, table, results):
    if session.mode == "sql":
        return list(session.db[table]["columns"])
    labels = []
    for _, row in results:
        for k in row:
            if k not in labels:
                labels.append(k)
    return labels
