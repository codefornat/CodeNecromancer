"""Smoke tests for accept, reject and rollback (tasks 4.1-4.5). Full coverage lives in 4.6-4.12."""
import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import sessions, storage, workspace
from app.config import settings
from app.main import app
from app.repairs import engine, store
from app.repairs.models import RepairKind, RepairStatus
from tests.test_phase2a import archive_bytes

ZIP = {"Content-Type": "application/zip"}
FILES = {"a.py": b"import os\nx = 1\n", "b.py": b"x = 1", "c.py": b'"""Doc."""\n'}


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
def ws(clients):
    response = clients[0].post("/api/workshop/workspace?name=w", content=archive_bytes(FILES), headers=ZIP)
    assert response.status_code == 201, response.text
    created = response.json()
    clients[0].post(f"/api/workshop/projects/{created['project_id']}/repairs/generate")
    return created


def working(ws, path):
    return Path(settings.workspace_dir, ws["workspace_id"], "working", path)


def repairs(client, ws):
    return client.get(f"/api/workshop/projects/{ws['project_id']}/repairs").json()


def pick(client, ws, kind, file):
    return next(r for r in repairs(client, ws)["repairs"] if r["kind"] == kind and r["file"] == file and r["status"] == "proposed")


def test_accept_applies_and_records(clients, ws):
    client, _ = clients
    repair = pick(client, ws, "final_newline", "b.py")
    response = client.post(f"/api/workshop/repairs/{repair['id']}/accept")
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["status"], body["apply_seq"]) == ("accepted", 1)
    assert working(ws, "b.py").read_bytes() == b"x = 1\n"
    assert body["post_sha256"] == hashlib.sha256(b"x = 1\n").hexdigest()
    listing = repairs(client, ws)
    assert [h["decision"] for h in listing["history"]] == ["accepted"]
    state = client.get(f"/api/workshop/projects/{ws['project_id']}").json()
    assert state["accepted_count"] == 1 and state["degraded"] is False


def test_potentially_changing_needs_confirmation(clients, ws):
    client, _ = clients
    repair = pick(client, ws, "unused_import", "a.py")
    refused = client.post(f"/api/workshop/repairs/{repair['id']}/accept")
    assert (refused.status_code, refused.json()["code"]) == (422, "confirmation_required")
    assert working(ws, "a.py").read_bytes() == FILES["a.py"]
    ok = client.post(f"/api/workshop/repairs/{repair['id']}/accept", json={"confirm_behaviour_impact": True})
    assert ok.status_code == 200 and working(ws, "a.py").read_bytes() == b"x = 1\n"


def test_reject_changes_no_file(clients, ws):
    client, _ = clients
    repair = pick(client, ws, "final_newline", "b.py")
    response = client.post(f"/api/workshop/repairs/{repair['id']}/reject")
    assert response.status_code == 200 and response.json()["status"] == "rejected"
    assert working(ws, "b.py").read_bytes() == FILES["b.py"]


def test_stale_base_hash_blocks_apply(clients, ws):
    client, _ = clients
    repair = pick(client, ws, "final_newline", "b.py")
    with workspace.workspace_mutation(ws["workspace_id"]) as handle:
        workspace.atomic_write(handle, "b.py", b"x = 2")
    response = client.post(f"/api/workshop/repairs/{repair['id']}/accept")
    assert (response.status_code, response.json()["code"]) == (409, "stale")
    assert working(ws, "b.py").read_bytes() == b"x = 2"
    assert store.find_repair(repair["id"]).status is RepairStatus.STALE


def test_rollback_restores_exact_bytes_and_reports_dependents(clients, ws):
    client, _ = clients
    first = pick(client, ws, "final_newline", "b.py")
    assert client.post(f"/api/workshop/repairs/{first['id']}/accept").status_code == 200
    client.post(f"/api/workshop/projects/{ws['project_id']}/repairs/regenerate-stale")
    second = pick(client, ws, RepairKind.DOCSTRING_STUB.value, "b.py")
    assert client.post(f"/api/workshop/repairs/{second['id']}/accept").status_code == 200
    blocked = client.post(f"/api/workshop/repairs/{first['id']}/rollback")
    assert (blocked.status_code, blocked.json()["code"], blocked.json()["dependents"]) == (409, "dependent_repairs", [second["id"]])
    assert client.post(f"/api/workshop/repairs/{second['id']}/rollback").status_code == 200
    done = client.post(f"/api/workshop/repairs/{first['id']}/rollback")
    assert done.status_code == 200 and done.json()["status"] == "rolled_back"
    assert working(ws, "b.py").read_bytes() == FILES["b.py"]


def test_rollback_conflict_when_file_changed(clients, ws):
    client, _ = clients
    repair = pick(client, ws, "final_newline", "b.py")
    client.post(f"/api/workshop/repairs/{repair['id']}/accept")
    with workspace.workspace_mutation(ws["workspace_id"]) as handle:
        workspace.atomic_write(handle, "b.py", b"other\n")
    response = client.post(f"/api/workshop/repairs/{repair['id']}/rollback")
    assert (response.status_code, response.json()["code"]) == (409, "rollback_conflict")
    assert working(ws, "b.py").read_bytes() == b"other\n"


def test_other_session_gets_404(clients, ws):
    a, b = clients
    repair = pick(a, ws, "final_newline", "b.py")
    foreign = b.post(f"/api/workshop/repairs/{repair['id']}/accept")
    missing = b.post("/api/workshop/repairs/00000000-0000-4000-8000-000000000000/accept")
    assert foreign.status_code == missing.status_code == 404 and foreign.json() == missing.json()


def test_crash_after_replace_rolls_forward_on_reconcile(clients, ws, monkeypatch):
    client, _ = clients
    repair = pick(client, ws, "final_newline", "b.py")

    def crash(*args, **kwargs):
        raise RuntimeError("simulated crash before the DB commit")

    with monkeypatch.context() as m:
        m.setattr(workspace, "commit_journal", crash)
        with pytest.raises(RuntimeError):
            engine.accept_repair(repair["id"], "s")
    assert working(ws, "b.py").read_bytes() == b"x = 1\n"
    assert store.find_repair(repair["id"]).status is RepairStatus.PROPOSED
    for _ in range(2):
        workspace.reconcile_workspace(ws["workspace_id"])
    done = store.find_repair(repair["id"])
    assert (done.status, done.apply_seq) == (RepairStatus.ACCEPTED, 1)


def test_unknown_hash_quarantines_and_blocks_mutation(clients, ws, monkeypatch):
    client, _ = clients
    repair = pick(client, ws, "final_newline", "b.py")
    with monkeypatch.context() as m:
        m.setattr(workspace, "commit_journal", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("crash")))
        with pytest.raises(RuntimeError):
            engine.accept_repair(repair["id"], "s")
    working(ws, "b.py").write_bytes(b"third party\n")  # neither pre nor post
    workspace.reconcile_workspace(ws["workspace_id"])
    assert working(ws, "b.py").read_bytes() == b"third party\n"
    assert client.get(f"/api/workshop/projects/{ws['project_id']}").json()["degraded"] is True
    other = pick(client, ws, "docstring_stub", "b.py")
    response = client.post(f"/api/workshop/repairs/{other['id']}/accept")
    assert (response.status_code, response.json()["code"]) == (409, "workspace_degraded")


def test_reconcile_refuses_while_another_holder_has_the_lock(clients, ws):
    with workspace.workspace_mutation(ws["workspace_id"]):
        result = workspace.recover_interrupted_operations()
        assert result["recovered"] == [] and result["degraded"] == []
        with pytest.raises(Exception) as exc:
            workspace.reconcile_workspace(ws["workspace_id"], wait_seconds=0.05)
        assert exc.value.detail["code"] == "workspace_busy"


def test_stale_epoch_cannot_commit(clients, ws):
    handle = workspace.acquire_lease(ws["workspace_id"], "old")
    conn = storage._connect()
    with conn:
        conn.execute("UPDATE workspace_locks SET holder_token = 'new', lease_epoch = lease_epoch + 1")
    conn.close()
    with pytest.raises(Exception) as exc:
        workspace.commit_journal("missing", handle)
    assert exc.value.detail["code"] == "lease_lost"


def test_heartbeat_renews_and_flags_lost_lease(clients, ws, monkeypatch):
    import time

    monkeypatch.setattr(workspace, "_heartbeat_interval", lambda: 0.05)

    def expiry():
        conn = storage._connect()
        try:
            return conn.execute("SELECT expires_at FROM workspace_locks").fetchone()["expires_at"]
        finally:
            conn.close()

    with workspace.workspace_mutation(ws["workspace_id"]) as handle:
        first = expiry()
        time.sleep(0.3)
        assert expiry() > first and not handle.lost.is_set()
        conn = storage._connect()
        with conn:
            conn.execute("UPDATE workspace_locks SET lease_epoch = lease_epoch + 1")
        conn.close()
        time.sleep(0.3)
        assert handle.lost.is_set()
        with pytest.raises(Exception) as exc:
            workspace.check_epoch(handle)
        assert exc.value.detail["code"] == "lease_lost"
