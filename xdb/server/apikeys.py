"""Project keys (M7c). A key lets one app use ONE database of ONE user, with 'read' or 'write' access,
without a password and without expiring after an hour. Like a password, keep it out of public code:
a key inside a website's JavaScript can be read by every visitor, so use read-only keys for public sites
(or call the database from your own backend).

Only a SHA-256 hash of the key is stored, so a key cannot be shown again after it is created.
"""
import hashlib
import re
import secrets
from datetime import datetime, timezone

from ..constants import DB_RE
from .models import ApiKey
from .users import UserError, find_user

PREFIX = "xdb_"
ACCESS = ("read", "write")


def hash_key(key):
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def looks_like_key(text):
    return isinstance(text, str) and text.startswith(PREFIX) and len(text) > 20


def create_key(db, username, name, database, access="write"):
    """Returns (record, the key text). The key text exists only in this return value."""
    user = find_user(db, username)
    if not user:
        raise UserError(404, "User not found")
    if not isinstance(database, str) or not DB_RE.match(database):
        raise UserError(400, "Database names may use letters, digits, _ and - only.")
    if access not in ACCESS:
        raise UserError(400, "access must be 'read' or 'write'.")
    name = (name or "").strip() or "unnamed"
    if len(name) > 60:
        raise UserError(400, "The key name is too long (60 characters at most).")
    from ..core.session import Session
    import os
    if not os.path.exists(Session.for_user("sql", user.username, user.role).db_file(database)):
        raise UserError(404, f"Database '{database}' does not exist for this user. Create it first.")
    key = PREFIX + secrets.token_urlsafe(32)
    rec = ApiKey(username=user.username, name=name, database=database, access=access, prefix=key[:10],
                 key_hash=hash_key(key), revoked=False, created=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    db.add(rec)
    db.commit()
    return rec, key


def describe(rec):
    return {"id": rec.id, "name": rec.name, "database": rec.database, "access": rec.access,
            "prefix": rec.prefix + "...", "revoked": bool(rec.revoked), "created": rec.created}


def list_keys(db, username):
    rows = db.query(ApiKey).filter(ApiKey.username == username).order_by(ApiKey.id)
    return [describe(r) for r in rows]


def revoke(db, username, key_id):
    rec = db.query(ApiKey).filter(ApiKey.id == key_id, ApiKey.username == username).first()
    if not rec:
        raise UserError(404, "Key not found")
    rec.revoked = True
    db.commit()
    return rec


def find_active(db, key):
    """The record for a key text, or None when it is unknown or revoked."""
    rec = db.query(ApiKey).filter(ApiKey.key_hash == hash_key(key)).first()
    return None if rec is None or rec.revoked else rec
