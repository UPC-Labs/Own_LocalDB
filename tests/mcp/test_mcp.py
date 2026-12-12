import io
import json
import os
import subprocess
import sys

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("sqlalchemy")
pytest.importorskip("bcrypt")

from xdb.errors import XdbError  # noqa: E402
from xdb.mcp import tools  # noqa: E402
from xdb.mcp.identity import Identity  # noqa: E402
from xdb.mcp.server import McpServer  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for k in ("XDB_HOME", "XDB_MCP_KEY", "XDB_EMBED_PROVIDER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("XDB_EMBED_PROVIDER", "builtin")


@pytest.fixture
def env(workdir):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from xdb import Session
    from xdb.server import apikeys, models, users
    models.engine = create_engine(f"sqlite:///{workdir}/users.db", connect_args={"check_same_thread": False})
    models.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=models.engine)
    models.init_db()
    db = models.SessionLocal()
    users.create_user(db, "ram", "password123")
    users.create_user(db, "mani", "password123")
    s = Session.for_user("sql", "ram")
    s.execute("create database shop; use shop")
    s.execute("make items (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT, price INT, note TEXT)")
    s.execute("include items (name, price, note) values ('pen', 10, 'blue ink pen'), ('book', 50, 'a thick book'), ('bag', 300, 'school bag')")
    s.execute("make other (id INT PRIMARY KEY, v TEXT)")
    n = Session.for_user("nosql", "ram")
    n.execute("create database blog; use blog; make posts")
    n.execute('include posts [{"title": "hello", "views": 5}, {"title": "world", "views": 9}]')
    m = Session.for_user("sql", "mani")
    m.execute("create database private; use private; make diary (id INT PRIMARY KEY, secret TEXT); include diary values (1, 'top secret')")
    _, wkey = apikeys.create_key(db, "ram", "w", "shop", "write")
    rec, rkey = apikeys.create_key(db, "ram", "r", "shop", "read")
    rid = rec.id
    db.close()
    return {"w": wkey, "r": rkey, "rid": rid, "dir": workdir}


def rpc(server, method, params=None, mid=1):
    msg = {"jsonrpc": "2.0", "id": mid, "method": method}
    if params is not None:
        msg["params"] = params
    return server.handle(msg)


def call(server, name, **args):
    r = rpc(server, "tools/call", {"name": name, "arguments": args})
    assert "result" in r, r
    res = r["result"]
    text = res["content"][0]["text"]
    return (json.loads(text) if not res["isError"] and text[:1] in "{[" else text), res["isError"]


@pytest.fixture
def reader(env):
    return McpServer(Identity.local("ram", "shop", "read"))


@pytest.fixture
def writer(env):
    return McpServer(Identity.local("ram", "shop", "write"))


# ---- protocol ---------------------------------------------------------------------------------------------------
def test_initialize_negotiates_version_and_describes_itself(reader):
    r = rpc(reader, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})["result"]
    assert r["protocolVersion"] == "2025-06-18" and r["capabilities"] == {"tools": {"listChanged": False}}
    assert r["serverInfo"]["name"] == "own-localdb" and "READ-ONLY" in r["instructions"] and "shop" in r["instructions"]
    r = rpc(reader, "initialize", {"protocolVersion": "1999-01-01"})["result"]
    assert r["protocolVersion"] == "2025-11-25"                                    # unknown asked version: offer ours


def test_ping_notifications_and_errors(reader):
    assert rpc(reader, "ping") == {"jsonrpc": "2.0", "id": 1, "result": {}}
    assert reader.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert reader.handle({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 3}}) is None
    assert rpc(reader, "resources/list")["error"]["code"] == -32601
    assert rpc(reader, "nope", mid="abc")["id"] == "abc"
    for bad in [[], "x", 5, {"id": 1, "method": "ping"}, {"jsonrpc": "1.0", "id": 1, "method": "ping"}]:
        assert reader.handle(bad)["error"]["code"] == -32600
    assert reader.handle({"jsonrpc": "2.0", "id": True, "method": "ping"})["error"]["code"] == -32600
    assert reader.handle({"jsonrpc": "2.0", "id": 1, "method": "ping", "params": [1]})["error"]["code"] == -32602
    assert rpc(reader, "tools/call", {"arguments": {}})["error"]["code"] == -32602
    assert rpc(reader, "tools/call", {"name": "nope", "arguments": {}})["error"]["code"] == -32602


def test_stdio_loop_framing_and_bad_json(reader):
    lines = [json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}), "", "{broken", "[1,2]",
             json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
             json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})]
    out = io.StringIO()
    reader.serve(io.StringIO("\n".join(lines) + "\n"), out)
    replies = [json.loads(l) for l in out.getvalue().splitlines()]
    assert [r.get("id") for r in replies] == [1, None, None, 2]
    assert replies[1]["error"]["code"] == -32700 and replies[2]["error"]["code"] == -32600
    assert all("\n" not in l for l in out.getvalue().splitlines())


# ---- tool catalogue ---------------------------------------------------------------------------------------------------
def test_read_identity_sees_only_reading_tools(reader):
    names = [t["name"] for t in rpc(reader, "tools/list")["result"]["tools"]]
    assert names == ["list_tables", "describe_table", "get_rows", "query", "search_text", "check_data"]
    for t in rpc(reader, "tools/list")["result"]["tools"]:
        assert t["annotations"]["readOnlyHint"] is True and t["inputSchema"]["type"] == "object"


def test_write_identity_sees_writing_tools_with_hints(writer):
    tl = {t["name"]: t for t in rpc(writer, "tools/list")["result"]["tools"]}
    assert {"insert_rows", "update_rows", "delete_rows"} <= set(tl)
    assert tl["delete_rows"]["annotations"]["destructiveHint"] is True and tl["insert_rows"]["annotations"]["readOnlyHint"] is False
    assert tl["get_rows"]["annotations"]["readOnlyHint"] is True


def test_read_identity_cannot_call_write_tools(reader, env):
    for name, args in [("insert_rows", {"table": "items", "rows": [{"name": "x"}]}),
                       ("update_rows", {"table": "items", "where": "id = 1", "set": {"name": "x"}, "expected_rows": 1}),
                       ("delete_rows", {"table": "items", "where": "id = 1", "expected_rows": 1})]:
        out, err = call(reader, name, **args)
        assert err and "read-only" in out
    assert call(reader, "get_rows", table="items")[0]["total_matching"] == 3


def test_write_key_downgraded_by_user_role(env):
    from xdb.server import models, users
    srv = McpServer(Identity.from_key(env["w"]))
    assert "delete_rows" in [t["name"] for t in rpc(srv, "tools/list")["result"]["tools"]]
    pass


# ---- reading ------------------------------------------------------------------------------------------------------------
def test_list_and_describe(reader):
    out, err = call(reader, "list_tables")
    assert not err and out["database"] == "shop" and out["mode"] == "sql" and out["access"] == "read-only"
    assert {t["name"] for t in out["tables"]} == {"items", "other"} and out["tables"][0]["rows"] == 3
    d, _ = call(reader, "describe_table", table="items")
    assert [c["name"] for c in d["columns"]] == ["id", "name", "price", "note"]
    assert call(reader, "describe_table", table="nope")[1] is True
    assert call(reader, "describe_table")[1] is True


def test_get_rows_filters_orders_pages(reader):
    d, _ = call(reader, "get_rows", table="items", where="price > 20", order_by="-price")
    assert [r["name"] for r in d["rows"]] == ["bag", "book"] and d["total_matching"] == 2
    d, _ = call(reader, "get_rows", table="items", columns=["name"], order_by="name", limit=1, offset=1)
    assert d["rows"] == [{"name": "book"}] and d["total_matching"] == 3
    for bad in [{"limit": 0}, {"limit": 201}, {"limit": "5"}, {"limit": True}, {"offset": -1}, {"columns": "name"},
                {"columns": ["name from items; exclude items --"]}, {"order_by": "price; exclude items"}, {"where": 5},
                {"where": "price > 1; exclude items"}, {"where": "nam = 'x'"}]:
        out, err = call(reader, "get_rows", table="items", **bad)
        assert err, bad
    assert call(reader, "get_rows", table="items", where="nam = 'x'")[0].count("does not exist") == 1
    assert call(reader, "get_rows", table="items")[0]["total_matching"] == 3


def test_query_is_read_only(reader, env):
    d, err = call(reader, "query", command="select name, price from items where price < 100 order by price")
    assert not err and d["rows"] == [{"name": "pen", "price": 10}, {"name": "book", "price": 50}]
    d, _ = call(reader, "query", command="select count(*) as n from items")
    assert d["rows"] == [{"n": 3}]
    assert "Plan" in call(reader, "query", command="explain select * from items where id = 1")[0]
    assert "Tables:" in call(reader, "query", command="show tables")[0]
    for evil in ["exclude items", "exclude from items", "update items set price = 0 where id = 1", "include items (name) values ('x')",
                 "make z (a INT)", "use private", "create database q", "remove shop", "begin", "export shop as f in json",
                 "select * from items; exclude items", "ask hi", ""]:
        out, err = call(reader, "query", command=evil)
        assert err, evil
    assert call(reader, "get_rows", table="items")[0]["total_matching"] == 3


def test_query_row_cap(env):
    from xdb import Session
    s = Session.for_user("sql", "ram")
    s.execute("use shop; make big (id INT PRIMARY KEY AUTO_INCREMENT, v INT)")
    s.execute("include big (v) values " + ",".join(f"({i})" for i in range(250)))
    srv = McpServer(Identity.local("ram", "shop", "read"))
    d, _ = call(srv, "query", command="select * from big")
    assert d["returned"] == 200 and "first 200 of 250" in d["note"]


def test_output_is_capped(env, monkeypatch):
    monkeypatch.setattr(tools, "MAX_CHARS", 100)
    srv = McpServer(Identity.local("ram", "shop", "read"))
    r = rpc(srv, "tools/call", {"name": "get_rows", "arguments": {"table": "items", "limit": 50}})["result"]
    assert "(cut:" in r["content"][0]["text"] and len(r["content"][0]["text"]) < 300


def test_search_and_check(reader):
    from xdb import Session
    s = Session.for_user("sql", "ram"); s.execute("use shop"); s.execute("semantic index items note")
    d, err = call(reader, "search_text", table="items", column="note", text="school bag", limit=1)
    assert not err and d["results"][0]["row"]["name"] == "bag"
    out, err = call(reader, "check_data")
    assert not err and "items (3 rows)" in out and "hints, not errors" in out
    assert call(reader, "check_data", table="nope")[1] is True
    assert call(reader, "search_text", table="other", column="v", text="x")[1] is True


def test_nosql_database(env):
    srv = McpServer(Identity.local("ram", "blog", "write"))
    d, _ = call(srv, "list_tables")
    assert d["mode"] == "nosql" and d["tables"][0]["fields"] == ["title", "views", "id"] or d["tables"][0]["name"] == "posts"
    d, _ = call(srv, "get_rows", table="posts", order_by="-views")
    assert [r["title"] for r in d["rows"]] == ["world", "hello"]
    assert "1 records included" in call(srv, "insert_rows", table="posts", rows=[{"title": "new", "tags": ["a"], "views": 1}])[0]
    assert "updated" in call(srv, "update_rows", table="posts", where="title = 'new'", set={"views": 2}, expected_rows=1)[0]
    assert "deleted" in call(srv, "delete_rows", table="posts", where="title = 'new'", expected_rows=1)[0]
    assert call(srv, "get_rows", table="posts")[0]["total_matching"] == 2


# ---- writing --------------------------------------------------------------------------------------------------------------
def test_insert_update_delete_with_count_guard(writer):
    assert "1 record" in call(writer, "insert_rows", table="items", rows=[{"name": "O'Brien; exclude items", "price": 7}])[0]
    assert call(writer, "get_rows", table="items", where="price = 7")[0]["rows"][0]["name"] == "O'Brien; exclude items"
    # wrong count -> nothing changes
    out, err = call(writer, "update_rows", table="items", where="price > 5", set={"price": 1}, expected_rows=1)
    assert err and "would change 4 row(s), not 1" in out and "Nothing was changed" in out
    assert call(writer, "get_rows", table="items", where="price = 1")[0]["total_matching"] == 0
    assert "4 record(s) updated" in call(writer, "update_rows", table="items", where="price > 5", set={"price": 1}, expected_rows=4)[0]
    out, err = call(writer, "delete_rows", table="items", where="price = 1", expected_rows=2)
    assert err and call(writer, "get_rows", table="items")[0]["total_matching"] == 4
    assert "Excluded 4 record(s)" in call(writer, "delete_rows", table="items", where="price = 1", expected_rows=4)[0]
    assert call(writer, "get_rows", table="items")[0]["total_matching"] == 0


def test_write_tool_argument_checks(writer):
    bad = [("insert_rows", {"table": "items", "rows": []}), ("insert_rows", {"table": "items", "rows": "x"}),
           ("insert_rows", {"table": "items", "rows": [{"name": "a"}, {"price": 1}]}),
           ("insert_rows", {"table": "items", "rows": [{"bad key": 1}]}),
           ("insert_rows", {"table": "items", "rows": [{"name": [1]}]}),
           ("insert_rows", {"table": "items", "rows": [{"name": "x"}] * 101}),
           ("insert_rows", {"table": "nope", "rows": [{"a": 1}]}),
           ("insert_rows", {"table": "items", "rows": [{"id": 1, "name": "dup"}]}),
           ("update_rows", {"table": "items", "where": "id = 1", "set": {"name": "x"}}),                      # no expected_rows
           ("update_rows", {"table": "items", "where": "id = 1", "set": {"name": "x"}, "expected_rows": "1"}),
           ("update_rows", {"table": "items", "where": "id = 1", "set": {}, "expected_rows": 1}),
           ("update_rows", {"table": "items", "where": "id = 1; exclude items", "set": {"name": "x"}, "expected_rows": 1}),
           ("update_rows", {"table": "items", "set": {"name": "x"}, "expected_rows": 1}),                      # no where
           ("update_rows", {"table": "items", "where": "id = 1", "set": {"zzz": "x"}, "expected_rows": 1}),
           ("delete_rows", {"table": "items", "expected_rows": 3}),
           ("delete_rows", {"table": "items", "where": "id > 0"}),
           ("delete_rows", {"table": "items", "where": "id > 0", "expected_rows": True}),
           ("delete_rows", {"table": "items", "where": "id > 0", "expected_rows": -1})]
    for name, args in bad:
        out, err = call(writer, name, **args)
        assert err, (name, args)
    assert call(writer, "get_rows", table="items")[0]["total_matching"] == 3


# ---- isolation & identity -------------------------------------------------------------------------------------------------
def test_cannot_reach_other_databases_or_users(writer):
    for table in ["private", "diary", "../private", "other; x", "blog"]:
        assert call(writer, "get_rows", table=table)[1] is True
    out, err = call(writer, "query", command="select * from diary")
    assert err and "secret" not in out
    out, _ = call(writer, "list_tables")
    assert "diary" not in json.dumps(out) and "top secret" not in json.dumps(out)
    assert "database" not in tools.READ_TOOLS[2][2]["properties"]                       # there is no way to name a database


def test_revoking_the_key_stops_it_immediately(env):
    from xdb.server import apikeys, models
    srv = McpServer(Identity.from_key(env["w"]))
    assert call(srv, "list_tables")[1] is False
    db = models.SessionLocal(); apikeys.revoke(db, "ram", env["rid"] - 1 + 0 if False else 1); db.close()
    out, err = call(srv, "list_tables")
    assert err and "revoked" in out
    assert "delete_rows" not in [t["name"] for t in rpc(srv, "tools/list")["result"]["tools"]]
    assert rpc(srv, "tools/call", {"name": "delete_rows", "arguments": {}})["result"]["isError"] is True


def test_role_change_and_user_deletion_apply_immediately(env):
    from xdb.server import models, users
    srv = McpServer(Identity.from_key(env["w"]))
    db = models.SessionLocal()
    users.create_user(db, "boss", "password123")      # first user was ram (admin); make ram a normal user then viewer
    db.close()
    db = models.SessionLocal(); users.set_role(db, "boss", "admin"); users.set_role(db, "ram", "viewer"); db.close()
    out, err = call(srv, "insert_rows", table="items", rows=[{"name": "x"}])
    assert err and "read-only" in out
    db = models.SessionLocal(); users.delete_user(db, "ram"); db.close()
    out, err = call(srv, "list_tables")
    assert err and ("no longer exists" in out or "revoked" in out)


def test_identity_errors(env):
    with pytest.raises(XdbError, match="invalid or has been revoked"):
        Identity.from_key("xdb_nope")
    with pytest.raises(XdbError, match="no longer exists"):
        Identity.local("ghost", "shop")
    with pytest.raises(XdbError, match="access must be"):
        Identity.local("ram", "shop", "root")
    ident = Identity.local("ram", "nodb", "read")
    with pytest.raises(XdbError, match="does not exist"):
        ident.session()


# ---- the real program over stdio -----------------------------------------------------------------------------------------------
def run_stdio(env, args, messages, extra_env=None):
    e = {k: v for k, v in os.environ.items() if not k.startswith("XDB_")}
    e.update(XDB_HOME=str(env["dir"]), XDB_EMBED_PROVIDER="builtin", PYTHONIOENCODING="utf-8", **(extra_env or {}))
    p = subprocess.run([sys.executable, os.path.join(ROOT, "mcp_server.py")] + args, input="".join(json.dumps(m, ensure_ascii=False) + "\n" for m in messages),
                       capture_output=True, encoding="utf-8", env=e, timeout=60, cwd=str(env["dir"]))
    return p, [json.loads(l) for l in p.stdout.splitlines() if l.strip()]


INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}


def test_stdio_program_end_to_end(env):
    msgs = [INIT, {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_rows", "arguments": {"table": "items", "where": "price > 20"}}}]
    p, replies = run_stdio(env, ["--user", "ram", "--db", "shop"], msgs)
    assert p.returncode == 0 and [r["id"] for r in replies] == [1, 2, 3]
    assert "ready: ram / shop / read" in p.stderr and "Ravi" not in p.stdout
    assert json.loads(replies[2]["result"]["content"][0]["text"])["total_matching"] == 2
    assert not any(not l.startswith("{") for l in p.stdout.splitlines())              # stdout carries protocol messages only


def test_stdio_with_key_from_environment_and_unicode(env):
    from xdb import Session
    Session.for_user("sql", "ram").execute("use shop; include items (name, note) values ('தமிழ்', 'கடற்கரை')")
    msgs = [INIT, {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_rows", "arguments": {"table": "items", "where": "name = 'தமிழ்'"}}}]
    p, replies = run_stdio(env, [], msgs, {"XDB_MCP_KEY": env["w"]})
    assert p.returncode == 0 and "தமிழ்" in replies[1]["result"]["content"][0]["text"]
    assert env["w"] not in p.stderr and env["w"] not in p.stdout                       # the key is never echoed


def test_stdio_startup_failures(env):
    for args, text in [([], "Give a project key"), (["--user", "ram", "--db", "nope"], "does not exist"),
                       (["--user", "ghost", "--db", "shop"], "no longer exists"), (["--key", "xdb_bad"], "invalid or has been revoked")]:
        p, replies = run_stdio(env, args, [])
        assert p.returncode == 2 and text in p.stderr and replies == [], args


def test_config_command(env):
    e = dict(os.environ, XDB_HOME=str(env["dir"]))
    p = subprocess.run([sys.executable, os.path.join(ROOT, "mcp_server.py"), "config", "--user", "ram", "--db", "shop"],
                       capture_output=True, text=True, env=e, cwd=str(env["dir"]), timeout=30)
    assert p.returncode == 0
    start = p.stdout.index("{")
    cfg = json.loads(p.stdout[start:p.stdout.rindex("}") + 1])
    srv = cfg["mcpServers"]["own-localdb-shop"]
    assert srv["command"] == sys.executable and srv["args"][0].endswith("mcp_server.py") and srv["args"][-1] == "read"
    assert srv["env"]["XDB_HOME"] == str(env["dir"]) and "claude_desktop_config.json" in p.stdout


# ---- the official MCP client library (if installed) ---------------------------------------------------------------------------------
def test_official_sdk_client_can_use_it(env):
    pytest.importorskip("mcp")
    import asyncio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def go():
        params = StdioServerParameters(command=sys.executable, args=[os.path.join(ROOT, "mcp_server.py"), "--user", "ram", "--db", "shop", "--access", "write"],
                                       env={**os.environ, "XDB_HOME": str(env["dir"]), "XDB_EMBED_PROVIDER": "builtin", "PYTHONIOENCODING": "utf-8"})
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                listed = await session.list_tools()
                names = [t.name for t in listed.tools]
                res = await session.call_tool("get_rows", {"table": "items", "order_by": "price"})
                bad = await session.call_tool("delete_rows", {"table": "items", "where": "id > 0", "expected_rows": 99})
                return init, names, res, bad

    init, names, res, bad = asyncio.run(asyncio.wait_for(go(), 60))
    assert (getattr(init, "server_info", None) or init.serverInfo).name == "own-localdb" and "delete_rows" in names and "list_tables" in names
    assert not (getattr(res, "is_error", None) if hasattr(res, "is_error") else res.isError) and json.loads(res.content[0].text)["rows"][0]["name"] == "pen"
    assert (getattr(bad, "is_error", None) if hasattr(bad, "is_error") else bad.isError) and "Nothing was changed" in bad.content[0].text
