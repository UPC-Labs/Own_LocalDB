import json
import os

import pytest

from xdb import Session
from xdb.ai import appbuilder as ab
from xdb.errors import XdbError
from test_assistant import FakeProvider, reply        # noqa: E402

LIB = ["make books (id INT PRIMARY KEY AUTO_INCREMENT, title TEXT NOT NULL, author TEXT, year INT)",
       "make members (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT NOT NULL)",
       "make loans (id INT PRIMARY KEY AUTO_INCREMENT, book_id INT, member_id INT, taken TIMESTAMP)",
       "create_index_placeholder"]
LIB[3] = "index loans (book_id)"


@pytest.fixture
def s(sql):
    sql.ai_provider = FakeProvider(reply(LIB[:3] + [LIB[3]], "Books, members and loans linked by ids."))
    return sql


def test_preview_then_yes_creates_everything(s):
    out = s.execute("buildapp library: books, members and who borrowed what")
    assert "App 'Library'  (database: library)" in out and "books: id INT, title TEXT" in out and "Create it? Type yes or no." in out
    assert "library" not in s.list_databases()                           # nothing yet
    done = s.execute("yes")
    assert "Created database 'library' with tables books, members, loans" in done and "No project key was made" in done
    assert os.path.exists("data/library.json") or any("library" in f for f in os.listdir("."))
    folder = os.path.join("Downloads", "apps", "library")
    assert sorted(os.listdir(folder)) == ["README.txt", "config.js", "index.html"]
    cfg = open(os.path.join(folder, "config.js"), encoding="utf-8").read()
    assert '"database": "library"' in cfg and '"title": "Library"' in cfg and "Books, members and loans" in cfg
    s.execute("use library")
    assert "books" in s.execute("show tables") and "id" in s.execute("describe books")
    assert "book_id" in s.execute("show indexes loans")
    s.execute("include books (title) values ('Dune')")                   # tables really work


def test_page_is_a_fixed_template(s):
    s.execute("buildapp library: x books")
    s.execute("yes")
    page = open(os.path.join("Downloads", "apps", "library", "index.html"), encoding="utf-8").read()
    assert page == open(ab.TEMPLATE, encoding="utf-8").read()
    assert "innerHTML = " not in page.replace('g.innerHTML = ""', "").replace("f.innerHTML = \"\"", "").replace(
        "g.innerHTML = '<p class=\"hint\">Nothing here yet.</p>'", "")
    assert "eval(" not in page and "document.write" not in page


def test_ai_text_cannot_break_into_the_page(sql):
    nasty = "</script><script>alert(1)</script>"
    sql.ai_provider = FakeProvider(reply(["make t (id INT PRIMARY KEY AUTO_INCREMENT, a TEXT)"], nasty))
    sql.execute("buildapp tester: a table")
    sql.execute("yes")
    folder = os.path.join("Downloads", "apps", "tester")
    cfg = open(os.path.join(folder, "config.js"), encoding="utf-8").read()
    assert "</script>" not in cfg and "<\\/script>" in cfg
    page = open(os.path.join(folder, "index.html"), encoding="utf-8").read()
    assert "alert(1)" not in page


def test_no_cancels(s):
    s.execute("buildapp library: books")
    assert "Cancelled" in s.execute("no")
    assert "library" not in s.list_databases() and not os.path.exists("Downloads")


def test_name_and_description_checks(s):
    for bad in ["buildapp", "buildapp library", "buildapp : books", "buildapp Bad Name!: books", "buildapp ab: books", "buildapp 1abc: books",
                "buildapp ../x: books"]:
        out = s.execute(bad)
        assert "Usage" in out or "App names use" in out, bad
    assert "Usage" in s.execute("buildapp library: hi")
    assert "too long" in s.execute("buildapp library: " + "x" * 1001)
    assert s.ai_provider.calls == []


def test_existing_database_or_folder_is_never_overwritten(s):
    s.execute("create database library")
    s.execute("buildapp library: books")
    assert "already exists" in s.execute("yes")
    s.ai_provider = FakeProvider(reply(LIB[:2]))
    s.execute("remove library")
    os.makedirs(os.path.join("Downloads", "apps", "library"))
    open(os.path.join("Downloads", "apps", "library", "mine.txt"), "w").write("keep")
    s.execute("buildapp library: books")
    out = s.execute("yes")
    assert "folder" in out and "already exists" in out and "library" not in s.list_databases()
    assert open(os.path.join("Downloads", "apps", "library", "mine.txt")).read() == "keep"


def test_failure_midway_removes_the_database(s, monkeypatch):
    s.execute("buildapp library: books")
    monkeypatch.setattr(ab, "write_files", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        s.assistant.pending["apply"]()
    assert "library" not in s.list_databases() and not os.path.exists(os.path.join("Downloads", "apps", "library"))


def test_bad_ai_plans_are_refused(sql):
    cases = [["exclude books"], ["include books values (1)"], ["make a (id INT)", "make a (id INT)"], ["select * from x"],
             ["make t (id INT)", "index other (id)"], [f"make t{i} (id INT PRIMARY KEY)" for i in range(9)],
             ["make t (" + ", ".join(f"c{i} INT" for i in range(21)) + ")"]]
    for cmds in cases:
        sql.ai_provider = FakeProvider(*[reply(cmds)] * 3)
        out = sql.execute("buildapp library: some app idea")
        assert "App '" not in out, cmds
    sql.ai_provider = FakeProvider("not json", "still not", "nope")
    assert "could not produce" in sql.execute("buildapp library: some app idea")


def test_check_plan_rechecks_everything():
    good = {"name": "shop", "commands": ["make a (id INT PRIMARY KEY)"], "explanation": "x"}
    assert ab.check_plan(good)["db"] == "shop"
    for patch in [{"name": "Bad Name!"}, {"commands": []}, {"commands": "make a (id INT)"}, {"commands": ["exclude a"]},
                  {"commands": ["make a (id INT); exclude a"]}, {"commands": [5]}, {"commands": ["make a (id INT)"] * 2}]:
        with pytest.raises(XdbError):
            ab.check_plan({**good, **patch})
    with pytest.raises(XdbError):
        ab.check_plan("x")
    assert ab.check_plan({**good, "name": "my-app"})["db"] == "my_app"


def test_tables_without_primary_key_are_allowed(sql):
    sql.ai_provider = FakeProvider(reply(["make notes (text TEXT)"]))
    out = sql.execute("buildapp notes-app: notes")
    assert "view-and-add only" in out


def test_viewer_and_nosql(sql, nosql):
    sql.role = "viewer"
    sql.ai_provider = FakeProvider(reply(LIB[:2]))
    assert "read-only" in sql.execute("buildapp library: books")
    assert "SQL mode" in nosql.execute("buildapp library: books")


def test_account_gets_a_key(workdir):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from xdb.server import apikeys, models, users
    models.engine = create_engine(f"sqlite:///{workdir}/users.db", connect_args={"check_same_thread": False})
    models.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=models.engine)
    models.init_db()
    db = models.SessionLocal()
    users.create_user(db, "ram", "password123")
    db.close()
    s = Session.for_user("sql", "ram")
    s.ai_provider = FakeProvider(reply(LIB[:2], "Two tables."))
    s.execute("buildapp library: books and members")
    out = s.execute("yes")
    assert "A project key was written into config.js" in out and "/apps/ram/library/" in out
    cfg = open(os.path.join(s.files_dir(), "apps", "library", "config.js"), encoding="utf-8").read()
    key = json.loads(cfg[cfg.index("{"):cfg.rindex("}") + 1])["key"]
    assert key.startswith("xdb_")
    db = models.SessionLocal()
    rec = apikeys.find_active(db, key)
    assert rec.database == "library" and rec.access == "write" and rec.username == "ram"
    db.close()


BAD_INDEX = ("make borrowed (id INT PRIMARY KEY AUTO_INCREMENT, student_id INT, book_id INT, return_date TIMESTAMP, "
             "index student_id, index book_id)")


def test_index_written_inside_make_is_repaired(sql):
    sql.ai_provider = FakeProvider(reply(["make books (id INT PRIMARY KEY AUTO_INCREMENT, title TEXT)", BAD_INDEX]))
    out = sql.execute("buildapp library: books borrowed by students")
    assert "borrowed: id INT, student_id INT, book_id INT, return_date TIMESTAMP" in out
    sql.execute("yes")
    sql.execute("use library")
    idx = sql.execute("show indexes borrowed")
    assert "student_id" in idx and "book_id" in idx


def test_repair_design_only_touches_inline_indexes():
    from xdb.ai.assistant import repair_design as r
    assert r(["make a (id INT, x TEXT, INDEX (x))"]) == ["make a (id INT, x TEXT)", "index a (x)"]
    assert r(["make a (id INT, index_no INT, key_x TEXT)"]) == ["make a (id INT, index_no INT, key_x TEXT)"]
    assert r(["make a (id INT, KEY x)", "index a (id)"]) == ["make a (id INT)", "index a (id)", "index a (x)"]
    assert r(["select * from a", "make b"]) == ["select * from a", "make b"]
    assert r(["make a (id INT, INDEX idx_a (id, x))"]) == ["make a (id INT)", "index a (id)", "index a (x)"]


def test_design_command_gets_the_same_repair(sql):
    sql.ai_provider = FakeProvider(reply(["make t (id INT PRIMARY KEY, a INT, index a)"]))
    out = sql.execute("design a table")
    assert "make t (id INT PRIMARY KEY, a INT)" in out and "index t (a)" in out


def test_multi_column_index_is_split(sql):
    from xdb.ai.assistant import repair_design as r
    assert r(["make t (id INT, a INT, b INT)", "index t (a, b)"]) == ["make t (id INT, a INT, b INT)", "index t (a)", "index t (b)"]
    assert r(["index t (a)", "index t (a, b)"]) == ["index t (a)", "index t (b)"]
    sql.ai_provider = FakeProvider(reply(["make borrows (id INT PRIMARY KEY AUTO_INCREMENT, book_id INT, member_id INT)",
                                          "index borrows (book_id, member_id)"]))
    out = sql.execute("buildapp library: borrowed books")
    assert "App 'Library'" in out
    sql.execute("yes")
    sql.execute("use library")
    idx = sql.execute("show indexes borrows")
    assert "book_id" in idx and "member_id" in idx


def test_app_with_many_commands_is_allowed_but_not_unlimited(sql):
    cmds = [f"make t{i} (id INT PRIMARY KEY AUTO_INCREMENT, a INT, b INT)" for i in range(5)] + \
           [f"index t{i} (a)" for i in range(5)]
    sql.ai_provider = FakeProvider(reply(cmds))
    out = sql.execute("buildapp bigger: five related tables")
    assert "App 'Bigger'" in out and "t4:" in out
    wide = ["make w (id INT PRIMARY KEY, " + ", ".join(f"c{i} INT" for i in range(17)) + ")"] + [f"index w (c{i})" for i in range(17)]
    sql.ai_provider = FakeProvider(*[reply(wide)] * 3)
    assert "Use at most 16 commands" in sql.execute("buildapp bigger2: five related tables")
    sql.ai_provider = FakeProvider(*[reply([f"make m{i} (id INT)" for i in range(13)])] * 3)
    assert "Use at most 12 commands" in sql.execute("design lots of tables")
