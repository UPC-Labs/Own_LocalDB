import json
import shutil
import sqlite3
import subprocess

import pytest

from xdb.importers import sql_reader

TRICKY = [
    (1, "O'Brien", 1.5, "2024-01-02 10:00:00"),
    (2, "Chennai, India", -2.25, None),
    (3, "line1\nline2", 0.0, "2024-03-04"),
    (4, "back\\slash and \"quotes\"", 1e-7, "2024-05-06T07:08:09"),
    (5, "தமிழ் வணக்கம்", 123456.789, None),
    (6, None, None, None),
    (7, "", 3.0, "2024-01-01"),
    (8, "'; DROP TABLE p; --", 9.99, None),
]


@pytest.fixture
def filled(sql):
    sql.execute("make p (id INT, name TEXT, score FLOAT, at TIMESTAMP)")
    table = sql.db["p"]
    table["data"] = [list(r) for r in TRICKY]
    sql.save()
    sql.execute("make q (n INT)")
    sql.execute("include q (5), (-7), (9007199254740993)")
    return sql


def out(workdir, name):
    return workdir / "Downloads" / name


def test_every_format_writes_the_right_extension(filled, workdir):
    expected = {"csv": "csv", "json": "json", "sql": "sql", "mysql": "sql", "postgres": "sql",
                "postgresql": "sql", "sqlite": "sql", "mongo": "js", "mongodb": "js", "xml": "xml"}
    for fmt, ext in expected.items():
        msg = filled.execute(f"export t as f_{fmt} in {fmt}")
        assert "successfully exported" in msg, msg
        assert out(workdir, f"f_{fmt}.{ext}").exists()
    assert not list((workdir / "Downloads").glob("*.tmp"))


def test_unknown_format_is_refused(filled):
    assert "Unsupported file format" in filled.execute("export t as x in yaml")


def test_sqlite_script_gives_identical_data(filled, workdir):
    filled.execute("export t as lite in sqlite")
    con = sqlite3.connect(":memory:")
    con.executescript(out(workdir, "lite.sql").read_text(encoding="utf-8"))
    rows = [tuple(r) for r in con.execute("select id, name, score, at from p order by id")]
    assert rows == TRICKY
    assert [r[0] for r in con.execute("select n from q order by rowid")] == [5, -7, 9007199254740993]
    types = {r[1]: r[2] for r in con.execute("pragma table_info(p)")}
    assert types == {"id": "INTEGER", "name": "TEXT", "score": "REAL", "at": "TIMESTAMP"}


def test_sqlite_script_can_run_twice(filled, workdir):
    filled.execute("export t as lite in sqlite")
    script = out(workdir, "lite.sql").read_text(encoding="utf-8")
    con = sqlite3.connect(":memory:")
    con.executescript(script)
    con.executescript(script)
    assert con.execute("select count(*) from p").fetchone()[0] == len(TRICKY)


def test_nosql_to_sqlite_keeps_bools_nested_and_missing_fields(nosql, workdir):
    nosql.execute("make u")
    nosql.execute("include u [{name: 'A, B', age: 3, ok: true}, {name: 'C'}]")
    nosql.db["u"][1]["tags"] = ["x", "y"]
    nosql.save()
    nosql.execute("export t as n in sqlite")
    con = sqlite3.connect(":memory:")
    con.executescript(out(workdir, "n.sql").read_text(encoding="utf-8"))
    cols = [r[1] for r in con.execute("pragma table_info(u)")]
    rows = {r[cols.index("name")]: dict(zip(cols, r)) for r in con.execute("select * from u")}
    assert rows["A, B"]["ok"] == 1 and rows["A, B"]["age"] == 3 and rows["A, B"]["tags"] is None
    assert json.loads(rows["C"]["tags"]) == ["x", "y"] and rows["C"]["age"] is None


def test_postgres_dialect(filled, workdir):
    filled.execute("export t as pg in postgres")
    text = out(workdir, "pg.sql").read_text(encoding="utf-8")
    assert text.startswith("-- Export") and "BEGIN;" in text and text.rstrip().endswith("COMMIT;")
    assert 'CREATE TABLE "p" ("id" BIGINT, "name" TEXT, "score" DOUBLE PRECISION, "at" TIMESTAMP)' in text
    assert "back\\slash" in text and "\\\\" not in text      # backslash is literal in PostgreSQL
    assert "`" not in text


def test_mysql_dialect_escapes_backslashes(filled, workdir):
    filled.execute("export t as my in mysql")
    text = out(workdir, "my.sql").read_text(encoding="utf-8")
    assert "SET NAMES utf8mb4;" in text and "ENGINE=InnoDB" in text
    assert "`id` BIGINT" in text and "`score` DOUBLE" in text and "`at` DATETIME" in text
    assert "back\\\\slash" in text                            # doubled for MySQL
    assert "'O''Brien'" in text


def test_invalid_dates_become_text_for_postgres_and_mysql(sql, workdir):
    sql.execute("make e (at TIMESTAMP)")
    sql.execute("include e ('not a date')")
    sql.execute("export t as pg in postgres")
    assert '"at" TEXT' in out(workdir, "pg.sql").read_text(encoding="utf-8")


@pytest.mark.parametrize("fmt", ["mysql", "postgres", "sqlite"])
def test_our_importer_reads_every_dialect_back(filled, workdir, fmt):
    filled.execute(f"export t as d in {fmt}")
    tables = {t.name: t for t in sql_reader.read(out(workdir, "d.sql").read_text(encoding="utf-8"))}
    assert [tuple(r) for r in tables["p"].rows] == TRICKY


def test_large_tables_are_batched(sql, workdir):
    sql.execute("make big (n INT)")
    sql.db["big"]["data"] = [[i] for i in range(1050)]
    sql.save()
    sql.execute("export t as b in sqlite")
    text = out(workdir, "b.sql").read_text()
    assert text.count("INSERT INTO") == 11
    con = sqlite3.connect(":memory:")
    con.executescript(text)
    assert con.execute("select count(*), sum(n) from big").fetchone() == (1050, sum(range(1050)))


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_mongo_script_inserts_identical_documents(filled, workdir):
    filled.execute("export t as m in mongo")
    script = out(workdir, "m.js").read_text(encoding="utf-8")
    harness = """
const calls = {};
const coll = name => ({ drop(){ calls[name] = []; }, insertMany(d){ calls[name].push(...d); } });
const db = { getCollection: coll, createCollection(n){ calls[n] = []; } };
""" + script + "\nconsole.log(JSON.stringify(calls));"
    harness_file = workdir / "harness.js"
    harness_file.write_text(harness, encoding="utf-8")
    res = subprocess.run(["node", str(harness_file)], capture_output=True, text=True, encoding="utf-8",
                         check=True)
    calls = json.loads(res.stdout)
    assert [tuple(d.values()) for d in calls["p"]] == TRICKY
    assert list(calls["p"][0].keys()) == ["id", "name", "score", "at"]


def test_mongo_script_for_nosql_and_empty_collection(nosql, workdir):
    nosql.execute("make u; make empty; include u [{n: 'x'}]")
    nosql.execute("export t as m in mongodb")
    text = out(workdir, "m.js").read_text()
    assert 'db.getCollection("u").insertMany' in text and 'db.createCollection("empty")' in text


def test_empty_nosql_collection_is_skipped_in_sql_script(nosql, workdir):
    nosql.execute("make u; make empty; include u [{n: 'x'}]")
    nosql.execute("export t as e in sqlite")
    text = out(workdir, "e.sql").read_text()
    assert "Skipped 'empty'" in text
    sqlite3.connect(":memory:").executescript(text)


def test_line_breaks_inside_data_are_not_rewritten(filled, workdir):
    """On Windows a plain text-mode write turned \n into \r\n inside exported values."""
    for fmt, name in (("sqlite", "a.sql"), ("mongo", "a.js"), ("json", "a.json")):
        filled.execute(f"export t as a in {fmt}")
        data = out(workdir, name).read_bytes()
        assert b"\r\n" not in data


def test_exports_go_to_the_project_downloads_folder(filled, workdir):
    msg = filled.execute("export t as where_am_i in csv")
    assert str(workdir / "Downloads" / "where_am_i.csv") in msg
    assert (workdir / "Downloads" / "where_am_i.csv").exists()
