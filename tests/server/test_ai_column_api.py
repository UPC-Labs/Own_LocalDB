import json
import threading
import time

import pytest

from server_helpers import auth, client, clean_security, signup  # noqa: F401
from xdb.ai import provider


class Fake:
    name = "fake"

    def __init__(self, gate=None):
        self.gate, self.calls = gate, 0

    def complete(self, system, messages, max_tokens=1500):
        self.calls += 1
        if self.gate:
            self.gate.wait(10)
        row = json.loads(messages[0]["content"])["row"]
        t = " ".join(row.values()).lower()
        return json.dumps({"value": "happy" if "love" in t else "neutral"})


@pytest.fixture
def owner(client, monkeypatch):
    monkeypatch.setenv("XDB_AI_PROVIDER", "ollama")
    signup(client, "ram")
    h = auth(client, "ram")
    client.post("/api/databases", json={"name": "shop"}, headers=h)
    client.post("/api/db/shop/execute", headers=h, json={"command": "make r (id INT PRIMARY KEY AUTO_INCREMENT, text TEXT)"})
    for t in ["I love it", "meh", "I love it too", "fine"]:
        client.post("/api/db/shop/execute", headers=h, json={"command": f"include r (text) values ('{t}')"})
    fake = Fake()
    monkeypatch.setattr(provider, "get_provider", lambda: fake)
    return client, h, fake


BODY = {"column": "mood", "using": ["text"], "instruction": "is it happy or neutral?", "kind": "labels", "labels": ["happy", "neutral"]}


def wait_done(c, h, job):
    for _ in range(200):
        v = c.get(f"/api/ai-jobs/{job}", headers=h).json()
        if v["state"] != "running":
            return v
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_preview_then_fill(owner):
    c, h, fake = owner
    r = c.post("/api/db/shop/tables/r/ai-column", json=BODY, headers=h)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["rows"] == 4 and len(d["sample"]) == 3 and d["sample"][0]["output"] == "happy" and "Sample answers" in d["text"]
    assert "mood" not in c.get("/api/db/shop/tables/r/rows", headers=h).json()["columns"]
    r = c.post("/api/db/shop/tables/r/ai-column", json={**BODY, "confirm": True}, headers=h)
    job = r.json()["job"]
    v = wait_done(c, h, job)
    assert v["state"] == "done" and v["done"] == 4, v
    rows = c.get("/api/db/shop/tables/r/rows", headers=h).json()["rows"]
    assert [x["mood"] for x in rows] == ["happy", "neutral", "happy", "neutral"]


def test_cancel_changes_nothing(owner, monkeypatch):
    c, h, _ = owner
    gate = threading.Event()
    monkeypatch.setattr(provider, "get_provider", lambda: Fake(gate))
    # preview needs answers too, so open the gate for it, then close it for the job
    gate.set()
    c.post("/api/db/shop/tables/r/ai-column", json=BODY, headers=h)
    gate.clear()
    job = c.post("/api/db/shop/tables/r/ai-column", json={**BODY, "confirm": True}, headers=h).json()["job"]
    assert c.delete(f"/api/ai-jobs/{job}", headers=h).status_code == 200
    gate.set()
    assert wait_done(c, h, job)["state"] == "cancelled"
    assert "mood" not in c.get("/api/db/shop/tables/r/rows", headers=h).json()["columns"]


def test_other_users_cannot_see_or_cancel_jobs(owner):
    c, h, _ = owner
    job = c.post("/api/db/shop/tables/r/ai-column", json={**BODY, "confirm": True}, headers=h).json()["job"]
    signup(c, "mani")
    h2 = auth(c, "mani")
    assert c.get(f"/api/ai-jobs/{job}", headers=h2).status_code == 404
    assert c.delete(f"/api/ai-jobs/{job}", headers=h2).status_code == 404
    assert c.get("/api/ai-jobs/nope", headers=h).status_code == 404
    assert c.get(f"/api/ai-jobs/{job}").status_code in (401, 403)
    wait_done(c, h, job)


def test_errors_and_permissions(owner):
    c, h, fake = owner
    for patch, code in [({"column": "text"}, 400), ({"using": ["ghost"]}, 400), ({"using": []}, 400), ({"kind": "weird"}, 400),
                        ({"labels": ["one"]}, 400), ({"instruction": "x"}, 400), ({"column": "bad name"}, 400)]:
        r = c.post("/api/db/shop/tables/r/ai-column", json={**BODY, **patch}, headers=h)
        assert r.status_code == code, (patch, r.text)
    assert fake.calls == 0
    assert c.post("/api/db/shop/tables/nope/ai-column", json=BODY, headers=h).status_code == 404
    assert c.post("/api/db/nope/tables/r/ai-column", json=BODY, headers=h).status_code == 404
    rk = c.post("/api/keys", headers=h, json={"name": "r", "database": "shop", "access": "read"}).json()["key"]
    assert c.post("/api/db/shop/tables/r/ai-column", json=BODY, headers={"X-API-Key": rk}).status_code == 403
    wk = c.post("/api/keys", headers=h, json={"name": "w", "database": "shop", "access": "write"}).json()["key"]
    assert c.post("/api/db/shop/tables/r/ai-column", json=BODY, headers={"X-API-Key": wk}).status_code == 200


def test_ai_down_is_a_clear_error(owner, monkeypatch):
    c, h, _ = owner
    from xdb.ai.provider import AIError

    def boom():
        raise AIError("Could not reach Ollama.")
    monkeypatch.setattr(provider, "get_provider", boom)
    r = c.post("/api/db/shop/tables/r/ai-column", json=BODY, headers=h)
    assert r.status_code == 400 and "Ollama" in r.json()["detail"]
