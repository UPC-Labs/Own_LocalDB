import json

import pytest

from server_helpers import auth, client, clean_security, signup  # noqa: F401
from xdb.ai import provider


class Fake:
    name = "fake"

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def complete(self, system, messages, max_tokens=1500):
        self.calls.append(messages)
        return self.replies.pop(0)


def q(*cmds):
    return json.dumps({"commands": list(cmds), "explanation": "x"})


@pytest.fixture
def owner(client, monkeypatch):
    monkeypatch.setenv("XDB_AI_PROVIDER", "ollama")
    signup(client, "ram")
    h = auth(client, "ram")
    client.post("/api/databases", json={"name": "shop"}, headers=h)
    client.post("/api/db/shop/execute", headers=h, json={"command": "make p (id INT PRIMARY KEY AUTO_INCREMENT, city TEXT, age INT)"})
    for c, a in [("Chennai", 20), ("Chennai", 30), ("Salem", 40)]:
        client.post("/api/db/shop/execute", headers=h, json={"command": f"include p (city, age) values ('{c}', {a})"})
    return client, h


def use(monkeypatch, *replies):
    fake = Fake(*replies)
    monkeypatch.setattr(provider, "get_provider", lambda: fake)
    return fake


def test_question_table_chart_and_memory(owner, monkeypatch):
    c, h = owner
    fake = use(monkeypatch, q("select city, count(*) as n from p group by city order by n desc"), "Chennai has 2.",
               q("select city, count(*) as n from p where age > 25 group by city"), "Less now.")
    r = c.post("/api/db/shop/chat", json={"question": "people per city"}, headers=h)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["columns"] == ["city", "n"] and d["rows"][0] == {"city": "Chennai", "n": 2} and d["answer"] == "Chennai has 2."
    assert d["chart"]["type"] == "bar" and "rendered" not in d and d["chat_id"]
    d2 = c.post("/api/db/shop/chat", json={"question": "only above 25 as a pie chart", "chat_id": d["chat_id"]}, headers=h).json()
    assert d2["chat_id"] == d["chat_id"] and d2["chart"]["type"] == "pie"
    assert "Earlier in this chat" in fake.calls[2][0]["content"] and "people per city" in fake.calls[2][0]["content"]


def test_new_chat_and_forget(owner, monkeypatch):
    c, h = owner
    fake = use(monkeypatch, q("select city from p"), "a", q("select city from p"), "b", q("select city from p"), "c")
    first = c.post("/api/db/shop/chat", json={"question": "one"}, headers=h).json()
    other = c.post("/api/db/shop/chat", json={"question": "two"}, headers=h).json()               # no chat_id = new chat
    assert other["chat_id"] != first["chat_id"] and "Earlier" not in fake.calls[2][0]["content"]
    assert c.delete(f"/api/db/shop/chat/{first['chat_id']}", headers=h).json() == {"forgotten": True}
    c.post("/api/db/shop/chat", json={"question": "three", "chat_id": first["chat_id"]}, headers=h)
    assert "Earlier" not in fake.calls[4][0]["content"]


def test_chats_are_private_per_user(owner, monkeypatch):
    c, h = owner
    fake = use(monkeypatch, q("select city from p"), "a", q("select city from p"), "b")
    mine = c.post("/api/db/shop/chat", json={"question": "secret plans"}, headers=h).json()
    signup(c, "mani")
    h2 = auth(c, "mani")
    c.post("/api/databases", json={"name": "shop"}, headers=h2)
    c.post("/api/db/shop/execute", headers=h2, json={"command": "make p (id INT, city TEXT)"})
    theirs = c.post("/api/db/shop/chat", json={"question": "hello", "chat_id": mine["chat_id"]}, headers=h2).json()
    assert theirs["chat_id"] != mine["chat_id"] and "secret plans" not in json.dumps(fake.calls[2])


def test_messages_errors_and_limits(owner, monkeypatch):
    c, h = owner
    use(monkeypatch, q("select citi from p"))
    d = c.post("/api/db/shop/chat", json={"question": "names"}, headers=h).json()
    assert "does not exist" in d["message"] and "Did you mean" in d["message"]
    assert "Usage" in c.post("/api/db/shop/chat", json={"question": "  "}, headers=h).json()["message"]
    assert "too long" in c.post("/api/db/shop/chat", json={"question": "x" * 1001}, headers=h).json()["message"]
    assert c.post("/api/db/nope/chat", json={"question": "hi"}, headers=h).status_code == 404
    assert c.post("/api/db/shop/chat", json={"question": "hi"}).status_code in (401, 403)
    assert c.post("/api/db/shop/chat", json={}, headers=h).status_code == 422
    use(monkeypatch, *[q("exclude from p")] * 3)
    assert "could not produce a valid command" in c.post("/api/db/shop/chat", json={"question": "delete all"}, headers=h).json()["message"]
    n = c.get("/api/db/shop/tables/p/rows", headers=h).json()["total"]
    assert n == 3


def test_read_key_can_chat_but_only_read(owner, monkeypatch):
    c, h = owner
    rk = c.post("/api/keys", headers=h, json={"name": "r", "database": "shop", "access": "read"}).json()["key"]
    use(monkeypatch, q("select city from p"), "ok")
    r = c.post("/api/db/shop/chat", json={"question": "cities"}, headers={"X-API-Key": rk})
    assert r.status_code == 200 and r.json()["total_rows"] == 3


def test_online_ai_gets_no_rows(owner, monkeypatch):
    c, h = owner
    monkeypatch.setenv("XDB_AI_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.delenv("XDB_AI_SHARE_DATA", raising=False)
    fake = use(monkeypatch, q("select city, age from p"))
    d = c.post("/api/db/shop/chat", json={"question": "all"}, headers=h).json()
    assert d["answer"] is None and "skipped" in d["answer_note"] and len(fake.calls) == 1
    assert "Salem" not in json.dumps(fake.calls)


def test_chat_limit_per_user(owner, monkeypatch):
    c, h = owner
    from xdb.server import data_api
    use(monkeypatch, *[x for _ in range(14) for x in (q("select city from p"), "a")])
    ids = [c.post("/api/db/shop/chat", json={"question": f"q{i}"}, headers=h).json()["chat_id"] for i in range(12)]
    assert len([k for k in data_api.CHATS if k[0] == "ram"]) == data_api.MAX_CHATS_PER_USER
    assert ("ram", ids[-1]) in data_api.CHATS and ("ram", ids[0]) not in data_api.CHATS
