import os
import stat
import sys
import time

import jwt
import pytest
from server_helpers import auth, clean_security, client, login, signup  # noqa: F401 (fixtures)

from xdb.server import security, users


# ---- the secret key -----------------------------------------------------------
def test_secret_from_environment(monkeypatch):
    monkeypatch.setenv("XDB_SECRET_KEY", "k" * 40)
    assert security.get_secret() == "k" * 40


def test_short_environment_secret_is_refused(monkeypatch):
    monkeypatch.setenv("XDB_SECRET_KEY", "short")
    with pytest.raises(RuntimeError, match="too short"):
        security.get_secret()


def test_secret_file_is_created_once_and_is_random(workdir):
    key = security.get_secret()
    assert len(key) == 64 and key != "supersecretkey"
    assert (workdir / ".xdb_secret").read_text() == key
    assert security.get_secret() == key
    if sys.platform != "win32":
        assert stat.S_IMODE(os.stat(workdir / ".xdb_secret").st_mode) == 0o600


def test_damaged_secret_file_is_reported(workdir):
    (workdir / ".xdb_secret").write_text("abc")
    with pytest.raises(RuntimeError, match="damaged"):
        security.get_secret()


def test_token_from_another_key_is_rejected(client, monkeypatch):
    signup(client, "alice")
    headers = auth(client, "alice")
    assert client.get("/me", headers=headers).status_code == 200
    monkeypatch.setenv("XDB_SECRET_KEY", "z" * 40)             # the key changed
    assert client.get("/me", headers=headers).status_code == 401


def test_forged_token_is_rejected(client):
    signup(client, "alice")
    forged = jwt.encode({"username": "alice", "role": "admin", "exp": time.time() + 999}, "supersecretkey",
                        algorithm="HS256")
    assert client.get("/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    no_exp = jwt.encode({"username": "alice"}, security.get_secret(), algorithm="HS256")
    assert client.get("/me", headers={"Authorization": f"Bearer {no_exp}"}).status_code == 401


# ---- token expiry ---------------------------------------------------------------
def test_expired_token_is_rejected(client):
    signup(client, "alice")
    old = security.create_token("alice", "admin", minutes=-1)
    r = client.get("/me", headers={"Authorization": f"Bearer {old}"})
    assert r.status_code == 401 and "expired" in r.json()["detail"]


def test_token_lifetime_comes_from_environment(monkeypatch):
    monkeypatch.setenv("XDB_TOKEN_MINUTES", "5")
    claims = security.decode_token(security.create_token("alice", "user"))
    assert 290 <= claims["exp"] - claims["iat"] <= 310
    assert security.token_minutes() == 5
    monkeypatch.setenv("XDB_TOKEN_MINUTES", "garbage")
    assert security.token_minutes() == security.DEFAULT_TOKEN_MINUTES


# ---- accounts -----------------------------------------------------------------------
def test_first_user_is_admin_then_users(client):
    assert "admin" in signup(client, "alice").json()["message"]
    assert signup(client, "bobby").json()["role"] == "user"
    assert login(client, "bobby").json()["role"] == "user"


@pytest.mark.parametrize("name", ["ab", "x" * 33, "../evil", "a/b", "a b", "bob.smith", "tamil_வணக்கம்", ""])
def test_bad_usernames_are_refused(client, name):
    assert signup(client, name).status_code == 400


def test_usernames_ignore_case(client):
    signup(client, "Alice")
    assert signup(client, "alice").status_code == 400
    assert signup(client, "ALICE").status_code == 400
    assert login(client, "aLiCe").status_code == 200


def test_password_rules(client):
    assert signup(client, "alice", "short").status_code == 400
    assert signup(client, "alice", "x" * 73).status_code == 400
    assert signup(client, "alice", "x" * 72).status_code == 201
    assert login(client, "alice", "x" * 80).status_code == 401              # too long to match, never a crash


def test_too_many_wrong_passwords_lock_the_account(client, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(security, "login_guard", security.LoginGuard(clock=lambda: now[0]))
    signup(client, "alice")
    for _ in range(5):
        assert login(client, "alice", "wrongwrong").status_code == 401
    r = login(client, "alice")                                              # even the right password
    assert r.status_code == 429 and "Try again" in r.json()["detail"]
    assert login(client, "someone_else").status_code == 401                 # others are unaffected
    now[0] += 301
    assert login(client, "alice").status_code == 200


def test_unknown_users_are_counted_too(client, monkeypatch):
    monkeypatch.setattr(security, "login_guard", security.LoginGuard(max_failures=3))
    for _ in range(3):
        login(client, "ghost", "whatever123")
    assert login(client, "ghost", "whatever123").status_code == 429


# ---- roles through the API ------------------------------------------------------------
@pytest.fixture
def team(client):
    signup(client, "alice")      # admin
    signup(client, "bobby")
    signup(client, "carol")
    return client


def test_only_admin_can_manage_users(team):
    assert team.get("/admin/users", headers=auth(team, "alice")).json() == [
        {"username": "alice", "role": "admin"}, {"username": "bobby", "role": "user"},
        {"username": "carol", "role": "user"}]
    assert team.get("/admin/users", headers=auth(team, "bobby")).status_code == 403
    assert team.put("/admin/users/carol/role", json={"role": "admin"}, headers=auth(team, "bobby")).status_code == 403
    assert team.delete("/admin/users/carol", headers=auth(team, "bobby")).status_code == 403
    assert team.get("/admin/users").status_code in (401, 403)


def test_role_change_takes_effect_immediately(team):
    bob = auth(team, "bobby")
    assert team.get("/me", headers=bob).json()["role"] == "user"
    r = team.put("/admin/users/bobby/role", json={"role": "viewer"}, headers=auth(team, "alice"))
    assert r.json() == {"username": "bobby", "role": "viewer"}
    assert team.get("/me", headers=bob).json()["role"] == "viewer"          # same old token


def test_role_validation_and_last_admin_protection(team):
    admin = auth(team, "alice")
    assert team.put("/admin/users/bobby/role", json={"role": "superuser"}, headers=admin).status_code == 400
    assert team.put("/admin/users/nobody/role", json={"role": "user"}, headers=admin).status_code == 404
    assert team.put("/admin/users/alice/role", json={"role": "user"}, headers=admin).status_code == 400
    assert team.delete("/admin/users/alice", headers=admin).status_code == 400
    team.put("/admin/users/bobby/role", json={"role": "admin"}, headers=admin)
    assert team.put("/admin/users/alice/role", json={"role": "user"}, headers=admin).status_code == 200


def test_deleted_user_loses_access_at_once(team):
    carol = auth(team, "carol")
    assert team.delete("/admin/users/carol", headers=auth(team, "alice")).status_code == 200
    assert team.get("/me", headers=carol).status_code == 401
    assert login(team, "carol").status_code == 401
    assert team.delete("/admin/users/carol", headers=auth(team, "alice")).status_code == 404


# ---- the local admin tool -----------------------------------------------------------
def test_admin_tool(team, capsys, monkeypatch):
    from xdb import admin
    from xdb.server import models
    monkeypatch.setattr(models, "SessionLocal", models.SessionLocal)
    assert admin.main(["list"]) == 0
    assert "alice" in capsys.readouterr().out
    assert admin.main(["set-role", "carol", "viewer"]) == 0
    assert login(team, "carol").json()["role"] == "viewer"
    assert admin.main(["set-role", "alice", "user"]) == 1                    # last admin
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "brandnewpass1")
    assert admin.main(["passwd", "bobby"]) == 0
    assert login(team, "bobby", "brandnewpass1").status_code == 200
    assert admin.main(["delete", "carol"]) == 0


def test_adopt_legacy_moves_only_database_files(workdir):
    from xdb import Session, admin
    s = Session("sql")
    s.execute("create database shop; use shop; make t (a INT)")
    (workdir / "notes.json").write_text('{"hello": "world"}')
    (workdir / "broken.json").write_text("{nope")
    moved = admin.adopt_legacy("Alice")
    assert moved == ["shop"]
    assert (workdir / "data" / "alice" / "shop.json").exists() and not (workdir / "shop.json").exists()
    assert (workdir / "notes.json").exists() and (workdir / "broken.json").exists()
    alice = Session.for_user("sql", "alice")
    assert "shop" in alice.execute("show databases")


def test_user_rules_functions_directly():
    with pytest.raises(users.UserError):
        users.check_password_rules("short")
