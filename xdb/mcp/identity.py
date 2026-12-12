"""Who the AI app acts as. It always acts as ONE user on ONE database with 'read' or 'write' access.

Two ways to say it:
  --key xdb_...   (or env XDB_MCP_KEY)   a project key made with the Keys button / xdb.admin new-key
  --user NAME --db DB [--access read|write]   straight from this computer (no key needed; read is the default)

Everything is checked again on each call, so revoking a key or deleting the user stops the AI at once.
"""
import os

from ..core.session import Session
from ..errors import XdbError
from ..server import apikeys, models, users


class Identity:
    def __init__(self, username, database, access, key=None):
        self.username, self.database, self.access, self.key = username, database, access, key

    @classmethod
    def from_key(cls, key):
        ident = cls(None, None, None, key)
        ident.refresh()
        return ident

    @classmethod
    def local(cls, username, database, access="read"):
        if access not in ("read", "write"):
            raise XdbError("access must be 'read' or 'write'.")
        ident = cls(username, database, access)
        ident.refresh()
        return ident

    def refresh(self):
        """Re-read the account (and key). Returns the user's current role, or raises XdbError."""
        models.init_db()
        db = models.SessionLocal()
        try:
            if self.key:
                rec = apikeys.find_active(db, self.key)
                if rec is None:
                    raise XdbError("This project key is invalid or has been revoked.")
                self.username, self.database, self.access = rec.username, rec.database, rec.access
            user = users.find_user(db, self.username)
            if user is None:
                raise XdbError(f"The account '{self.username}' no longer exists.")
            self.username = user.username
            self.role = "viewer" if self.access == "read" else user.role
            return self.role
        finally:
            db.close()

    @property
    def can_write(self):
        return self.access == "write" and self.role != "viewer"

    def session(self):
        """A fresh session on the bound database, in the mode the database file says."""
        from ..core import storage
        probe = Session.for_user("sql", self.username, self.role)
        path = probe.db_file(self.database)
        if not os.path.exists(path):
            raise XdbError(f"Database '{self.database}' does not exist for '{self.username}'.")
        kind = storage.detect_type(storage.load(path))
        s = Session.for_user(kind if kind in ("sql", "nosql") else "sql", self.username, self.role)
        s.execute(f"use {self.database}")
        if s.db is None:
            raise XdbError(f"Could not open database '{self.database}'.")
        return s
