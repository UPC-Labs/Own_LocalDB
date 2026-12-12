import json

import pytest

from xdb import Session


@pytest.fixture
def users(sql):
    sql.execute("make users (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT NOT NULL, "
                "email TEXT UNIQUE, city TEXT DEFAULT 'Chennai', created TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
    return sql


def rows(session, query):
    from xdb.engines import sql as engine
    from xdb.parsing import parse_script
    return [tuple(r) for r in engine.select_rows(session, parse_script(query, "sql")[0]).rows]


def test_make_reports_rules(sql):
    msg = sql.execute("make t (id INT PRIMARY KEY, n TEXT NOT NULL UNIQUE, c TEXT DEFAULT 'x')")
    assert "PRIMARY KEY" in msg and "NOT NULL, UNIQUE" in msg and "DEFAULT 'x'" in msg


def test_column_list_insert_uses_defaults_and_auto_increment(users):
    assert "2 record" in users.execute("include users (name, email) values ('Ram','r@x.com'), ('Priya','p@x.com')")
    data = rows(users, "select id, name, city from users order by id")
    assert data == [(1, "Ram", "Chennai"), (2, "Priya", "Chennai")]
    stamp = rows(users, "select created from users where id = 1")[0][0]
    assert len(stamp) == 19 and stamp[4] == "-"


def test_auto_increment_continues_after_explicit_id_and_null(users):
    users.execute("include users (id, name) values (10, 'A')")
    users.execute("include users (name) values ('B')")
    users.execute("include users (null, 'C', null, 'x', null)")
    assert [r[0] for r in rows(users, "select id from users order by id")] == [10, 11, 12]


def test_primary_key_duplicate_is_refused_and_nothing_inserted(users):
    users.execute("include users (id, name) values (1, 'A')")
    out = users.execute("include users (id, name) values (2, 'B'), (1, 'C')")
    assert "PRIMARY KEY constraint failed" in out and "1" in out
    assert rows(users, "select count(*) from users") == [(1,)]


def test_duplicate_inside_one_insert_is_refused(users):
    out = users.execute("include users (name, email) values ('A','e'), ('B','e')")
    assert "UNIQUE constraint failed" in out
    assert rows(users, "select count(*) from users") == [(0,)]


def test_unique_allows_many_nulls_but_not_repeats(users):
    users.execute("include users (name) values ('A'), ('B')")                 # two NULL emails
    assert rows(users, "select count(*) from users") == [(2,)]
    users.execute("include users (name, email) values ('C', 'c@x')")
    assert "UNIQUE constraint failed" in users.execute("include users (name, email) values ('D', 'c@x')")


def test_not_null(users):
    assert "NOT NULL constraint failed: column 'name'" in users.execute("include users (email) values ('a@b')")
    assert "NOT NULL constraint failed" in users.execute("include users (null, null, null, null, null)")
    users.execute("include users (name) values ('A')")
    assert "NOT NULL constraint failed" in users.execute("update users set name = null where id = 1")
    assert rows(users, "select name from users") == [("A",)]


def test_update_cannot_break_unique(users):
    users.execute("include users (name, email) values ('A','a@x'), ('B','b@x')")
    assert "UNIQUE constraint failed" in users.execute("update users set email = 'a@x' where id = 2")
    assert rows(users, "select email from users order by id") == [("a@x",), ("b@x",)]
    assert "PRIMARY KEY constraint failed" in users.execute("update users set id = 1 where id = 2")
    assert "2 record" in users.execute("update users set city = 'Salem' where id > 0")
    assert "1 record" in users.execute("update users set email = 'z@x' where id = 2")     # own value is fine


def test_update_of_unique_value_to_itself_and_swap_target(users):
    users.execute("include users (name, email) values ('A','a@x')")
    assert "1 record" in users.execute("update users set email = 'a@x' where id = 1")


def test_rules_survive_reopen_and_old_tables_still_work(workdir):
    s = Session("sql")
    s.execute("create database d; use d")
    s.execute("make t (id INT PRIMARY KEY, n TEXT NOT NULL)")
    s.execute("include t (1, 'a')")
    s2 = Session("sql")
    s2.execute("use d")
    assert "PRIMARY KEY constraint failed" in s2.execute("include t (1, 'b')")
    # a table from before M4 has no rules at all
    s2.db["old"] = {"columns": ["a"], "types": {"a": "INT"}, "data": [[1], [1]]}
    s2.save()
    assert "1 record" in s2.execute("include old (1)")


def test_bad_definitions(sql):
    assert "Only one PRIMARY KEY" in sql.execute("make t (a INT PRIMARY KEY, b INT PRIMARY KEY)")
    assert "AUTO_INCREMENT works only" in sql.execute("make t (a INT AUTO_INCREMENT)")
    assert "AUTO_INCREMENT works only" in sql.execute("make t (a TEXT PRIMARY KEY AUTO_INCREMENT)")
    assert "Type mismatch" in sql.execute("make t (a INT DEFAULT 'abc')")
    assert "only works on TIMESTAMP" in sql.execute("make t (a TEXT DEFAULT now)")
    assert "cannot be NULL" in sql.execute("make t (a TEXT NOT NULL DEFAULT null)")


def test_column_list_errors(users):
    assert "does not exist" in users.execute("include users (nope) values (1)")
    assert "Column mismatch" in users.execute("include users (name, email) values ('A')")
    assert "listed twice" in users.execute("include users (name, name) values ('A','B')")


def test_positional_insert_with_bare_words_still_works(sql):
    sql.execute("make t (a TEXT, b TEXT)")
    assert "1 record" in sql.execute("include t (hello, world)")


def test_describe(users):
    out = users.execute("describe users")
    assert "PRIMARY KEY, AUTO_INCREMENT" in out and "DEFAULT 'Chennai'" in out
    assert "Indexes: id, email" in out


def test_nosql_describe_and_sql_only_messages(nosql):
    nosql.execute("make u; include u [{a: 1, b: 2}]")
    assert "Fields seen: a, b, id" in nosql.execute("describe u")
    assert "SQL mode" in nosql.execute("index u (a)")
