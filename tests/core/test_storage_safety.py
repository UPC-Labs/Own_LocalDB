import json
import os
import subprocess
import sys
import textwrap

import pytest

from xdb.core import storage


def test_save_is_complete_and_leaves_no_temp_file(workdir):
    storage.save("a.json", {"t": [1, 2, 3]})
    assert json.load(open("a.json")) == {"t": [1, 2, 3]}
    assert not os.path.exists("a.json.tmp")


def test_failure_while_writing_keeps_the_old_file(workdir, monkeypatch):
    storage.save("a.json", {"old": True})

    def broken_dump(obj, f, **kw):
        f.write('{"half": ')          # a partly written file
        raise RuntimeError("disk full")

    monkeypatch.setattr(storage.json, "dump", broken_dump)
    with pytest.raises(RuntimeError):
        storage.save("a.json", {"new": True})
    assert json.load(open("a.json")) == {"old": True}
    assert not os.path.exists("a.json.tmp")


def test_process_killed_mid_save_keeps_the_old_file(workdir):
    """A real crash: the process dies right after the temp file is written."""
    storage.save("a.json", {"rows": list(range(5))})
    child = textwrap.dedent(f"""
        import os, sys
        sys.path.insert(0, {os.path.dirname(os.path.dirname(os.path.dirname(__file__)))!r})
        from xdb.core import storage
        os.replace = lambda *a: os._exit(9)          # power cut before the swap
        storage.save("a.json", {{"rows": list(range(100000))}})
    """)
    result = subprocess.run([sys.executable, "-c", child], cwd=str(workdir))
    assert result.returncode == 9
    assert json.load(open("a.json")) == {"rows": list(range(5))}     # still the old, complete data


def test_locked_file_gives_clear_error(workdir, monkeypatch):
    def locked(a, b):
        raise PermissionError("locked")
    monkeypatch.setattr(storage.os, "replace", locked)
    monkeypatch.setattr(storage.time, "sleep", lambda s: None)
    with pytest.raises(storage.XdbError) as e:
        storage.save("a.json", {})
    assert "locked by another program" in str(e.value)
