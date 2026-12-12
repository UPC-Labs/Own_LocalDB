"""JSON import.

Understood shapes:
  * {"table": [ {row}, ... ], ...}   an xdb export (either mode)
  * [ {row}, ... ]                   one table
  * one JSON object per line         mongoexport / JSON Lines, one table
"""
import json

from ..errors import XdbError
from .common import MISSING, ImportTable


def _records(name, records):
    if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
        raise XdbError(f"'{name or 'the file'}' must be a list of objects like [{{\"a\": 1}}, ...].")
    columns = []
    for rec in records:
        for key in rec:
            if key not in columns:
                columns.append(key)
    return ImportTable(name, columns, [[rec.get(c, MISSING) for c in columns] for rec in records])


def read(text):
    try:
        data = json.loads(text)
    except json.JSONDecodeError as first_error:
        lines = [ln for ln in text.splitlines() if ln.strip()]
        try:
            data = [json.loads(ln) for ln in lines]
        except json.JSONDecodeError:
            raise XdbError(f"The JSON file is not valid ({first_error.msg}, line {first_error.lineno}).")
    if isinstance(data, list):
        return [_records("", data)]
    if isinstance(data, dict) and data and all(isinstance(v, list) for v in data.values()):
        return [_records(name, recs) for name, recs in data.items()]
    raise XdbError("Unrecognised JSON. Use {\"table\": [rows...]} or a list of row objects.")
