"""Passwords, the secret signing key, login tokens and the failed-login lock.

The secret key is never written in the code:
  1. if the environment variable XDB_SECRET_KEY is set (32+ characters), that is used;
  2. otherwise a random key is created once and kept in the file .xdb_secret
     (keep that file private; it is listed in .gitignore).
Tokens expire after XDB_TOKEN_MINUTES minutes (default 60).
"""
import os
import secrets
import time
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

ALGORITHM = "HS256"
MIN_SECRET_LENGTH = 32
DEFAULT_TOKEN_MINUTES = 60
SECRET_FILE = ".xdb_secret"
_file_secret_cache = {}


def get_secret():
    env = os.environ.get("XDB_SECRET_KEY")
    if env:
        if len(env) < MIN_SECRET_LENGTH:
            raise RuntimeError(f"XDB_SECRET_KEY is too short. Use at least {MIN_SECRET_LENGTH} characters.")
        return env
    from .. import paths
    path = paths.secret_file(SECRET_FILE)
    if path not in _file_secret_cache:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                key = f.read().strip()
            if len(key) < MIN_SECRET_LENGTH:
                raise RuntimeError(f"{SECRET_FILE} looks damaged. Delete it and a new key will be created "
                                   "(everyone will have to log in again).")
        else:
            key = secrets.token_hex(32)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(key)
            print(f"[xdb] Created {SECRET_FILE} with a new random secret key. Keep this file private.")
        _file_secret_cache[path] = key
    return _file_secret_cache[path]


def token_minutes():
    try:
        return float(os.environ.get("XDB_TOKEN_MINUTES", DEFAULT_TOKEN_MINUTES))
    except ValueError:
        return DEFAULT_TOKEN_MINUTES


# bcrypt only reads the first 72 bytes of a password, so longer ones are refused.
MAX_PASSWORD_BYTES = 72
MIN_PASSWORD_LENGTH = 8


def hash_password(password):
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password, hashed):
    if len(password.encode()) > MAX_PASSWORD_BYTES:
        return False
    return bcrypt.checkpw(password.encode(), hashed.encode())


def create_token(username, role, minutes=None):
    now = datetime.now(timezone.utc)
    life = timedelta(minutes=token_minutes() if minutes is None else minutes)
    claims = {"username": username, "role": role, "iat": now, "exp": now + life}
    return jwt.encode(claims, get_secret(), algorithm=ALGORITHM)


def decode_token(token):
    """Raises jwt.ExpiredSignatureError or jwt.InvalidTokenError on a bad or expired token."""
    return jwt.decode(token, get_secret(), algorithms=[ALGORITHM], options={"require": ["exp", "username"]})


class LoginGuard:
    """Locks a username for a while after too many wrong passwords (slows down guessing)."""

    def __init__(self, max_failures=5, window=300, lock_seconds=300, clock=time.monotonic):
        self.max_failures, self.window, self.lock_seconds, self.clock = max_failures, window, lock_seconds, clock
        self.failures = {}      # name -> list of failure times
        self.locked_until = {}

    def seconds_locked(self, name):
        until = self.locked_until.get(name.lower(), 0)
        left = until - self.clock()
        return int(left) + 1 if left > 0 else 0

    def failed(self, name):
        key, now = name.lower(), self.clock()
        recent = [t for t in self.failures.get(key, []) if now - t < self.window] + [now]
        self.failures[key] = recent
        if len(recent) >= self.max_failures:
            self.locked_until[key] = now + self.lock_seconds
            self.failures[key] = []

    def succeeded(self, name):
        self.failures.pop(name.lower(), None)
        self.locked_until.pop(name.lower(), None)


login_guard = LoginGuard()
