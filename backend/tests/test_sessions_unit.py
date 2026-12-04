import re
import sqlite3

import pytest
from fastapi import Depends, FastAPI
from starlette.testclient import TestClient  # plain client: these tests assert CSRF failures
from pydantic import SecretStr

from app import sessions
from app.config import settings
from app.main import app
from app.routers import session as session_router


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "projects.sqlite3"
    monkeypatch.setattr(settings, "database_path", str(path))
    sessions.reset_rate_limits()
    return path


@pytest.fixture
def client(db):
    with TestClient(app) as c:
        yield c


@pytest.fixture
def csrf_client(db):
    mini = FastAPI()
    mini.include_router(session_router.router, prefix="/api")

    @mini.post("/change", dependencies=[Depends(sessions.verify_csrf)])
    def change():
        return {"ok": True}

    with TestClient(mini) as c:
        yield c


def headers(csrf: str, **extra) -> dict:
    return {"X-Requested-With": "XMLHttpRequest", "X-CSRF-Token": csrf, **extra}


def test_token_entropy_hash_only_and_cookie_flags(client, db):
    response = client.get("/api/session")
    assert response.status_code == 200
    token = client.cookies.get("session")
    assert len(token) >= 43 and re.fullmatch(r"[A-Za-z0-9_-]+", token)
    set_cookie = response.headers["set-cookie"].lower()
    assert "httponly" in set_cookie and "samesite=lax" in set_cookie and "path=/" in set_cookie
    assert "secure" not in set_cookie
    body = response.json()
    assert set(body) == {"csrf_token", "isolation_healthy", "deployment_mode", "uploads_enabled"}
    con = sqlite3.connect(db)
    rows = [r[0] for r in con.execute("SELECT token_hash FROM sessions")]
    dump = "\n".join(con.iterdump())
    con.close()
    assert rows == [sessions.hash_token(token)]
    assert token not in dump


def test_secure_cookie_over_https(client):
    r = client.get("/api/session", headers={"X-Forwarded-Proto": "https"})
    assert "secure" in r.headers["set-cookie"].lower()


def test_reload_returns_same_csrf_and_no_new_session(client, db):
    first = client.get("/api/session")
    second = client.get("/api/session")
    assert first.json()["csrf_token"] == second.json()["csrf_token"]
    assert "set-cookie" not in second.headers
    con = sqlite3.connect(db)
    assert con.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 1
    con.close()


def test_unknown_cookie_creates_new_session(client):
    r = client.get("/api/session", headers={"Cookie": "session=not-a-real-token"})
    assert "set-cookie" in r.headers
    assert "not-a-real-token" not in r.headers["set-cookie"]


def test_csrf_flow_and_cross_session_failure(csrf_client, db):
    token_a = csrf_client.get("/api/session").json()["csrf_token"]
    assert csrf_client.post("/change", headers=headers(token_a)).status_code == 200
    # Missing headers / wrong token
    assert csrf_client.post("/change").status_code == 403
    assert csrf_client.post("/change", headers={"X-CSRF-Token": token_a}).status_code == 403
    bad = csrf_client.post("/change", headers=headers("0" * 64))
    assert bad.status_code == 403 and bad.json()["detail"]["code"] == "csrf_failed"
    # Disallowed origin
    assert csrf_client.post("/change", headers=headers(token_a, Origin="http://evil.example")).status_code == 403
    assert csrf_client.post("/change", headers=headers(token_a, Origin="http://localhost:5173")).status_code == 200
    assert csrf_client.post("/change", headers=headers(token_a, Referer="http://evil.example/x")).status_code == 403
    # Session B cannot use A's token
    with TestClient(csrf_client.app) as other:
        token_b = other.get("/api/session").json()["csrf_token"]
        assert token_b != token_a
        assert other.post("/change", headers=headers(token_a)).status_code == 403
        assert other.post("/change", headers=headers(token_b)).status_code == 200


def test_csrf_requires_session_cookie(csrf_client):
    token = csrf_client.get("/api/session").json()["csrf_token"]
    csrf_client.cookies.clear()
    assert csrf_client.post("/change", headers=headers(token)).status_code == 403


def test_rate_limit_blocks_with_retry_after_and_window_resets(monkeypatch):
    sessions.reset_rate_limits()
    now = [1000.0]
    monkeypatch.setattr(sessions, "_clock", lambda: now[0])
    monkeypatch.setattr(settings, "rate_limit_uploads_per_hour", 2)
    sessions.enforce_rate_limit("h", "upload")
    now[0] += 10
    sessions.enforce_rate_limit("h", "upload")
    with pytest.raises(Exception) as exc:
        sessions.enforce_rate_limit("h", "upload")
    assert exc.value.status_code == 429
    assert int(exc.value.headers["Retry-After"]) == 3591
    sessions.enforce_rate_limit("other", "upload")  # separate session
    sessions.enforce_rate_limit("h", "ai")  # separate bucket
    now[0] += 3590  # first event leaves the window
    sessions.enforce_rate_limit("h", "upload")
    with pytest.raises(Exception):
        sessions.enforce_rate_limit("h", "upload")
    sessions.reset_rate_limits()


def test_isolation_healthy_by_mode(db, monkeypatch):
    assert sessions.isolation_healthy() is True  # local mode
    monkeypatch.setattr(settings, "deployment_mode", "public")
    monkeypatch.setattr(settings, "session_secret", None)
    assert sessions.isolation_healthy() is False
    monkeypatch.setattr(settings, "session_secret", SecretStr("short"))
    assert sessions.isolation_healthy() is False
    monkeypatch.setattr(settings, "session_secret", SecretStr("s" * 32))
    assert sessions.isolation_healthy() is True
