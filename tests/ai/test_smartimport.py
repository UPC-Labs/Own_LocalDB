import json

import pytest

from xdb.ai import smartimport as si
from xdb.errors import XdbError
from test_assistant import FakeProvider        # noqa: E402

MESSY = (
    "Full Name,City,Salary,Phone,Notes\n"
    "  Anu  Raj ,chennai,\"Rs. 1,200\",9876543210,NA\n"
    "Ravi,Chennai,\"₹2,500.50\",9876543211,-\n"
    "Mani,Chennai ,300,9876543212,good\n"
    "Ravi,Chennai,\"₹2,500.50\",9876543211,-\n"
    ",,,,\n"
    "Kumar,Salem,,0123456789,null\n"
)


def write(name, text):
    with open(name, "w", encoding="utf-8") as f:
        f.write(text)


def plan_reply(**over):
    plan = {"table": "staff", "summary": "Staff with their city and pay.",
            "columns": [{"from": "Full Name", "name": "full_name", "type": "TEXT", "meaning": "person's name"},
                        {"from": "City", "name": "city", "type": "TEXT", "meaning": "home city"},
                        {"from": "Salary", "name": "salary", "type": "FLOAT", "meaning": "pay"},
                        {"from": "Phone", "name": "phone", "type": "TEXT", "meaning": "phone number"},
                        {"from": "Notes", "name": "notes", "type": "TEXT", "meaning": "free note"}]}
    plan.update(over)
    return json.dumps(plan)


# ---- pure cleaning ------------------------------------------------------------------------------------------
def test_cleaning_rules():
    cols, rows = si.read_raw(MESSY, "csv")
    p = si.clean(cols, rows)
    assert p["duplicates"] == 1 and p["empty_rows"] == 1 and len(p["rows"]) == 4
    assert p["kinds"] == {"Full Name": "TEXT", "City": "TEXT", "Salary": "FLOAT", "Phone": "TEXT", "Notes": "TEXT"}
    by = {r[0]: r for r in p["rows"]}
    assert "Anu Raj" in by                                         # inner and outer spaces
    assert {r[1] for r in p["rows"]} == {"Chennai", "Salem"}        # chennai / Chennai / "Chennai " -> one spelling
    assert sorted(r[2] for r in p["rows"] if r[2] is not None) == [300.0, 1200.0, 2500.5]
    assert all(r[4] in (None, "good") for r in p["rows"])           # NA, -, null -> empty
    assert [r[3] for r in p["rows"]][-1] == "0123456789"            # phone-like stays text, zero kept
    ops = {(c["column"], c["op"]) for c in p["changes"]}
    assert {("City", "same_word"), ("Salary", "number"), ("Notes", "empty_word"), ("Full Name", "trim")} <= ops


def test_numbers_are_conservative():
    p = si.clean(["a", "b", "c", "d"], [["1,5", "12abc", "007", "3"], ["2", "5", "008", "4.5"]])
    assert p["kinds"] == {"a": "TEXT", "b": "TEXT", "c": "TEXT", "d": "FLOAT"}     # '1,5' is not a number; 007 keeps zeros
    assert si.clean(["a"], [["1,200"], ["3"]])["kinds"]["a"] == "INT"


def test_read_errors():
    for text, kind in [("", "csv"), ("a,b\n", "csv"), ("a,a\n1,2\n", "csv"), ("a,b\n1,2,3\n", "csv"), (",b\n1,2\n", "csv"),
                       ("[1,2]", "json"), ("[]", "json"), ("{}", "json"), ("x", "sql")]:
        with pytest.raises(XdbError):
            si.read_raw(text, kind)
    cols, rows = si.read_raw('[{"a": 1, "b": null}, {"a": 2, "c": true}]', "json")
    assert cols == ["a", "b", "c"] and rows == [["1", None, None], ["2", None, "true"]]
    cols, rows = si.read_raw('{"a": 1}\n{"a": 2}\n', "json")                 # one object per line
    assert rows == [["1"], ["2"]]


# ---- the console flow ------------------------------------------------------------------------------------------
def test_preview_then_yes_imports(sql):
    write("messy.csv", MESSY)
    fake = sql.ai_provider = FakeProvider(plan_reply())
    out = sql.execute("smartimport messy.csv")
    assert "table 'staff'" in out and "Full Name -> full_name" in out and "Nothing is saved yet" in out
    assert "'chennai' -> 'Chennai'" in out and "1 exact duplicate" in out and "1 completely empty" in out
    assert "added: automatic row number" in out
    assert "staff" not in sql.db                                        # not saved before yes
    done = sql.execute("yes")
    assert "Imported 4 row(s) into 'staff'" in done
    rows = sql.execute("select full_name, city, salary from staff order by id")
    assert "Anu Raj" in rows and "1200" in rows and "chennai" not in rows
    assert "id INT" in sql.execute("describe staff") or "id" in sql.execute("describe staff")
    sql.execute("include staff (full_name) values ('New')")             # AUTO_INCREMENT primary key works
    assert "5" in sql.execute("select id from staff where full_name = 'New'")


def test_no_cancels(sql):
    write("m.csv", MESSY)
    sql.ai_provider = FakeProvider(plan_reply())
    sql.execute("smartimport m.csv")
    assert "Cancelled" in sql.execute("no") and "staff" not in sql.db
    sql.ai_provider = FakeProvider(plan_reply())
    sql.execute("smartimport m.csv")
    sql.execute("show tables")                                          # any other command drops the waiting import
    assert "Nothing is waiting" in sql.execute("yes")


def test_privacy_samples_only_when_allowed(sql, monkeypatch):
    write("m.csv", MESSY)
    monkeypatch.setenv("XDB_AI_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.delenv("XDB_AI_SHARE_DATA", raising=False)
    fake = sql.ai_provider = FakeProvider(plan_reply())
    sql.execute("smartimport m.csv")
    sent = json.dumps(fake.calls[0][1])
    assert "Ravi" not in sent and "Salem" not in sent and "Salary" in sent         # names only
    monkeypatch.setenv("XDB_AI_SHARE_DATA", "yes")
    fake = sql.ai_provider = FakeProvider(plan_reply())
    sql.execute("smartimport m.csv")
    assert "Salem" in json.dumps(fake.calls[0][1])


def test_local_ollama_sees_examples(sql, monkeypatch):
    write("m.csv", MESSY)
    monkeypatch.setenv("XDB_AI_PROVIDER", "ollama")
    fake = sql.ai_provider = FakeProvider(plan_reply())
    sql.execute("smartimport m.csv")
    assert "Salem" in json.dumps(fake.calls[0][1])


def test_bad_ai_answers_fall_back_safely(sql):
    write("m.csv", MESSY)
    bad_replies = [
        "not json at all",
        plan_reply(table="drop table; --"),
        plan_reply(columns=[{"from": "Ghost", "name": "x", "type": "TEXT"}]),
        plan_reply(columns=[{"from": "City", "name": "bad name!", "type": "TEXT"}]),
        plan_reply(columns=[{"from": "City", "name": "select", "type": "TEXT"}]),
        plan_reply(columns=[{"from": "City", "name": "a", "type": "TEXT"}, {"from": "Phone", "name": "a", "type": "TEXT"}]),
        plan_reply(columns=[{"from": "City", "name": "c", "type": "INT"}]),                 # city is not numeric
        plan_reply(columns=[{"from": "City", "name": "c", "type": "BLOB"}]),
        plan_reply(columns=[{"from": "City", "name": "c", "type": "TEXT"}, {"from": "City", "name": "d", "type": "TEXT"}]),
    ]
    for r in bad_replies:
        fake = sql.ai_provider = FakeProvider(r, r)                      # two attempts, both bad
        out = sql.execute("smartimport m.csv")
        assert "table 'm'" in out and "safe default names" in out or "not usable" in out, r
        assert "full_name" in out and len(fake.calls) == 2
        sql.execute("no")


def test_second_attempt_can_repair(sql):
    write("m.csv", MESSY)
    fake = sql.ai_provider = FakeProvider("nonsense", plan_reply())
    out = sql.execute("smartimport m.csv")
    assert "table 'staff'" in out and len(fake.calls) == 2
    assert "Rejected" in fake.calls[1][1][-1]["content"]


def test_ai_unreachable_still_works(sql, monkeypatch):
    from xdb.ai.provider import AIError
    write("m.csv", MESSY)

    class Down:
        name = "ollama"
        def complete(self, *a, **k):
            raise AIError("Could not reach Ollama at x. Is it running?\nmore")
    sql.ai_provider = Down()
    out = sql.execute("smartimport m.csv")
    assert "AI not used: Could not reach Ollama" in out and "table 'm'" in out and "full_name" in out
    assert "Imported 4 row" in sql.execute("yes")


def test_into_and_clashes(sql):
    write("m.csv", MESSY)
    sql.ai_provider = FakeProvider(plan_reply(table="ignored"))
    out = sql.execute("smartimport m.csv into people")
    assert "table 'people'" in out
    sql.execute("yes")
    assert "already exists" in sql.execute("smartimport m.csv into people")
    assert "not a valid table name" in sql.execute("smartimport m.csv into bad-name")
    assert "not a valid table name" in sql.execute("smartimport m.csv into select")
    assert "not found" in sql.execute("smartimport nothere.csv")
    write("a.sql", "x")
    assert "supports .csv and .json" in sql.execute("smartimport a.sql")
    assert "Usage" in sql.execute("smartimport")


def test_table_created_during_preview_is_not_overwritten(sql):
    write("m.csv", MESSY)
    sql.ai_provider = FakeProvider(plan_reply())
    sql.execute("smartimport m.csv")
    sql.db["staff"] = {"columns": ["x"], "types": {"x": "INT"}, "data": [[1]]}      # appears meanwhile
    assert "already exists" in sql.execute("yes")
    assert sql.db["staff"]["data"] == [[1]]


def test_existing_id_column_becomes_the_key(sql):
    write("ids.csv", "id,name\n10,a\n20,b\n")
    sql.ai_provider = FakeProvider("x", "x")
    out = sql.execute("smartimport ids.csv")
    assert "added" not in out
    sql.execute("yes")
    sql.execute("include ids (name) values ('c')")
    assert "21" in sql.execute("select id from ids where name = 'c'")
    write("dup.csv", "id,name\n1,a\n1,b\n")
    sql.ai_provider = FakeProvider("x", "x")
    out = sql.execute("smartimport dup.csv")
    assert "xdb_id" in out
    sql.execute("yes")
    assert "xdb_id" in sql.execute("describe dup")


def test_json_file_and_nosql(nosql):
    write("p.json", json.dumps([{"name": " Anu ", "age": "20", "city": "salem"}, {"name": "Ravi", "age": "21", "city": "Salem"},
                                {"name": "Ravi", "age": "21", "city": "Salem"}]))
    nosql.ai_provider = FakeProvider("x", "x")
    out = nosql.execute("smartimport p.json")
    assert "NOSQL mode" in out and "2 will be imported" in out
    nosql.execute("yes")
    docs = nosql.db["p"]
    assert [d["name"] for d in docs] == ["Anu", "Ravi"] and docs[0]["age"] == 20 and docs[0]["city"] == "Salem" and docs[1]["id"] == 2


def test_viewer_cannot_smart_import(workdir):
    from xdb import Session
    s = Session("sql", role="viewer") if "role" in Session.__init__.__code__.co_varnames else None
    if s is None:
        pytest.skip("no role argument")
    s.role = "viewer"
    s.db = {}
    write("m.csv", MESSY)
    assert "read-only" in s.execute("smartimport m.csv")


def test_weird_names_get_safe_names():
    p = si.clean(["First Name", "2nd", "select", "ñame", "a-b", "a b"], [["x"] * 6])
    plan = si.default_plan(p, "t")
    names = [v["name"] for v in plan["columns"].values()]
    assert names[0] == "first_name" and names[1] == "c_2nd" and names[2] == "select_col"
    assert len(set(names)) == len(names) and all(si.IDENT.match(n) for n in names)
