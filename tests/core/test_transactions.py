import json

import pytest

from xdb import Session


def on_disk(name="t"):
    return json.load(open(f"{name}.json"))


def test_commit_saves_everything_at_once(sql):
    sql.execute("make p (id INT PRIMARY KEY, n TEXT)")
    sql.execute("begin")
    sql.execute("include p (1, 'a')")
    sql.execute("include p (2, 'b')")
    assert on_disk()["p"]["data"] == []                       # nothing written yet
    assert "committed" in sql.execute("commit")
    assert on_disk()["p"]["data"] == [[1, "a"], [2, "b"]]


def test_rollback_undoes_inserts_updates_deletes_and_new_tables(sql):
    sql.execute("make p (id INT PRIMARY KEY, n TEXT)")
    sql.execute("include p (1, 'a'), (2, 'b')")
    sql.execute("begin")
    sql.execute("include p (3, 'c')")
    sql.execute("update p set n = 'z' where id = 1")
    sql.execute("exclude from p where id = 2")
    sql.execute("make q (x INT)")
    assert "rolled back" in sql.execute("rollback")
    assert sql.db["p"]["data"] == [[1, "a"], [2, "b"]] and "q" not in sql.db
    assert on_disk()["p"]["data"] == [[1, "a"], [2, "b"]]
    assert "PRIMARY KEY constraint failed" in sql.execute("include p (1, 'again')")     # index is correct again
    assert "1 record" in sql.execute("include p (3, 'c')")                               # id 3 is free again


def test_failed_statement_inside_transaction_keeps_it_open(sql):
    sql.execute("make p (id INT PRIMARY KEY)")
    sql.execute("begin; include p (1)")
    assert "PRIMARY KEY constraint failed" in sql.execute("include p (1)")
    sql.execute("include p (2)")
    sql.execute("commit")
    assert on_disk()["p"]["data"] == [[1], [2]]


def test_script_with_begin_and_error_can_be_rolled_back(sql):
    sql.execute("make p (id INT PRIMARY KEY)")
    out = sql.execute("begin; include p (1); include p (1); include p (2)")
    assert "constraint failed" in out and sql.in_tx
    sql.execute("rollback")
    assert sql.db["p"]["data"] == []


def test_transaction_rules(sql):
    assert "no open transaction" in sql.execute("commit")
    assert "no open transaction" in sql.execute("rollback")
    sql.execute("begin")
    assert "already open" in sql.execute("begin")
    assert "COMMIT or ROLLBACK" in sql.execute("use t")
    assert "COMMIT or ROLLBACK" in sql.execute("exit t")
    assert "COMMIT or ROLLBACK" in sql.execute("remove t")
    sql.execute("rollback")
    assert "Exited" in sql.execute("exit t")


def test_begin_needs_a_database():
    assert "No database selected" in Session("sql").execute("begin")


def test_discard_on_console_exit(sql):
    sql.execute("make p (id INT)")
    sql.execute("begin; include p (1)")
    sql.discard_transaction()
    assert not sql.in_tx and on_disk()["p"]["data"] == []


def test_nosql_transactions(nosql):
    nosql.execute("make u; include u [{a: 1}]")
    nosql.execute("begin")
    nosql.execute("include u [{a: 2}]")
    nosql.execute("delete from u where a = 1")
    nosql.execute("rollback")
    assert [d["a"] for d in on_disk()["u"]] == [1] and [d["a"] for d in nosql.db["u"]] == [1]


def test_tanglish_transaction_words(sql):
    sql.execute("make p (id INT)")
    sql.execute("thodangu; include p (1)")
    sql.execute("thirumbu")
    assert sql.db["p"]["data"] == []
