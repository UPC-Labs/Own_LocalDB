from server_helpers import auth, clean_security, client, login, signup  # noqa: F401 (fixtures)


def test_register_login_and_protected(client):
    assert signup(client, "alice").status_code == 201
    assert signup(client, "alice").status_code == 400
    assert login(client, "alice", "wrongpassword").status_code == 401
    data = login(client, "alice").json()
    assert data["username"] == "alice" and data["role"] == "admin"
    r = client.get("/protected", headers={"Authorization": f"Bearer {data['token']}"})
    assert r.status_code == 200 and "Welcome alice" in r.json()["message"]
    assert client.get("/protected", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get("/protected").status_code in (401, 403)          # no token at all


def test_me(client):
    signup(client, "alice")
    assert client.get("/me", headers=auth(client, "alice")).json() == {"username": "alice", "role": "admin"}
