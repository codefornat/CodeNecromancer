"""Session isolation, cookie, CSRF and fail-closed tests (task 2.11).

Reuses the focused tests in test_ownership.py, test_sessions_unit.py,
test_workshop_router.py and test_workshop_main.py; this module adds the
enumerated Property 9 check over every route, a stateful Hypothesis test, the
legacy-record matrix and the CSRF/cookie flow against the real app.
"""
import hashlib
import json
import shutil
import sqlite3
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient  # conftest swaps in the CSRF-aware client
from hypothesis import HealthCheck, given, settings as hsettings, strategies as st
from pydantic import SecretStr
from starlette.testclient import TestClient as PlainClient  # no automatic CSRF headers

from app import sessions, storage
from app.analysis import analyze
from app.config import settings
from app.main import app, check_worker_count
from app.providers import Availability
from app.routers import recovery
from tests.test_phase2a import archive_bytes

ZIP = {"Content-Type": "application/zip"}
FILES = {"a.py": b"def f():\n    pass\n", "pkg/b.py": b"x = 1\n"}
MISSING_ID = "00000000-0000-4000-8000-000000000000"
ORIGIN = settings.cors_origins[0]


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    class OfflineProvider:  # never reach a real Ollama; the planner falls back to its deterministic plan
        def availability(self):
            return Availability(available=False, model="none", reason="offline in tests")

    monkeypatch.setattr(recovery, "get_provider", OfflineProvider)
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "projects.sqlite3"))
    monkeypatch.setattr(settings, "workspace_dir", str(tmp_path / "ws"))
    sessions.reset_rate_limits()


@pytest.fixture
def clients():
    with TestClient(app) as a, TestClient(app) as b:
        yield a, b


@pytest.fixture
def plain():
    with PlainClient(app) as c:
        yield c


def csrf_headers(c, **extra):
    token = c.get("/api/session").json()["csrf_token"]
    return {"X-CSRF-Token": token, "X-Requested-With": "XMLHttpRequest", **extra}


# --- route enumeration -------------------------------------------------------------------------

# Every route whose path takes a project, version, workspace, plan or file identifier.
# A new such route that is not listed here fails test_every_id_route_is_enumerated.
ID_ROUTES = [
    ("GET", "/api/projects/{project_id}/analysis"),
    ("DELETE", "/api/projects/{project_id}"),
    ("GET", "/api/projects/{project_id}/architecture"),
    ("POST", "/api/projects/{project_id}/recovery-plan"),
    ("GET", "/api/projects/{project_id}/recovery-plan"),
    ("POST", "/api/projects/{project_id}/recovery-plan/{plan_id}/progress"),
    ("POST", "/api/projects/{project_id}/versions"),
    ("GET", "/api/projects/{project_id}/versions"),
    ("GET", "/api/projects/{original_id}/comparisons/{recovered_id}"),
    ("GET", "/api/projects/{original_id}/comparisons/{recovered_id}/report"),
    ("GET", "/api/workshop/projects/{project_id}"),
    ("POST", "/api/workshop/projects/{project_id}/workspace"),
    ("GET", "/api/workshop/projects/{project_id}/files"),
    ("GET", "/api/workshop/projects/{project_id}/files/{path}"),
    ("POST", "/api/workshop/projects/{project_id}/repairs/generate"),
    ("GET", "/api/workshop/projects/{project_id}/repairs"),
    ("POST", "/api/workshop/projects/{project_id}/repairs/regenerate-stale"),
    ("POST", "/api/workshop/projects/{project_id}/reanalyze"),
    ("GET", "/api/workshop/projects/{project_id}/export"),
    ("GET", "/api/workshop/projects/{project_id}/report"),
    ("POST", "/api/workshop/repairs/{repair_id}/accept"),
    ("POST", "/api/workshop/repairs/{repair_id}/reject"),
    ("POST", "/api/workshop/repairs/{repair_id}/rollback"),
    ("GET", "/api/workshop/repairs/{repair_id}/diff"),
]

# Routes without any identifier. Collections are covered by the list tests, the rest take no
# record reference and either create caller-owned records or return static data.
LIST_ROUTES = [("GET", "/api/projects")]
NO_ID_ROUTES = LIST_ROUTES + [
    ("GET", "/api/health"),
    ("GET", "/api/session"),
    ("GET", "/api/demo/analysis"),
    ("GET", "/api/ai/availability"),
    ("POST", "/api/projects"),
    ("POST", "/api/demo/resurrection"),
    ("POST", "/api/workshop/workspace"),
    ("POST", "/api/demo/workshop"),
]


def app_routes() -> set[tuple[str, str]]:
    """(METHOD, path template) for every API route, derived from the live application."""
    found = set()
    for path, operations in app.openapi()["paths"].items():
        if not path.startswith("/api/"):  # other tests register throwaway routes on the shared app
            continue
        for method in operations:
            found.add((method.upper(), path))
    return found


def test_every_id_route_is_enumerated():
    routes = app_routes()
    with_ids = {r for r in routes if "{" in r[1]}
    assert with_ids == set(ID_ROUTES), (
        "Routes taking an identifier changed; add an isolation case. "
        f"unlisted={sorted(with_ids - set(ID_ROUTES))} stale={sorted(set(ID_ROUTES) - with_ids)}"
    )
    assert routes - with_ids == set(NO_ID_ROUTES), (
        "Routes without identifiers changed; classify them. "
        f"unlisted={sorted(routes - with_ids - set(NO_ID_ROUTES))} stale={sorted(set(NO_ID_ROUTES) - (routes - with_ids))}"
    )


# --- world setup and state snapshots -----------------------------------------------------------


def workshop_upload(client, name="w"):
    r = client.post(f"/api/workshop/workspace?name={name}", content=archive_bytes(FILES), headers=ZIP)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def world(clients):
    """Session A owns a workshop project, a version, a recovery plan and a workspace on disk."""
    a, b = clients
    created = workshop_upload(a)
    pid = created["project_id"]
    vid = a.post(f"/api/projects/{pid}/versions?name=v", content=archive_bytes(FILES), headers=ZIP).json()["id"]
    plan = a.post(f"/api/projects/{pid}/recovery-plan")
    assert plan.status_code == 201, plan.text
    generated = a.post(f"/api/workshop/projects/{pid}/repairs/generate")
    assert generated.status_code == 201, generated.text
    repairs = generated.json()["repairs"]
    assert repairs, "fixture must yield at least one repair for the repair_id routes"
    return {"repair_id": repairs[0]["id"], "a": a, "b": b, "pid": pid, "vid": vid, "plan_id": plan.json()["id"], "workspace_id": created["workspace_id"]}


def state_snapshot() -> dict:
    """Every DB table (except the session table itself) plus every workspace file with its hash."""
    con = sqlite3.connect(settings.database_path)
    try:
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        db = {t: sorted(map(repr, con.execute(f"SELECT * FROM {t}").fetchall())) for t in tables if t != "sessions"}
    finally:
        con.close()
    root = Path(settings.workspace_dir)
    fs = {}
    if root.exists():
        for p in sorted(root.rglob("*")):
            fs[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
    return {"db": db, "fs": fs}


def send(client, method, template, ids):
    url = template.format(**ids)
    kwargs = {}
    if template.endswith("/versions") and method == "POST":
        url += "?name=v"
        kwargs = {"content": archive_bytes(FILES), "headers": ZIP}
    elif template.endswith("/report") and "/workshop/" in template:
        url += f"?recovered_id={ids['recovered_id']}"
    elif template.endswith("/progress"):
        kwargs = {"json": {"completed_ids": []}}
    return client.request(method, url, **kwargs)


# --- Property 9 --------------------------------------------------------------------------------


# Feature: resurrection-workshop, Property 9: Session isolation
# Validates: Requirements 13.5, 13.6, 13.8, 10.9
@pytest.mark.parametrize("method,template", ID_ROUTES, ids=[f"{m} {t}" for m, t in ID_ROUTES])
def test_session_isolation_for_every_id_route(world, method, template):
    a, b = world["a"], world["b"]
    real = {
        "project_id": world["pid"], "original_id": world["pid"], "recovered_id": world["vid"],
        "plan_id": world["plan_id"], "path": "a.py", "repair_id": world["repair_id"],
    }
    absent = {**real, "project_id": MISSING_ID, "original_id": MISSING_ID, "recovered_id": MISSING_ID, "repair_id": MISSING_ID}
    before = state_snapshot()
    denied = send(b, method, template, real)
    missing = send(b, method, template, absent)
    assert denied.status_code == missing.status_code == 404, (denied.text, missing.text)
    assert denied.content == missing.content  # byte-identical body
    assert denied.headers["content-type"] == missing.headers["content-type"]
    assert state_snapshot() == before  # B changed nothing of A's: database rows and files intact
    # The owner still has full access (not just a blanket 404 for everyone).
    assert a.get(f"/api/projects/{world['pid']}/analysis").status_code == 200
    assert a.get(f"/api/workshop/projects/{world['pid']}/files/a.py").json()["content"].startswith("def f")


def test_comparison_with_one_foreign_side_is_the_generic_404(world):
    a, b = world["a"], world["b"]
    mine = workshop_upload(b, "b")["project_id"]
    absent = b.get(f"/api/projects/{MISSING_ID}/comparisons/{MISSING_ID}")
    for client, left, right in [(b, mine, world["vid"]), (b, world["pid"], mine), (a, world["pid"], mine), (a, mine, world["vid"])]:
        for suffix in ("", "/report"):
            r = client.get(f"/api/projects/{left}/comparisons/{right}{suffix}")
            assert r.status_code == 404 and r.content == absent.content


def test_list_endpoints_never_contain_foreign_records(world):
    a, b = world["a"], world["b"]
    mine = workshop_upload(b, "b")["project_id"]
    a_ids = {world["pid"], world["vid"]}
    assert {p["id"] for p in b.get("/api/projects").json()} == {mine}
    assert {p["id"] for p in a.get("/api/projects").json()} == a_ids
    assert b.get(f"/api/projects/{mine}/versions").json()["versions"][0]["id"] == mine
    assert {v["id"] for v in a.get(f"/api/projects/{world['pid']}/versions").json()["versions"]} == a_ids


# Feature: resurrection-workshop, Property 9: Session isolation
# Validates: Requirements 13.5, 13.6, 13.8
OPS = st.lists(
    st.tuples(st.integers(0, 2), st.sampled_from(["upload", "list", "delete_own", "delete_foreign", "read_foreign"]), st.integers(0, 50)),
    min_size=1,
    max_size=14,
)


@hsettings(max_examples=100, deadline=None, suppress_health_check=list(HealthCheck))
@given(session_count=st.integers(2, 3), ops=OPS)
def test_random_interleavings_never_cross_sessions(session_count, ops):
    """Two or three sessions upload, list and delete on one shared app; none sees or removes another's records."""
    tmp = tempfile.mkdtemp()
    old_db, old_ws = settings.database_path, settings.workspace_dir
    settings.database_path = str(Path(tmp, "projects.sqlite3"))
    settings.workspace_dir = str(Path(tmp, "ws"))
    sessions.reset_rate_limits()
    try:
        clients = [TestClient(app) for _ in range(session_count)]
        owned: list[list[str]] = [[] for _ in clients]
        for who, op, pick in ops:
            who %= session_count
            client = clients[who]
            if op == "upload":
                r = client.post("/api/projects?name=p", content=archive_bytes(FILES), headers=ZIP)
                assert r.status_code == 201
                owned[who].append(r.json()["id"])
            elif op == "list":
                assert {p["id"] for p in client.get("/api/projects").json()} == set(owned[who])
            elif op == "delete_own" and owned[who]:
                pid = owned[who].pop(pick % len(owned[who]))
                assert client.delete(f"/api/projects/{pid}").status_code == 204
            elif op in ("delete_foreign", "read_foreign"):
                foreign = [pid for i, ids in enumerate(owned) if i != who for pid in ids]
                if foreign:
                    pid = foreign[pick % len(foreign)]
                    r = client.delete(f"/api/projects/{pid}") if op == "delete_foreign" else client.get(f"/api/projects/{pid}/analysis")
                    assert r.status_code == 404 and r.json() == {"detail": "Project not found"}
        for client, ids in zip(clients, owned):  # every record survived and is visible only to its owner
            assert {p["id"] for p in client.get("/api/projects").json()} == set(ids)
            for pid in ids:
                assert client.get(f"/api/projects/{pid}/analysis").status_code == 200
        for c in clients:
            c.close()
    finally:
        settings.database_path, settings.workspace_dir = old_db, old_ws
        shutil.rmtree(tmp, ignore_errors=True)


# --- legacy (ownerless) records ----------------------------------------------------------------


@pytest.mark.parametrize("mode", ["local", "public"])
def test_legacy_records_by_deployment_mode(clients, monkeypatch, mode):
    a, b = clients
    legacy = storage.create_project("legacy", analyze(FILES))["id"]
    mine = workshop_upload(a)["project_id"]
    monkeypatch.setattr(settings, "deployment_mode", mode)
    monkeypatch.setattr(settings, "session_secret", SecretStr("s" * 32))
    absent = {"detail": "Project not found"}
    reads = {
        f"/api/projects/{legacy}/analysis": 200,
        f"/api/projects/{legacy}/architecture": 200,
        f"/api/projects/{legacy}/versions": 200,
        f"/api/workshop/projects/{legacy}": 409,  # visible but has no stored source: reimport_required
    }
    for client in (a, b):
        for url, visible_status in reads.items():
            r = client.get(url)
            if mode == "local":
                assert r.status_code == visible_status, url
            else:
                assert (r.status_code, r.json()) == (404, absent), url
        listed = {p["id"] for p in client.get("/api/projects").json()}
        assert (legacy in listed) == (mode == "local")
    assert mine in {p["id"] for p in a.get("/api/projects").json()}
    assert mine not in {p["id"] for p in b.get("/api/projects").json()}
    if mode == "public":
        assert b.delete(f"/api/projects/{legacy}").status_code == 404
        assert storage.get_project(legacy) is not None  # the denied delete changed nothing


# --- cookies and CSRF --------------------------------------------------------------------------


def test_session_cookie_attributes(plain):
    cookie = plain.get("/api/session").headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "secure" not in cookie
    with PlainClient(app) as other:
        forwarded = other.get("/api/session", headers={"X-Forwarded-Proto": "https"}).headers["set-cookie"].lower()
    assert "secure" in forwarded and "httponly" in forwarded and "samesite=lax" in forwarded
    with PlainClient(app, base_url="https://testserver") as https:
        assert "secure" in https.get("/api/session").headers["set-cookie"].lower()


def test_session_endpoint_creates_session_and_reload_returns_same_token(plain):
    first = plain.get("/api/session")
    assert first.status_code == 200 and len(first.json()["csrf_token"]) == 64
    assert plain.get("/api/session").json()["csrf_token"] == first.json()["csrf_token"]
    with PlainClient(app) as other:
        assert other.get("/api/session").json()["csrf_token"] != first.json()["csrf_token"]


def test_csrf_enforcement_on_real_routes(plain):
    token_a = plain.get("/api/session").json()["csrf_token"]
    good = {"X-CSRF-Token": token_a, "X-Requested-With": "XMLHttpRequest"}
    assert plain.post("/api/demo/resurrection", headers=good).status_code == 201
    assert plain.post("/api/demo/resurrection", headers={"X-CSRF-Token": token_a}).status_code == 403  # no X-Requested-With
    assert plain.post("/api/demo/resurrection", headers={**good, "Origin": "http://evil.example"}).status_code == 403
    assert plain.post("/api/demo/resurrection", headers={**good, "Origin": ORIGIN}).status_code == 201
    # Safe methods need neither token nor header.
    for url in ("/api/projects", "/api/health", "/api/demo/analysis", "/api/session"):
        assert plain.get(url).status_code == 200, url
    with PlainClient(app) as other:  # session B presenting A's token
        other.get("/api/session")
        r = other.post("/api/demo/resurrection", headers=good)
        assert r.status_code == 403
        assert r.json() == {"detail": "CSRF validation failed", "code": "csrf_failed"}
        assert other.get("/api/projects").json() == []  # nothing was created for B


# --- public mode, unhealthy isolation ----------------------------------------------------------


def test_public_unhealthy_isolation_returns_503_and_still_serves_demo_analysis(world, monkeypatch):
    a = world["a"]
    monkeypatch.setattr(settings, "deployment_mode", "public")
    monkeypatch.setattr(settings, "session_secret", None)  # real health check fails: no secret
    assert sessions.isolation_healthy() is False
    pid, body = world["pid"], archive_bytes(FILES)
    gated = [
        ("POST", "/api/projects?name=p", {"content": body, "headers": ZIP}),
        ("POST", "/api/workshop/workspace?name=w", {"content": body, "headers": ZIP}),
        ("POST", f"/api/projects/{pid}/versions?name=v", {"content": body, "headers": ZIP}),
        ("POST", f"/api/projects/{pid}/recovery-plan", {}),
        ("GET", f"/api/workshop/projects/{pid}", {}),
        ("GET", f"/api/workshop/projects/{pid}/files", {}),
        ("GET", f"/api/workshop/projects/{pid}/files/a.py", {}),
        ("POST", f"/api/workshop/projects/{pid}/workspace", {}),
    ]
    before = state_snapshot()
    for method, url, kwargs in gated:
        r = a.request(method, url, **kwargs)
        assert r.status_code == 503, url
        assert r.json()["code"] == "isolation_unavailable", url
    assert state_snapshot() == before
    demo = a.get("/api/demo/analysis")
    assert demo.status_code == 200 and demo.json()["analysis"]["findings"] is not None
    assert a.get("/api/session").json()["isolation_healthy"] is False


# --- worker count ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "env,argv",
    [({"WEB_CONCURRENCY": "2"}, []), ({"NECROMANCER_WORKERS": "3"}, []), ({}, ["--workers", "2"])],
)
def test_public_mode_startup_stops_with_more_than_one_worker(env, argv, monkeypatch):
    with pytest.raises(RuntimeError, match="single worker"):
        check_worker_count("public", env, argv)


def test_lifespan_stops_public_startup_with_multiple_workers(monkeypatch):
    monkeypatch.setattr(settings, "deployment_mode", "public")
    monkeypatch.setenv("NECROMANCER_WORKERS", "2")
    with pytest.raises(RuntimeError):
        with PlainClient(app):
            pass
