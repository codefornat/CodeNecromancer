"""Focused tests for the Workshop router skeleton (task 2.9)."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import sessions, storage
from app.analysis import analyze
from app.config import settings
from app.main import app
from tests.test_phase2a import archive_bytes

ZIP = {"Content-Type": "application/zip"}
FILES = {"a.py": b"def f():\n    pass\n", "pkg/b.py": b"x = 1\n"}
MISSING = {"detail": "Project not found"}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "projects.sqlite3"))
    monkeypatch.setattr(settings, "workspace_dir", str(tmp_path / "ws"))
    sessions.reset_rate_limits()


@pytest.fixture
def clients():
    with TestClient(app) as a, TestClient(app) as b:
        yield a, b


def workshop_upload(client, name="w"):
    response = client.post(f"/api/workshop/workspace?name={name}", content=archive_bytes(FILES), headers=ZIP)
    assert response.status_code == 201, response.text
    return response.json()


def test_upload_creates_project_and_workspace_and_files_work(clients):
    a, _ = clients
    created = workshop_upload(a)
    pid = created["project_id"]
    assert created["file_count"] == 2 and created["status"] == "ready"
    assert Path(settings.workspace_dir, created["workspace_id"], "working", "a.py").is_file()
    assert a.get(f"/api/projects/{pid}/analysis").status_code == 200
    assert a.get(f"/api/workshop/projects/{pid}").json()["workspace_id"] == created["workspace_id"]
    listing = a.get(f"/api/workshop/projects/{pid}/files").json()["files"]
    assert [f["path"] for f in listing] == ["a.py", "pkg/b.py"]
    content = a.get(f"/api/workshop/projects/{pid}/files/pkg/b.py").json()
    assert content["content"] == "x = 1\n" and content["size"] == 6
    assert a.get(f"/api/workshop/projects/{pid}/files/..%2Fa.py").status_code in (400, 404)
    assert a.get(f"/api/workshop/projects/{pid}/files/missing.py").status_code == 404


def test_legacy_project_is_reimport_required(clients):
    a, _ = clients
    legacy = storage.create_project("legacy", analyze(FILES))["id"]
    for suffix in ("", "/files"):
        response = a.get(f"/api/workshop/projects/{legacy}{suffix}")
        assert response.status_code == 409
        assert response.json()["code"] == "reimport_required"
        assert "Reimport" in response.json()["detail"]
    assert workspace_count() == 0


def workspace_count():
    conn = storage._connect()
    try:
        return conn.execute("SELECT COUNT(*) FROM workspaces").fetchone()[0]
    finally:
        conn.close()


def test_existing_project_is_source_immutable(clients):
    a, _ = clients
    pid = workshop_upload(a)["project_id"]
    plain = a.post("/api/projects?name=p", content=archive_bytes(FILES), headers=ZIP).json()["id"]
    for target in (pid, plain):
        response = a.post(f"/api/workshop/projects/{target}/workspace", content=archive_bytes(FILES), headers=ZIP)
        assert response.status_code == 409
        assert response.json()["code"] == "source_immutable"
    assert workspace_count() == 1  # nothing attached to the plain project


def test_cross_session_404_identical_to_missing(clients):
    a, b = clients
    pid = workshop_upload(a)["project_id"]
    missing = "00000000-0000-4000-8000-000000000000"
    for suffix in ("", "/files", "/files/a.py", "/workspace"):
        method = b.post if suffix == "/workspace" else b.get
        other = method(f"/api/workshop/projects/{pid}{suffix}")
        absent = method(f"/api/workshop/projects/{missing}{suffix}")
        assert (other.status_code, other.json()) == (404, MISSING)
        assert (absent.status_code, absent.json()) == (404, MISSING)


def test_public_unhealthy_isolation_fails_closed_but_demo_analysis_works(clients, monkeypatch):
    a, _ = clients
    pid = workshop_upload(a)["project_id"]
    monkeypatch.setattr(settings, "deployment_mode", "public")
    monkeypatch.setattr(sessions, "isolation_healthy", lambda: False)
    body = archive_bytes(FILES)
    requests = [
        ("POST", "/api/workshop/workspace?name=w", {"content": body, "headers": ZIP}),
        ("POST", "/api/projects?name=p", {"content": body, "headers": ZIP}),
        ("POST", f"/api/projects/{pid}/versions?name=v", {"content": body, "headers": ZIP}),
        ("POST", f"/api/projects/{pid}/recovery-plan", {}),
        ("GET", f"/api/workshop/projects/{pid}/files", {}),
    ]
    for method, url, kwargs in requests:
        response = a.request(method, url, **kwargs)
        assert response.status_code == 503, url
        assert response.json()["code"] == "isolation_unavailable"
    assert a.get("/api/demo/analysis").status_code == 200
    assert a.get("/api/session").json()["isolation_healthy"] is False


def test_local_mode_unaffected_by_isolation_helper(clients, monkeypatch):
    a, _ = clients
    monkeypatch.setattr(sessions, "isolation_healthy", lambda: False)  # ignored outside public mode
    assert a.post("/api/projects?name=p", content=archive_bytes(FILES), headers=ZIP).status_code == 201


def test_delete_project_removes_workspace_dir_and_owner_rows(clients):
    a, _ = clients
    created = workshop_upload(a)
    root = Path(settings.workspace_dir, created["workspace_id"])
    assert root.is_dir()
    assert a.delete(f"/api/projects/{created['project_id']}").status_code == 204
    assert not root.exists()
    assert workspace_count() == 0
    assert storage.get_owner("workspace", created["workspace_id"]) is None
    assert storage.get_owner("project", created["project_id"]) is None


def test_delete_project_without_workspace_still_works(clients):
    a, _ = clients
    pid = a.post("/api/projects?name=p", content=archive_bytes(FILES), headers=ZIP).json()["id"]
    assert a.delete(f"/api/projects/{pid}").status_code == 204
