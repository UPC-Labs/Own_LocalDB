"""'check TABLE': looks for things that are probably mistakes. Runs on your computer, uses no AI, sends nothing anywhere.

Reports (each with a few examples):
  - numbers far outside the normal range (outliers)
  - duplicate rows, and duplicates in columns that are otherwise unique (e.g. an email used twice)
  - columns that are mostly empty
  - the same value written differently (Chennai / chennai / "Chennai ")
  - text with leading or trailing spaces
  - NoSQL: a field holding different kinds of values, or missing from some records
"""
import statistics
from collections import Counter, defaultdict

from ..datatypes import MISSING, is_number
from ..errors import XdbError

MIN_NUMBERS = 8          # fewer values than this is too little to call anything an outlier
EXAMPLES = 3


def _present(v):
    return v is not None and v is not MISSING


def _fmt(v):
    return repr(v) if isinstance(v, str) else str(v)


def table_view(session, name):
    """(columns, rows as lists, primary key column or None) in either mode."""
    session.require_db()
    if name not in session.db:
        raise XdbError(f"Table '{name}' does not exist.")
    t = session.db[name]
    if session.mode == "sql":
        return t["columns"], [list(r) for r in t["data"]], (t.get("rules") or {}).get("primary_key")
    cols = []
    for rec in t:
        for k in rec:
            if k not in cols:
                cols.append(k)
    return cols, [[rec.get(c, MISSING) for c in cols] for rec in t], "id"


def outliers(values):
    """Indexes of values outside 1.5 x IQR, and also more than 3.5 robust deviations from the median."""
    nums = [v for v in values if is_number(v)]
    if len(nums) < MIN_NUMBERS:
        return []
    q1, _, q3 = statistics.quantiles(nums, n=4)
    iqr = q3 - q1
    median = statistics.median(nums)
    mad = statistics.median(abs(x - median) for x in nums)
    out = []
    for i, v in enumerate(values):
        if not is_number(v):
            continue
        beyond_fence = iqr > 0 and (v < q1 - 1.5 * iqr or v > q3 + 1.5 * iqr)
        if mad > 0:
            far = abs(0.6745 * (v - median) / mad) > 3.5
        else:
            far = v != median                  # more than half the values are identical: anything else stands out
        if (beyond_fence or iqr == 0) and far:
            out.append(i)
    return out


def check_table(session, name):
    """A list of finding lines (empty when nothing looks wrong)."""
    cols, rows, pk = table_view(session, name)
    n = len(rows)
    if n == 0:
        return []
    findings = []
    idcol = cols.index(pk) if pk in cols else None

    def label(i):
        return f"row {rows[i][idcol]}" if idcol is not None and _present(rows[i][idcol]) else f"row #{i + 1}"

    for ci, col in enumerate(cols):
        values = [r[ci] for r in rows]
        have = [v for v in values if _present(v)]
        if col == pk:
            continue
        # empty columns
        empty = n - len(have)
        if have and n >= 5 and empty / n > 0.3:
            findings.append(f"{col}: {empty} of {n} rows are empty ({round(100 * empty / n)}%).")
        # NoSQL: field missing from some records / mixed kinds
        if session.mode == "nosql":
            missing = sum(1 for v in values if v is MISSING)
            if 0 < missing < n and n >= 5:
                findings.append(f"{col}: missing from {missing} of {n} records.")
            kinds = Counter("number" if is_number(v) else type(v).__name__ for v in have)
            if len(kinds) > 1:
                findings.append(f"{col}: mixed kinds of values ({', '.join(f'{k} x{c}' for k, c in kinds.most_common())}).")
        # outliers
        bad = outliers(values)
        if bad:
            ex = ", ".join(f"{_fmt(values[i])} ({label(i)})" for i in bad[:EXAMPLES])
            findings.append(f"{col}: {len(bad)} value(s) far from the rest: {ex}.")
        text = [(i, v) for i, v in enumerate(values) if isinstance(v, str)]
        if text:
            # spaces at the edges
            padded = [i for i, v in text if v != v.strip()]
            if padded:
                ex = ", ".join(f"{_fmt(values[i])} ({label(i)})" for i in padded[:EXAMPLES])
                findings.append(f"{col}: {len(padded)} value(s) with spaces at the start or end: {ex}.")
            # same word, different spelling of case/spacing
            groups = defaultdict(set)
            for _, v in text:
                groups[" ".join(v.split()).casefold()].add(v)
            variants = [sorted(g) for g in groups.values() if len(g) > 1]
            if variants:
                ex = "; ".join(" / ".join(_fmt(x) for x in g[:4]) for g in variants[:EXAMPLES])
                findings.append(f"{col}: the same value is written differently: {ex}.")
        # duplicates in a column that is nearly unique
        counts = Counter(hashable(v) for v in have)
        if len(have) >= 5 and len(counts) / len(have) >= 0.9:
            dupes = [k for k, c in counts.items() if c > 1]
            if dupes:
                ex = ", ".join(_fmt(k) for k in dupes[:EXAMPLES])
                findings.append(f"{col}: mostly unique, but {len(dupes)} value(s) appear more than once: {ex}.")
    # whole-row duplicates (ignoring the primary key)
    seen = defaultdict(list)
    for i, r in enumerate(rows):
        key = tuple(hashable(v) for ci, v in enumerate(r) if ci != idcol)
        if any(_present(v) for v in key):
            seen[key].append(i)
    dup_groups = [g for g in seen.values() if len(g) > 1]
    if dup_groups:
        ex = "; ".join(" = ".join(label(i) for i in g[:4]) for g in dup_groups[:EXAMPLES])
        findings.append(f"{sum(len(g) - 1 for g in dup_groups)} duplicate row(s) (same values apart from the id): {ex}.")
    return findings


def hashable(v):
    import json
    return json.dumps(v, sort_keys=True, default=str) if isinstance(v, (dict, list)) else v


def report(session, name=None):
    names = [name] if name else list(session.require_db().keys())
    if not names:
        return "No tables to check."
    lines = []
    for t in names:
        found = check_table(session, t)
        _, rows, _ = table_view(session, t)
        if found:
            lines.append(f"{t} ({len(rows)} rows): {len(found)} thing(s) to look at")
            lines.extend("  - " + f for f in found)
        else:
            lines.append(f"{t} ({len(rows)} rows): nothing suspicious found")
    lines.append("These are hints, not errors: check each one yourself before changing data.")
    return "\n".join(lines)
