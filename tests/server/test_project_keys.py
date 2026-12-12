import pytest

from server_helpers import auth, client, clean_security, signup  # noqa: F401


@pytest.fixture
def owner(client):
    signup(client, "ram")
    h = auth(client, "ram")
    client.post("/api/databases", json={"name": "shop"}, headers=h)
    client.post("/api/databases", json={"name": "other"}, headers=h)
    client.post("/api/db/shop/execute", headers=h, json={"command": "make items (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT)"})
    client.post("/api/db/other/execute", headers=h, json={"command": "make t (id INT)"})
    return client, h


def new_key(client, h, access="write", database="shop", name="app"):
    r = client.post("/api/keys", headers=h, json={"name": name, "database": database, "access": access})
    assert r.status_code == 201, r.text
    return r.json()


def kh(key):
    return {"X-API-Key": key}


def test_create_returns_key_once_and_lists_without_it(owner):
    client, h = owner
    k = new_key(client, h)
    assert k["key"].startswith("xdb_") and len(k["key"]) > 30 and "cannot be shown again" in k["warning"]
    listed = client.get("/api/keys", headers=h).json()
    assert len(listed) == 1 and "key" not in listed[0] and listed[0]["database"] == "shop"
    assert k["key"] not in str(listed)


def test_only_a_hash_is_stored(owner):
    client, h = owner
    k = new_key(client, h)
    from xdb.server import models
    db = models.SessionLocal()
    try:
        rec = db.query(models.ApiKey).first()
        assert rec.key_hash != k["key"] and k["key"] not in (rec.key_hash, rec.prefix, rec.name)
    finally:
        db.close()


def test_write_key_works_in_both_headers(owner):
    client, h = owner
    key = new_key(client, h)["key"]
    r = client.post("/api/db/shop/tables/items/rows", headers=kh(key), json={"values": {"name": "pen"}})
    assert r.status_code == 201
    r = client.get("/api/db/shop/tables/items/rows", headers={"Authorization": "Bearer " + key})
    assert r.status_code == 200 and r.json()["rows"][0]["name"] == "pen"
    assert client.post("/api/db/shop/execute", headers=kh(key), json={"command": "select * from items"}).json()["rows"]


def test_key_is_limited_to_its_database(owner):
    client, h = owner
    key = new_key(client, h)["key"]
    assert client.get("/api/db/other/tables", headers=kh(key)).status_code == 403
    assert client.get("/api/db/other/tables/t/rows", headers=kh(key)).status_code == 403
    assert [d["name"] for d in client.get("/api/databases", headers=kh(key)).json()] == ["shop"]
    assert client.post("/api/databases", headers=kh(key), json={"name": "new"}).status_code == 403
    assert client.delete("/api/databases/shop", headers=kh(key)).status_code == 403
    assert client.get("/api/db/shop/tables", headers=kh(key)).status_code == 200


def test_read_key_cannot_change_anything(owner):
    client, h = owner
    client.post("/api/db/shop/tables/items/rows", headers=h, json={"values": {"name": "pen"}})
    key = new_key(client, h, access="read")["key"]
    assert client.get("/api/db/shop/tables/items/rows", headers=kh(key)).json()["total"] == 1
    assert client.post("/api/db/shop/tables/items/rows", headers=kh(key), json={"values": {"name": "x"}}).status_code == 403
    assert client.patch("/api/db/shop/tables/items/rows", headers=kh(key), params={"where": "id = 1"}, json={"set": {"name": "x"}}).status_code == 403
    assert client.delete("/api/db/shop/tables/items/rows", headers=kh(key), params={"where": "id = 1"}).status_code == 403
    assert client.post("/api/db/shop/execute", headers=kh(key), json={"command": "exclude items"}).status_code == 403
    assert client.get("/api/db/shop/tables/items/rows", headers=h).json()["total"] == 1


def test_key_cannot_manage_keys_or_use_console_or_admin(owner):
    client, h = owner
    key = new_key(client, h)["key"]
    assert client.post("/api/keys", headers=kh(key), json={"database": "shop"}).status_code in (401, 403)
    assert client.get("/api/keys", headers=kh(key)).status_code in (401, 403)
    assert client.post("/api/console", headers=kh(key), json={"command": "show tables"}).status_code in (401, 403)
    assert client.get("/admin/users", headers=kh(key)).status_code in (401, 403)
    assert client.get("/me", headers=kh(key)).status_code in (401, 403)


def test_revoke_stops_the_key(owner):
    client, h = owner
    k = new_key(client, h)
    assert client.get("/api/db/shop/tables", headers=kh(k["key"])).status_code == 200
    assert client.delete(f"/api/keys/{k['id']}", headers=h).status_code == 200
    r = client.get("/api/db/shop/tables", headers=kh(k["key"]))
    assert r.status_code == 401 and "revoked" in r.json()["detail"]
    assert client.get("/api/keys", headers=h).json()[0]["revoked"] is True


@pytest.mark.parametrize("bad", ["", "xdb_", "xdb_nope", "x" * 40, "xdb_" + "a" * 43])
def test_wrong_keys_rejected(owner, bad):
    client, h = owner
    assert client.get("/api/db/shop/tables", headers=kh(bad)).status_code == 401


def test_keys_belong_to_their_owner(owner):
    client, h = owner
    k = new_key(client, h)
    signup(client, "mani")
    h2 = auth(client, "mani")
    assert client.get("/api/keys", headers=h2).json() == []
    assert client.delete(f"/api/keys/{k['id']}", headers=h2).status_code == 404
    assert client.get("/api/db/shop/tables", headers=kh(k["key"])).status_code == 200
    assert client.post("/api/keys", headers=h2, json={"database": "shop"}).status_code == 404      # not mani's database


def test_create_key_validation(owner):
    client, h = owner
    assert client.post("/api/keys", headers=h, json={"database": "nope"}).status_code == 404
    assert client.post("/api/keys", headers=h, json={"database": "../x"}).status_code == 400
    assert client.post("/api/keys", headers=h, json={"database": "shop", "access": "root"}).status_code == 400
    assert client.post("/api/keys", headers=h, json={"database": "shop", "name": "n" * 61}).status_code == 400
    assert client.post("/api/keys", json={"database": "shop"}).status_code in (401, 403)


def test_role_downgrade_and_user_deletion_apply_to_keys(owner):
    client, h = owner
    signup(client, "view")
    h2 = auth(client, "view")
    client.post("/api/databases", json={"name": "mine"}, headers=h2)
    client.post("/api/db/mine/execute", headers=h2, json={"command": "make t (id INT)"})
    key = new_key(client, h2, database="mine")["key"]
    assert client.post("/api/db/mine/tables/t/rows", headers=kh(key), json={"values": {"id": 1}}).status_code == 201
    client.put("/admin/users/view/role", headers=h, json={"role": "viewer"})
    assert client.post("/api/db/mine/tables/t/rows", headers=kh(key), json={"values": {"id": 2}}).status_code == 403
    assert client.delete("/admin/users/view", headers=h).status_code == 200
    assert client.get("/api/db/mine/tables", headers=kh(key)).status_code == 401


def test_cors_allows_key_header(owner):
    client, _ = owner
    r = client.options("/api/databases", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET",
                                                  "Access-Control-Request-Headers": "x-api-key"})
    assert r.status_code == 200 and "x-api-key" in r.headers["access-control-allow-headers"].lower()


def test_admin_cli_key_commands(owner, capsys):
    client, h = owner
    from xdb import admin
    assert admin.main(["new-key", "ram", "shop", "read", "demo app"]) == 0
    out = capsys.readouterr().out
    key = next(w for w in out.split() if w.startswith("xdb_"))
    assert "VITE_XDB_KEY=" + key in out and "VITE_XDB_DB=shop" in out
    assert client.get("/api/db/shop/tables", headers=kh(key)).status_code == 200
    admin.main(["keys", "ram"])
    listing = capsys.readouterr().out
    assert "demo app" in listing and key not in listing
    assert admin.main(["revoke-key", "ram", "1"]) == 0
    assert client.get("/api/db/shop/tables", headers=kh(key)).status_code == 401
    assert admin.main(["new-key", "ram", "nodb"]) == 1
