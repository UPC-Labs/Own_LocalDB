import json

import pytest

from xdb.ai import converse as cv
from test_assistant import FakeProvider, reply        # noqa: E402


@pytest.fixture
def people(sql, monkeypatch):
    monkeypatch.setenv("XDB_AI_PROVIDER", "ollama")
    sql.execute("make people (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT, city TEXT, age INT)")
    for n, c, a in [("p1", "Chennai", 20), ("p2", "Chennai", 30), ("p3", "Salem", 40), ("p4", "Salem", 50), ("p5", "Madurai", 60)]:
        sql.execute(f"include people (name, city, age) values ('{n}', '{c}', {a})")
    return sql


# ---- memory ----------------------------------------------------------------------------------------------------------
def test_follow_up_gets_earlier_queries_but_never_rows(people):
    fake = people.ai_provider = FakeProvider(reply(["select name from people where city = 'Salem'"]), "Two people.",
                                             reply(["select name from people where city = 'Salem' and age > 45"]), "One person.")
    people.execute("chat who lives in Salem?")
    out = people.execute("chat now only above 45")
    asked = fake.calls[2][1][0]["content"]
    assert "Earlier in this chat" in asked and "who lives in Salem?" in asked and "city = 'Salem'" in asked
    assert asked.rstrip().endswith("now only above 45") and "1 row" not in asked and "2 row(s)" in asked
    for _, msgs in fake.calls[:1] + fake.calls[2:3]:
        assert "p3" not in json.dumps(msgs) and "p4" not in json.dumps(msgs)           # no result rows in the question step
    assert out.splitlines()[0] == "One person."
    assert "no earlier" not in fake.calls[0][1][0]["content"] and "Earlier" not in fake.calls[0][1][0]["content"]


def test_memory_keeps_only_six_turns_and_reset_forgets(people):
    replies = []
    for i in range(8):
        replies += [reply([f"select name from people where age > {i}"]), "ok"]
    fake = people.ai_provider = FakeProvider(*replies, reply(["select name from people"]), "ok")
    for i in range(8):
        people.execute(f"chat question number {i}")
    assert [t["question"] for t in people.assistant.convo.turns] == [f"question number {i}" for i in range(2, 8)]
    assert "Chat memory cleared" in people.execute("chat reset")
    people.execute("chat fresh start")
    assert "Earlier" not in fake.calls[-2][1][0]["content"]


def test_memory_resets_when_database_changes_or_idle(people):
    fake = people.ai_provider = FakeProvider(reply(["select name from people"]), "a", reply(["select name from people"]), "b",
                                             reply(["select name from people"]), "c")
    people.execute("chat first")
    people.execute("create database other; use other; make people (id INT, name TEXT)")
    people.execute("chat second")
    assert "Earlier" not in fake.calls[2][1][0]["content"]
    people.assistant.convo.last_used -= cv.IDLE_SECONDS + 5
    people.execute("chat third")
    assert "Earlier" not in fake.calls[4][1][0]["content"]


def test_failed_questions_are_not_remembered(people):
    people.ai_provider = FakeProvider(reply(["select nam from people"]))
    assert "does not exist" in people.execute("chat names")
    assert people.assistant.convo.turns == []


# ---- charts ----------------------------------------------------------------------------------------------------------------
ROWS = [{"city": "Chennai", "n": 2}, {"city": "Salem", "n": 2}, {"city": "Madurai", "n": 1}]


def test_auto_chart_only_for_label_plus_number():
    c = cv.chart_for(["city", "n"], ROWS)
    assert c == {"type": "bar", "label": "city", "value": "n", "labels": ["Chennai", "Salem", "Madurai"], "values": [2, 2, 1]}
    assert cv.chart_for(["city", "n"], ROWS[:1]) is None                                    # one row
    assert cv.chart_for(["id", "name", "age"], [{"id": 1, "name": "a", "age": 5}, {"id": 2, "name": "b", "age": 6}]) is None   # not asked
    assert cv.chart_for(["city", "n"], [{"city": "a", "n": "x"}, {"city": "b", "n": "y"}]) is None
    many = [{"k": str(i), "v": i} for i in range(31)]
    assert cv.chart_for(["k", "v"], many) is None and cv.chart_for(["k", "v"], many[:30])["type"] == "bar"


def test_asked_for_charts():
    r3 = [{"id": 1, "name": "a", "age": 5}, {"id": 2, "name": "b", "age": 6}]
    assert cv.chart_for(["id", "name", "age"], r3, "auto")["label"] == "name"
    assert cv.chart_for(["city", "n"], ROWS, "pie")["type"] == "pie"
    assert cv.chart_for(["city", "n"], ROWS, "line")["type"] == "line"
    assert cv.chart_for(["city", "n"], [{"city": str(i), "n": 1} for i in range(9)], "pie")["type"] == "bar"      # too many slices
    assert cv.chart_for(["city", "n"], [{"city": "a", "n": -1}, {"city": "b", "n": 3}], "pie")["type"] == "bar"
    assert cv.chart_for(["a"], [{"a": 1}, {"a": 2}], "auto") is None
    assert cv.chart_for(["city", "n"], [{"city": "a", "n": None}, {"city": "b", "n": 2}], "bar") is None            # 1 usable point


def test_wanted_chart_words():
    assert cv.wanted_chart("show it as a pie chart") == "pie" and cv.wanted_chart("bar graph of cities") == "bar"
    assert cv.wanted_chart("line chart please") == "line" and cv.wanted_chart("make a chart") == "auto"
    assert cv.wanted_chart("who lives in Salem") is None and cv.wanted_chart("compiler pipeline") is None


def test_chart_note_when_impossible(people):
    people.ai_provider = FakeProvider(reply(["select name from people where id = 1"]), "p1")
    got = cv.ask(people.assistant, cv.Conversation(), "show as a pie chart")
    assert got["chart"] is None and "could not draw a chart" in got["chart_note"]


# ---- the full result -----------------------------------------------------------------------------------------------------------
def test_structured_result(people):
    people.ai_provider = FakeProvider(reply(["select city, count(*) as n from people group by city order by n desc"]), "Chennai and Salem tie.")
    got = cv.ask(people.assistant, cv.Conversation(), "how many people per city?")
    assert got["columns"] == ["city", "n"] and got["total_rows"] == 3 and got["rows"][0]["n"] == 2
    assert got["chart"]["type"] == "bar" and got["answer"] == "Chennai and Salem tie."
    assert got["query"].startswith("select city")


def test_rows_are_capped(people):
    people.execute("include people (name, city, age) values " + ",".join(f"('x{i}', 'Z', {i})" for i in range(300)))
    people.ai_provider = FakeProvider(reply(["select * from people"]), "many")
    got = cv.ask(people.assistant, cv.Conversation(), "everyone")
    assert got["total_rows"] == 305 and len(got["rows"]) == cv.MAX_ROWS


def test_nosql_chat(nosql, monkeypatch):
    monkeypatch.setenv("XDB_AI_PROVIDER", "ollama")
    nosql.execute("make notes")
    nosql.execute('include notes [{"t": "a", "n": 1}, {"t": "b", "n": 2}]')
    nosql.ai_provider = FakeProvider(reply(["select t, n from notes"]), "two notes")
    got = cv.ask(nosql.assistant, cv.Conversation(), "list notes as a chart")
    assert got["total_rows"] == 2 and got["chart"]["labels"] == ["a", "b"]


def test_viewer_can_chat_and_cannot_change(people):
    people.role = "viewer"
    people.ai_provider = FakeProvider(reply(["select name from people"]), "names")
    assert "p1" in people.execute("chat names")
    people.ai_provider = FakeProvider(*[reply(["exclude from people"])] * 3)
    assert "could not produce a valid command" in people.execute("chat delete all")
