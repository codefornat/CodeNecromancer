"""Public-mode startup validation (fail closed) and local-mode warnings."""

import logging

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app import main, sessions
from app.config import Settings, settings
from app.main import app, validate_public_startup

GOOD_SECRET = SecretStr("s" * 40)
ORIGINS = ["https://app.example.com"]


def make(mode="public", secret=GOOD_SECRET, origins=ORIGINS) -> Settings:
    return Settings.model_construct(
        **{**settings.model_dump(), "deployment_mode": mode, "session_secret": secret, "cors_origins": origins}
    )


def _db_down(monkeypatch):
    def boom(*_a, **_k):
        raise OSError("db unreachable")

    monkeypatch.setattr(sessions.storage, "get_session", boom)


def test_valid_public_config_starts():
    validate_public_startup(make(), {}, [])


@pytest.mark.parametrize(
    "secret,fragment",
    [(None, "missing"), ("", "missing"), ("short-secret-value", "too short")],
)
def test_public_refuses_missing_or_short_secret(secret, fragment):
    value = SecretStr(secret) if secret is not None else None
    with pytest.raises(RuntimeError, match=fragment) as caught:
        validate_public_startup(make(secret=value), {}, [])
    if secret:
        assert secret not in str(caught.value) and str(len(secret)) not in str(caught.value)


@pytest.mark.parametrize("origins", [[], [""], ["*"], ["https://a.example", "*"]])
def test_public_refuses_empty_or_wildcard_cors(origins):
    with pytest.raises(RuntimeError, match="CORS"):
        validate_public_startup(make(secret=GOOD_SECRET, origins=origins), {}, [])


def test_public_refuses_unreachable_database(monkeypatch):
    _db_down(monkeypatch)
    with pytest.raises(RuntimeError, match="database is unreachable"):
        validate_public_startup(make(secret=GOOD_SECRET), {}, [])


def test_public_refuses_multiple_workers():
    with pytest.raises(RuntimeError, match="single worker"):
        validate_public_startup(make(secret=GOOD_SECRET), {"WEB_CONCURRENCY": "2"}, [])


def test_local_mode_only_warns(monkeypatch, caplog):
    _db_down(monkeypatch)
    cfg = make(mode="local", secret=None, origins=["*"])
    with caplog.at_level(logging.WARNING, logger=main.logger.name):
        validate_public_startup(cfg, {"WEB_CONCURRENCY": "2"}, [])
    for text in ("missing", "CORS", "database is unreachable", "workers configured"):
        assert text in caplog.text


def test_lifespan_refuses_public_without_secret(monkeypatch):
    monkeypatch.setattr(settings, "deployment_mode", "public")
    monkeypatch.setattr(settings, "session_secret", None)
    with pytest.raises(RuntimeError, match="missing"):
        with TestClient(app):
            pass


def test_isolation_healthy_matches_startup_validation(monkeypatch):
    monkeypatch.setattr(settings, "deployment_mode", "public")
    monkeypatch.setattr(settings, "session_secret", SecretStr("x" * 31))
    assert sessions.isolation_healthy() is False
    monkeypatch.setattr(settings, "session_secret", GOOD_SECRET)
    assert sessions.isolation_healthy() is True
    monkeypatch.setattr(settings, "cors_origins", ["*"])
    assert sessions.isolation_healthy() is False
