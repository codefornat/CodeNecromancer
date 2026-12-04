"""Guided demo workspace, public upload restriction and demo score verification (tasks 8.1, 8.2, 8.4)."""
import hashlib
import socket
from pathlib import Path

import pytest
from pydantic import SecretStr

from app import demo_workshop, sessions, storage, workspace
from app.analysis import analyze
from app.comparison import compare_snapshots
from app.config import Settings, settings
from app.main import app
from app.providers import Availability
from app.repairs.models import RepairKind
from fastapi.testclient import TestClient
from tests.test_phase2a import archive_bytes

ZIP = {"Content-Type": "application/zip"}
DEMO_DIR = demo_workshop.DEMO_DIR
GOLDEN_SCORE = 74.3
SECRET = SecretStr("s" * 40)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "projects.sqlite3"))
    monkeypatch.setattr(settings, "workspace_dir", str(tmp_path / "ws"))
    sessions.reset_rate_limits()


@pytest.fixture
def clients():
    with TestClient(app) as a, TestClient(app) as b:
        yield a, b


@pytest.fixture
def public(monkeypatch):
    """Public mode with healthy isolation and no explicit upload setting."""
    monkeypatch.setattr(settings, "deployment_mode", "public")
    monkeypatch.setattr(settings, "session_secret", SECRET)
    monkeypatch.setattr(settings, "public_uploads_enabled", None)


def demo_hashes() -> dict[str, str]:
    return {p.relative_to(DEMO_DIR).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(DEMO_DIR.rglob("*")) if p.is_file()}


def read_tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def create_demo(client) -> dict:
    response = client.post("/api/demo/workshop")
    assert response.status_code in (200, 201), response.text
    return response.json()


# --- Public upload restriction ---

def test_uploads_enabled_defaults_and_override():
    assert Settings(_env_file=None, deployment_mode="local").uploads_enabled is True
    assert Settings(_env_file=None, deployment_mode="public").uploads_enabled is False
    assert Settings(_env_file=None, deployment_mode="public", public_uploads_enabled=True).uploads_enabled is True
    assert Settings(_env_file=None, deployment_mode="local", public_uploads_enabled=False).uploads_enabled is False


def test_session_exposes_uploads_enabled(clients, public, monkeypatch):
    a, _ = clients
    assert a.get("/api/session").json()["uploads_enabled"] is False
    monkeypatch.setattr(settings, "public_uploads_enabled", True)
    assert a.get("/api/session").json()["uploads_enabled"] is True
    monkeypatch.setattr(settings, "deployment_mode", "local")
    monkeypatch.setattr(settings, "public_uploads_enabled", None)
    assert a.get("/api/session").json()["uploads_enabled"] is True


GATED = [
    "/api/projects?name=x",
    "/api/projects/00000000-0000-0000-0000-000000000000/versions?name=x",
    "/api/workshop/workspace?name=x",
    "/api/workshop/projects/00000000-0000-0000-0000-000000000000/workspace",
]


@pytest.mark.parametrize("url", GATED)
def test_gated_routes_return_403_in_public_mode(clients, public, url):
    a, _ = clients
    response = a.post(url, content=archive_bytes({"a.py": b"x = 1\n"}), headers=ZIP)
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "uploads_disabled"
    assert "guided demo" in response.json()["detail"]
    assert storage.list_projects() == []


def test_unhealthy_isolation_still_wins_over_uploads_disabled(clients, public, monkeypatch):
    a, _ = clients
    monkeypatch.setattr(sessions, "isolation_healthy", lambda: False)
    response = a.post("/api/projects?name=x", content=archive_bytes({"a.py": b"x = 1\n"}), headers=ZIP)
    assert response.status_code == 503 and response.json()["code"] == "isolation_unavailable"


def test_explicit_enable_allows_public_uploads_and_explicit_disable_blocks_local(clients, public, monkeypatch):
    a, _ = clients
    monkeypatch.setattr(settings, "public_uploads_enabled", True)
    assert a.post("/api/projects?name=x", content=archive_bytes({"a.py": b"x = 1\n"}), headers=ZIP).status_code == 201
    monkeypatch.setattr(settings, "deployment_mode", "local")
    monkeypatch.setattr(settings, "public_uploads_enabled", False)
    assert a.post("/api/workshop/workspace?name=y", content=archive_bytes({"a.py": b"x = 1\n"}), headers=ZIP).status_code == 403


def test_demo_endpoints_work_in_public_mode_with_uploads_disabled(clients, public):
    a, _ = clients
    assert settings.uploads_enabled is False
    assert a.get("/api/demo/analysis").status_code == 200
    assert a.post("/api/demo/resurrection").status_code == 201
    body = create_demo(a)
    assert body["created"] is True and body["state"]["project_id"] == body["project_id"]


def test_demo_workshop_fails_closed_when_isolation_unhealthy(clients, public, monkeypatch):
    a, _ = clients
    monkeypatch.setattr(sessions, "isolation_healthy", lambda: False)
    response = a.post("/api/demo/workshop")
    assert response.status_code == 503 and response.json()["code"] == "isolation_unavailable"
    assert storage.list_projects() == []
    assert not Path(settings.workspace_dir).exists() or not any(Path(settings.workspace_dir).iterdir())
    assert a.get("/api/demo/analysis").status_code == 200  # in-memory read-only fallback


# --- Demo workspace ---

def test_demo_workshop_is_idempotent_per_session_and_separate_across_sessions(clients):
    a, b = clients
    first = a.post("/api/demo/workshop")
    assert first.status_code == 201 and first.json()["created"] is True
    second = a.post("/api/demo/workshop")
    assert second.status_code == 200 and second.json()["created"] is False
    assert second.json()["project_id"] == first.json()["project_id"]
    state = a.get(f"/api/workshop/projects/{first.json()['project_id']}").json()
    assert first.json()["state"] == state
    other = b.post("/api/demo/workshop")
    assert other.status_code == 201 and other.json()["project_id"] != first.json()["project_id"]
    assert other.json()["state"]["workspace_id"] != state["workspace_id"]
    assert b.get(f"/api/workshop/projects/{first.json()['project_id']}").status_code == 404
    assert len(storage.list_projects()) == 2


def test_demo_workspace_recreated_after_expiry(clients):
    a, _ = clients
    first = create_demo(a)
    workspace.delete_workspace(first["state"]["workspace_id"])
    again = create_demo(a)
    assert again["created"] is True and again["project_id"] != first["project_id"]
    assert len(storage.list_projects()) == 1


def test_demo_workshop_uses_upload_rate_limit_only_when_creating(clients, monkeypatch):
    a, _ = clients
    monkeypatch.setattr(settings, "rate_limit_uploads_per_hour", 1)
    create_demo(a)
    assert a.post("/api/demo/workshop").status_code == 200  # reuse is not rate limited
    workspace.delete_workspace(a.post("/api/demo/workshop").json()["state"]["workspace_id"])
    assert a.post("/api/demo/workshop").status_code == 429


def test_demo_workspace_respects_session_quota(clients, monkeypatch):
    a, _ = clients
    monkeypatch.setattr(settings, "session_max_bytes", 10)
    response = a.post("/api/demo/workshop")
    assert response.status_code == 429 and response.json()["code"] == "session_quota_exceeded"
    assert storage.list_projects() == []


# --- Demo content and generated repair kinds ---

def test_demo_shape_and_golden_score():
    files = demo_workshop.load_demo_files()
    result = analyze(files)
    assert result["score"]["value"] == GOLDEN_SCORE
    assert len([p for p in files if p.endswith(".py")]) >= 4
    assert any(line != line.rstrip() for line in files["legacy.py"].decode().splitlines())
    assert not files["isolated.py"].endswith(b"\n")


def test_all_four_repair_kinds_are_generated_for_the_demo(clients):
    a, _ = clients
    pid = create_demo(a)["project_id"]
    response = a.post(f"/api/workshop/projects/{pid}/repairs/generate")
    assert response.status_code == 201, response.text
    kinds = {r["kind"] for r in response.json()["repairs"]}
    assert kinds == {k.value for k in RepairKind}
    assert any(r["rule_id"] in ("docstring.missing_function", "docstring.missing_class") for r in response.json()["repairs"])


# --- Score verification through the whole API flow ---

@pytest.fixture
def offline(monkeypatch):
    """Ollama unavailable and every outgoing connection blocked (and counted)."""
    attempts: list[str] = []

    class Unavailable:
        def availability(self):
            return Availability(available=False, model=settings.ollama_model, reason="unavailable in test")

    def blocked(*args, **kwargs):
        attempts.append("network")
        raise OSError("network blocked in test")

    monkeypatch.setattr("app.routers.recovery.get_provider", lambda: Unavailable())
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    return attempts


def accept_selected(client, pid: str, kinds: set[str]) -> list[dict]:
    """Generate and accept every repair of the given kinds, regenerating stale ones as needed."""
    generated = client.post(f"/api/workshop/projects/{pid}/repairs/generate")
    assert generated.status_code == 201, generated.text
    accepted: list[dict] = []
    for _ in range(10):
        pending = [r for r in client.get(f"/api/workshop/projects/{pid}/repairs").json()["repairs"]
                   if r["status"] == "proposed" and r["kind"] in kinds]
        if not pending:
            break
        stale = False
        for repair in pending:
            body = {"confirm_behaviour_impact": repair["behaviour_impact"] == "potentially_changing"}
            response = client.post(f"/api/workshop/repairs/{repair['id']}/accept", json=body)
            if response.status_code == 409 and response.json()["code"] == "stale":
                stale = True
                continue
            assert response.status_code == 200, response.text
            accepted.append(response.json())
        if stale:
            assert client.post(f"/api/workshop/projects/{pid}/repairs/regenerate-stale").status_code == 201
    assert accepted and not [r for r in client.get(f"/api/workshop/projects/{pid}/repairs").json()["repairs"]
                             if r["status"] == "proposed" and r["kind"] in kinds]
    return accepted


@pytest.mark.parametrize("kinds", [
    {k.value for k in RepairKind},
    {"trailing_whitespace", "final_newline", "unused_import"},
], ids=["all-kinds", "no-docstrings"])
def test_workshop_demo_scores_match_analyze(clients, offline, kinds):
    a, _ = clients
    before_hashes = demo_hashes()
    created = create_demo(a)
    pid, wid = created["project_id"], created["state"]["workspace_id"]
    assert a.get("/api/ai/availability").json()["available"] is False

    accepted = accept_selected(a, pid, kinds)
    assert {r["kind"] for r in accepted} <= kinds

    reanalysed = a.post(f"/api/workshop/projects/{pid}/reanalyze")
    assert reanalysed.status_code == 201, reanalysed.text
    rid = reanalysed.json()["recovered_project_id"]
    api = a.get(f"/api/projects/{pid}/comparisons/{rid}?include_progress=true").json()
    report = a.get(f"/api/workshop/projects/{pid}/report?recovered_id={rid}").json()

    # Independent recomputation from the ACTUAL workspace contents.
    root = Path(settings.workspace_dir).resolve() / wid
    original_files, working_files = read_tree(root / "original"), read_tree(root / "working")
    assert original_files == demo_workshop.load_demo_files()
    assert working_files != original_files
    original, recovered = analyze(original_files), analyze(working_files)
    expected = compare_snapshots(original, recovered, include_progress=True)
    expected_progress = expected["resurrection_progress"]
    expected_comparison = {k: v for k, v in expected.items() if k != "resurrection_progress"}

    assert original["score"]["value"] == GOLDEN_SCORE
    assert api["comparison"]["score"] == expected["score"]
    assert api["comparison"] == expected_comparison
    assert api["resurrection_progress"] == expected_progress
    assert report["health_score"] == {
        "original": original["score"]["value"], "recovered": recovered["score"]["value"],
        "delta": expected["score"]["delta"],
    }
    assert report["resurrection_progress"]["resolved"] == expected_progress["resolved"]
    assert report["resurrection_progress"]["percent"] == expected_progress["percent"]
    assert expected["score"]["delta"] == pytest.approx(recovered["score"]["value"] - original["score"]["value"], abs=1e-6)

    # A positive delta is only legitimate when a docstring finding was resolved.
    resolved_rules = {item["finding"]["rule_id"] for item in expected["findings"]["resolved"]}
    docstring_resolved = bool(resolved_rules & {"docstring.missing_function", "docstring.missing_class"})
    delta = api["comparison"]["score"]["delta"]
    if delta > 0:
        assert docstring_resolved
    if "docstring_stub" in kinds:
        assert docstring_resolved and delta > 0
    else:
        assert not docstring_resolved  # zero or negative deltas are reported exactly as computed
        assert delta == expected["score"]["delta"] and delta <= 0

    # The flow never needed Ollama or the network, and never touched the demo sources.
    assert offline == []
    assert demo_hashes() == before_hashes
