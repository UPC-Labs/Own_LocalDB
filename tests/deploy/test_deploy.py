import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("sqlalchemy")
pytest.importorskip("bcrypt")

from xdb import deploy  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for k in ("XDB_SECRET_KEY", "XDB_HOME", "XDB_ALLOW_REGISTER", "XDB_ENV", "PORT", "XDB_PORT", "XDB_TOKEN_MINUTES"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def local(workdir):
    """A local setup like the developer's computer: account 'ram' with a SQL db, a NoSQL db, and two keys."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from xdb import Session
    from xdb.server import apikeys, models, security, users
    models.engine = create_engine(f"sqlite:///{workdir}/users.db", connect_args={"check_same_thread": False})
    models.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=models.engine)
    models.init_db()
    monkey_guard = security.LoginGuard()
    security.login_guard = monkey_guard
    db = models.SessionLocal()
    users.create_user(db, "ram", "password123")
    users.create_user(db, "mani", "password123")
    s = Session.for_user("sql", "ram")
    s.execute("create database shop; use shop")
    s.execute("make items (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT)")
    s.execute("include items (name) values ('pen'), ('book')")
    n = Session.for_user("nosql", "ram")
    n.execute("create database blog; use blog; make posts")
    n.execute('include posts [{"title": "hello"}]')
    Session.for_user("sql", "mani").execute("create database secret")
    _, wkey = apikeys.create_key(db, "ram", "app", "shop", "write")
    _, rkey = apikeys.create_key(db, "ram", "site", "shop", "read")
    _, bkey = apikeys.create_key(db, "ram", "blogkey", "blog", "read")
    rec, revoked = apikeys.create_key(db, "ram", "old", "shop", "write")
    apikeys.revoke(db, "ram", rec.id)
    db.close()
    return {"w": wkey, "r": rkey, "b": bkey, "revoked": revoked, "dir": workdir}


def bundle(local, **kw):
    return deploy.build_bundle("ram", out=str(local["dir"] / "golive"), **kw)


# ---- bundle contents ---------------------------------------------------------------------------------------------
def test_bundle_layout(local):
    r = bundle(local, domain="api.example.com", origins="https://myapp.com/, http://localhost:5173")
    out = local["dir"] / "golive"
    for f in ["Dockerfile", "docker-compose.yml", "Caddyfile", ".env", ".gitignore", ".dockerignore", "README-DEPLOY.md",
              "docker-entrypoint.sh", "requirements-server.txt", "xdb/server/app.py", "static/ui.html",
              "state/users.db", "state/data/ram/shop.json", "state/data/ram/blog.json"]:
        assert (out / f).exists(), f
    assert not list(out.rglob("__pycache__")) and not (out / "xdb" / "deploy.py.bak").exists()
    assert r["databases"] == ["blog", "shop"] and r["account"] == "ram"
    assert not (out / "state" / "data" / "mani").exists()                     # nobody else's data
    assert not any("secret" in p.name for p in (out / "state" / "data").rglob("*.json"))


def test_env_file(local):
    bundle(local, domain="api.example.com", origins="https://myapp.com/, http://localhost:5173")
    env = dict(l.split("=", 1) for l in (local["dir"] / "golive" / ".env").read_text().splitlines() if "=" in l and not l.startswith("#"))
    assert len(env["XDB_SECRET_KEY"]) == 64 and env["XDB_ALLOW_REGISTER"] == "false" and env["XDB_ENV"] == "production"
    assert env["XDB_CORS_ORIGINS"] == "https://myapp.com,http://localhost:5173" and env["XDB_DOMAIN"] == "api.example.com"
    first = env["XDB_SECRET_KEY"]
    bundle(local, force=True)
    again = (local["dir"] / "golive" / ".env").read_text()
    assert first not in again                                                  # a fresh secret each time, never reused
    if os.name == "posix":
        assert oct((local["dir"] / "golive" / ".env").stat().st_mode & 0o777) == "0o600"


def test_secret_not_copied_anywhere_else(local):
    (local["dir"] / ".xdb_secret").write_text("local-secret-" + "x" * 40)
    bundle(local)
    for p in (local["dir"] / "golive").rglob("*"):
        if p.is_file() and p.suffix not in (".db",):
            assert "local-secret-" not in p.read_text(errors="ignore"), p


def test_only_owner_account_and_active_keys_for_included_dbs(local):
    bundle(local, names=["shop"])
    con = sqlite3.connect(local["dir"] / "golive" / "state" / "users.db")
    assert con.execute("select username, role from users").fetchall() == [("ram", "admin")]
    keys = con.execute("select name, database, access, revoked from api_keys order by id").fetchall()
    assert keys == [("app", "shop", "write", 0), ("site", "shop", "read", 0)]      # not the revoked one, not the blog key
    raw = open(local["dir"] / "golive" / "state" / "users.db", "rb").read()
    assert local["w"].encode() not in raw and b"password123" not in raw          # hashes only


def test_no_keys_option_and_warnings(local):
    r = bundle(local)
    assert any("WRITE access" in w for w in r["warnings"])
    r = bundle(local, with_keys=False, force=True)
    assert r["keys"] == []
    con = sqlite3.connect(local["dir"] / "golive" / "state" / "users.db")
    assert con.execute("select count(*) from api_keys").fetchone()[0] == 0


def test_refuses_bad_input(local):
    with pytest.raises(Exception, match="no account"):
        deploy.build_bundle("ghost", out=str(local["dir"] / "x"))
    with pytest.raises(Exception, match="no databases"):
        from xdb.server import models, users
        db = models.SessionLocal(); users.create_user(db, "newbie", "password123"); db.close()
        deploy.build_bundle("newbie", out=str(local["dir"] / "x"))
    with pytest.raises(Exception, match="not found"):
        bundle(local, names=["nope"])
    with pytest.raises(Exception, match="domain"):
        bundle(local, domain="https://x.com/path")
    bundle(local)
    with pytest.raises(Exception, match="already exists"):
        bundle(local)
    bundle(local, force=True)


def test_refuses_damaged_database(local):
    (local["dir"] / "data" / "ram" / "shop.json").write_text("{broken")
    with pytest.raises(Exception, match="corrupted"):
        bundle(local)
    assert not (local["dir"] / "golive").exists()


def test_compose_files_are_valid_yaml(local):
    yaml = pytest.importorskip("yaml")
    bundle(local, domain="api.example.com")
    c = yaml.safe_load((local["dir"] / "golive" / "docker-compose.yml").read_text())
    assert set(c["services"]) == {"xdb", "caddy"} and "ports" not in c["services"]["xdb"]
    bundle(local, force=True)
    c = yaml.safe_load((local["dir"] / "golive" / "docker-compose.yml").read_text())
    assert set(c["services"]) == {"xdb"} and c["services"]["xdb"]["ports"] == ["8000:8000"]
    assert not (local["dir"] / "golive" / "Caddyfile").exists()


def test_guide_is_filled_in(local):
    bundle(local, domain="api.example.com", origins="https://myapp.com")
    g = (local["dir"] / "golive" / "README-DEPLOY.md").read_text()
    assert "https://api.example.com/health" in g and "new-key ram DATABASE" in g and "{" not in g.replace('{"status":"ok"}', "")
    assert "2 project key(s)" in g or "3 project key(s)" in g
    bundle(local, force=True)
    g = (local["dir"] / "golive" / "README-DEPLOY.md").read_text()
    assert "It is empty right now" in g and "http://YOUR_SERVER_IP:8000" in g


def test_search_index_with_ollama_warns(local):
    side = local["dir"] / "data" / "ram" / "shop.vectors"
    side.write_text(json.dumps({"version": 1, "indexes": {"items.name": {"model": "ollama:nomic-embed-text", "dim": 1, "rows": {}}}}))
    r = bundle(local)
    assert any("Ollama" in w for w in r["warnings"])
    assert (local["dir"] / "golive" / "state" / "data" / "ram" / "shop.vectors").exists()


def test_exports(local):
    r = bundle(local, with_exports=True)
    out = local["dir"] / "golive" / "exports"
    assert (out / "shop" / "shop_postgres.sql").exists() and (out / "shop" / "shop_mysql.sql").exists()
    assert (out / "shop" / "shop_sqlite.sql").exists() and (out / "shop" / "shop_csv.csv").exists() or list((out / "shop").glob("*.csv"))
    assert list((out / "blog").glob("*.js")) and "CREATE TABLE" in (out / "shop" / "shop_postgres.sql").read_text().upper()
    assert len(r["exports"]) == 6


def test_cli(local, capsys):
    assert deploy.main(["bundle", "ram", "--out", str(local["dir"] / "g2"), "--db", "shop"]) == 0
    out = capsys.readouterr().out
    assert "Bundle ready" in out and "WARNING" in out and "CORS_ORIGINS is empty" in out
    assert deploy.main(["bundle", "ghost", "--out", str(local["dir"] / "g3")]) == 1


# ---- backup ----------------------------------------------------------------------------------------------------------
def test_backup_and_restore(local):
    zpath = local["dir"] / "b" / "backup.zip"
    count, has_users = deploy.make_backup(str(zpath))
    assert count >= 3 and has_users
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        assert "users.db" in names and "data/ram/shop.json" in names and "BACKUP-INFO.txt" in names
        assert not any(n.endswith(".tmp") for n in names)
        restored = local["dir"] / "restored"
        z.extractall(restored)
    assert sqlite3.connect(restored / "users.db").execute("select count(*) from users").fetchone()[0] == 2
    assert json.loads((restored / "data" / "ram" / "shop.json").read_text())["items"]["data"][0][1] == "pen"
    assert not list((local["dir"] / "b").glob("*.tmp"))


# ---- XDB_HOME and server switches -----------------------------------------------------------------------------------------
def test_xdb_home_moves_all_state(workdir, monkeypatch):
    from xdb import Session, paths
    home = workdir / "state"
    monkeypatch.setenv("XDB_HOME", str(home))
    s = Session.for_user("sql", "Ram")
    assert s.data_dir == str(home / "data" / "ram") and s.files_dir() == str(home / "Downloads" / "ram")
    assert paths.users_db_path() == str(home / "users.db") and paths.secret_file() == str(home / ".xdb_secret")
    s.execute("create database d")
    assert (home / "data" / "ram" / "d.json").exists() and not (workdir / "data").exists()


def test_default_paths_unchanged(workdir):
    from xdb import Session
    s = Session.for_user("sql", "ram")
    assert s.data_dir == str(workdir / "data" / "ram")


# ---- the real thing: run the BUNDLED server like Docker would ---------------------------------------------------------------
def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def http(method, url, body=None, headers=None):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def test_bundled_server_runs_with_same_password_and_keys(local, tmp_path):
    bundle(local, origins="https://myapp.com")
    out = local["dir"] / "golive"
    state = tmp_path / "volume"                                     # like the Docker volume: seeded from state/ once
    import shutil
    shutil.copytree(out / "state", state)
    port = free_port()
    env = {k: v for k, v in os.environ.items() if not k.startswith("XDB_")}
    env.update(PYTHONPATH=str(out), XDB_HOME=str(state), XDB_ENV="production", XDB_ALLOW_REGISTER="false", PORT=str(port),
               XDB_SECRET_KEY="s" * 40, XDB_CORS_ORIGINS="https://myapp.com", XDB_HOST="127.0.0.1", PYTHONIOENCODING="utf-8")
    proc = subprocess.Popen([sys.executable, "-I", "-m", "xdb.server"] if False else [sys.executable, "-m", "xdb.server"],
                            cwd=out, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(base + "/health", timeout=1)
                break
            except Exception:
                time.sleep(0.25)
        else:
            proc.terminate()
            pytest.fail("bundled server did not start:\n" + proc.stdout.read().decode(errors="ignore"))
        assert http("GET", base + "/health") == (200, {"status": "ok"})
        assert http("GET", base + "/docs")[0] == 404 and http("GET", base + "/openapi.json")[0] == 404
        status, body = http("POST", base + "/register", {"username": "stranger", "password": "password123"})
        assert status == 403 and "closed" in body["detail"]
        status, body = http("POST", base + "/login", {"username": "ram", "password": "password123"})
        assert status == 200 and body["role"] == "admin"                       # same password, hash was copied
        tok = {"Authorization": "Bearer " + body["token"]}
        assert http("POST", base + "/login", {"username": "mani", "password": "password123"})[0] == 401   # others are not on this server
        assert [d["name"] for d in http("GET", base + "/api/databases", headers=tok)[1]] == ["blog", "shop"]
        status, rows = http("GET", base + "/api/db/shop/tables/items/rows", headers={"X-API-Key": local["w"]})
        assert status == 200 and [r["name"] for r in rows["rows"]] == ["pen", "book"]     # the SAME key still works
        assert http("POST", base + "/api/db/shop/tables/items/rows", {"values": {"name": "ink"}}, {"X-API-Key": local["r"]})[0] == 403
        assert http("GET", base + "/api/db/shop/tables/items/rows", headers={"X-API-Key": local["revoked"]})[0] == 401
        assert http("GET", base + "/api/db/shop/tables/items/rows", headers={"X-API-Key": local["b"]})[0] == 403   # blog key, shop db
        assert http("POST", base + "/api/db/shop/tables/items/rows", {"values": {"name": "ink"}}, {"X-API-Key": local["w"]})[0] == 201
        # CORS: only the configured site
        req = urllib.request.Request(base + "/api/databases", method="OPTIONS",
                                     headers={"Origin": "https://myapp.com", "Access-Control-Request-Method": "GET"})
        assert urllib.request.urlopen(req).headers["access-control-allow-origin"] == "https://myapp.com"
        req = urllib.request.Request(base + "/api/databases", method="OPTIONS",
                                     headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
        try:
            headers = urllib.request.urlopen(req).headers
        except urllib.error.HTTPError as e:           # a refused origin gets a 400 and no allow header
            headers = e.headers
        assert "access-control-allow-origin" not in headers
        with urllib.request.urlopen(base + "/ui", timeout=10) as r:
            assert r.status == 200 and b"Own_LocalDB" in r.read()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    # all state stayed in the volume folder; the bundle itself is untouched
    assert (state / "data" / "ram" / "shop.json").exists() and not (out / "data").exists() and not (out / "users.db").exists()
    assert "ink" in (state / "data" / "ram" / "shop.json").read_text()


def test_admin_add_user_cli(local, monkeypatch, capsys):
    from xdb import admin
    answers = iter(["longpassword1", "longpassword1"])
    monkeypatch.setattr(admin.getpass, "getpass", lambda prompt="": next(answers))
    assert admin.main(["add-user", "newperson", "viewer"]) == 0
    assert "newperson" in capsys.readouterr().out
    answers = iter(["longpassword1", "different"])
    assert admin.main(["add-user", "other"]) == 1
    answers = iter(["short", "short"])
    assert admin.main(["add-user", "other"]) == 1


# ---- the container entrypoint (run with plain sh, no Docker needed) ----------------------------------------------------
@pytest.mark.skipif(os.name != "posix", reason="needs sh")
def test_entrypoint_seeds_once(tmp_path):
    seed, volume = tmp_path / "seed", tmp_path / "vol"
    (seed / "data").mkdir(parents=True)
    (seed / "users.db").write_text("seed-users")
    (seed / "data" / "x.json").write_text("{}")
    volume.mkdir()
    script = tmp_path / "entry.sh"
    script.write_text(deploy.ENTRYPOINT.replace("/seed/", str(seed) + "/"))
    env = dict(os.environ, XDB_HOME=str(volume))
    assert subprocess.run(["sh", "-n", str(script)]).returncode == 0
    r = subprocess.run(["sh", str(script), "echo", "started"], env=env, capture_output=True, text=True)
    assert r.returncode == 0 and "started" in r.stdout and (volume / "data" / "x.json").exists()
    (volume / "users.db").write_text("changed-by-server")            # the server has been running and changed things
    (volume / "data" / "x.json").write_text('{"edited": 1}')
    subprocess.run(["sh", str(script), "true"], env=env, check=True)
    assert (volume / "users.db").read_text() == "changed-by-server" and "edited" in (volume / "data" / "x.json").read_text()


def test_dockerfile_matches_the_bundle(local):
    bundle(local)
    out = local["dir"] / "golive"
    d = (out / "Dockerfile").read_text()
    for needed in ("COPY requirements-server.txt", "COPY xdb ./xdb", "COPY static ./static", "COPY state /seed", "COPY docker-entrypoint.sh",
                   "python\", \"-m\", \"xdb.server", "XDB_HOME=/var/lib/xdb", "XDB_ALLOW_REGISTER=false"):
        assert needed in d, needed
    # every file the Dockerfile copies really exists in the bundle
    for name in ("requirements-server.txt", "xdb", "static", "state", "docker-entrypoint.sh"):
        assert (out / name).exists(), name
    assert "\r" not in (out / "docker-entrypoint.sh").read_text()       # CRLF would break the script inside Linux
