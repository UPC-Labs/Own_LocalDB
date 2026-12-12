import sqlite3

import pytest

from xdb import diagram as dg
from server_helpers import auth, client, clean_security, signup  # noqa: F401

SCHEMA = [
    "make students (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT NOT NULL, email TEXT UNIQUE, joined TIMESTAMP DEFAULT NOW)",
    "make books (id INT PRIMARY KEY AUTO_INCREMENT, title TEXT, price FLOAT DEFAULT 9.5)",
    "make loans (id INT PRIMARY KEY AUTO_INCREMENT, student_id INT, book_id INT, note TEXT DEFAULT 'it''s ok')",
    "index loans (book_id)",
]


@pytest.fixture
def lib(sql):
    for c in SCHEMA:
        sql.execute(c)
    return sql


def test_sqlite_ddl_really_runs(lib):
    text = dg.ddl(lib, "sqlite", foreign_keys=True)
    con = sqlite3.connect(":memory:")
    con.executescript(text)
    names = {r[0] for r in con.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'")}
    assert names == {"students", "books", "loans"}
    con.execute("insert into students (name) values ('a')")
    assert con.execute("select id from students").fetchone() == (1,)
    assert con.execute("pragma foreign_key_list(loans)").fetchall() and "idx_loans_book_id" in text
    con.execute("insert into loans (student_id, book_id) values (1, 1)")
    assert con.execute("select note from loans").fetchone() == ("it's ok",)


def test_dialect_differences(lib):
    pg, my = dg.ddl(lib, "postgres"), dg.ddl(lib, "mysql")
    assert "SERIAL PRIMARY KEY" in pg and "DOUBLE PRECISION" in pg and "DEFAULT CURRENT_TIMESTAMP" in pg and '"students"' in pg
    assert "AUTO_INCREMENT PRIMARY KEY" in my and "`email` VARCHAR(255) UNIQUE" in my and "`students`" in my
    assert "FOREIGN KEY" not in pg and "FOREIGN KEY" in dg.ddl(lib, "postgres", True)


def test_referenced_tables_come_first(sql):
    sql.execute("make loans (id INT PRIMARY KEY, student_id INT)")
    sql.execute("make students (id INT PRIMARY KEY)")
    text = dg.ddl(sql, "postgres", True)
    assert text.index('CREATE TABLE "students"') < text.index('CREATE TABLE "loans"')


def test_bad_inputs(lib, nosql):
    with pytest.raises(ValueError):
        dg.ddl(lib, "oracle")
    with pytest.raises(ValueError):
        dg.ddl(nosql, "postgres")


def test_endpoint(client):
    signup(client, "ram")
    h = auth(client, "ram")
    client.post("/api/databases", json={"name": "lib"}, headers=h)
    for c in SCHEMA:
        client.post("/api/db/lib/execute", json={"command": c}, headers=h)
    r = client.get("/api/db/lib/ddl", headers=h, params={"dialect": "mysql", "foreign_keys": "true"})
    assert r.status_code == 200 and "CREATE TABLE `loans`" in r.json()["sql"] and "FOREIGN KEY" in r.json()["sql"]
    assert client.get("/api/db/lib/ddl", headers=h, params={"dialect": "oracle"}).status_code == 400
    assert client.get("/api/db/nope/ddl", headers=h).status_code == 404
    assert client.get("/api/db/lib/ddl").status_code in (401, 403)
