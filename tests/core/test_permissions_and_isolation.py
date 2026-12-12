import pytest

from xdb import Session
from xdb.core import permissions
from xdb.errors import XdbError


def make(mode, user, role="user"):
    return Session.for_user(mode, user, role)


# ---- every user has a private folder ----------------------------------------------------
def test_users_cannot_see_or_open_each_others_databases(workdir):
    alice, bob = make("sql", "alice"), make("sql", "bobby")
    alice.execute("create database shop; use shop; make t (secret TEXT); include t ('alice only')")
    assert (workdir / "data" / "alice" / "shop.json").exists()
    assert "shop" in alice.execute("show databases")
    assert bob.execute("show databases") == "No databases found."
    assert "does not exist" in bob.execute("use shop")
    assert "does not exist" in bob.execute("remove shop")
    assert (workdir / "data" / "alice" / "shop.json").exists()
    assert bob.execute("create database shop") == "Database 'shop' created successfully."   # their own, separate
    bob.execute("use shop; make t (x INT)")
    alice.execute("use shop")
    assert "alice only" in alice.execute("select * from t")


@pytest.mark.parametrize("name", ["../alice/shop", "..\\alice\\shop", "/etc/passwd", "alice/shop", "..", "a.b"])
def test_database_names_cannot_climb_out_of_the_folder(workdir, name):
    alice, bob = make("sql", "alice"), make("sql", "bobby")
    alice.execute("create database shop; use shop")
    for cmd in (f"use {name}", f"create database {name}", f"remove {name}"):
        out = bob.execute(cmd)
        assert "is not a valid name" in out, cmd
    assert (workdir / "data" / "alice" / "shop.json").exists()
    assert not (workdir / "data" / "bobby" / "shop.json").exists()


def test_same_user_different_case_shares_one_folder(workdir):
    make("sql", "Alice").execute("create database shop")
    assert "shop" in make("sql", "alice").execute("show databases")
    assert (workdir / "data" / "alice").is_dir()


@pytest.mark.parametrize("bad", ["../evil", "a/b", "ab", "x" * 40, "", "a b", None, "..\\x"])
def test_bad_usernames_cannot_get_a_session(bad):
    with pytest.raises(XdbError):
        Session.for_user("sql", bad)


def test_exports_and_imports_stay_inside_the_users_folder(workdir):
    alice, bob = make("sql", "alice"), make("sql", "bobby")
    alice.execute("create database shop; use shop; make t (a INT); include t (1)")
    msg = alice.execute("export shop as backup in csv")
    assert str(workdir / "Downloads" / "alice" / "backup.csv") in msg
    assert (workdir / "Downloads" / "alice" / "backup.csv").exists()
    bob.execute("create database mine; use mine")
    assert "was not found" in bob.execute("import backup.csv")                       # alice's file
    (workdir / "leak.csv").write_text("a\n1\n")                                      # a file in the project root
    assert "was not found" in bob.execute("import leak.csv")
    assert "Imported" in Session("sql").execute("create database z; use z; import leak.csv")   # old behaviour
    (workdir / "Downloads" / "bobby").mkdir(parents=True)
    (workdir / "Downloads" / "bobby" / "ok.csv").write_text("a\n1\n")
    assert "Imported" in bob.execute("import ok.csv")


def test_old_style_sessions_still_use_the_current_folder(workdir):
    s = Session("sql")
    s.execute("create database old; use old")
    assert (workdir / "old.json").exists()


# ---- roles --------------------------------------------------------------------------------
@pytest.fixture
def shop_owner(workdir):
    owner = make("sql", "alice")
    owner.execute("create database shop; use shop; make t (id INT PRIMARY KEY, n TEXT); include t (1, 'a'); index t (n)")
    return owner


def viewer_of(username="alice"):
    v = make("sql", username, "viewer")
    v.execute("use shop")
    return v


def test_viewer_can_read(shop_owner):
    v = viewer_of()
    assert "a" in v.execute("select * from t")
    assert "t" in v.execute("show tables")
    assert "PRIMARY KEY" in v.execute("describe t")
    assert "INDEX LOOKUP" in v.execute("explain select * from t where id = 1")
    assert "n" in v.execute("show indexes t")
    assert "successfully exported" in v.execute("export shop as v in json")
    assert "Exited" in v.execute("exit shop")


@pytest.mark.parametrize("cmd,word", [
    ("make u (a INT)", "MAKE"), ("include t (2, 'b')", "INCLUDE"), ("update t set n = 'z' where id = 1", "UPDATE"),
    ("exclude from t where id = 1", "EXCLUDE"), ("exclude t", "EXCLUDE"), ("index t (id)", "CREATE INDEX"),
    ("unindex t (n)", "DROP INDEX"), ("begin", "BEGIN"), ("import x.csv", "IMPORT"),
    ("create database other", "CREATE DB"), ("remove shop", "REMOVE DB"),
])
def test_viewer_cannot_change_anything(shop_owner, cmd, word):
    v = viewer_of()
    out = v.execute(cmd)
    assert "read-only" in out and word in out, out
    assert v.execute("select id from t").count("| 1 ") == 1 and "| 2 " not in v.execute("select id from t")


def test_viewer_changes_leave_the_file_untouched(shop_owner, workdir):
    before = (workdir / "data" / "alice" / "shop.json").read_bytes()
    v = viewer_of()
    for cmd in ("include t (9, 'x')", "exclude from t where id = 1", "make q (a INT)", "remove shop"):
        v.execute(cmd)
    assert (workdir / "data" / "alice" / "shop.json").read_bytes() == before


def test_demoting_a_user_mid_session_blocks_writes_at_once(shop_owner):
    assert "1 record" in shop_owner.execute("include t (2, 'b')")
    shop_owner.role = "viewer"                       # what the console does when the admin changes the role
    assert "read-only" in shop_owner.execute("include t (3, 'c')")
    shop_owner.role = "user"
    assert "1 record" in shop_owner.execute("include t (3, 'c')")


def test_viewer_in_nosql_mode(workdir):
    owner = make("nosql", "alice")
    owner.execute("create database n; use n; make u; include u [{a: 1}]")
    v = make("nosql", "alice", "viewer")
    v.execute("use n")
    assert '"a": 1' in v.execute("select * from u")
    assert "contains 1 record" in v.execute("count u")
    for cmd in ("include u [{a: 2}]", "delete from u where a = 1", "update u set a = 5 where a = 1", "make w"):
        assert "read-only" in v.execute(cmd), cmd


def test_admin_and_user_roles_can_write_their_own_data(workdir):
    for role in ("user", "admin", None):
        s = make("sql", "alice", role) if role else Session("sql")
        s.execute("create database d; use d")
        assert "created" in s.execute("make t (a INT)") or "already" in s.execute("make t (a INT)")
        assert "1 record" in s.execute("include t (1)")


def test_unknown_role_gets_nothing(workdir):
    s = make("sql", "alice", "hacker")
    assert "unknown role" in s.execute("create database d")
    assert "unknown role" in s.execute("show databases")


def test_permission_table_is_consistent():
    assert permissions.ROLES == ("admin", "user", "viewer")
    for kind in permissions.READ_ONLY_COMMANDS:
        permissions.check("viewer", kind)
