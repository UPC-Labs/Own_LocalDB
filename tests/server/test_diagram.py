import pytest

from xdb import diagram as dg
from server_helpers import auth, client, clean_security, signup  # noqa: F401

SCHEMA = [
    "make students (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT NOT NULL, email TEXT UNIQUE)",
    "make books (id INT PRIMARY KEY AUTO_INCREMENT, title TEXT)",
    "make categories (id INT PRIMARY KEY AUTO_INCREMENT, label TEXT)",
    "make loans (id INT PRIMARY KEY AUTO_INCREMENT, student_id INT, book_id INT, category_id INT UNIQUE, note TEXT DEFAULT 'none')",
    "index loans (book_id)",
]


@pytest.fixture
def lib(sql):
    for c in SCHEMA:
        sql.execute(c)
    return sql


def test_tables_and_relations(lib):
    d = dg.build(lib)
    assert [t["name"] for t in d["tables"]] == ["students", "books", "categories", "loans"]
    loans = d["tables"][3]
    assert loans["indexes"] == ["book_id"] and loans["columns"][0]["pk"] and loans["columns"][0]["auto"]
    assert d["tables"][0]["columns"][1]["not_null"] and d["tables"][0]["columns"][2]["unique"]
    rels = {(r["from_table"], r["from_column"], r["to_table"], r["to_column"], r["kind"]) for r in d["relations"]}
    assert rels == {("loans", "student_id", "students", "id", "many-to-one"), ("loans", "book_id", "books", "id", "many-to-one"),
                    ("loans", "category_id", "categories", "id", "one-to-one")}


def test_relation_guessing_is_careful(sql):
    for c in ["make person (pid INT PRIMARY KEY, name TEXT)", "make orders (id INT PRIMARY KEY, person_id INT, ghost_id INT, order_id INT, id2 INT)",
              "make company (id INT PRIMARY KEY)", "make staff (id INT PRIMARY KEY, companyid INT, company_id TEXT)",
              "make cities (id INT PRIMARY KEY)", "make shops (id INT PRIMARY KEY, city_id INT)"]:
        sql.execute(c)
    rels = {(r["from_table"], r["from_column"], r["to_table"], r["to_column"]) for r in dg.relations(dg.tables_of(sql))}
    assert ("orders", "person_id", "person", "pid") in rels                # links to the real primary key, whatever its name
    assert ("shops", "city_id", "cities", "id") in rels                     # y -> ies
    assert ("staff", "companyid", "company", "id") in rels                  # studentid without underscore
    assert not any(r[1] == "ghost_id" for r in rels)                        # no such table
    assert not any(r[1] == "order_id" for r in rels)                        # no table called order(s)... and never to itself
    assert not any(r[1] == "company_id" for r in rels)                      # TEXT does not match INT key


def test_mermaid_and_schema_text(lib):
    d = dg.build(lib)
    m = d["mermaid"]
    assert m.startswith("erDiagram") and "INT id PK" in m and "INT student_id FK" in m
    assert 'loans }o--|| students : "student_id"' in m and 'loans ||--|| categories : "category_id"' in m
    assert d["schema"].splitlines()[0] == "make students (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT NOT NULL, email TEXT UNIQUE)"
    assert "note TEXT DEFAULT 'none'" in d["schema"] and d["schema"].splitlines()[-1] == "index loans (book_id)"
    # the exported text really recreates the structure
    from xdb import Session
    other = Session("sql")
    other.execute("create database copy; use copy")
    for line in d["schema"].splitlines():
        out = other.execute(line)
        assert out.startswith(("Table '", "Index created")), out
    assert dg.build(other)["tables"][3]["columns"][3]["unique"] and dg.build(other)["tables"][3]["indexes"] == ["book_id"]


def test_nosql(nosql):
    nosql.execute("make users; make posts")
    nosql.execute('include users [{"name": "a", "age": 3, "tags": ["x"], "meta": {"k": 1}, "score": 1.5}]')
    nosql.execute('include posts [{"title": "t", "user_id": 1}, {"title": "u", "user_id": null}]')
    d = dg.build(nosql)
    types = {c["name"]: c["type"] for c in d["tables"][0]["columns"]}
    assert types == {"name": "TEXT", "age": "INT", "tags": "LIST", "meta": "OBJECT", "score": "FLOAT", "id": "INT"}
    assert {(r["from_table"], r["from_column"], r["to_table"]) for r in d["relations"]} == {("posts", "user_id", "users")}
    assert d["schema"] == "make users\nmake posts"


def test_empty_database(sql):
    d = dg.build(sql)
    assert d == {"mode": "sql", "tables": [], "relations": [], "mermaid": "erDiagram", "schema": ""}


# ---- REST ------------------------------------------------------------------------------------------------------------------
def test_endpoint(client):
    signup(client, "ram")
    h = auth(client, "ram")
    client.post("/api/databases", json={"name": "lib"}, headers=h)
    for c in SCHEMA:
        assert client.post("/api/db/lib/execute", json={"command": c}, headers=h).status_code == 200
    r = client.get("/api/db/lib/diagram", headers=h)
    assert r.status_code == 200
    d = r.json()
    assert len(d["tables"]) == 4 and len(d["relations"]) == 3 and "erDiagram" in d["mermaid"]
    assert client.get("/api/db/nope/diagram", headers=h).status_code == 404
    assert client.get("/api/db/lib/diagram").status_code in (401, 403)
    rk = client.post("/api/keys", headers=h, json={"name": "r", "database": "lib", "access": "read"}).json()["key"]
    assert client.get("/api/db/lib/diagram", headers={"X-API-Key": rk}).status_code == 200
    signup(client, "mani")
    assert client.get("/api/db/lib/diagram", headers=auth(client, "mani")).status_code == 404


def test_workbench_screen_is_in_the_web_app():
    from ui_files import all_ui, ui_html
    js, html = all_ui(), ui_html()
    for needle in ["function buildDiagram", "function buildDesigner", "function buildQuery", "function buildExport", "function buildTable", "function openPalette",
                   "/diagram", "/ddl?dialect=", "PATCH", "Download PNG", "Download SVG", "function initAi", "function chatSend", "function openAiColumn",
                   "function openBuilder", "function openImport", "function openKeys"]:
        assert needle in js, needle
    for needle in ['id="rail"', 'id="tree"', 'id="tabs"', 'id="views"', 'id="ai"', 'id="palBtn"', 'id="status"', "/static/app.css", "/static/js/main.js"]:
        assert needle in html, needle
    assert "eval(" not in js and "document.write" not in js and "new Function" not in js


def test_ui_never_puts_server_text_on_the_page_as_html():
    from ui_files import all_ui
    js = all_ui()
    assert "innerHTML" not in js and "outerHTML" not in js and "insertAdjacentHTML" not in js


def test_every_script_in_the_page_exists():
    import os
    import re
    from ui_files import ROOT, ui_html
    for src in re.findall(r'(?:src|href)="/static/([^"?]+)', ui_html()):
        assert os.path.exists(os.path.join(ROOT, src)), src
