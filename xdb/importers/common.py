"""What every reader produces, and where import files are looked for."""
import os
import re
from dataclasses import dataclass

from ..datatypes import MISSING  # noqa: F401 (re-exported for the readers)
from ..errors import XdbError


@dataclass
class ImportTable:
    name: str
    columns: list
    rows: list              # lists of python values, same order as columns
    types: dict = None      # column -> INT/FLOAT/TEXT/TIMESTAMP when the file states them
    drop_empty: bool = False  # CSV: an empty cell means "no value", so NoSQL documents skip it


def find_file(name, folders):
    """Look for the file in each folder in turn (the session decides which folders are allowed)."""
    for folder in folders:
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            return path
    raise XdbError(f"File '{name}' was not found. Put it in: " + " or ".join(folders))


def file_kind(path):
    ext = os.path.splitext(path)[1].lower()
    kinds = {".csv": "csv", ".json": "json", ".jsonl": "json", ".ndjson": "json", ".sql": "sql"}
    if ext not in kinds:
        raise XdbError("Unsupported file type. Import supports .csv, .json and .sql files.")
    return kinds[ext]


def clean_name(raw, what):
    """Make a table or column name safe: letters, digits and underscores only."""
    name = re.sub(r"\W", "_", str(raw).strip())
    if not name:
        raise XdbError(f"A {what} name in the file is empty.")
    return name


def default_table_name(path):
    return clean_name(os.path.splitext(os.path.basename(path))[0], "table")
