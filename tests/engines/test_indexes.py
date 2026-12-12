import pytest

from xdb.engines import sql as engine
from xdb.parsing import parse_script


@pytest.fixture
def big(sql):
    sql.execute("make t (id INT PRIMARY KEY, city TEXT, n INT)")
    sql.db["t"]["data"] = [[i, f"c{i % 50}", i * 2] for i in range(1, 2001)]
    sql.save()
    return sql


def result(session, query):
    return engine.select_rows(session, parse_script(query, "sql")[0])


def test_primary_key_lookup_reads_one_row(big):
    r = result(big, "select * from t where id = 777")
    assert r.rows == [[777, "c27", 1554]] and r.examined == 1 and "index" in r.plan


def test_unindexed_column_scans_everything(big):
    r = result(big, "select * from t where city = 'c3'")
    assert len(r.rows) == 40 and r.examined == 2000 and r.plan == "full scan"


def test_created_index_skips_the_scan(big):
    big.execute("index t (city)")
    r = result(big, "select id from t where city = 'c3' order by id")
    assert r.examined == 40 and [x[0] for x in r.rows][:3] == [3, 53, 103]


def test_index_is_used_with_in_and_and_and_gives_same_answer(big):
    full = sorted(result(big, "select id from t where city in ('c1','c2') and n > 100").rows)
    big.execute("index t city")
    r = result(big, "select id from t where city in ('c1','c2') and n > 100")
    assert r.examined == 80 and sorted(r.rows) == full


def test_or_and_not_and_ranges_fall_back_to_scan_but_stay_correct(big):
    r = result(big, "select id from t where id = 5 or id = 6")
    assert r.examined == 2000 and sorted(x[0] for x in r.rows) == [5, 6]
    assert result(big, "select id from t where id > 1995").examined == 2000


def test_index_stays_correct_after_insert_update_delete(big):
    big.execute("index t (city)")
    big.execute("include t (5000, 'new', 1)")
    assert [r[0] for r in result(big, "select id from t where city = 'new'").rows] == [5000]
    big.execute("update t set city = 'moved' where id = 5000")
    assert result(big, "select id from t where city = 'new'").rows == []
    assert [r[0] for r in result(big, "select id from t where city = 'moved'").rows] == [5000]
    big.execute("exclude from t where city = 'c3'")
    assert result(big, "select id from t where city = 'c3'").rows == []
    assert result(big, "select id from t where id = 4").rows == [[4]]
    assert big.execute("exclude from t where id = 4").startswith("Excluded 1")
    assert result(big, "select id from t where id = 4").rows == []


def test_update_and_delete_use_the_index_too(big):
    assert "1 record" in big.execute("update t set n = 0 where id = 10")
    assert result(big, "select n from t where id = 10").rows == [[0]]
    assert "Excluded 1" in big.execute("exclude from t where id = 11")


def test_join_filter_on_first_table_uses_index(big):
    big.execute("make u (id INT, label TEXT)")
    big.execute("include u (7, 'seven'), (8, 'eight')")
    r = result(big, "select t.id, u.label from t join u on t.id = u.id where t.id = 7")
    assert r.rows == [[7, "seven"]] and r.examined == 1


def test_index_value_types_follow_column_type(big):
    assert result(big, "select id from t where id = '12'").rows == [[12]]      # text converted to INT
    assert "Type mismatch" in big.execute("select * from t where id = 'abc'")
    assert result(big, "select id from t where id in (1, 2, null)").rows == [[1], [2]]


def test_explain_and_show_and_drop_index(big):
    out = big.execute("explain select * from t where id = 5")
    assert "INDEX LOOKUP on 'id' -> reads 1 of 2000 rows" in out
    assert "FULL SCAN" in big.execute("explain select * from t where city = 'c1'")
    assert "Index created" in big.execute("index t (city)")
    assert "already indexed" in big.execute("index t (city)")
    assert "already indexed" in big.execute("index t (id)")
    assert "INDEX LOOKUP on 'city'" in big.execute("explain select * from t where city = 'c1'")
    shown = big.execute("show indexes t")
    assert "automatic (PRIMARY KEY)" in shown and "created with INDEX" in shown
    assert "removed" in big.execute("unindex t (city)")
    assert "FULL SCAN" in big.execute("explain select * from t where city = 'c1'")
    assert "cannot be removed" in big.execute("unindex t (id)")
    assert "no index" in big.execute("unindex t (city)")
    assert "does not exist" in big.execute("index t (nope)")


def test_index_definition_is_saved(workdir):
    from xdb import Session
    s = Session("sql")
    s.execute("create database d; use d; make t (a INT, b TEXT); include t (1,'x'), (2,'y'); index t (b)")
    s2 = Session("sql")
    s2.execute("use d")
    assert "INDEX LOOKUP on 'b'" in s2.execute("explain select * from t where b = 'x'")
