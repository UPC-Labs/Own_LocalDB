"""Pieces every exporter shares: where files go and how a database is read."""
import os
import platform
from dataclasses import dataclass, field

from ..datatypes import infer_type


def get_downloads_directory():
    """Exports go to the Downloads folder inside the project (the folder you run main.py from)."""
    return os.path.join(os.getcwd(), "Downloads")


def system_downloads_directory():
    if platform.system() == "Windows":
        return os.path.join(os.environ.get("USERPROFILE", os.path.expanduser("~")), "Downloads")
    return os.path.join(os.path.expanduser("~"), "Downloads")


def write_file(path, text, newline="\n"):
    """Write a text file in one step, so an interrupted export never leaves half a file.

    newline="\n" stops Windows from turning line breaks inside your data into \r\n.
    """
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline=newline) as f:
        f.write(text)
    os.replace(tmp, path)


@dataclass
class Table:
    """A table in a neutral shape that both database modes convert into."""
    name: str
    columns: list
    types: dict = field(default_factory=dict)   # column -> INT, FLOAT, TEXT, TIMESTAMP, BOOL, JSON
    rows: list = field(default_factory=list)    # list of lists, same order as columns
    rules: dict = field(default_factory=dict)   # primary_key, unique, not_null, defaults, default_now, auto
    indexes: list = field(default_factory=list)  # extra indexed columns

    def column_values(self, col):
        i = self.columns.index(col)
        return [r[i] for r in self.rows]

    def documents(self):
        return [dict(zip(self.columns, r)) for r in self.rows]


def tables_of(db, mode):
    """Read an open database (either mode) as a list of Table objects."""
    tables = []
    for name, content in db.items():
        if mode == "sql":
            if isinstance(content, dict) and "columns" in content and "data" in content:
                raw = content.get("rules") or {}
                rules = {"primary_key": raw.get("primary_key"), "unique": list(raw.get("unique", [])),
                         "not_null": list(raw.get("not_null", [])), "defaults": dict(raw.get("defaults", {})),
                         "default_now": list(raw.get("default_now", [])), "auto": raw.get("auto")}
                tables.append(Table(name, list(content["columns"]), dict(content["types"]),
                                    [list(r) for r in content["data"]], rules, list(content.get("indexes", []))))
            continue
        if not isinstance(content, list):
            continue
        columns = []
        for rec in content:
            for key in rec:
                if key not in columns:
                    columns.append(key)
        rows = [[rec.get(c) for c in columns] for rec in content]
        t = Table(name, columns, {}, rows)
        t.types = {c: infer_type(t.column_values(c)) for c in columns}
        tables.append(t)
    return tables
