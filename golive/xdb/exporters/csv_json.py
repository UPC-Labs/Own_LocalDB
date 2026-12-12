"""CSV and JSON exports."""
import csv
import io
import json

from .common import write_file


def write_csv(path, tables):
    buf = io.StringIO(newline="")
    w = csv.writer(buf)
    for t in tables:
        w.writerow([f"Table: {t.name}"])
        if t.columns:
            w.writerow(t.columns)
        for row in t.rows:
            w.writerow([json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for v in row])
        w.writerow([])
    write_file(path, buf.getvalue(), newline="")


def write_json(path, tables, db, mode):
    if mode == "sql":
        out = {t.name: t.documents() for t in tables}
    else:
        out = {t.name: db[t.name] for t in tables}
    write_file(path, json.dumps(out, indent=4, default=str, ensure_ascii=False))
