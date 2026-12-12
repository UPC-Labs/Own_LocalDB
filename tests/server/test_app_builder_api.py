import json
import os

import pytest

from server_helpers import auth, client, clean_security, signup  # noqa: F401
from xdb.ai import provider

PLAN = ["make books (id INT PRIMARY KEY AUTO_INCREMENT, title TEXT NOT NULL, author TEXT)", "make members (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT)"]


class Fake:
    name = "fake"

    def __init__(self, *replies):
        self.replies = list(replies)

    def complete(self, system, messages, max_tokens=1500):
        return self.replies.pop(0)


def design(cmds=PLAN, why="Books and members."):
    return json.dumps({"commands": cmds, "explanation": why})


@pytest.fixture
def owner(client, monkeypatch):
    signup(client, "ram")
    h = auth(client, "ram")
    monkeypatch.setattr(provider, "get_provider", lambda: Fake(design(), design(), design()))
    return client, h


def preview(c, h, name="library", desc="books and members"):
    return c.post("/api/app-builder/preview", json={"name": name, "description": desc}, headers=h)


def test_preview_create_and_open(owner):
    c, h = owner
    r = preview(c, h)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["plan"]["db"] == "library" and "books: id INT" in d["text"]
    assert c.get("/api/databases", headers=h).json() == []                         # nothing created by a preview
    r = c.post("/api/app-builder/create", json={"plan": d["plan"]}, headers=h)
    assert r.status_code == 201, r.text
    res = r.json()
    assert res["database"] == "library" and res["tables"] == ["books", "members"] and res["path"] == "/apps/ram/library/"
    assert "folder" not in res and res["key"].startswith("xdb_")
    # the key in config.js really works for this database only
    page = c.get("/apps/ram/library/")
    assert page.status_code == 200 and "Made with Own_LocalDB" in page.text
    cfg = c.get("/apps/ram/library/config.js").text
    key = json.loads(cfg[cfg.index("{"):cfg.rindex("}") + 1])["key"]
    assert key == res["key"]
    ok = c.post("/api/db/library/tables/books/rows", json={"values": {"title": "Dune"}}, headers={"X-API-Key": key})
    assert ok.status_code == 201
    assert c.get("/api/db/library/tables", headers={"X-API-Key": key}).json()["tables"][0]["name"] == "books"
    c.post("/api/databases", json={"name": "other"}, headers=h)
    assert c.get("/api/db/other/tables", headers={"X-API-Key": key}).status_code == 403
    assert c.get("/apps/ram/library", follow_redirects=False).status_code in (301, 302, 307)


def test_static_route_is_narrow(owner):
    c, h = owner
    plan = preview(c, h).json()["plan"]
    c.post("/api/app-builder/create", json={"plan": plan}, headers=h)
    for path in ["/apps/ram/library/README.txt", "/apps/ram/library/../../users.db", "/apps/ram/library/sub/index.html",
                 "/apps/mani/library/index.html", "/apps/ram/nothere/index.html", "/apps/ra/library/index.html", "/apps/ram/Lib/index.html",
                 "/apps/ram/library/%2e%2e/config.js"]:
        assert c.get(path).status_code == 404, path


def test_static_route_off_in_production(owner, monkeypatch):
    c, h = owner
    plan = preview(c, h).json()["plan"]
    c.post("/api/app-builder/create", json={"plan": plan}, headers=h)
    monkeypatch.setenv("XDB_ENV", "production")
    assert c.get("/apps/ram/library/config.js").status_code == 404


def test_create_rechecks_the_plan(owner):
    c, h = owner
    plan = preview(c, h).json()["plan"]
    for bad in [{**plan, "commands": ["exclude books"]}, {**plan, "name": "../x"}, {**plan, "commands": []}, {"x": 1}]:
        assert c.post("/api/app-builder/create", json={"plan": bad}, headers=h).status_code == 400
    assert c.get("/api/databases", headers=h).json() == []
    assert c.post("/api/app-builder/create", json={"plan": plan}, headers=h).status_code == 201
    assert c.post("/api/app-builder/create", json={"plan": plan}, headers=h).status_code == 400          # already exists


def test_errors_auth_and_keys(owner):
    c, h = owner
    assert preview(c, h, name="x").status_code == 400
    assert preview(c, h, desc="hi").status_code == 400
    assert c.post("/api/app-builder/preview", json={"name": "library", "description": "books"}).status_code in (401, 403)
    k = c.post("/api/databases", json={"name": "d"}, headers=h)
    key = c.post("/api/keys", headers=h, json={"name": "w", "database": "d", "access": "write"}).json()["key"]
    assert c.post("/api/app-builder/preview", json={"name": "library", "description": "books and members"}, headers={"X-API-Key": key}).status_code == 403


def test_other_users_apps_are_theirs(owner, monkeypatch):
    c, h = owner
    plan = preview(c, h).json()["plan"]
    c.post("/api/app-builder/create", json={"plan": plan}, headers=h)
    signup(c, "mani")
    h2 = auth(c, "mani")
    monkeypatch.setattr(provider, "get_provider", lambda: Fake(design()))
    p2 = preview(c, h2).json()["plan"]
    assert c.post("/api/app-builder/create", json={"plan": p2}, headers=h2).status_code == 201     # same name, own space
    assert "library" in c.get("/api/databases", headers=h2).json()[0]["name"]
    k1 = json.loads(c.get("/apps/ram/library/config.js").text.split("=", 1)[1].rstrip().rstrip(";"))["key"]
    k2 = json.loads(c.get("/apps/mani/library/config.js").text.split("=", 1)[1].rstrip().rstrip(";"))["key"]
    assert k1 != k2


def test_viewer_cannot_build(owner, monkeypatch):
    c, h = owner
    from xdb.server import models, users
    signup(c, "mani")
    db = models.SessionLocal()
    users.set_role(db, "mani", "viewer")
    db.close()
    h2 = auth(c, "mani")
    r = preview(c, h2)
    assert r.status_code == 403
