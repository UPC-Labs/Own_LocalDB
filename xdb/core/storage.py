"""Reading and writing database files.

Database files keep the same JSON layout as before, so existing .json
databases keep working.
"""
import json
import os
import time

from ..errors import XdbError


def db_path(name, folder=None):
    return os.path.join(folder, f"{name}.json") if folder else f"{name}.json"


def load(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        # The old code silently treated a broken file as empty, and the next
        # save then wiped it. Refuse to load instead, so the data survives.
        raise XdbError(
            f"Database file '{path}' is corrupted ({e.msg}, line {e.lineno}). "
            "It was not loaded, so nothing was overwritten. Fix or restore the file first."
        )
    if not isinstance(data, dict):
        raise XdbError(f"'{path}' is not a valid xdb database file.")
    return data


def save(path, data):
    """Write the database so a crash can never leave a half-written file.

    The new content goes to a temporary file first and is forced onto the disk.
    Only then does it replace the real file, in one step. If anything goes wrong
    before that step, the old file is untouched.
    """
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, indent=4)
            f.flush()
            os.fsync(f.fileno())
        _replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _replace(tmp, path):
    # On Windows, an antivirus or indexer can hold the file for a moment. Try a few times.
    for attempt in range(6):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 5:
                raise XdbError(f"Could not save '{path}': the file is locked by another program. "
                               "Your data is safe in memory; try the command again.")
            time.sleep(0.05 * (attempt + 1))


def detect_type(data):
    """Return 'empty', 'sql', 'nosql' or 'unknown' for a loaded database."""
    if not data:
        return "empty"
    if all(isinstance(t, dict) and {"columns", "types", "data"} <= t.keys() for t in data.values()):
        return "sql"
    if all(isinstance(t, list) for t in data.values()):
        return "nosql"
    return "unknown"
