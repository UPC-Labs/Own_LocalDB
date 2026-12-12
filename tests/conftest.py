import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from xdb import Session  # noqa: E402


@pytest.fixture(autouse=True)
def workdir(tmp_path, monkeypatch):
    """Every test runs in an empty temp folder, so no real databases are touched."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    return tmp_path


@pytest.fixture
def sql():
    s = Session("sql")
    s.execute("create database t; use t")
    return s


@pytest.fixture
def nosql():
    s = Session("nosql")
    s.execute("create database t; use t")
    return s
