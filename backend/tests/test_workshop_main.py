import logging

import pytest
from starlette.testclient import TestClient as PlainClient  # no automatic CSRF headers

from app import main
from app.config import settings
from app.main import app, check_worker_count, detect_worker_count, validate_cors_origins

ORIGIN = settings.cors_origins[0]


@pytest.fixture
def plain():
    with PlainClient(app) as c:
        yield c


def csrf_headers(c):
    token = c.get("/api/session").json()["csrf_token"]
    return {"X-CSRF-Token": token, "X-Requested-With": "XMLHttpRequest"}


def test_post_without_csrf_is_403(plain):
    r = plain.post("/api/demo/resurrection")
    assert r.status_code == 403
    assert r.json() == {"detail": "CSRF validation failed", "code": "csrf_failed"}


def test_post_with_valid_csrf_passes_the_middleware(plain):
    r = plain.post("/api/demo/resurrection", headers=csrf_headers(plain))
    assert r.status_code != 403


def test_get_is_unaffected(plain):
    assert plain.get("/api/health").status_code == 200
    assert plain.get("/api/session").status_code == 200


def test_other_http_exceptions_keep_their_shape(plain):
    assert plain.get("/nonexistent-route").json() == {"detail": "Not Found"}


def test_oversize_content_length_is_413(plain, monkeypatch):
    monkeypatch.setattr(settings, "max_request_bytes", 10)
    r = plain.post("/api/projects?name=x", content=b"x" * 11, headers=csrf_headers(plain))
    assert r.status_code == 413
    assert r.json()["code"] == "request_too_large"


def test_oversize_streamed_body_without_content_length_is_413(plain, monkeypatch):
    monkeypatch.setattr(settings, "max_request_bytes", 10)

    def chunks():
        yield b"x" * 6
        yield b"x" * 6

    r = plain.post("/api/projects?name=x", content=chunks(), headers={**csrf_headers(plain), "Content-Type": "application/zip"})
    assert r.status_code == 413
    assert r.json()["code"] == "request_too_large"


def test_cors_credentials_for_allowed_origin(plain):
    r = plain.get("/api/health", headers={"Origin": ORIGIN})
    assert r.headers["access-control-allow-origin"] == ORIGIN
    assert r.headers["access-control-allow-credentials"] == "true"


def test_cors_absent_for_disallowed_origin(plain):
    r = plain.get("/api/health", headers={"Origin": "http://evil.example"})
    # Starlette still emits allow-credentials on simple responses; without an
    # allow-origin match the browser rejects the response.
    assert "access-control-allow-origin" not in r.headers


def test_security_headers_kept(plain):
    r = plain.get("/api/health")
    assert "content-security-policy" in r.headers
    assert r.headers["x-frame-options"] == "DENY"


def test_wildcard_origin_rejected_with_credentials():
    with pytest.raises(ValueError):
        validate_cors_origins(["*"], allow_credentials=True)
    assert validate_cors_origins(["http://a.example"]) == ["http://a.example"]


# --- worker detection ---


@pytest.mark.parametrize(
    "env,argv,expected",
    [
        ({}, [], 1),
        ({"WEB_CONCURRENCY": "4"}, [], 4),
        ({"NECROMANCER_WORKERS": "3"}, [], 3),
        ({}, ["uvicorn", "app.main:app", "--workers", "2"], 2),
        ({}, ["uvicorn", "app.main:app", "--workers=5"], 5),
        ({"WEB_CONCURRENCY": "abc"}, ["--workers", "x"], 1),
    ],
)
def test_detect_worker_count(env, argv, expected):
    assert detect_worker_count(env, argv) == expected


@pytest.mark.parametrize(
    "env,argv",
    [
        ({"WEB_CONCURRENCY": "2"}, []),
        ({"NECROMANCER_WORKERS": "2"}, []),
        ({}, ["--workers", "2"]),
        ({}, ["--workers=2"]),
    ],
)
def test_public_mode_refuses_multiple_workers(env, argv):
    with pytest.raises(RuntimeError, match="single worker"):
        check_worker_count("public", env, argv)


@pytest.mark.parametrize(
    "env,argv",
    [({"WEB_CONCURRENCY": "2"}, []), ({"NECROMANCER_WORKERS": "2"}, []), ({}, ["--workers=2"])],
)
def test_local_mode_warns_only(env, argv, caplog):
    with caplog.at_level(logging.WARNING, logger=main.logger.name):
        assert check_worker_count("local", env, argv) == 2
    assert "workers detected" in caplog.text


def test_public_mode_single_worker_starts():
    assert check_worker_count("public", {"WEB_CONCURRENCY": "1"}, ["--workers", "1"]) == 1


def test_lifespan_refuses_in_public_mode(monkeypatch):
    monkeypatch.setattr(settings, "deployment_mode", "public")
    monkeypatch.setenv("WEB_CONCURRENCY", "2")
    with pytest.raises(RuntimeError):
        with PlainClient(app):
            pass
