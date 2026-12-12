"""Rules and limits shared across the project."""
import re

NAME_RE = re.compile(r"^\w+$")            # table and column names
DB_RE = re.compile(r"^[\w-]+$")           # database names
FILE_RE = re.compile(r"^[\w-][\w.-]*$")   # export file names

SUPPORTED_TYPES = ("INT", "FLOAT", "TEXT", "TIMESTAMP")
EXPORT_FORMATS = ("CSV", "JSON", "SQL", "MYSQL", "POSTGRES", "POSTGRESQL", "SQLITE", "MONGO", "MONGODB", "XML")
