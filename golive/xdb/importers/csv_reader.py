"""CSV import.

Two shapes are understood:
  * an xdb export, where each table starts with a 'Table: name' row
  * a plain CSV, where the first row is the column names (one table)
An empty cell becomes NULL. A column is INT or FLOAT when every value is a number.
"""
import csv
import io

from ..datatypes import text_to_number
from ..errors import XdbError
from .common import ImportTable


def _blocks(rows):
    """Split rows into (table_name or None, [rows]) blocks."""
    blocks, current, name = [], [], None
    for row in rows:
        if not any(cell.strip() for cell in row):
            if current or name is not None:
                blocks.append((name, current))
                current, name = [], None
            continue
        if not current and name is None and len(row) == 1 and row[0].startswith("Table: "):
            name = row[0][len("Table: "):].strip()
            continue
        current.append(row)
    if current or name is not None:
        blocks.append((name, current))
    return blocks


def _typed_column(cells):
    """Turn a column of text cells into numbers/None where every value allows it."""
    values = [None if c == "" else c for c in cells]
    present = [v for v in values if v is not None]
    numbers = [text_to_number(v) for v in present]
    if present and all(n is not None for n in numbers):
        if all(isinstance(n, int) for n in numbers):
            kind, conv = "INT", int
        else:
            kind, conv = "FLOAT", float
        out = iter(conv(n) for n in numbers)
        return kind, [next(out) if v is not None else None for v in values]
    return "TEXT", values


def read(text):
    rows = list(csv.reader(io.StringIO(text, newline="")))
    tables = []
    for name, block in _blocks(rows):
        if not block:
            continue  # a table with no columns and no rows
        header, body = block[0], block[1:]
        header = [h.strip() for h in header]
        if "" in header:
            raise XdbError(f"The CSV header row has an empty column name (table '{name or 'csv'}').")
        if len(set(header)) != len(header):
            raise XdbError(f"The CSV header row has a repeated column name (table '{name or 'csv'}').")
        for n, row in enumerate(body, start=2):
            if len(row) != len(header):
                raise XdbError(f"CSV row {n} has {len(row)} values but the header has {len(header)} columns.")
        types, columns_data = {}, []
        for i, col in enumerate(header):
            kind, values = _typed_column([row[i] for row in body])
            types[col] = kind
            columns_data.append(values)
        rows_out = [list(r) for r in zip(*columns_data)] if body else []
        tables.append(ImportTable(name or "", header, rows_out, types, drop_empty=True))
    if not tables:
        raise XdbError("The CSV file has no data.")
    if len(tables) > 1 and any(t.name == "" for t in tables):
        raise XdbError("This CSV has several tables but some have no 'Table: name' row.")
    return tables
