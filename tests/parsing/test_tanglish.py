from xdb import Session
from xdb.parsing.tanglish import ALIASES, canonical


def test_aliases_do_not_clash_with_each_other_or_english():
    seen = {}
    for english, spellings in ALIASES.items():
        for word in spellings:
            assert word not in ALIASES, f"{word} is also an English keyword"
            assert word not in seen, f"{word} used for {seen[word]} and {english}"
            seen[word] = english


def test_canonical():
    assert canonical("KAATTU") == "select"
    assert canonical("select") == "select"
    assert canonical("students") == "students"


def test_sql_flow_in_tanglish(sql):
    sql.execute("sei p (id INT, name TEXT)")
    assert "1 record" in sql.execute("serthu p (1, 'Chennai, India')")
    sql.execute("serthu p (2, 'Madurai')")
    assert "Chennai, India" in sql.execute("kaattu * ingirunthu p enga id = 1")
    out = sql.execute("kaattu name ingirunthu p varisai padi id irangu")
    assert out.index("Madurai") < out.index("Chennai")
    sql.execute("maathru p amai name = 'Salem' enga id = 2")
    assert "Salem" in sql.execute("kaattu ellam ingirunthu p")
    sql.execute("azhi ingirunthu p enga id = 1")
    assert "Chennai" not in sql.execute("kaattu * ingirunthu p")
    assert "p" in sql.execute("kaami tablegal")


def test_nosql_flow_in_tanglish(nosql):
    nosql.execute("sei people")
    nosql.execute("serthu people {name: 'Ram', city: 'Trichy'}")
    assert "Ram" in nosql.execute("kaattu * ingirunthu people")
    assert "1" in nosql.execute("ennu people")


def test_database_commands_in_tanglish():
    s = Session("sql")
    s.execute("uruvaaku database shop")
    assert "shop" in s.execute("kaami databasegal")
    s.execute("edu shop")
    assert s.name == "shop"


def test_names_that_look_like_aliases_still_work(sql):
    sql.execute("make enga (id INT)")
    sql.execute("include enga (5)")
    assert "5" in sql.execute("select * from enga where id = 5")


def test_english_still_works(sql):
    sql.execute("make p (id INT)")
    assert "1 record" in sql.execute("include p (1)")
