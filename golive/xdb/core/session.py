"""One session = one open database plus the mode (sql or nosql).

Both engines share this layer for the database-level commands
(CREATE DATABASE, USE, SHOW, REMOVE, EXIT), so the logic exists only once.
"""
import copy
import glob
import json
import os

from ..engines import get_engine
from ..engines.indexes import TableIndex
import re

from ..ai.hints import add_hint
from ..errors import XdbError
from ..parsing import parse_script
from . import permissions, storage

USERNAME_RE = re.compile(r"^[A-Za-z0-9_-]{3,32}$")


class Session:
    def __init__(self, mode, data_dir=None, role=None, username=None, files_dir=None):
        """data_dir: folder holding this session's databases (None = the current folder, as before).
        role: see permissions.py (None = no restriction). files_dir: where exports go / imports are read."""
        if mode not in ("sql", "nosql"):
            raise ValueError("mode must be 'sql' or 'nosql'")
        self.mode = mode
        self.data_dir = data_dir
        self.role = role
        self.username = username
        self._files_dir = files_dir
        self.db = None
        self.name = None
        self.path = None
        self.in_tx = False          # True between BEGIN and COMMIT / ROLLBACK
        self._snapshot = None
        self._indexes = {}
        self.ai_provider = None     # tests can plug in a fake; None = use the environment settings
        self.last_failure = None    # (command text, error message) of the latest failed command
        from ..ai import Assistant
        self.assistant = Assistant(self)

    @classmethod
    def for_user(cls, mode, username, role="user"):
        """A session locked to one user's private folders: data/<user>/ and Downloads/<user>/."""
        if not isinstance(username, str) or not USERNAME_RE.match(username):
            raise XdbError("Invalid username for a database folder.")
        folder = username.lower()          # Windows folders ignore case, so 'Ram' and 'ram' must match
        from .. import paths
        return cls(mode, data_dir=os.path.join(paths.data_root(), folder), role=role,
                   username=folder, files_dir=os.path.join(paths.files_root(), folder))

    # ---- where files live ------------------------------------------------
    def db_file(self, name):
        return storage.db_path(name, self.data_dir)

    def files_dir(self):
        """Folder that exports are written to."""
        return self._files_dir or os.path.join(os.getcwd(), "Downloads")

    def import_folders(self):
        """Folders an import may read from. A logged-in user only sees their own folder."""
        if self._files_dir:
            return [self._files_dir]
        from ..exporters.common import get_downloads_directory, system_downloads_directory
        return [os.getcwd(), get_downloads_directory(), system_downloads_directory()]

    # ---- helpers used by the engines -----------------------------------
    def require_db(self):
        if self.db is None:
            raise XdbError("No database selected. Use 'USE database_name' first.")
        return self.db

    def save(self):
        if self.in_tx:
            return              # changes stay in memory until COMMIT writes them in one step
        storage.save(self.path, self.db)

    def index_of(self, name):
        """The in-memory index for a table (built the first time it is needed)."""
        table = self.db[name]
        cached = self._indexes.get(name)
        if cached is None or cached.table is not table:
            cached = self._indexes[name] = TableIndex(table)
        return cached

    def touch(self, name):
        """Call after rows were changed or removed, so the table's index is rebuilt before next use."""
        cached = self._indexes.get(name)
        if cached is not None:
            cached.invalidate()

    # ---- running commands ----------------------------------------------
    def execute(self, text):
        try:
            handled = self.assistant.intercept(text)
        except XdbError as e:
            return str(e)
        except Exception as e:
            return f"Internal error: {type(e).__name__}: {e}"
        if handled is not None:
            return handled
        try:
            commands = parse_script(text, self.mode)
        except XdbError as e:
            self.last_failure = (text, str(e))
            return add_hint(self, str(e))
        outputs = []
        for cmd in commands:
            try:
                outputs.append(self._run(cmd))
            except XdbError as e:
                self.last_failure = (text, str(e))
                outputs.append(add_hint(self, str(e)))
                break
            except Exception as e:  # never crash the console on a bug
                outputs.append(f"Internal error: {type(e).__name__}: {e}")
                break
        return "\n".join(outputs)

    def _run(self, cmd):
        permissions.check(self.role, cmd.kind)
        common = getattr(self, f"_do_{cmd.kind}", None)
        if common:
            return common(cmd)
        return get_engine(self.mode).execute(self, cmd)

    # ---- transactions (same for SQL and NoSQL) -------------------------
    def _do_begin(self, cmd):
        self.require_db()
        if self.in_tx:
            raise XdbError("A transaction is already open. Use COMMIT or ROLLBACK first.")
        self._snapshot = copy.deepcopy(self.db)
        self.in_tx = True
        return "Transaction started. Nothing is written to disk until COMMIT; ROLLBACK undoes everything."

    def _do_commit(self, cmd):
        if not self.in_tx:
            raise XdbError("There is no open transaction. Use BEGIN first.")
        self.in_tx = False
        self._snapshot = None
        self.save()
        return "Transaction committed. All changes are saved."

    def _do_rollback(self, cmd):
        if not self.in_tx:
            raise XdbError("There is no open transaction. Use BEGIN first.")
        self.db = self._snapshot
        self._snapshot = None
        self.in_tx = False
        self._indexes = {}
        return "Transaction rolled back. All changes since BEGIN were undone."

    def discard_transaction(self):
        """Used when the console closes with a transaction still open."""
        if self.in_tx:
            self._do_rollback(None)

    def _refuse_in_tx(self):
        if self.in_tx:
            raise XdbError("A transaction is open. Use COMMIT or ROLLBACK first.")

    # ---- database-level commands (same for SQL and NoSQL) --------------
    def _do_create_db(self, cmd):
        name = cmd["name"]
        path = self.db_file(name)
        if os.path.exists(path):
            return f"Database '{name}' already exists."
        if self.data_dir:
            os.makedirs(self.data_dir, exist_ok=True)
        storage.save(path, {})
        return f"Database '{name}' created successfully."

    def _do_use(self, cmd):
        self._refuse_in_tx()
        name = cmd["name"]
        path = self.db_file(name)
        if not os.path.exists(path):
            return f"Database '{name}' does not exist."
        data = storage.load(path)
        kind = storage.detect_type(data)
        if kind in ("sql", "nosql") and kind != self.mode:
            other = "SQL" if kind == "sql" else "NoSQL"
            raise XdbError(f"'{name}' is a {other} database. Restart and choose {other} to use it.")
        self.db, self.name, self.path = data, name, path
        self._indexes = {}
        return f"Using database '{name}'."

    def _do_remove_db(self, cmd):
        name = cmd["name"]
        path = self.db_file(name)
        if self.path == path:
            self._refuse_in_tx()
        if not os.path.exists(path):
            return f"Database '{name}' does not exist."
        os.remove(path)
        from ..ai.semantic import remove_sidecar
        remove_sidecar(path)
        if self.path == path:
            self.db = self.name = self.path = None
        return f"Database '{name}' deleted successfully."

    def _do_exit_db(self, cmd):
        self._refuse_in_tx()
        name = cmd["name"]
        if self.db is None:
            return "No database is currently in use."
        if not os.path.exists(self.db_file(name)):
            return f"Database '{name}' does not exist."
        if self.path != self.db_file(name):
            return f"Database '{name}' is not currently in use."
        self.save()
        self.db = self.name = self.path = None
        return f"Exited from database '{name}'. You can now use another database."

    def list_databases(self):
        """[(name, kind)] for this session's folder; kind is sql, nosql, empty or corrupted."""
        found = []
        for path in sorted(glob.glob(os.path.join(self.data_dir or ".", "*.json"))):
            name = os.path.basename(path)[:-5]
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except (json.JSONDecodeError, OSError):
                found.append((name, "corrupted"))
                continue
            if isinstance(data, dict) and storage.detect_type(data) in ("sql", "nosql", "empty"):
                found.append((name, storage.detect_type(data)))
        return found

    def refresh(self):
        """Re-read the open database from disk (another program, e.g. the console, may have changed it).
        Skipped inside a transaction, because those changes only live in memory."""
        if self.db is None or self.in_tx or not self.path:
            return
        if not os.path.exists(self.path):
            self.db = self.name = self.path = None
        else:
            self.db = storage.load(self.path)
        self._indexes = {}

    def _do_show_databases(self, cmd):
        labels = {"sql": "SQL", "nosql": "NoSQL", "empty": "Empty"}
        found = []
        for path in sorted(glob.glob(os.path.join(self.data_dir or ".", "*.json"))):
            name = os.path.basename(path)[:-5]
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except (json.JSONDecodeError, OSError):
                found.append(f"{name} (Corrupted)")
                continue
            if isinstance(data, dict) and storage.detect_type(data) in labels:
                found.append(f"{name} ({labels[storage.detect_type(data)]})")
        return "Databases: " + ", ".join(found) if found else "No databases found."

    def _do_show_tables(self, cmd):
        db = self.require_db()
        return f"Tables: {', '.join(db.keys())}" if db else "No tables found."
