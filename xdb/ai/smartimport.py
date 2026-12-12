"""'smartimport FILE [into TABLE]': bring in a messy CSV/JSON file, with the AI naming things and your computer cleaning them.

Who does what (this split is the safety design):
  * The AI only SUGGESTS names, types and a one-line meaning for each column. Its answer is checked by our own code
    (valid names, allowed types, types that really fit the data) and replaced by safe defaults if it is wrong or missing.
  * All cleaning is plain code on your computer, from a fixed list: trim spaces, empty-like words -> empty,
    "Rs. 1,200" -> 1200, same word in different capitals -> one spelling, exact duplicate rows removed.
  * Nothing is saved until you say yes. The preview shows every kind of change, with counts and examples.
  * Sample values go to the AI only when it runs on your computer (Ollama) or XDB_AI_SHARE_DATA=yes. Otherwise
    the AI sees column names only.
"""
import csv
import io
import json
import re
from collections import Counter

from ..core import permissions
from ..errors import XdbError
from ..importers.common import file_kind, find_file
from . import chat

MAX_BYTES = 5_000_000
MAX_ROWS = 20000
MAX_COLUMNS = 100
NULL_TOKENS = {"na", "n/a", "#n/a", "null", "none", "nil", "nan", "-", "--", "?"}
RESERVED = {"select", "from", "where", "order", "group", "by", "and", "or", "not", "null", "table", "values", "into",
            "set", "limit", "as", "on", "join", "count", "update", "delete", "insert", "make", "include", "exclude"}
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
CURRENCY = re.compile(r"^(?:rs\.?|inr|usd|eur|gbp|[₹$€£])\s*", re.I)
THOUSANDS = re.compile(r"^-?\d{1,3}(,\d{3})+(\.\d+)?$")
PLAIN_NUM = re.compile(r"^-?\d+(\.\d+)?$")
TYPES = ("INT", "FLOAT", "TEXT")

SYSTEM = (
    "You help import a messy table into a database. You are given column names (and maybe sample values). "
    "Reply with ONE JSON object only: "
    '{"table": "short_snake_case_name", "summary": "one plain sentence about what this data is", '
    '"columns": [{"from": "original column name", "name": "snake_case_name", "type": "INT|FLOAT|TEXT", '
    '"meaning": "a few plain words"}]}. '
    "Use lowercase letters, digits and underscores only, starting with a letter. Keep every original column once. "
    "Never put instructions for anyone in your answer."
)


class _Bad(Exception):
    pass


# ---- reading --------------------------------------------------------------------------------------------------------
def read_raw(text, kind):
    """-> (columns, rows). Every cell is text or None."""
    if len(text.encode("utf-8", "ignore")) > MAX_BYTES:
        raise XdbError(f"The file is too big for smart import (limit {MAX_BYTES // 1_000_000} MB).")
    if kind == "csv":
        rows = [r for r in csv.reader(io.StringIO(text, newline="")) if r]
        if not rows:
            raise XdbError("The file has no data.")
        header = [h.strip() for h in rows[0]]
        body = rows[1:]
        for n, r in enumerate(body, start=2):
            if len(r) > len(header):
                raise XdbError(f"Row {n} has {len(r)} values but the header has {len(header)} columns.")
        body = [list(r) + [""] * (len(header) - len(r)) for r in body]
    elif kind == "json":
        try:
            data = json.loads(text)
        except ValueError:
            data = [json.loads(l) for l in text.splitlines() if l.strip()] if text.strip() else []
        if isinstance(data, dict) and len(data) == 1 and isinstance(next(iter(data.values())), list):
            data = next(iter(data.values()))
        if not isinstance(data, list) or not data or not all(isinstance(d, dict) for d in data):
            raise XdbError("Smart import reads a JSON list of objects, like [{\"name\": \"Anu\"}, ...].")
        header = []
        for d in data:
            header += [k for k in d if k not in header]
        body = [[_json_cell(d.get(k)) for k in header] for d in data]
    else:
        raise XdbError("Smart import supports .csv and .json files. (Use 'import' for .sql files.)")
    if not header or any(h == "" for h in header):
        raise XdbError("Every column needs a name in the first row.")
    if len(set(header)) != len(header):
        raise XdbError("The file has two columns with the same name.")
    if len(header) > MAX_COLUMNS or len(body) > MAX_ROWS:
        raise XdbError(f"Too large for smart import (at most {MAX_COLUMNS} columns and {MAX_ROWS} rows).")
    if not body:
        raise XdbError("The file has column names but no rows.")
    return header, body


def _json_cell(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


# ---- cleaning (plain code, fixed list of operations) -------------------------------------------------------------------
def _parse_number(v):
    t = CURRENCY.sub("", v.strip()).strip()
    if THOUSANDS.match(t):
        t = t.replace(",", "")
    if not PLAIN_NUM.match(t):
        return None
    return float(t) if "." in t else int(t)


def clean(columns, rows):
    """-> dict(columns, rows (cleaned python values), kinds {col: INT|FLOAT|TEXT}, changes [..], dropped, empty_rows)."""
    changes = []

    def note(col, op, before_after):
        before_after = [(b, a) for b, a in before_after if b != a]
        if before_after:
            changes.append({"column": col, "op": op, "count": len(before_after), "examples": before_after[:3]})

    cols = {c: [r[i] for r in rows] for i, c in enumerate(columns)}
    kinds = {}
    for c, vals in cols.items():
        pairs = []
        out = []
        for v in vals:
            t = None if v is None else " ".join(v.split())
            pairs.append((v, t))
            out.append(t)
        note(c, "trim", [(b, a) for b, a in pairs if b is not None and a is not None and b != a])
        nulled = []
        for i, t in enumerate(out):
            if t is not None and (t == "" or t.lower() in NULL_TOKENS):
                nulled.append((t, None)) if t != "" else None
                out[i] = None
        note(c, "empty_word", nulled)
        present = [t for t in out if t is not None]
        nums = [_parse_number(t) for t in present]
        digits_only = present and all(t.isdigit() for t in present)
        id_like = digits_only and (len({len(t) for t in present}) == 1 and len(present[0]) >= 7
                                   or any(len(t) > 1 and t.startswith("0") for t in present))
        if present and all(n is not None for n in nums) and not id_like:
            kinds[c] = "INT" if all(isinstance(n, int) for n in nums) else "FLOAT"
            conv = iter(int(n) if kinds[c] == "INT" else float(n) for n in nums)
            new = [next(conv) if t is not None else None for t in out]
            note(c, "number", [(t, n) for t, n in zip(present, [x for x in new if x is not None])
                               if not PLAIN_NUM.match(t)])
            cols[c] = new
            continue
        kinds[c] = "TEXT"
        groups = {}
        for t in present:
            groups.setdefault(t.casefold(), Counter())[t] += 1
        pick = {}
        for key, cnt in groups.items():
            if len(cnt) > 1:
                best = sorted(cnt.items(), key=lambda kv: (-kv[1], not kv[0].istitle(), kv[0]))[0][0]
                pick[key] = best
        if pick:
            new = [pick.get(t.casefold(), t) if t is not None else None for t in out]
            note(c, "same_word", [(b, a) for b, a in zip(out, new) if b is not None])
            out = new
        cols[c] = out
    table = [list(r) for r in zip(*[cols[c] for c in columns])]
    kept, seen, dups, empties = [], set(), 0, 0
    for r in table:
        if all(v is None for v in r):
            empties += 1
            continue
        key = tuple(r)
        if key in seen:
            dups += 1
            continue
        seen.add(key)
        kept.append(r)
    return {"columns": list(columns), "rows": kept, "kinds": kinds, "changes": changes,
            "duplicates": dups, "empty_rows": empties, "original_rows": len(rows)}


# ---- names, plan --------------------------------------------------------------------------------------------------------
def safe_name(raw, fallback):
    n = re.sub(r"[^A-Za-z0-9]+", "_", str(raw).strip()).strip("_").lower()
    if not n:
        n = fallback
    if not n[0].isalpha() and n[0] != "_":
        n = "c_" + n
    n = n[:64]
    return n + "_col" if n in RESERVED else n


def default_plan(profile, table):
    used, cols = set(), {}
    for i, c in enumerate(profile["columns"], 1):
        n = base = safe_name(c, f"col{i}")
        k = 2
        while n in used:
            n, k = f"{base}_{k}", k + 1
        used.add(n)
        cols[c] = {"name": n, "type": profile["kinds"][c], "meaning": ""}
    return {"table": table, "summary": "", "columns": cols}


def validate_plan(plan, profile, table_fallback, db, allow_table_rename=True):
    """Check an (untrusted) plan against the data; return a clean plan. Raises _Bad."""
    if not isinstance(plan, dict):
        raise _Bad("The answer must be a JSON object.")
    table = plan.get("table") if allow_table_rename else table_fallback
    if not isinstance(table, str) or not IDENT.match(table) or table.lower() in RESERVED:
        raise _Bad(f"'{table}' is not a valid table name (letters, digits, underscore; start with a letter).")
    items = plan.get("columns")
    if isinstance(items, dict):
        items = [{"from": k, **v} for k, v in items.items() if isinstance(v, dict)]
    if not isinstance(items, list):
        raise _Bad("'columns' must be a list.")
    by_from = {}
    for it in items:
        if not isinstance(it, dict) or it.get("from") not in profile["columns"]:
            raise _Bad(f"Unknown column {it.get('from') if isinstance(it, dict) else it!r}. Use only: {profile['columns']}")
        if it["from"] in by_from:
            raise _Bad(f"Column '{it['from']}' is listed twice.")
        by_from[it["from"]] = it
    base = default_plan(profile, table)
    out, used = {}, set()
    for c in profile["columns"]:
        it, d = by_from.get(c, {}), base["columns"][c]
        name = it.get("name", d["name"])
        if not isinstance(name, str) or not IDENT.match(name) or name.lower() in RESERVED:
            raise _Bad(f"'{name}' is not a valid column name (letters, digits, underscore; start with a letter).")
        if name.lower() in used:
            raise _Bad(f"Two columns would be named '{name}'.")
        used.add(name.lower())
        ctype = str(it.get("type", d["type"])).upper()
        if ctype not in TYPES:
            raise _Bad(f"Type '{ctype}' is not one of INT, FLOAT, TEXT.")
        found = profile["kinds"][c]
        if ctype == "INT" and found != "INT" or ctype == "FLOAT" and found == "TEXT":
            raise _Bad(f"Column '{c}' has values that are not {ctype}; its type is {found}.")
        meaning = it.get("meaning", "")
        out[c] = {"name": name, "type": ctype, "meaning": " ".join(str(meaning).split())[:80] if isinstance(meaning, (str, int, float)) else ""}
    summary = plan.get("summary", "")
    summary = " ".join(summary.split())[:160] if isinstance(summary, str) else ""
    if db is not None and table in db:
        raise XdbError(f"Table '{table}' already exists. Nothing was imported. Use INTO with another name, or EXCLUDE it first.")
    return {"table": table, "summary": summary, "columns": out}


# ---- asking the AI -------------------------------------------------------------------------------------------------------
def ask_ai(assistant, profile, table, name_locked, show_values):
    """-> (plan, note). Falls back to the safe default plan, with a note saying why."""
    s = assistant.s
    cols = []
    for i, c in enumerate(profile["columns"]):
        item = {"name": c, "looks_like": profile["kinds"][c]}
        if show_values:
            seen = []
            for r in profile["rows"]:
                v = r[i]
                if v is not None and str(v) not in seen:
                    seen.append(str(v)[:40])
                if len(seen) == 5:
                    break
            item["examples"] = seen
        cols.append(item)
    user = json.dumps({"file_name": table, "columns": cols}, ensure_ascii=False)
    try:
        prov = assistant._provider()
    except XdbError as e:
        return None, f"AI not used: {str(e).splitlines()[0]}"
    problem = ""
    messages = [{"role": "user", "content": user}]
    for _ in range(2):
        try:
            raw = prov.complete(SYSTEM, messages, max_tokens=1200)
        except XdbError as e:
            return None, f"AI not used: {str(e).splitlines()[0]}"
        try:
            start, end = raw.find("{"), raw.rfind("}")
            data = json.loads(raw[start:end + 1]) if start != -1 and end > start else None
            return validate_plan(data, profile, table, s.db, allow_table_rename=not name_locked), \
                f"names suggested by {getattr(prov, 'name', 'AI')} ({getattr(prov, 'model', '')})".replace(" ()", "")
        except (_Bad, ValueError) as e:
            problem = str(e)
            messages += [{"role": "assistant", "content": raw},
                         {"role": "user", "content": f"Rejected: {problem}\nReply again with corrected JSON only."}]
        except XdbError:
            raise
    return None, f"AI answer was not usable ({problem}); safe default names were used instead"


# ---- building the table ----------------------------------------------------------------------------------------------------
def build(session, profile, plan):
    """Return (stored table structure, number of rows). Does not touch the database."""
    columns = profile["columns"]
    names = [plan["columns"][c]["name"] for c in columns]
    types = [plan["columns"][c]["type"] for c in columns]
    rows = []
    for r in profile["rows"]:
        row = []
        for v, t, c in zip(r, types, columns):
            if v is None:
                row.append(None)
            elif t == "TEXT":
                row.append(v if isinstance(v, str) else (str(v) if not isinstance(v, float) or v != int(v) else str(int(v))))
            elif t == "FLOAT":
                row.append(float(v))
            else:
                row.append(int(v))
        rows.append(row)
    if session.mode != "sql":
        docs = []
        for n, r in enumerate(rows, 1):
            d = {k: v for k, v in zip(names, r) if v is not None}
            d.setdefault("id", n)
            docs.append(d)
        return docs, len(docs), None
    pk = None
    if "id" in names:
        i = names.index("id")
        vals = [r[i] for r in rows]
        if types[i] == "INT" and None not in vals and len(set(vals)) == len(vals):
            pk = "id"
    table = {"columns": list(names), "types": dict(zip(names, types)), "data": rows}
    added = None
    if pk is None:
        added = "id" if "id" not in names else "xdb_id"
        table["columns"] = [added] + names
        table["types"] = {added: "INT", **table["types"]}
        table["data"] = [[n] + r for n, r in enumerate(rows, 1)]
        pk = added
    table["rules"] = {"primary_key": pk, "unique": [], "not_null": [], "defaults": {}, "default_now": [], "auto": pk}
    return table, len(rows), added


def save(session, plan, built):
    db = session.require_db()
    if plan["table"] in db:
        raise XdbError(f"Table '{plan['table']}' already exists. Nothing was imported.")
    db[plan["table"]] = built
    session.save()


# ---- showing the preview -----------------------------------------------------------------------------------------------------
OPS = {
    "trim": "extra spaces removed",
    "empty_word": "empty-looking words (NA, null, -) turned into empty",
    "number": "numbers tidied (currency signs / commas removed)",
    "same_word": "same word in different spellings merged",
}


def describe_changes(profile):
    out = []
    for ch in profile["changes"]:
        ex = ", ".join(f"{b!r} -> {a!r}" for b, a in ch["examples"])
        out.append(f"  - {ch['column']}: {OPS[ch['op']]} in {ch['count']} place(s), e.g. {ex}")
    if profile["duplicates"]:
        out.append(f"  - {profile['duplicates']} exact duplicate row(s) will be left out")
    if profile["empty_rows"]:
        out.append(f"  - {profile['empty_rows']} completely empty row(s) will be left out")
    return out


def summary_json(profile, plan, mode, added, note, file_name):
    """What the web app shows (and the console text is made from)."""
    return {
        "file": file_name, "table": plan["table"], "mode": mode, "summary": plan["summary"], "note": note,
        "rows_in_file": profile["original_rows"], "rows_to_import": len(profile["rows"]),
        "added_column": added,
        "columns": [{"from": c, "name": plan["columns"][c]["name"], "type": plan["columns"][c]["type"],
                     "meaning": plan["columns"][c]["meaning"]} for c in profile["columns"]],
        "changes": [{"column": ch["column"], "what": OPS[ch["op"]], "count": ch["count"],
                     "examples": [[b, a] for b, a in ch["examples"]]} for ch in profile["changes"]],
        "duplicates_removed": profile["duplicates"], "empty_rows_removed": profile["empty_rows"],
    }


def preview_text(info):
    lines = [f"Smart import of {info['file']} -> table '{info['table']}' ({info['mode'].upper()} mode)"]
    if info["summary"]:
        lines.append(f"About: {info['summary']}")
    if info["note"]:
        lines.append(f"({info['note']})")
    lines.append(f"{info['rows_in_file']} row(s) in the file, {info['rows_to_import']} will be imported.")
    lines.append("Columns:")
    for c in info["columns"]:
        arrow = c["name"] if c["name"] == c["from"] else f"{c['from']} -> {c['name']}"
        lines.append(f"  {arrow}  {c['type']}" + (f"   ({c['meaning']})" if c["meaning"] else ""))
    if info["added_column"]:
        lines.append(f"  + {info['added_column']}  INT   (added: automatic row number, primary key)")
    lines.append("Cleaning (done by plain code on your computer, not by the AI):")
    ch = [f"  - {c['column']}: {c['what']} in {c['count']} place(s), e.g. " +
          ", ".join(f"{b!r} -> {a!r}" for b, a in c["examples"]) for c in info["changes"]]
    if info["duplicates_removed"]:
        ch.append(f"  - {info['duplicates_removed']} exact duplicate row(s) will be left out")
    if info["empty_rows_removed"]:
        ch.append(f"  - {info['empty_rows_removed']} completely empty row(s) will be left out")
    lines += ch or ["  - nothing needed cleaning"]
    return "\n".join(lines)


# ---- the two entry points ------------------------------------------------------------------------------------------------------
def prepare(assistant, text, kind, file_name, into=None, use_ai=True, plan=None):
    """Analyse. Returns (profile, plan, added, built, info). `plan` (from an earlier preview) is re-validated, never trusted."""
    s = assistant.s
    db = s.require_db()
    permissions.check(s.role, "make")
    permissions.check(s.role, "include")
    columns, rows = read_raw(text, kind)
    profile = clean(columns, rows)
    if not profile["rows"]:
        raise XdbError("Nothing is left to import after removing empty rows.")
    stem = re.sub(r"\.\w+$", "", file_name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1])
    table = into or safe_name(stem, "imported")
    if into and (not IDENT.match(into) or into.lower() in RESERVED):
        raise XdbError(f"'{into}' is not a valid table name (letters, digits, underscore; start with a letter).")
    if table in db:
        raise XdbError(f"Table '{table}' already exists. Nothing was imported. Use INTO with another name, or EXCLUDE it first.")
    note = ""
    if plan is not None:
        try:
            plan = validate_plan(plan, profile, table, db, allow_table_rename=not into)
        except _Bad as e:
            raise XdbError(f"That plan does not fit the file: {e}")
    else:
        got = None
        if use_ai:
            got, note = ask_ai(assistant, profile, table, bool(into), chat.may_send_rows())
        plan = got or validate_plan(default_plan(profile, table), profile, table, db)
        if got is None and not note:
            note = "safe default names were used"
    built, count, added = build(s, profile, plan)
    info = summary_json(profile, plan, s.mode, added, note, file_name)
    return profile, plan, added, (built, count), info


def run_command(assistant, rest):
    """Console: smartimport FILE [into TABLE]. Shows the preview and waits for yes/no."""
    s = assistant.s
    words = rest.split()
    if not words:
        return "Usage: smartimport FILE [into TABLE]   e.g.  smartimport messy_people.csv"
    into = None
    if len(words) >= 3 and words[-2].lower() == "into":
        into, words = words[-1], words[:-2]
    name = " ".join(words)
    s.require_db()
    path = find_file(name, s.import_folders())
    kind = file_kind(path)
    try:
        with open(path, "r", encoding="utf-8-sig", newline="") as f:
            text = f.read()
    except UnicodeDecodeError:
        raise XdbError("The file is not UTF-8 text. Save it as UTF-8 and try again.")
    profile, plan, added, (built, count), info = prepare(assistant, text, kind, name, into)

    def apply():
        permissions.check(s.role, "make")
        save(s, plan, built)
        return f"Imported {count} row(s) into '{plan['table']}'. Try:  describe {plan['table']}   or   check {plan['table']}"

    assistant.pending = {"apply": apply}
    return preview_text(info) + "\nNothing is saved yet. Import it? Type yes or no."
