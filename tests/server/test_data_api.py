import json
import os

import pytest

from server_helpers import auth, client, clean_security, signup  # noqa: F401  (fixtures)


@pytest.fixture
def ram(client):
    """A logged-in user 'ram' (the first user, so admin) with a SQL database 'shop' and a table."""
    signup(client, "ram")
    h = auth(client, "ram")
    assert client.post("/api/databases", json={"name": "shop"}, headers=h).status_code == 201
    r = client.post("/api/db/shop/execute", headers=h, json={
        "command": "make users (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT NOT NULL, age INT, city TEXT)"})
    assert r.status_code == 200, r.text
    return client, h


def rows(client, h, path="/api/db/shop/tables/users/rows", **params):
    r = client.get(path, headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


# ---- auth & isolation ---------------------------------------------------------------------
def test_requires_login(client):
    for method, path in [("get", "/api/databases"), ("get", "/api/db/x/tables"), ("post", "/api/console")]:
        assert getattr(client, method)(path).status_code in (401, 403)
    bad = {"Authorization": "Bearer nonsense"}
    assert client.get("/api/databases", headers=bad).status_code == 401


def test_users_cannot_see_each_others_data(ram):
    client, h = ram
    signup(client, "mani")
    h2 = auth(client, "mani")
    assert client.get("/api/databases", headers=h2).json() == []
    assert client.get("/api/db/shop/tables", headers=h2).status_code == 404
    assert client.delete("/api/databases/shop", headers=h2).status_code == 404
    assert client.get("/api/db/shop/tables", headers=h).status_code == 200


@pytest.mark.parametrize("name", ["../x", "a/b", "a b", "..", "x.json", "a;b"])
def test_bad_database_names_rejected(ram, name):
    client, h = ram
    assert client.post("/api/databases", json={"name": name}, headers=h).status_code in (400, 422)
    r = client.get(f"/api/db/{name}/tables", headers=h)
    assert r.status_code in (400, 404, 422)


# ---- databases & tables -------------------------------------------------------------------
def test_database_list_create_delete(ram):
    client, h = ram
    assert client.post("/api/databases", json={"name": "shop"}, headers=h).status_code == 409
    names = {d["name"]: d["type"] for d in client.get("/api/databases", headers=h).json()}
    assert names == {"shop": "sql"}
    assert client.get("/api/databases?mode=nosql", headers=h).json() == []
    assert client.delete("/api/databases/shop", headers=h).status_code == 200
    assert client.get("/api/databases", headers=h).json() == []
    assert client.delete("/api/databases/shop", headers=h).status_code == 404


def test_tables_and_schema(ram):
    client, h = ram
    t = client.get("/api/db/shop/tables", headers=h).json()
    assert t["mode"] == "sql" and t["tables"][0]["name"] == "users"
    cols = {c["name"]: c for c in t["tables"][0]["columns"]}
    assert cols["id"]["type"] == "INT" and "PRIMARY KEY" in cols["id"]["rules"].upper()
    assert client.get("/api/db/shop/tables/users", headers=h).json()["rows"] == 0
    assert client.get("/api/db/shop/tables/nope", headers=h).status_code == 404
    assert client.get("/api/db/shop/tables/bad name/rows", headers=h).status_code in (400, 404)


# ---- rows: SQL ------------------------------------------------------------------------------
def test_insert_and_read(ram):
    client, h = ram
    r = client.post("/api/db/shop/tables/users/rows", headers=h, json={"values": {"name": "Ram", "age": 20, "city": "Chennai"}})
    assert r.status_code == 201 and "1 record" in r.json()["message"]
    r = client.post("/api/db/shop/tables/users/rows", headers=h, json={"rows": [
        {"name": "Mani", "age": 17, "city": "Madurai"}, {"name": "Anu", "age": 31, "city": None}]})
    assert r.status_code == 201 and "2 record" in r.json()["message"]
    d = rows(client, h)
    assert d["total"] == 3 and d["count"] == 3 and d["columns"] == ["id", "name", "age", "city"]
    assert d["rows"][0] == {"id": 1, "name": "Ram", "age": 20, "city": "Chennai"}
    assert d["rows"][2]["city"] is None


def seed(client, h):
    client.post("/api/db/shop/tables/users/rows", headers=h, json={"rows": [
        {"name": f"u{i:02d}", "age": 10 + i, "city": "A" if i % 2 else "B"} for i in range(1, 11)]})


def test_filter_order_page_columns(ram):
    client, h = ram
    seed(client, h)
    d = rows(client, h, where="age > 15 and city = 'A'", order="-age")
    assert [r["name"] for r in d["rows"]] == ["u09", "u07"] and d["total"] == 2
    d = rows(client, h, limit=4, offset=8)
    assert d["count"] == 2 and d["total"] == 10 and d["limit"] == 4
    d = rows(client, h, columns="name,age", order="name", limit=1)
    assert d["rows"] == [{"name": "u01", "age": 11}]
    assert client.get("/api/db/shop/tables/users/rows?limit=0", headers=h).status_code == 422
    assert client.get("/api/db/shop/tables/users/rows?limit=5000", headers=h).status_code == 422


def test_where_cannot_smuggle_commands(ram):
    client, h = ram
    seed(client, h)
    for evil in ["1 = 1; exclude users", "age > 1; exclude from users", "id = 1) or (1 = 1"]:
        r = client.get("/api/db/shop/tables/users/rows", headers=h, params={"where": evil})
        assert r.status_code == 400, evil
        r = client.delete("/api/db/shop/tables/users/rows", headers=h, params={"where": evil})
        assert r.status_code == 400, evil
        r = client.patch("/api/db/shop/tables/users/rows", headers=h, params={"where": evil}, json={"set": {"age": 1}})
        assert r.status_code == 400, evil
    assert rows(client, h)["total"] == 10
    r = client.get("/api/db/shop/tables/users/rows", headers=h, params={"order": "age; exclude users"})
    assert r.status_code == 400
    r = client.get("/api/db/shop/tables/users/rows", headers=h, params={"columns": "name from users; exclude users --"})
    assert r.status_code == 400


def test_semicolon_inside_a_string_is_fine(ram):
    client, h = ram
    client.post("/api/db/shop/tables/users/rows", headers=h, json={"values": {"name": "a;b", "age": 1}})
    assert rows(client, h, where="name = 'a;b'")["count"] == 1


@pytest.mark.parametrize("text", ["O'Brien", "x'; exclude users; --", 'say "hi"', "line1\nline2", "தமிழ்", "50% off_", "back\\slash"])
def test_strange_text_values_round_trip(ram, text):
    client, h = ram
    r = client.post("/api/db/shop/tables/users/rows", headers=h, json={"values": {"name": text}})
    assert r.status_code == 201, r.text
    assert rows(client, h)["rows"][0]["name"] == text
    r = client.patch("/api/db/shop/tables/users/rows", headers=h, params={"where": "id = 1"}, json={"set": {"city": text}})
    assert r.status_code == 200
    assert rows(client, h)["rows"][0]["city"] == text
    assert client.get("/api/db/shop/tables/users", headers=h).json()["rows"] == 1


def test_rule_violations_are_400_and_change_nothing(ram):
    client, h = ram
    seed(client, h)
    assert client.post("/api/db/shop/tables/users/rows", headers=h, json={"values": {"age": 5}}).status_code == 400   # NOT NULL
    assert client.post("/api/db/shop/tables/users/rows", headers=h, json={"values": {"id": 1, "name": "dup"}}).status_code == 400
    assert client.post("/api/db/shop/tables/users/rows", headers=h, json={"values": {"name": "x", "age": "old"}}).status_code == 400
    assert client.post("/api/db/shop/tables/users/rows", headers=h, json={"values": {"nope": 1}}).status_code == 400
    assert client.post("/api/db/shop/tables/users/rows", headers=h, json={"values": {}}).status_code == 400
    assert client.post("/api/db/shop/tables/users/rows", headers=h, json={"values": {"name": [1]}}).status_code == 400
    assert client.post("/api/db/shop/tables/users/rows", headers=h, json={"rows": [{"name": "a"}, {"age": 1}]}).status_code == 400
    assert rows(client, h)["total"] == 10


def test_update_and_delete(ram):
    client, h = ram
    seed(client, h)
    r = client.patch("/api/db/shop/tables/users/rows", headers=h, params={"where": "age < 13"}, json={"set": {"city": "Z", "age": 0}})
    assert r.status_code == 200 and "2 record" in r.json()["message"]
    assert rows(client, h, where="city = 'Z'")["total"] == 2
    assert client.patch("/api/db/shop/tables/users/rows", headers=h, json={"set": {"age": 1}}).status_code == 400   # no where
    assert client.patch("/api/db/shop/tables/users/rows", headers=h, params={"where": "id = 1"}, json={"set": {}}).status_code == 400
    assert client.delete("/api/db/shop/tables/users/rows", headers=h).status_code == 400      # no where: never wipes
    r = client.delete("/api/db/shop/tables/users/rows", headers=h, params={"where": "city = 'Z'"})
    assert r.status_code == 200 and "2 record" in r.json()["message"]
    assert rows(client, h)["total"] == 8


def test_unknown_column_in_where_is_400_with_hint(ram):
    client, h = ram
    r = client.get("/api/db/shop/tables/users/rows", headers=h, params={"where": "nam = 'x'"})
    assert r.status_code == 400 and "does not exist" in r.json()["detail"]


# ---- /execute ----------------------------------------------------------------------------------
def test_execute_select_returns_json_and_text(ram):
    client, h = ram
    seed(client, h)
    r = client.post("/api/db/shop/execute", headers=h, json={"command": "select city, count(*) as n from users group by city order by city"})
    d = r.json()
    assert r.status_code == 200 and d["columns"] == ["city", "n"] and d["rows"] == [{"city": "A", "n": 5}, {"city": "B", "n": 5}]
    assert "| city" in d["output"]


@pytest.mark.parametrize("cmd", ["begin", "commit", "use other", "create database z", "remove shop", "exit db shop",
                                 "export shop as f in json", "import f.csv", "ask hi", "yes"])
def test_execute_blocks_session_level_commands(ram, cmd):
    client, h = ram
    r = client.post("/api/db/shop/execute", headers=h, json={"command": cmd})
    assert r.status_code == 400
    assert os.path.exists("data/ram/shop.json")


def test_execute_bad_command(ram):
    client, h = ram
    r = client.post("/api/db/shop/execute", headers=h, json={"command": "selekt *"})
    assert r.status_code == 400 and r.json()["detail"]
    assert client.post("/api/db/shop/execute", headers=h, json={"command": "  "}).status_code == 400


def test_execute_multi_statement(ram):
    client, h = ram
    r = client.post("/api/db/shop/execute", headers=h, json={"command": "include users (name) values ('a'); include users (name) values ('b')"})
    assert r.status_code == 200 and rows(client, h)["total"] == 2


# ---- roles -----------------------------------------------------------------------------------------
def test_viewer_is_read_only(ram):
    client, h = ram
    seed(client, h)
    signup(client, "view")
    r = client.put("/admin/users/view/role", headers=h, json={"role": "viewer"})
    assert r.status_code == 200
    # a viewer has their own empty folder: give them data by role-swap trick is not needed, test with own db
    h2 = auth(client, "view")
    client.put("/admin/users/view/role", headers=h, json={"role": "user"})
    assert client.post("/api/databases", json={"name": "mine"}, headers=h2).status_code == 201
    client.post("/api/db/mine/execute", headers=h2, json={"command": "make t (id INT, v TEXT); include t (1, 'x')"})
    client.put("/admin/users/view/role", headers=h, json={"role": "viewer"})
    assert client.get("/api/db/mine/tables/t/rows", headers=h2).status_code == 200
    assert client.post("/api/db/mine/tables/t/rows", headers=h2, json={"values": {"id": 2}}).status_code == 403
    assert client.patch("/api/db/mine/tables/t/rows", headers=h2, params={"where": "id = 1"}, json={"set": {"v": "y"}}).status_code == 403
    assert client.delete("/api/db/mine/tables/t/rows", headers=h2, params={"where": "id = 1"}).status_code == 403
    assert client.post("/api/db/mine/execute", headers=h2, json={"command": "exclude t"}).status_code == 403
    assert client.post("/api/db/mine/execute", headers=h2, json={"command": "select * from t"}).status_code == 200
    assert client.post("/api/databases", json={"name": "another"}, headers=h2).status_code == 403
    assert client.delete("/api/databases/mine", headers=h2).status_code == 403
    assert rows(client, h2, "/api/db/mine/tables/t/rows")["total"] == 1


# ---- NoSQL --------------------------------------------------------------------------------------------
@pytest.fixture
def docs(client):
    signup(client, "ram")
    h = auth(client, "ram")
    client.post("/api/databases", json={"name": "blog"}, headers=h)
    client.post("/api/db/blog/execute?mode=nosql", headers=h, json={"command": "make posts"})
    return client, h


def test_nosql_crud(docs):
    client, h = docs
    r = client.post("/api/db/blog/tables/posts/rows", headers=h, json={"rows": [
        {"title": "Hello", "tags": ["a", "b"], "views": 5, "meta": {"draft": True}},
        {"title": "World", "views": 9}]})
    assert r.status_code == 201, r.text
    d = rows(client, h, "/api/db/blog/tables/posts/rows", order="-views")
    assert [x["title"] for x in d["rows"]] == ["World", "Hello"] and d["total"] == 2
    assert d["rows"][1]["tags"] == ["a", "b"] and d["rows"][1]["meta"] == {"draft": True} and d["rows"][0]["id"] == 2
    r = client.patch("/api/db/blog/tables/posts/rows", headers=h, params={"where": "id = 1"}, json={"set": {"views": 50, "pinned": True}})
    assert r.status_code == 200
    d = rows(client, h, "/api/db/blog/tables/posts/rows", where="views > 10")
    assert d["rows"][0]["pinned"] is True
    assert client.delete("/api/db/blog/tables/posts/rows", headers=h, params={"where": "title = 'World'"}).status_code == 200
    assert rows(client, h, "/api/db/blog/tables/posts/rows")["total"] == 1
    t = client.get("/api/db/blog/tables", headers=h).json()
    assert t["mode"] == "nosql" and "title" in t["tables"][0]["fields"]
    assert client.get("/api/databases?mode=nosql", headers=h).json()[0]["type"] == "nosql"


def test_nosql_strange_text_and_smuggling(docs):
    client, h = docs
    client.post("/api/db/blog/tables/posts/rows", headers=h, json={"values": {"title": "it's \"x\"; exclude posts"}})
    assert rows(client, h, "/api/db/blog/tables/posts/rows")["rows"][0]["title"] == "it's \"x\"; exclude posts"
    r = client.delete("/api/db/blog/tables/posts/rows", headers=h, params={"where": "id = 1; exclude posts"})
    assert r.status_code == 400
    assert rows(client, h, "/api/db/blog/tables/posts/rows")["total"] == 1
    assert client.post("/api/db/blog/tables/posts/rows", headers=h, json={"values": {"bad key": 1}}).status_code == 400


# ---- console ---------------------------------------------------------------------------------------------
def console(client, h, command, mode="sql"):
    r = client.post("/api/console", headers=h, json={"mode": mode, "command": command})
    assert r.status_code == 200, r.text
    return r.json()


def test_console_remembers_database_and_transaction(client):
    signup(client, "ram")
    h = auth(client, "ram")
    assert console(client, h, "create database d; use d")["database"] == "d"
    console(client, h, "make t (id INT)")
    assert console(client, h, "begin")["in_transaction"] is True
    console(client, h, "include t (1)")
    d = console(client, h, "rollback")
    assert d["in_transaction"] is False and "No records" in console(client, h, "select * from t")["output"]
    assert console(client, h, "", mode="nosql")["database"] is None          # separate console per mode
    assert client.post("/api/console", headers=h, json={"mode": "x", "command": "show tables"}).status_code == 400


def test_console_sees_changes_made_through_the_api(ram):
    client, h = ram
    console(client, h, "use shop")
    client.post("/api/db/shop/tables/users/rows", headers=h, json={"values": {"name": "FromApi"}})
    assert "FromApi" in console(client, h, "select * from users")["output"]
    console(client, h, "include users (name) values ('FromConsole')")
    assert rows(client, h, where="name = 'FromConsole'")["count"] == 1


def test_console_ai_confirm_flow(ram):
    client, h = ram
    from xdb.server import console_api
    from test_assistant_fake import FakeProvider
    console(client, h, "use shop")
    console(client, h, "include users (name, age) values ('Ram', 20)")
    s = console_api.consoles[("ram", "sql")]
    s.ai_provider = FakeProvider(json.dumps({"commands": ["select * from users where name = 'Ram'"], "explanation": "x"}))
    d = console(client, h, "ask find ram")
    assert d["waiting_for_confirmation"] is True and "READ-ONLY" in d["output"]
    d = console(client, h, "yes")
    assert d["waiting_for_confirmation"] is False and "Ram" in d["output"]


def test_console_role_change_applies_immediately(ram):
    client, h = ram
    signup(client, "view")
    h2 = auth(client, "view")
    console(client, h2, "create database mine; use mine; make t (id INT)")
    client.put("/admin/users/view/role", headers=h, json={"role": "viewer"})
    assert "read-only" in console(client, h2, "include t (1)")["output"]


# ---- browser access (CORS) and the web page -------------------------------------------------------------------------
def test_cors_allows_react_dev_server(client):
    r = client.options("/api/databases", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET",
                                                  "Access-Control-Request-Headers": "authorization"})
    assert r.headers.get("access-control-allow-origin") == "http://localhost:5173"
    r = client.options("/api/databases", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in r.headers


def test_cors_extra_origin_from_env(monkeypatch, workdir):
    from xdb.server.app import cors_origins
    monkeypatch.setenv("XDB_CORS_ORIGINS", "https://mysite.example, http://localhost:9999")
    assert "https://mysite.example" in cors_origins() and "http://localhost:9999" in cors_origins()
    monkeypatch.setenv("XDB_CORS_ORIGINS", "*")
    assert cors_origins() == ["*"]


def test_web_page_is_served(client):
    os.makedirs("static", exist_ok=True)
    src = os.path.join(os.path.dirname(__file__), "..", "..", "static", "ui.html")
    with open(src, encoding="utf-8") as f, open("static/ui.html", "w", encoding="utf-8") as g:
        g.write(f.read())
    r = client.get("/ui")
    assert r.status_code == 200 and "Own_LocalDB" in r.text and "text/html" in r.headers["content-type"]
    r = client.get("/", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/ui"
    assert client.get("/docs").status_code == 200


# ---- semantic search over REST (M8) ---------------------------------------------------------------------------------
def test_semantic_search_rest(ram, monkeypatch):
    monkeypatch.setenv("XDB_EMBED_PROVIDER", "builtin")
    client, h = ram
    client.post("/api/db/shop/execute", headers=h, json={"command": "make places (id INT PRIMARY KEY AUTO_INCREMENT, about TEXT)"})
    client.post("/api/db/shop/tables/places/rows", headers=h, json={"rows": [
        {"about": "long sandy beach on the Chennai coast"}, {"about": "historic temple in Madurai"}]})
    p = "/api/db/shop/tables/places"
    assert client.get(p + "/search", headers=h, params={"column": "about", "q": "beach"}).status_code == 400
    r = client.post(p + "/semantic-index", headers=h, json={"column": "about"})
    assert r.status_code == 200 and r.json()["indexed"] == 2 and r.json()["model"] == "builtin-hash-512"
    r = client.get(p + "/search", headers=h, params={"column": "about", "q": "chenai beech", "limit": 1})
    d = r.json()
    assert r.status_code == 200 and len(d["results"]) == 1 and "beach" in d["results"][0]["row"]["about"]
    assert d["approximate"] is True and d["unindexed"] == 0
    for bad in [{"column": "about; x", "q": "a"}, {"column": "about"}, {"column": "about", "q": "a", "limit": 0}, {"column": "nope", "q": "a"}]:
        assert client.get(p + "/search", headers=h, params=bad).status_code in (400, 422)
    assert client.get("/api/db/shop/tables/nope/search", headers=h, params={"column": "a", "q": "x"}).status_code == 404
    assert client.post(p + "/semantic-index", headers=h, json={"column": "../x"}).status_code == 400
    assert client.get(p + "/search", params={"column": "about", "q": "x"}).status_code in (401, 403)


def test_semantic_roles_over_rest(ram, monkeypatch):
    monkeypatch.setenv("XDB_EMBED_PROVIDER", "builtin")
    client, h = ram
    client.post("/api/db/shop/execute", headers=h, json={"command": "make places (id INT PRIMARY KEY AUTO_INCREMENT, about TEXT)"})
    client.post("/api/db/shop/tables/places/rows", headers=h, json={"values": {"about": "a quiet beach"}})
    client.post("/api/db/shop/tables/places/semantic-index", headers=h, json={"column": "about"})
    k = client.post("/api/keys", headers=h, json={"database": "shop", "access": "read"}).json()["key"]
    kh = {"X-API-Key": k}
    assert client.get("/api/db/shop/tables/places/search", headers=kh, params={"column": "about", "q": "beach"}).status_code == 200
    assert client.post("/api/db/shop/tables/places/semantic-index", headers=kh, json={"column": "about"}).status_code == 403
