import json

import pytest

from xdb import Session
from xdb.ai import provider
from xdb.ai.assistant import parse_reply
from xdb.ai.hints import add_hint


class FakeProvider:
    """Plays back canned replies and remembers what it was sent."""
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def complete(self, system, messages, max_tokens=1500):
        self.calls.append((system, [dict(m) for m in messages]))
        return self.replies.pop(0)


def reply(commands, why="because"):
    return json.dumps({"commands": commands, "explanation": why})


@pytest.fixture
def students(sql):
    sql.execute("make students (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT NOT NULL, marks INT);"
                "include students (name, marks) values ('Ravi', 90), ('Mani', 40), ('Anu', 75)")
    return sql


# ---- privacy: schema only ---------------------------------------------------
def test_only_schema_is_sent_never_rows(students):
    fake = students.ai_provider = FakeProvider(reply(["select * from students"]))
    students.execute("ask show all students")
    system, messages = fake.calls[0]
    assert "students(" in system and "marks INT" in system
    assert "Ravi" not in system and "Mani" not in system
    assert "Ravi" not in json.dumps(messages)


def test_nosql_schema_only(nosql):
    nosql.execute("make people; include people {\"name\": \"Secret\", \"age\": 5}")
    fake = nosql.ai_provider = FakeProvider(reply(["select * from people"]))
    nosql.execute("ask list people")
    assert "age" in fake.calls[0][0] and "Secret" not in fake.calls[0][0]


# ---- confirm / cancel -------------------------------------------------------
def test_ask_shows_proposal_and_does_not_run(students):
    students.ai_provider = FakeProvider(reply(["exclude from students where marks < 50"], "Removes failing students"))
    out = students.execute("ask remove students who failed")
    assert "DELETES DATA" in out and "affects 1 of 3" in out and "Type yes or no" in out
    assert students.execute("select count(*) from students").count("3") == 1     # still 3 rows


def test_yes_runs_it(students):
    students.ai_provider = FakeProvider(reply(["exclude from students where marks < 50"]))
    students.execute("ask remove failures")
    out = students.execute("yes")
    assert "Excluded 1 record" in out
    assert "Mani" not in students.execute("select * from students")


def test_no_cancels(students):
    students.ai_provider = FakeProvider(reply(["exclude from students where marks < 50"]))
    students.execute("ask remove failures")
    assert "Cancelled" in students.execute("no")
    assert "Nothing is waiting" in students.execute("yes")
    assert "Mani" in students.execute("select * from students")


@pytest.mark.parametrize("yes", ["aam", "sari", "y", "ok", "run", "YES"])
@pytest.mark.parametrize("no", ["venda", "illai", "cancel", "n"])
def test_tanglish_confirm_words(students, yes, no):
    students.ai_provider = FakeProvider(reply(["exclude from students where id = 1"]),
                                        reply(["exclude from students where id = 2"]))
    students.execute("kelu first student remove pannu")
    assert "Cancelled" in students.execute(no)
    students.execute("kelvi second student remove")
    assert "Excluded 1" in students.execute(yes)


def test_any_other_command_cancels_pending(students):
    students.ai_provider = FakeProvider(reply(["exclude from students where id = 1"]))
    students.execute("ask remove first")
    students.execute("show tables")
    assert "Nothing is waiting" in students.execute("yes")
    assert "Ravi" in students.execute("select * from students")


def test_yes_without_proposal(sql):
    assert "Nothing is waiting" in sql.execute("yes")


def test_read_only_label(students):
    students.ai_provider = FakeProvider(reply(["select * from students where marks > 80"]))
    out = students.execute("ask who scored high")
    assert "READ-ONLY" in out and "affects" not in out
    assert "Ravi" in students.execute("yes")


def test_drop_and_truncate_warnings(students):
    students.ai_provider = FakeProvider(reply(["exclude students"]))
    assert "removes the whole table" in students.execute("ask delete the table")
    students.ai_provider = FakeProvider(reply(["exclude from students"]))
    out = students.execute("ask empty it")
    assert "ALL records" in out and "affects 3 of 3" in out


def test_update_preview_count(students):
    students.ai_provider = FakeProvider(reply(["update students set marks = 100 where marks > 50"]))
    out = students.execute("ask give full marks to passed")
    assert "CHANGES DATA" in out and "affects 2 of 3" in out


def test_nosql_preview_and_run(nosql):
    nosql.execute("make p; include p [{\"n\": \"a\", \"v\": 1}, {\"n\": \"b\", \"v\": 2}]")
    nosql.ai_provider = FakeProvider(reply(["delete from p where v = 2"]))
    out = nosql.execute("ask remove b")
    assert "affects 1 of 2" in out
    assert "1 record(s) deleted" in nosql.execute("yes")


# ---- safety of AI output ------------------------------------------------------
def test_disallowed_kinds_are_rejected_then_retried(students):
    fake = students.ai_provider = FakeProvider(reply(["remove t"]), reply(["select * from students"]))
    out = students.execute("ask delete my database")
    assert "READ-ONLY" in out and len(fake.calls) == 2
    assert "not allowed" in fake.calls[1][1][-1]["content"]


@pytest.mark.parametrize("bad", ["use other", "remove t", "create database x", "export t as f in json", "begin", "import x.csv"])
def test_never_proposes_db_level_commands(students, bad):
    students.ai_provider = FakeProvider(*[reply([bad])] * 3)
    out = students.execute("ask something")
    assert "could not produce a valid command" in out
    assert students.assistant.pending is None


def test_parse_error_is_fed_back(students):
    fake = students.ai_provider = FakeProvider(reply(["selekt * frm students"]), reply(["select * from students"]))
    out = students.execute("ask all")
    assert "READ-ONLY" in out
    assert "rejected" in fake.calls[1][1][-1]["content"]


def test_wrong_column_in_where_is_retried(students):
    fake = students.ai_provider = FakeProvider(reply(["exclude from students where score < 50"]),
                                               reply(["exclude from students where marks < 50"]))
    out = students.execute("ask remove failures")
    assert "affects 1 of 3" in out and len(fake.calls) == 2


def test_gives_up_after_three_bad_answers(students):
    fake = students.ai_provider = FakeProvider("nonsense", "still nonsense", "no json here")
    assert "could not produce" in students.execute("ask hi")
    assert len(fake.calls) == 3


def test_too_many_commands(students):
    students.ai_provider = FakeProvider(*[reply(["show tables"] * 6)] * 3)
    assert "could not produce" in students.execute("ask hi")


def test_semicolon_smuggling_rejected(students):
    students.ai_provider = FakeProvider(*[reply(["select * from students; exclude students"])] * 3)
    assert "could not produce" in students.execute("ask hi")
    assert "Ravi" in students.execute("select * from students")


def test_empty_commands_shows_reason(students):
    students.ai_provider = FakeProvider(reply([], "I cannot do joins on foreign keys"))
    out = students.execute("ask magic")
    assert "could not turn that" in out and "foreign keys" in out
    assert students.assistant.pending is None


def test_needs_database():
    s = Session("sql")
    s.ai_provider = FakeProvider(reply(["show tables"]))
    assert "No database selected" in s.execute("ask list tables")


def test_empty_and_long_questions(students):
    assert "Usage" in students.execute("ask")
    assert "too long" in students.execute("ask " + "x" * 1001)


# ---- atomic batches -----------------------------------------------------------
def test_batch_rolls_back_on_failure(students):
    students.ai_provider = FakeProvider(reply(["update students set marks = 1 where id = 1",
                                               "include students (id, name) values (2, 'dup')"]))
    students.execute("ask do two things")
    out = students.execute("yes")
    assert "Nothing was changed" in out
    assert not students.in_tx
    assert "90" in students.execute("select marks from students where id = 1")


def test_batch_success_commits(sql):
    sql.ai_provider = FakeProvider(reply(["make a (id INT)", "include a (1), (2)"]))
    sql.execute("ask make table a with two rows")
    out = sql.execute("yes")
    assert not sql.in_tx and "created" in out
    s2 = Session("sql", data_dir=None)
    s2.execute("use t")
    assert "2" in s2.execute("select count(*) from a")


def test_batch_inside_user_transaction_does_not_commit(students):
    students.execute("begin")
    students.ai_provider = FakeProvider(reply(["update students set marks = 1 where id = 1",
                                               "update students set marks = 2 where id = 2"]))
    students.execute("ask change two")
    students.execute("yes")
    assert students.in_tx
    students.execute("rollback")
    assert "90" in students.execute("select marks from students where id = 1")


# ---- roles ----------------------------------------------------------------------
def test_viewer_can_ask_read_only_but_not_change(students):
    students.role = "viewer"
    students.ai_provider = FakeProvider(reply(["select * from students"]))
    assert "READ-ONLY" in students.execute("ask list")
    students.ai_provider = FakeProvider(reply(["exclude from students"]))
    out = students.execute("ask wipe")
    assert "read-only" in out and students.assistant.pending is None
    students.ai_provider = FakeProvider()
    assert "read-only" in students.execute("design a shop")


# ---- design ------------------------------------------------------------------------
def test_design_creates_tables(sql):
    sql.ai_provider = FakeProvider(reply([
        "make students (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT NOT NULL)",
        "make marks (id INT PRIMARY KEY AUTO_INCREMENT, student_id INT, score INT)",
        "index marks (student_id)"], "marks.student_id links to students.id"))
    out = sql.execute("design a college app with students and marks")
    assert "CHANGES DATA" in out and "links to" in out
    sql.execute("yes")
    assert "students" in sql.execute("show tables") and "marks" in sql.execute("show tables")
    assert "student_id" in sql.execute("show indexes marks")


def test_design_rejects_data_commands(sql):
    sql.ai_provider = FakeProvider(*[reply(["make a (id INT)", "include a (1)"])] * 3)
    assert "could not produce" in sql.execute("design x")


def test_design_rejects_existing_table(students):
    fake = students.ai_provider = FakeProvider(reply(["make students (id INT)"]), reply(["make courses (id INT)"]))
    out = students.execute("design courses too")
    assert "courses" in out and "already exists" in fake.calls[1][1][-1]["content"]


def test_design_not_in_nosql(nosql):
    assert "SQL mode" in nosql.execute("design a shop")


# ---- fix ---------------------------------------------------------------------------
def test_fix_needs_a_failure(students):
    assert "Nothing to fix" in students.execute("fix")


def test_fix_flow(students):
    students.execute("select * from studnts")
    fake = students.ai_provider = FakeProvider(reply(["select * from students"], "Table name was misspelled"))
    out = students.execute("fix")
    assert "studnts" in fake.calls[0][1][0]["content"] and "misspelled" in out
    assert "Ravi" in students.execute("yes")


# ---- hints (no AI needed) -------------------------------------------------------------
def test_did_you_mean_table(students):
    assert "Did you mean table 'students'?" in students.execute("select * from studnts")


def test_did_you_mean_column(students):
    out = students.execute("select nam from students")
    assert "Did you mean column 'name'?" in out


def test_no_hint_when_nothing_close(students):
    out = students.execute("select zzzzzz from students")
    assert "Did you mean" not in out


def test_hint_nosql(nosql):
    nosql.execute("make people; include people {\"name\": \"a\"}")
    assert "Did you mean table 'people'?" in nosql.execute("select * from peple")


def test_hint_without_db():
    assert add_hint(Session("sql"), "Table 'x' does not exist.") == "Table 'x' does not exist."


# ---- reply parsing -----------------------------------------------------------------------
def test_parse_reply_variants():
    assert parse_reply('```json\n{"commands": ["show tables"], "explanation": "x"}\n```') == (["show tables"], "x")
    assert parse_reply('Sure! {"command": "show tables;"}')[0] == ["show tables"]
    assert parse_reply("```sql\nselect 1 from a;\nselect 2 from b;\n```")[0] == ["select 1 from a", "select 2 from b"]
    for bad in ["", "hello", '{"commands": "show tables"}', '{"commands": [1]}', '{"x": 1}']:
        with pytest.raises(Exception):
            parse_reply(bad)


# ---- providers ---------------------------------------------------------------------------
class Resp:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body

    def json(self):
        if self._body is None:
            raise ValueError
        return self._body


@pytest.fixture
def env(monkeypatch):
    for k in ("XDB_AI_KEY", "ANTHROPIC_API_KEY", "XDB_AI_PROVIDER", "XDB_AI_MODEL", "XDB_OLLAMA_URL", "XDB_AI_TIMEOUT"):
        monkeypatch.delenv(k, raising=False)
    return monkeypatch


def test_defaults_to_ollama_without_key(env, monkeypatch, sql):
    def refuse(*a, **k):
        raise provider.requests.ConnectionError("down")
    monkeypatch.setattr(provider.requests, "post", refuse)
    out = sql.execute("ask hello")
    assert "Could not reach Ollama" in out and "ollama pull llama3.2:3b" in out
    st = sql.execute("ai status")
    assert "Ollama (local)" in st and "llama3.2:3b" in st


def test_key_switches_default_to_claude(env, sql):
    env.setenv("ANTHROPIC_API_KEY", "sk-x")
    assert provider.provider_name() == "anthropic"
    env.setenv("XDB_AI_PROVIDER", "ollama")
    assert provider.provider_name() == "ollama"


def test_anthropic_chosen_without_key(env, sql):
    env.setenv("XDB_AI_PROVIDER", "anthropic")
    out = sql.execute("ask hello")
    assert "no key is set" in out and "ollama" in out.lower()


def test_anthropic_request_shape(env, monkeypatch):
    env.setenv("ANTHROPIC_API_KEY", "sk-secret-123")
    seen = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        seen.update(url=url, headers=headers, body=json, timeout=timeout)
        return Resp(200, {"content": [{"type": "text", "text": "hi "}, {"type": "text", "text": "there"}]})

    monkeypatch.setattr(provider.requests, "post", fake_post)
    p = provider.get_provider()
    assert p.complete("SYS", [{"role": "user", "content": "Q"}]) == "hi there"
    assert seen["url"] == "https://api.anthropic.com/v1/messages"
    assert seen["headers"]["x-api-key"] == "sk-secret-123"
    assert seen["headers"]["anthropic-version"] == "2023-06-01"
    assert seen["body"]["system"] == "SYS" and seen["body"]["model"] == "claude-sonnet-5-5"
    assert seen["body"]["messages"] == [{"role": "user", "content": "Q"}]
    assert "sk-secret" not in provider.status_text()


@pytest.mark.parametrize("status,words", [(401, "key was rejected"), (403, "key was rejected"),
                                          (429, "too many"), (500, "HTTP 500")])
def test_anthropic_error_mapping_never_leaks_key(env, monkeypatch, sql, status, words):
    env.setenv("XDB_AI_KEY", "sk-secret-123")
    monkeypatch.setattr(provider.requests, "post", lambda *a, **k: Resp(status, {}))
    out = sql.execute("ask hello")
    assert words in out and "sk-secret" not in out


def test_network_errors(env, monkeypatch, sql):
    env.setenv("XDB_AI_KEY", "k")

    def boom_timeout(*a, **k):
        raise provider.requests.Timeout()

    def boom_conn(*a, **k):
        raise provider.requests.ConnectionError("dns k")
    monkeypatch.setattr(provider.requests, "post", boom_timeout)
    assert "too long" in sql.execute("ask hello")
    monkeypatch.setattr(provider.requests, "post", boom_conn)
    assert "Could not reach" in sql.execute("ask hello")


def test_garbled_answer(env, monkeypatch, sql):
    env.setenv("XDB_AI_KEY", "k")
    monkeypatch.setattr(provider.requests, "post", lambda *a, **k: Resp(200, {"nope": 1}))
    assert "could not be understood" in sql.execute("ask hello")


def test_ollama_provider(env, monkeypatch):
    env.setenv("XDB_AI_PROVIDER", "ollama")
    seen = {}

    def fake_post(url, json=None, timeout=None, headers=None):
        seen.update(url=url, body=json, timeout=timeout)
        return Resp(200, {"message": {"content": "ok"}})

    monkeypatch.setattr(provider.requests, "post", fake_post)
    p = provider.get_provider()
    assert p.complete("SYS", [{"role": "user", "content": "Q"}]) == "ok"
    assert seen["url"] == "http://localhost:11434/api/chat" and seen["body"]["stream"] is False
    assert seen["body"]["format"] == "json" and seen["body"]["model"] == "llama3.2:3b"
    assert seen["body"]["options"]["temperature"] == 0 and seen["timeout"] == 180.0
    assert seen["body"]["messages"][0] == {"role": "system", "content": "SYS"}
    assert "local" in provider.status_text()


def test_unknown_provider(env, sql):
    env.setenv("XDB_AI_PROVIDER", "bogus")
    assert "Unknown XDB_AI_PROVIDER" in sql.execute("ask hi")


def test_ai_status_with_key(env, sql):
    env.setenv("XDB_AI_KEY", "sk-abc")
    out = sql.execute("ai status")
    assert "Claude" in out and "sk-abc" not in out and "never sent" in out


def test_end_to_end_with_patched_http(env, monkeypatch, students):
    env.setenv("XDB_AI_KEY", "k")
    text = reply(["select name from students where marks > 80"], "High scorers")
    monkeypatch.setattr(provider.requests, "post",
                        lambda *a, **k: Resp(200, {"content": [{"type": "text", "text": text}]}))
    assert "High scorers" in students.execute("ask top students")
    assert "Ravi" in students.execute("yes")
