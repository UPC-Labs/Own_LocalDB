"""Where the server keeps its files.

By default everything lives in the folder you start xdb from (data/, Downloads/, users.db, .xdb_secret).
On a real server set XDB_HOME=/some/folder and everything lives there instead, so one folder (or one Docker volume)
holds all state and is easy to back up.
"""
import os


def home():
    value = (os.environ.get("XDB_HOME") or "").strip()
    return os.path.abspath(value) if value else None


def data_root():
    return os.path.join(home(), "data") if home() else os.path.abspath("data")


def files_root():
    return os.path.join(home(), "Downloads") if home() else os.path.abspath("Downloads")


def users_db_path():
    return os.path.join(home(), "users.db") if home() else os.path.abspath("users.db")


def secret_file(default_name=".xdb_secret"):
    return os.path.join(home(), default_name) if home() else os.path.abspath(default_name)
