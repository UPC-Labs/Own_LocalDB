"""Exporting a database to files other tools can read.

    export <db> as <file> in <FORMAT>

CSV and JSON are readable by anything. MYSQL, POSTGRES and SQLITE write a SQL
script for that database. MONGO writes a mongosh script. XML writes one XML file. SQL is the old name
for MYSQL. Files go to the project's Downloads folder (a logged-in user gets Downloads/<username>/).
"""
import os

from ..errors import XdbError
from . import csv_json, mongo, sqlfile, xml_file
from .common import tables_of, write_file

# format typed by the user -> (canonical name, file extension, label)
FORMATS = {
    "CSV": ("CSV", "csv", "CSV"),
    "JSON": ("JSON", "json", "JSON"),
    "SQL": ("MYSQL", "sql", "MySQL SQL script"),
    "MYSQL": ("MYSQL", "sql", "MySQL SQL script"),
    "POSTGRES": ("POSTGRES", "sql", "PostgreSQL SQL script"),
    "POSTGRESQL": ("POSTGRES", "sql", "PostgreSQL SQL script"),
    "SQLITE": ("SQLITE", "sql", "SQLite SQL script"),
    "MONGO": ("MONGO", "js", "MongoDB (mongosh) script"),
    "MONGODB": ("MONGO", "js", "MongoDB (mongosh) script"),
    "XML": ("XML", "xml", "XML"),
}


def export(s, cmd):
    s.require_db()
    name = cmd["db"]
    if name != s.name:
        raise XdbError(f"'{name}' is not the database in use. Run USE {name} first.")
    if not s.db:
        return "Error: Database is empty or has an invalid structure for export."
    kind, ext, label = FORMATS[cmd["fmt"]]
    tables = tables_of(s.db, s.mode)
    if not tables:
        return "Error: Database is empty or has an invalid structure for export."

    folder = s.files_dir()
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{cmd['file']}.{ext}")
    if kind == "CSV":
        csv_json.write_csv(path, tables)
    elif kind == "JSON":
        csv_json.write_json(path, tables, s.db, s.mode)
        if s.mode == "sql":
            label = "NoSQL-ready JSON"
    elif kind == "XML":
        xml_file.write_xml(path, name, s.mode, tables)
    elif kind == "MONGO":
        write_file(path, mongo.build_script(name, tables))
    else:
        write_file(path, sqlfile.build_script(kind, name, tables))
    return f"Database '{name}' successfully exported as {label}! File saved at: {path}"


__all__ = ["export", "FORMATS"]
