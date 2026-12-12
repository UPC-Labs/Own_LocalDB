import json

import pytest

from xdb.ai import anomalies
from xdb.ai.assistant import Assistant
from test_assistant import FakeProvider, reply        # noqa: E402  (same folder; pytest rootdir inserts it)


def mk(sql, ages):
    sql.execute("make people (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT, email TEXT, city TEXT, age INT)")
    for i, age in enumerate(ages, 1):
        sql.execute(f"include people (name, email, city, age) values ('p{i}', 'p{i}@x.com', 'Chennai', {age})")
    return sql


# ---- outlier maths -------------------------------------------------------------------------------------
def test_outliers_pure():
    assert anomalies.outliers([20, 21, 22, 23, 24, 25, 26, 27, 250]) == [8]
    assert anomalies.outliers([20, 21, 22, 23, 24, 25, 26, 27]) == []
    assert anomalies.outliers([1, 2, 3]) == []                       # too few values to judge
    assert anomalies.outliers([5] * 9 + [900]) == [9]                # most values identical
    assert anomalies.outliers([5] * 10) == []
    assert anomalies.outliers([None, "x", True] + list(range(20, 30))) == []
    assert anomalies.outliers([20, 21, 22, 23, 24, 25, 26, 27, -300]) == [8]


def test_check_flags_outlier_with_row_id(sql):
    mk(sql, [20, 21, 22, 23, 24, 25, 26, 27, 250])
    out = sql.execute("check people")
    assert "age: 1 value(s) far from the rest: 250 (row 9)" in out and "hints, not errors" in out


def test_clean_table(sql):
    mk(sql, [20, 21, 22, 23, 24, 25, 26, 27])
    assert "nothing suspicious found" in sql.execute("check people")


def test_duplicates_empties_case_and_spaces(sql):
    sql.execute("make c (id INT PRIMARY KEY AUTO_INCREMENT, email TEXT, city TEXT, note TEXT)")
    rows = [("a@x.com", "Chennai", None), ("b@x.com", "chennai", None), ("c@x.com", "Chennai ", None),
            ("d@x.com", "Madurai", None), ("a@x.com", "Salem", "hi"), ("e@x.com", "Madurai", None)]
    for e, c, n in rows:
        sql.execute(f"include c (email, city, note) values ('{e}', '{c}', {'null' if n is None else repr(n)})")
    sql.execute("include c (email, city, note) values ('z@x.com', 'Madurai', null), ('z@x.com', 'Madurai', null)")
    out = sql.execute("check c")
    assert "note: 7 of 8 rows are empty" in out
    assert "same value is written differently" in out and "'Chennai'" in out and "'chennai'" in out
    assert "spaces at the start or end: 'Chennai ' (row 3)" in out
    assert "duplicate row(s)" in out and "row 7 = row 8" in out


def test_duplicate_in_a_mostly_unique_column(sql):
    sql.execute("make c (id INT PRIMARY KEY AUTO_INCREMENT, email TEXT)")
    for i in range(10):
        sql.execute(f"include c (email) values ('u{i}@x.com')")
    sql.execute("include c (email) values ('u3@x.com')")
    out = sql.execute("check c")
    assert "email: mostly unique, but 1 value(s) appear more than once: 'u3@x.com'" in out


def test_check_all_tables_and_errors(sql):
    assert "No tables to check" in sql.execute("check")
    mk(sql, [1, 2, 3])
    sql.execute("make empty (a INT)")
    out = sql.execute("check")
    assert "people (3 rows)" in out and "empty (0 rows): nothing suspicious" in out
    assert "does not exist" in sql.execute("check nope")


def test_nosql_mixed_kinds_and_missing(nosql):
    nosql.execute("make u")
    docs = [{"age": 20, "tag": "a"}, {"age": 21}, {"age": "22"}, {"age": 23}, {"age": 24, "tag": "b"}, {"age": 25}]
    nosql.execute("include u " + json.dumps(docs))
    out = nosql.execute("check u")
    assert "age: mixed kinds of values (number x5, str x1)" in out
    assert "tag: missing from 4 of 6 records" in out


def test_check_changes_nothing_and_viewer_allowed(sql):
    mk(sql, [20, 21, 22, 23, 24, 25, 26, 27, 250])
    sql.role = "viewer"
    before = json.dumps(sql.db, sort_keys=True)
    assert "250" in sql.execute("check people")
    assert json.dumps(sql.db, sort_keys=True) == before


# ---- chat ------------------------------------------------------------------------------------------------------
@pytest.fixture
def people(sql):
    mk(sql, [20, 30, 40])
    sql.execute("update people set city = 'Madurai' where id = 1")
    return sql


def test_chat_with_local_model_answers_in_words(people, monkeypatch):
    monkeypatch.setenv("XDB_AI_PROVIDER", "ollama")
    fake = people.ai_provider = FakeProvider(reply(["select city, count(*) as n from people group by city order by n desc"]),
                                             "Chennai has the most people (2).")
    out = people.execute("chat which city has the most people?")
    assert out.splitlines()[0] == "Chennai has the most people (2)."
    assert "Query used: select city" in out and "| Chennai" in out
    assert "Chennai" in fake.calls[1][1][0]["content"]          # the answer step saw the query result


def test_chat_sends_result_rows_only_to_local_model(people, monkeypatch):
    monkeypatch.setenv("XDB_AI_PROVIDER", "ollama")
    rec = people.ai_provider = FakeProvider(reply(["select name from people where age > 25"]), "Two people.")
    people.execute("chat who is over 25")
    assert "p2" in rec.calls[1][1][0]["content"] and "p3" in rec.calls[1][1][0]["content"]
    assert "p1" not in rec.calls[1][1][0]["content"]          # only the query result, not the whole table


def test_chat_online_ai_never_sees_rows_by_default(people, monkeypatch):
    monkeypatch.setenv("XDB_AI_PROVIDER", "anthropic")
    monkeypatch.setenv("XDB_AI_KEY", "k")
    monkeypatch.delenv("XDB_AI_SHARE_DATA", raising=False)
    rec = people.ai_provider = FakeProvider(reply(["select name from people where age > 25"]))
    out = people.execute("chat who is over 25")
    assert len(rec.calls) == 1 and "p2" in out and "answer sentence is skipped" in out
    for _, msgs in rec.calls:
        assert "p2" not in json.dumps(msgs)


def test_chat_online_ai_with_explicit_consent(people, monkeypatch):
    monkeypatch.setenv("XDB_AI_PROVIDER", "anthropic")
    monkeypatch.setenv("XDB_AI_KEY", "k")
    monkeypatch.setenv("XDB_AI_SHARE_DATA", "yes")
    rec = people.ai_provider = FakeProvider(reply(["select name from people where age > 25"]), "p2 and p3.")
    assert people.execute("chat who is over 25").startswith("p2 and p3.")
    assert len(rec.calls) == 2


def test_chat_cannot_change_data(people, monkeypatch):
    monkeypatch.setenv("XDB_AI_PROVIDER", "ollama")
    people.ai_provider = FakeProvider(*[reply(["exclude from people where id = 1"])] * 3)
    out = people.execute("chat delete the first person")
    assert "could not produce a valid command" in out and people.assistant.pending is None
    assert "p1" in people.execute("select * from people")


def test_chat_edge_cases(people, monkeypatch):
    monkeypatch.setenv("XDB_AI_PROVIDER", "ollama")
    assert "Usage" in people.execute("chat")
    assert "too long" in people.execute("chat " + "x" * 1001)
    people.ai_provider = FakeProvider(reply(["select * from people", "select name from people"]))
    assert "one query" in people.execute("chat two things")
    people.ai_provider = FakeProvider(reply(["select nam from people"]))
    out = people.execute("chat names")
    assert "does not exist" in out and "Did you mean column 'name'" in out
    people.ai_provider = FakeProvider(reply(["select * from people"]), "ok")
    people.execute("chat everyone")
    assert "p1" in people.execute("select * from people")


def test_chat_answer_failure_still_shows_table(people, monkeypatch):
    monkeypatch.setenv("XDB_AI_PROVIDER", "ollama")
    from xdb.errors import XdbError

    class Boom(FakeProvider):
        def complete(self, system, messages, max_tokens=1500):
            if not self.replies:
                raise XdbError("model busy")
            return super().complete(system, messages, max_tokens)
    people.ai_provider = Boom(reply(["select name from people"]))
    out = people.execute("chat names")
    assert "Could not put the answer into words: model busy" in out and "| p1" in out


def test_chat_needs_database():
    from xdb import Session
    assert "No database selected" in Session("sql").execute("chat hi")
