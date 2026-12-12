"""Shared setup for the server tests: a throwaway user database, no leftover secrets, small helpers."""
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("sqlalchemy")
pytest.importorskip("bcrypt")


@pytest.fixture(autouse=True)
def clean_security(monkeypatch):
    """No leftover secret or lock state from other tests or from your real environment."""
    from xdb.server import security
    monkeypatch.delenv("XDB_SECRET_KEY", raising=False)
    monkeypatch.delenv("XDB_TOKEN_MINUTES", raising=False)
    monkeypatch.setattr(security, "login_guard", security.LoginGuard())


@pytest.fixture
def client(workdir):
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from xdb.server import models
    from xdb.server.app import create_app

    # point the user table at a throwaway file, never the real users.db
    models.engine = create_engine(f"sqlite:///{workdir}/test_users.db", connect_args={"check_same_thread": False})
    models.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=models.engine)
    return TestClient(create_app())


def signup(client, username, password="password123"):
    return client.post("/register", json={"username": username, "password": password})


def login(client, username, password="password123"):
    return client.post("/login", json={"username": username, "password": password})


def auth(client, username, password="password123"):
    token = login(client, username, password).json()["token"]
    return {"Authorization": f"Bearer {token}"}
