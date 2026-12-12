import json

import pytest

from server_helpers import auth, client, clean_security, signup  # noqa: F401
from xdb.ai import provider

CSV = "Full Name,City,Salary\n Anu ,chennai,\"Rs. 1,200\"\nRavi,Chennai,300\nRavi,Chennai,300\n"
PLAN = {"table": "staff", "summary": "Staff.", "columns": [
    {"from": "Full Name", "name": "full_name", "type": "TEXT", "meaning": "name"},
    {"from": "City", "name": "city", "type": "TEXT"}, {"from": "Salary", "name": "salary", "type": "INT"}]}


class Fake:
    name = "fake"

    def __init__(self, reply):
        self.reply, self.n = reply, 0

    def complete(self, *a, **k):
        self.n += 1
        return json.dumps(self.reply) if isinstance(self.reply, dict) else self.reply


@pytest.fixture
def owner(client, monkeypatch):
    signup(client, "ram")
    h = auth(client, "ram")
    client.post("/api/databases", json={"name": "shop"}, headers=h)
    fake = Fake(PLAN)
    monkeypatch.setattr(provider, "get_provider", lambda: fake)
    return client, h, fake


def post(c, h, **kw):
    body = {"filename": "staff.csv", "content": CSV}
    body.update(kw)
    return c.post("/api/db/shop/smart-import", json=body, headers=h)


def test_preview_then_confirm(owner):
    c, h, fake = owner
    r = post(c, h)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["preview"]["table"] == "staff" and d["preview"]["rows_to_import"] == 2 and d["preview"]["duplicates_removed"] == 1
    assert "Nothing is saved yet" not in d["text"] and "Smart import of staff.csv" in d["text"]
    assert c.get("/api/db/shop/tables", headers=h).json()["tables"] == []               # preview saves nothing
    calls = fake.n
    r = post(c, h, confirm=True, plan=d["plan"])
    assert r.status_code == 200 and r.json() == {"imported": 2, "table": "staff"} and fake.n == calls   # no second AI call
    rows = c.get("/api/db/shop/tables/staff/rows", headers=h).json()["rows"]
    assert [x["full_name"] for x in rows] == ["Anu", "Ravi"] and rows[0]["city"] == "Chennai" and rows[0]["salary"] == 1200
    assert post(c, h, confirm=True, plan=d["plan"]).status_code == 400              # already exists


def test_confirm_needs_plan_and_checks_it(owner):
    c, h, _ = owner
    assert "Preview the file first" in post(c, h, confirm=True).json()["detail"]
    for bad in [{**PLAN, "table": "x; drop"}, {**PLAN, "columns": [{"from": "City", "name": "a b", "type": "TEXT"}]},
                {**PLAN, "columns": [{"from": "City", "name": "c", "type": "INT"}]}, {"table": 5}, {"columns": "x"}]:
        r = post(c, h, confirm=True, plan=bad)
        assert r.status_code == 400 and "plan" in r.json()["detail"].lower(), bad
    assert c.get("/api/db/shop/tables", headers=h).json()["tables"] == []


def test_errors_and_auth(owner):
    c, h, _ = owner
    assert post(c, h, filename="x.txt").status_code == 400
    assert post(c, h, content="").status_code == 400
    assert post(c, h, content="a\n1\n", filename="data.sql").status_code == 400
    assert c.post("/api/db/shop/smart-import", json={"filename": "a.csv", "content": CSV}).status_code in (401, 403)
    assert c.post("/api/db/nope/smart-import", json={"filename": "a.csv", "content": CSV}, headers=h).status_code == 404
    assert c.post("/api/db/shop/smart-import", json={"filename": "a.csv"}, headers=h).status_code == 422
    r = post(c, h, table="bad name")
    assert r.status_code == 400


def test_read_key_cannot_import_write_key_can(owner):
    c, h, _ = owner
    rk = c.post("/api/keys", headers=h, json={"name": "r", "database": "shop", "access": "read"}).json()["key"]
    wk = c.post("/api/keys", headers=h, json={"name": "w", "database": "shop", "access": "write"}).json()["key"]
    r = c.post("/api/db/shop/smart-import", json={"filename": "a.csv", "content": CSV}, headers={"X-API-Key": rk})
    assert r.status_code == 403
    r = c.post("/api/db/shop/smart-import", json={"filename": "a.csv", "content": CSV}, headers={"X-API-Key": wk})
    assert r.status_code == 200


def test_ai_down_still_previews(owner, monkeypatch):
    c, h, _ = owner
    from xdb.ai.provider import AIError

    def boom():
        raise AIError("Could not reach Ollama at x.\nhelp")
    monkeypatch.setattr(provider, "get_provider", boom)
    d = post(c, h).json()
    assert d["preview"]["table"] == "staff" and "AI not used" in d["preview"]["note"]
    assert d["preview"]["columns"][0]["name"] == "full_name"
    assert post(c, h, use_ai=False).json()["preview"]["note"] == "safe default names were used"


def test_ui_has_the_import_panel():
    from ui_files import all_ui
    js = all_ui()
    assert "function openImport" in js and "/smart-import" in js and "pre.textContent = d.text" in js
