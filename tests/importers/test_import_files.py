import json

import pytest

from xdb import Session
from xdb.importers import csv_reader, sql_reader

ROWS = [
    [1, "O'Brien", 1.5, "2024-01-02 10:00:00"],
    [2, "Chennai, India", -2.25, None],
    [3, "line1\nline2", 0.0, "2024-03-04"],
    [4, "தமிழ்", 7.0, None],
    [5, None, None, None],
]


def fresh(mode, name="u"):
    s = Session(mode)
    s.execute(f"create database {name}; use {name}")
    return s


def downloads(workdir, name, text):
    folder = workdir / "Downloads"
    folder.mkdir(exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")


@pytest.fixture
def source(sql):
    sql.execute("make p (id INT, name TEXT, score FLOAT, at TIMESTAMP)")
    sql.db["p"]["data"] = [list(r) for r in ROWS]
    sql.save()
    sql.execute("make q (n INT)")
    sql.execute("include q (1), (2)")
    return sql


# ---- round trips between xdb databases ------------------------------------
@pytest.mark.parametrize("fmt,ext", [("json", "json"), ("sqlite", "sql"), ("mysql", "sql"),
                                     ("postgres", "sql")])
def test_sql_round_trip_is_identical(source, workdir, fmt, ext):
    source.execute(f"export t as rt in {fmt}")
    target = fresh("sql")
    msg = target.execute(f"import rt.{ext}")
    assert msg.startswith("Imported 2 table(s)"), msg
    assert target.db["p"]["data"] == source.db["p"]["data"]
    assert target.db["q"]["data"] == source.db["q"]["data"]
    assert target.db["p"]["columns"] == ["id", "name", "score", "at"]
    assert target.db["p"]["types"] == {"id": "INT", "name": "TEXT", "score": "FLOAT", "at": "TIMESTAMP"} \
        or fmt == "json"


def test_csv_round_trip_keeps_values_but_empty_text_is_null(source, workdir):
    source.execute("export t as rt in csv")
    target = fresh("sql")
    assert "Imported 2" in target.execute("import rt.csv")
    assert target.db["p"]["data"] == source.db["p"]["data"]
    assert target.db["p"]["types"]["id"] == "INT" and target.db["p"]["types"]["score"] == "FLOAT"


def test_nosql_round_trip_all_formats(nosql, workdir):
    nosql.execute("make u")
    nosql.execute("include u [{name: 'A, B', age: 3, ok: true}, {name: 'C', score: 2.5}]")
    nosql.db["u"][1]["tags"] = ["x", {"k": 1}]
    nosql.save()
    nosql.execute("export t as j in json")
    target = fresh("nosql", "j1")
    target.execute("import j.json")
    assert target.db["u"] == nosql.db["u"]

    nosql.execute("export t as s in sqlite")
    target = fresh("nosql", "j2")
    assert "Imported" in target.execute("import s.sql")
    assert [d["name"] for d in target.db["u"]] == ["A, B", "C"]
    assert target.db["u"][0]["ok"] == 1          # SQL has no boolean, so it comes back as 1


def test_nosql_csv_skips_empty_cells(nosql, workdir):
    nosql.execute("make u")
    nosql.execute("include u [{name: 'A', age: 3}, {name: 'B'}]")
    nosql.execute("export t as c in csv")
    target = fresh("nosql", "c1")
    target.execute("import c.csv")
    assert target.db["u"] == [{"id": 1, "name": "A", "age": 3}, {"id": 2, "name": "B"}]


# ---- plain files from other tools -------------------------------------------
def test_plain_csv_into_table(sql, workdir):
    downloads(workdir, "people.csv", "id,name,age\n1,Ram,20\n2,\"Kumar, S\",\n")
    msg = sql.execute("import people.csv")
    assert "'people' (2 records)" in msg
    assert sql.db["people"]["data"] == [[1, "Ram", 20], [2, "Kumar, S", None]]
    assert sql.db["people"]["types"] == {"id": "INT", "name": "TEXT", "age": "INT"}
    assert "Imported" in sql.execute("import people.csv into other")
    assert "other" in sql.db


def test_csv_with_bom_and_crlf(sql, workdir):
    (workdir / "x.csv").write_bytes("﻿a,b\r\n1,2.5\r\n".encode("utf-8"))
    sql.execute("import x.csv")
    assert sql.db["x"]["data"] == [[1, 2.5]]


def test_current_folder_wins_over_downloads(sql, workdir):
    downloads(workdir, "d.csv", "a\n1\n")
    (workdir / "d.csv").write_text("a\n2\n")
    sql.execute("import d.csv")
    assert sql.db["d"]["data"] == [[2]]


def test_json_list_and_jsonlines(sql, workdir):
    (workdir / "a.json").write_text(json.dumps([{"x": 1, "y": "a"}, {"x": 2}]))
    sql.execute("import a.json")
    assert sql.db["a"]["data"] == [[1, "a"], [2, None]]
    (workdir / "b.json").write_text('{"x": 1}\n{"x": 2}\n')
    sql.execute("import b.json into bb")
    assert sql.db["bb"]["data"] == [[1], [2]]


def test_json_in_sql_mode_turns_nested_and_bool_into_values(sql, workdir):
    (workdir / "n.json").write_text(json.dumps([{"ok": True, "tags": ["a"]}, {"ok": False, "tags": []}]))
    sql.execute("import n.json")
    t = sql.db["n"]
    assert t["types"] == {"ok": "INT", "tags": "TEXT"}
    assert t["data"] == [[1, '["a"]'], [0, "[]"]]


def test_mysqldump_style_file(sql, workdir):
    (workdir / "dump.sql").write_text("""
-- MySQL dump 10.13
/*!40101 SET NAMES utf8 */;
DROP TABLE IF EXISTS `users`;
CREATE TABLE `users` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `name` varchar(100) DEFAULT NULL,
  `price` decimal(10,2) DEFAULT NULL,
  `created` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_name` (`name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
LOCK TABLES `users` WRITE;
INSERT INTO `users` VALUES (1,'it\\'s; ok',9.5,'2024-01-01 00:00:00'),(2,NULL,-3,NULL);
UNLOCK TABLES;
""")
    sql.execute("import dump.sql")
    t = sql.db["users"]
    assert t["columns"] == ["id", "name", "price", "created"]
    assert t["types"] == {"id": "INT", "name": "TEXT", "price": "FLOAT", "created": "TIMESTAMP"}
    assert t["data"] == [[1, "it's; ok", 9.5, "2024-01-01 00:00:00"], [2, None, -3.0, None]]


def test_pg_dump_inserts_style_file(sql, workdir):
    (workdir / "pg.sql").write_text("""
SET statement_timeout = 0;
CREATE TABLE public.items (
    id integer NOT NULL,
    label text,
    ok boolean,
    cost double precision
);
INSERT INTO public.items (id, label, ok, cost) VALUES (1, 'a;b', true, 1.5);
INSERT INTO public.items (cost, id) VALUES (2, 2);
ALTER TABLE ONLY public.items ADD CONSTRAINT items_pkey PRIMARY KEY (id);
""")
    sql.execute("import pg.sql")
    assert sql.db["items"]["data"] == [[1, "a;b", 1, 1.5], [2, None, None, 2.0]]


def test_pg_copy_dump_is_refused(sql, workdir):
    (workdir / "c.sql").write_text("CREATE TABLE t (a int);\nCOPY t (a) FROM stdin;\n1\n\\.\n")
    assert "COPY" in sql.execute("import c.sql")
    assert "t" not in sql.db


# ---- safety ---------------------------------------------------------------
def test_existing_table_is_never_overwritten(sql, workdir):
    sql.execute("make people (id INT); include people (9)")
    downloads(workdir, "people.csv", "id\n1\n")
    msg = sql.execute("import people.csv")
    assert "already exist" in msg and "Nothing was imported" in msg
    assert sql.db["people"]["data"] == [[9]]


def test_bad_row_imports_nothing(sql, workdir):
    (workdir / "m.json").write_text(json.dumps({"good": [{"a": 1}], "bad": [{"a": 1}, {"a": "x"}]}))
    sql.db  # noqa
    (workdir / "m.sql").write_text(
        "CREATE TABLE good (a int); INSERT INTO good VALUES (1);"
        "CREATE TABLE bad (a int); INSERT INTO bad VALUES ('x');")
    msg = sql.execute("import m.sql")
    assert "row 1" in msg and "expects INT" in msg
    assert sql.db == {}


def test_error_messages(sql, workdir):
    assert "was not found" in sql.execute("import nope.csv")
    (workdir / "a.xml").write_text("<a/>")
    assert "Unsupported file type" in sql.execute("import a.xml")
    (workdir / "bad.csv").write_text("a,b\n1\n")
    assert "row 2 has 1 values" in sql.execute("import bad.csv")
    (workdir / "dup.csv").write_text("a,a\n1,2\n")
    assert "repeated column" in sql.execute("import dup.csv")
    (workdir / "bad.json").write_text("{not json")
    assert "not valid" in sql.execute("import bad.json")
    (workdir / "e.csv").write_text("")
    assert "no data" in sql.execute("import e.csv")
    (workdir / "nosql.sql").write_text("SET x=1;")
    assert "No CREATE TABLE" in sql.execute("import nosql.sql")
    assert "Unterminated" not in sql.execute("import")      # missing file name is a clear error
    assert sql.db == {}


def test_import_needs_a_database():
    s = Session("sql")
    assert "No database selected" in s.execute("import x.csv")


def test_names_are_cleaned(sql, workdir):
    (workdir / "my data.csv").write_text("first name,age\nRam,3\n")
    # a file name with a space cannot be typed, so use INTO
    (workdir / "mydata.csv").write_text("first name,age\nRam,3\n")
    sql.execute("import mydata.csv into t1")
    assert sql.db["t1"]["columns"] == ["first_name", "age"]


def test_into_with_many_tables_is_refused(source, workdir):
    source.execute("export t as many in json")
    target = fresh("sql")
    assert "only be used with a file that holds one table" in target.execute("import many.json into z")


def test_tanglish_import(sql, workdir):
    downloads(workdir, "p.csv", "a\n1\n")
    assert "Imported" in sql.execute("irakkumathi p.csv ulle thaen")
    assert "thaen" in sql.db


def test_csv_blank_block_handling():
    tables = csv_reader.read("Table: a\nx\n1\n\nTable: empty\n\nTable: b\ny\n2\n")
    assert [t.name for t in tables] == ["a", "b"]


def test_sql_reader_handles_semicolons_and_comments_in_text():
    tables = sql_reader.read("CREATE TABLE t (a text); -- a comment; here\n"
                             "INSERT INTO t VALUES ('x;y -- not a comment /* nor this */');")
    assert tables[0].rows == [["x;y -- not a comment /* nor this */"]]
