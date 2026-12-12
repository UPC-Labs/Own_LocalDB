"""The M3 goal: the same query gives the same answer in xdb and in SQLite."""
import sqlite3

import pytest

from xdb.engines import sql as sql_engine
from xdb.parsing import parse_script

STUDENTS = [
    (1, "Ram", "Chennai", 88.5, 1),
    (2, "priya", "Madurai", 92.0, 1),
    (3, "O'Neil", None, 70.25, 2),
    (4, "Ravi", "Chennai", 55.0, None),
    (5, "Anu", "Salem", 92.0, 2),
    (6, "ram", "Chennai", None, 3),
    (7, "SITA", "Madurai", -5.5, 2),
    (8, "", "Salem", 0.0, 1),
]
DEPTS = [(1, "CSE"), (2, "ECE"), (4, "MECH")]


@pytest.fixture
def both(sql):
    sql.execute("make students (id INT, name TEXT, city TEXT, marks FLOAT, dept_id INT)")
    sql.execute("make depts (id INT, dname TEXT)")
    sql.db["students"]["data"] = [list(r) for r in STUDENTS]
    sql.db["depts"]["data"] = [list(r) for r in DEPTS]
    sql.save()
    lite = sqlite3.connect(":memory:")
    lite.execute("create table students (id INT, name TEXT, city TEXT, marks REAL, dept_id INT)")
    lite.execute("create table depts (id INT, dname TEXT)")
    lite.executemany("insert into students values (?,?,?,?,?)", STUDENTS)
    lite.executemany("insert into depts values (?,?)", DEPTS)
    return sql, lite


def xdb_rows(session, query):
    cmd = parse_script(query, "sql")[0]
    return [tuple(r) for r in sql_engine.select_rows(session, cmd).rows]


def same(a, b):
    if len(a) != len(b):
        return False
    for ra, rb in zip(a, b):
        if len(ra) != len(rb):
            return False
        for x, y in zip(ra, rb):
            if isinstance(x, float) or isinstance(y, float):
                if x is None or y is None or abs(x - y) > 1e-9 * max(1, abs(x), abs(y)):
                    return False
            elif x != y:
                return False
    return True


def key(r):
    return tuple((v is not None, repr(v)) for v in r)


# queries with a full ORDER BY must match exactly, in order
ORDERED = [
    "select id, city from students order by city, id",
    "select id, city from students order by city desc, id desc",
    "select id, marks from students order by marks desc, id",
    "select id, marks from students order by marks, id",
    "select name from students order by name, id",
    "select id, name from students order by 2 desc, 1",
    "select name as n, id from students order by n, id",
    "select id from students order by id limit 3",
    "select id from students order by id limit 3 offset 2",
    "select id from students order by id limit 2, 3",
    "select id from students order by id limit 0",
    "select id from students order by id limit 100 offset 6",
    "select id from students order by id limit 5 offset 100",
    "select city, count(*) from students group by city order by city",
    "select city, count(*) as n from students group by city order by n desc, city",
    "select city, count(*) from students group by city order by count(*) desc, city",
    "select dept_id, count(*), sum(marks), avg(marks), min(marks), max(marks) from students group by dept_id order by dept_id",
    "select dept_id, count(*) from students group by dept_id having count(*) > 1 order by dept_id",
    "select city, dept_id, count(*) from students group by city, dept_id order by city, dept_id",
    "select city from students group by city having max(marks) >= 92 order by city",
    "select distinct city from students order by city",
    "select distinct dept_id from students order by dept_id desc",
    "select distinct city, dept_id from students order by city, dept_id",
    "select s.name, d.dname from students s join depts d on s.dept_id = d.id order by s.id",
    "select s.id, d.dname from students s left join depts d on s.dept_id = d.id order by s.id",
    "select d.dname, s.name from depts d left join students s on s.dept_id = d.id order by d.id, s.id",
    "select d.dname, count(*) from depts d join students s on s.dept_id = d.id group by d.dname order by d.dname",
    "select d.dname, count(s.id) from depts d left join students s on s.dept_id = d.id group by d.dname order by d.dname",
    "select d.dname, avg(s.marks) from depts d join students s on s.dept_id = d.id where s.marks > 0 "
    "group by d.dname order by d.dname",
    "select s.id from students as s inner join depts as d on d.id = s.dept_id and d.dname != 'CSE' order by s.id",
    "select a.id, b.id from students a join students b on a.city = b.city and a.id < b.id order by a.id, b.id",
    "select name, dname from students join depts on dept_id = depts.id order by name, dname",
]

# queries without ORDER BY: same rows, any order
UNORDERED = [
    "select * from students",
    "select name, city from students",
    "select * from students where marks > 80",
    "select * from students where marks >= 70.25",
    "select * from students where marks < 80",
    "select * from students where marks != 92",
    "select * from students where marks <> 92",
    "select * from students where id <> 3",
    "select * from students where marks > -6",
    "select * from students where city = 'Chennai' and marks > 60",
    "select * from students where city = 'Salem' or marks > 90",
    "select * from students where city = 'Chennai' or city = 'Salem' and marks > 50",
    "select * from students where (city = 'Chennai' or city = 'Salem') and marks > 50",
    "select * from students where not city = 'Chennai'",
    "select * from students where not (marks > 60 and city = 'Chennai')",
    "select * from students where city != 'Chennai'",
    "select * from students where name like 'r%'",
    "select * from students where name like 'RAM'",
    "select * from students where name like '%a%'",
    "select * from students where name like '_am'",
    "select * from students where name like ''",
    "select * from students where name not like 'r%'",
    "select * from students where name like 'O''N%'",
    "select * from students where city in ('Chennai', 'Madurai')",
    "select * from students where city not in ('Chennai')",
    "select * from students where city in ('Chennai', null)",
    "select * from students where city not in ('Chennai', null)",
    "select * from students where id in (1, 2, 99)",
    "select * from students where id not in (1, 2, 99)",
    "select * from students where marks in (92, 0)",
    "select * from students where city is null",
    "select * from students where city is not null",
    "select * from students where marks is null or dept_id is null",
    "select * from students where marks between 50 and 90",
    "select * from students where marks not between 50 and 90",
    "select * from students where id between 2 and 4 and city is not null",
    "select distinct city from students",
    "select distinct dept_id from students",
    "select distinct city, dept_id from students",
    "select count(*) from students",
    "select count(city), count(marks), count(*) from students",
    "select sum(marks), avg(marks), min(marks), max(marks) from students",
    "select min(name), max(name), min(city), max(city) from students",
    "select sum(id), avg(id), max(id) from students",
    "select count(distinct city), count(distinct dept_id), count(distinct marks) from students",
    "select count(*) as total, max(marks) as best from students where city = 'Chennai'",
    "select count(*), sum(marks), avg(marks), min(marks), max(marks) from students where id > 999",
    "select city, count(*) from students group by city",
    "select city, sum(marks) from students group by city having sum(marks) > 100",
    "select dept_id, count(*) from students where marks is not null group by dept_id",
    "select s.name, d.dname from students s join depts d on s.dept_id = d.id",
    "select s.name, d.dname from students s join depts d on s.dept_id = d.id where d.dname = 'ECE'",
    "select * from students s left join depts d on s.dept_id = d.id",
    "select d.dname from depts d left join students s on s.dept_id = d.id where s.id is null",
    "select s.*, d.dname from students s join depts d on s.dept_id = d.id",
    "select count(*) from students s join depts d on s.dept_id = d.id",
    "select count(*) from students a join students b on a.city = b.city",
]


@pytest.mark.parametrize("query", ORDERED)
def test_ordered_queries_match_sqlite(both, query):
    session, lite = both
    assert same(xdb_rows(session, query), [tuple(r) for r in lite.execute(query)]), query


@pytest.mark.parametrize("query", UNORDERED)
def test_unordered_queries_match_sqlite(both, query):
    session, lite = both
    mine = sorted(xdb_rows(session, query), key=key)
    theirs = sorted((tuple(r) for r in lite.execute(query)), key=key)
    assert same(mine, theirs), query
