import json

import pytest


@pytest.fixture
def people(sql):
    sql.execute("make p (id INT, name TEXT, city TEXT, marks FLOAT)")
    sql.execute("include p (1,'Ram','Chennai',88.5), (2,'Priya','Madurai',92), (3,'Anu',null,70)")
    return sql


# ---- clear errors ----------------------------------------------------------
def test_null_needs_is_null(people):
    assert "IS NULL" in people.execute("select * from p where city = null")
    assert "IS NULL" in people.execute("select * from p where city != null")


def test_aggregate_in_where_is_refused(people):
    assert "not in WHERE" in people.execute("select * from p where count(*) > 1")


def test_group_by_rules(people):
    assert "must be listed in GROUP BY" in people.execute("select name, count(*) from p group by city")
    assert "must be listed in GROUP BY" in people.execute("select name, count(*) from p")
    assert "can't be combined" in people.execute("select * from p group by city")


def test_other_errors(people):
    assert "does not exist" in people.execute("select nope from p")
    assert "does not exist" in people.execute("select * from p where nope = 1")
    assert "LIMIT needs a whole number" in people.execute("select * from p limit -1")
    assert "LIMIT needs a whole number" in people.execute("select * from p limit two")
    assert "needs a number column" in people.execute("select sum(name) from p")
    assert "Type mismatch" in people.execute("select * from p where id > 'abc'")
    assert "Only COUNT" in people.execute("select sum(*) from p")
    assert "was given twice" in people.execute("select * from p where id = 1 where id = 2")
    assert "out of range" in people.execute("select id from p order by 5")


def test_ambiguous_and_unknown_tables(sql):
    sql.execute("make a (id INT); make b (id INT)")
    sql.execute("include a (1); include b (1)")
    assert "more than one table" in sql.execute("select id from a join b on a.id = b.id")
    assert "not part of this query" in sql.execute("select z.id from a")
    assert "does not exist" in sql.execute("select * from a join nope on a.id = nope.id")
    assert "same name" in sql.execute("select * from a join a on a.id = a.id")


def test_unquoted_text_still_works_and_hints(people):
    assert "Ram" in people.execute("select * from p where name = Ram")
    assert "quotes" in people.execute("select * from p where name = Ram Kumar")


# ---- update / delete use the full condition language ------------------------
def test_update_and_exclude_with_new_conditions(people):
    assert "2 record" in people.execute("update p set city = 'X' where id > 1")
    assert "1 record" in people.execute("update p set marks = 1 where city = 'X' and name like 'a%'")
    assert "Excluded 2" in people.execute("exclude from p where id in (1, 3)")
    assert "Madurai" not in people.execute("select city from p")


def test_update_without_where_is_still_refused(people):
    assert "needs a WHERE" in people.execute("update p set city = 'X'")


# ---- friendly details ---------------------------------------------------------
def test_headers_show_what_was_typed(people):
    out = people.execute("select count(*) as total, max(marks) from p")
    assert "total" in out and "MAX(marks)" in out


def test_null_ordering_like_sqlite(people):
    out = people.execute("select name from p order by city")
    assert out.index("Anu") < out.index("Ram")            # NULL first when ascending
    out = people.execute("select name from p order by city desc")
    assert out.index("Anu") > out.index("Ram")            # and last when descending


def test_tanglish_queries(people):
    assert "Priya" in people.execute("kaattu name ingirunthu p enga marks > 90")
    out = people.execute("kaattu name ingirunthu p varisai padi marks irangu varambu 1")
    assert "Priya" in out and "Ram" not in out
    assert "90.25" in people.execute("kaattu sarasari(marks) ingirunthu p enga id idaiyil 1 matrum 2")
    assert "Priya" in people.execute("kaattu name ingirunthu p enga city pola 'mad%'")


# ---- NoSQL ----------------------------------------------------------------------
@pytest.fixture
def docs(nosql):
    nosql.execute("make u")
    nosql.execute("include u [{name: 'Ram', age: 30, city: 'Chennai'}, {name: 'Priya', age: 25, city: 'Madurai'}, "
                  "{name: 'Anu', age: 25}, {name: 'Ravi', age: 40, city: 'Chennai'}]")
    return nosql


def rows(out):
    return json.loads(out)


def test_nosql_operators_and_logic(docs):
    assert [r["name"] for r in rows(docs.execute("select name from u where age > 26 order by name"))] == ["Ram", "Ravi"]
    assert len(rows(docs.execute("select * from u where age = 25 or city = 'Chennai'"))) == 4
    assert [r["name"] for r in rows(docs.execute("select name from u where name like 'r%' and age < 35"))] == ["Ram"]
    assert [r["name"] for r in rows(docs.execute("select name from u where city is null"))] == ["Anu"]
    assert len(rows(docs.execute("select * from u where city in ('Madurai', 'Chennai')"))) == 3
    assert len(rows(docs.execute("select * from u where age = '25'"))) == 2        # text '25' matches 25


def test_nosql_star_keeps_documents_as_stored(docs):
    anu = rows(docs.execute("select * from u where name = 'Anu'"))[0]
    assert "city" not in anu                              # a missing field is not turned into null
    named = rows(docs.execute("select name, city from u where name = 'Anu'"))[0]
    assert named == {"name": "Anu", "city": None}


def test_nosql_aggregates_group_limit_distinct(docs):
    out = rows(docs.execute("select city, count(*) as n, avg(age) as a from u group by city order by city"))
    assert out == [{"city": None, "n": 1, "a": 25.0}, {"city": "Chennai", "n": 2, "a": 35.0},
                   {"city": "Madurai", "n": 1, "a": 25.0}]
    assert rows(docs.execute("select max(age), min(age), sum(age) from u")) == [{"MAX(age)": 40, "MIN(age)": 25,
                                                                                  "SUM(age)": 120}]
    assert [r["age"] for r in rows(docs.execute("select distinct age from u order by age"))] == [25, 30, 40]
    assert len(rows(docs.execute("select * from u order by age desc limit 2 offset 1"))) == 2
    assert "needs numbers" in docs.execute("select sum(name) from u")


def test_nosql_join(nosql):
    nosql.execute("make a; make b")
    nosql.execute("include a [{k: 1, n: 'x'}, {k: 2, n: 'y'}]")
    nosql.execute("include b [{k: 1, m: 'p'}]")
    out = rows(nosql.execute("select a.n, b.m from a join b on a.k = b.k"))
    assert out == [{"n": "x", "m": "p"}]
    out = rows(nosql.execute("select a.k, b.k from a left join b on a.k = b.k order by a.k"))
    assert out == [{"a.k": 1, "b.k": 1}, {"a.k": 2, "b.k": None}]


def test_nosql_update_delete_with_conditions(docs):
    assert "3 record(s) updated" in docs.execute("update u set vip = true where age < 30 or name = 'Ravi'")
    assert "1 record(s) deleted" in docs.execute("delete from u where age >= 40 and city = 'Chennai'")
    assert "Ravi" not in docs.execute("select name from u")
