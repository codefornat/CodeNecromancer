import threading
import time

import pytest
from fastapi import HTTPException

from app import storage, workspace
from app.config import settings

WS = "ws-1"


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "t.sqlite3"))
    conn = storage._connect()
    with conn:
        conn.execute("INSERT INTO projects (id, name, analysis) VALUES ('p', 'p', '{}')")
        conn.execute(
            "INSERT INTO workspaces (id, project_id, original_sha256_manifest) VALUES (?, 'p', '{}')",
            (WS,),
        )
    conn.close()
    yield
    workspace.set_clock(None)


def _lock_rows():
    conn = storage._connect()
    try:
        return conn.execute("SELECT * FROM workspace_locks").fetchall()
    finally:
        conn.close()


def _code(exc):
    return exc.value.status_code, exc.value.detail["code"]


def test_lock_released_after_exception():
    with pytest.raises(RuntimeError):
        with workspace.workspace_mutation(WS, "a"):
            raise RuntimeError("boom")
    assert _lock_rows() == []
    with workspace.workspace_mutation(WS, "b", wait_seconds=0.1):
        pass


def test_lock_released_after_keyboard_interrupt():
    with pytest.raises(KeyboardInterrupt):
        with workspace.workspace_mutation(WS, "a"):
            raise KeyboardInterrupt
    assert _lock_rows() == []
    with workspace.workspace_mutation(WS, "b", wait_seconds=0.1):
        pass


def test_second_acquirer_gets_workspace_busy():
    with workspace.workspace_mutation(WS, "a"):
        with pytest.raises(HTTPException) as exc:
            with workspace.workspace_mutation(WS, "b", wait_seconds=0.1):
                pytest.fail("must not enter")
        assert _code(exc) == (409, "workspace_busy")
        # DB lease alone also refuses (as another process would see it).
        with pytest.raises(HTTPException) as exc:
            workspace.acquire_lease(WS, "c", wait_seconds=0.05)
        assert _code(exc) == (409, "workspace_busy")


def test_stale_epoch_gets_lease_lost_and_cannot_release_new_holder():
    now = [1000.0]
    workspace.set_clock(lambda: now[0])
    old = workspace.acquire_lease(WS, "a")
    workspace.check_epoch(old)
    now[0] += settings.lease_timeout_seconds + 1
    new = workspace.acquire_lease(WS, "b")
    assert new.epoch == old.epoch + 1
    with pytest.raises(HTTPException) as exc:
        workspace.check_epoch(old)
    assert _code(exc) == (409, "lease_lost")
    assert workspace.release_lease(old) is False
    assert len(_lock_rows()) == 1
    workspace.check_epoch(new)
    assert workspace.release_lease(new) is True
    assert _lock_rows() == []


def test_expired_takeover_calls_reconcile_hook_once_before_holder_runs(monkeypatch):
    calls = []
    monkeypatch.setattr(workspace, "reconcile_hook", lambda wid: calls.append(wid))
    now = [1000.0]
    workspace.set_clock(lambda: now[0])
    first = workspace.acquire_lease(WS, "a")
    assert calls == []  # fresh acquisition is not a takeover
    now[0] += settings.lease_timeout_seconds + 1
    with workspace.workspace_mutation(WS, "b") as handle:
        assert calls == [WS]
        assert handle.epoch == first.epoch + 1
    assert calls == [WS]


def test_unexpired_lease_is_not_taken_over():
    now = [1000.0]
    workspace.set_clock(lambda: now[0])
    workspace.acquire_lease(WS, "a")
    now[0] += settings.lease_timeout_seconds - 1
    with pytest.raises(HTTPException) as exc:
        workspace.acquire_lease(WS, "b", wait_seconds=0.05)
    assert _code(exc) == (409, "workspace_busy")


def test_threads_mutually_exclusive():
    active = 0
    overlaps = 0
    entered = 0
    guard = threading.Lock()
    errors = []

    def worker(i):
        nonlocal active, overlaps, entered
        try:
            with workspace.workspace_mutation(WS, f"t{i}", wait_seconds=30):
                with guard:
                    active += 1
                    entered += 1
                    if active > 1:
                        overlaps += 1
                time.sleep(0.01)
                with guard:
                    active -= 1
        except BaseException as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert entered == 10
    assert overlaps == 0
    assert _lock_rows() == []


def test_threads_db_lease_exactly_one_winner():
    results = []
    barrier = threading.Barrier(8)

    def worker(i):
        barrier.wait()
        try:
            results.append(workspace.acquire_lease(WS, f"t{i}", wait_seconds=0.05))
        except HTTPException as e:
            results.append(e.detail["code"])

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    winners = [r for r in results if isinstance(r, workspace.LeaseHandle)]
    assert len(winners) == 1
    assert results.count("workspace_busy") == 7


# --- Storage smoke tests (task 2.7) ---

import hashlib
from pathlib import Path

FILES = {"a.py": b"print(1)\n", "pkg/b.py": b"x = 2\n"}


def _snap(files=FILES):
    return {"file_hashes": {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}}


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "workspace_dir", str(tmp_path / "ws"))
    storage.create_session("sess")
    conn = storage._connect()
    with conn:
        conn.execute("DELETE FROM workspaces WHERE id = ?", (WS,))
    conn.close()
    return tmp_path


def _make():
    return workspace.create_workspace("p", "sess", dict(FILES), _snap())


def test_create_read_write_delete(store):
    wid = _make()
    assert workspace.list_working_files(wid) == ["a.py", "pkg/b.py"]
    assert workspace.read_working_file(wid, "pkg/b.py") == b"x = 2\n"
    conn = storage._connect()
    row = conn.execute("SELECT * FROM workspaces WHERE id = ?", (wid,)).fetchone()
    conn.close()
    assert row["source_manifest_sha256"] and row["file_count"] == 2 and row["bytes_used"] == 15
    with workspace.workspace_mutation(wid) as handle:
        digest = workspace.atomic_write(handle, "a.py", b"print(2)\n")
    assert digest == hashlib.sha256(b"print(2)\n").hexdigest()
    assert workspace.read_working_file(wid, "a.py") == b"print(2)\n"
    original = Path(settings.workspace_dir).resolve() / wid / "original" / "a.py"
    assert original.read_bytes() == b"print(1)\n"  # original unchanged by working edits
    assert workspace.delete_workspace(wid) is True
    assert not (Path(settings.workspace_dir) / wid).exists()
    assert workspace.run_cleanup_pass() == {"deleted": 0, "busy": 0, "pending": 0, "bytes": 0}


def test_integrity_mismatch_leaves_nothing(store):
    bad = {"file_hashes": {**_snap()["file_hashes"], "a.py": "0" * 64}}
    with pytest.raises(HTTPException) as exc:
        workspace.create_workspace("p", "sess", dict(FILES), bad)
    assert _code(exc) == (409, "source_integrity_error")
    assert list(Path(settings.workspace_dir).iterdir()) == []
    conn = storage._connect()
    assert conn.execute("SELECT COUNT(*) FROM workspaces WHERE id != ?", (WS,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM reservations").fetchone()[0] == 0
    conn.close()


def test_resolve_path_rejects_hostile(store):
    wid = _make()
    for bad in ["", "/a.py", "../x", "a/../../x", "C:/x", "a\\b", "\\\\srv\\s", "a.py:ads", "a\x00", "a.py.", "a.py "]:
        with pytest.raises(workspace.WorkspacePathError):
            workspace.resolve_path(wid, bad)


def test_cleanup_skips_busy_then_deletes_and_expiry(store, monkeypatch):
    monkeypatch.setattr(settings, "workspace_ttl_seconds", 10)
    wid = _make()
    future = time.time() + 3600
    workspace.ensure_not_expired(wid)
    with workspace.workspace_mutation(wid):
        assert workspace.run_cleanup_pass(now=future) == {"deleted": 0, "busy": 1, "pending": 0, "bytes": 0}
        assert (Path(settings.workspace_dir) / wid).exists()
    with pytest.raises(HTTPException) as exc:
        workspace.ensure_not_expired(wid, now=future)
    assert _code(exc) == (404, "workspace_not_found")
    assert not (Path(settings.workspace_dir) / wid).exists()
    assert _create_after_delete_row_gone(wid)


def _create_after_delete_row_gone(wid):
    conn = storage._connect()
    try:
        return conn.execute("SELECT 1 FROM workspaces WHERE id = ?", (wid,)).fetchone() is None
    finally:
        conn.close()


def test_cleanup_pass_deletes_expired_next_pass(store, monkeypatch):
    monkeypatch.setattr(settings, "workspace_ttl_seconds", 10)
    wid = _make()
    result = workspace.run_cleanup_pass(now=time.time() + 3600)
    assert result["deleted"] == 1 and result["bytes"] == 30
    assert _create_after_delete_row_gone(wid)


# --- Task 2.12: quota, lifecycle, source and Windows integration tests ---
#
# Lock behaviour (2.14), storage smoke tests (2.7), reserve/release units (2.8), archive name
# rules (2.6), hostile-path properties (2.10) and router basics (2.9) live in their own files.
# Only integration-level cases that those files do not cover are added here.

import io
import json
import os
import subprocess
import zipfile

from pydantic import SecretStr
from fastapi.testclient import TestClient

from app import sessions
from app.archive import UnsafeArchive, read_archive
from app.main import app
from tests.test_phase2a import archive_bytes
from tests.test_archive_names import zip_of

ZIP = {"Content-Type": "application/zip"}


@pytest.fixture
def api(store):
    sessions.reset_rate_limits()
    with TestClient(app) as client:
        yield client


def _upload(client, name="w", files=None):
    response = client.post(
        f"/api/workshop/workspace?name={name}", content=archive_bytes(files or FILES), headers=ZIP
    )
    assert response.status_code == 201, response.text
    return response.json()


def _upload_raw(client, data, name="w"):
    return client.post(f"/api/workshop/workspace?name={name}", content=data, headers=ZIP)


def _count(table, where="1=1"):
    conn = storage._connect()
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]  # noqa: S608 - test constants
    finally:
        conn.close()


def _project_count():
    return len([p for p in storage.list_projects() if p["id"] != "p"])  # "p" is the autouse fixture project


def _ws_dirs():
    base = Path(settings.workspace_dir)
    return [p for p in base.iterdir()] if base.exists() else []


def _assert_nothing_left(projects_before=0):
    assert _count("workspaces") == 0
    assert _count("reservations") == 0
    assert _ws_dirs() == []
    assert _project_count() == projects_before


# -- Limits through the API --


def test_api_global_storage_limit(api, monkeypatch):
    monkeypatch.setattr(settings, "global_storage_bytes", 30)  # one 15-byte upload fits twice, 24 bytes does not
    first = _upload(api, files=FILES)  # 15 bytes
    assert first["bytes_used"] == 15
    response = _upload_raw(api, archive_bytes({"c.py": b"x = 1\n" * 4}))  # 24 bytes, 15 + 24 > 30
    assert (response.status_code, response.json()["code"]) == (413, "global_storage_exceeded")
    assert _count("workspaces") == 1 and _count("reservations") == 0
    assert _project_count() == 1 and len(_ws_dirs()) == 1


def test_api_max_workspaces(api, monkeypatch):
    monkeypatch.setattr(settings, "max_workspaces", 1)
    _upload(api)
    response = _upload_raw(api, archive_bytes(FILES), name="second")
    assert (response.status_code, response.json()["code"]) == (503, "workspace_capacity_reached")
    assert _count("workspaces") == 1 and _count("reservations") == 0
    assert _project_count() == 1 and len(_ws_dirs()) == 1


def test_api_request_body_limit_413_request_too_large(api, monkeypatch):
    monkeypatch.setattr(settings, "max_request_bytes", 10)
    body = archive_bytes(FILES)
    assert len(body) > 10
    response = _upload_raw(api, body)
    assert (response.status_code, response.json()["code"]) == (413, "request_too_large")
    _assert_nothing_left()

    def chunks():  # no Content-Length: the streamed byte count is enforced
        yield body[:8]
        yield body[8:]

    response = api.post("/api/workshop/workspace?name=w", content=chunks(), headers=ZIP)
    assert (response.status_code, response.json()["code"]) == (413, "request_too_large")
    _assert_nothing_left()


# -- TTL expiry and cleanup --


def test_api_lazy_expiry_deletes_workspace_and_row(api, monkeypatch):
    monkeypatch.setattr(settings, "workspace_ttl_seconds", 10)
    created = _upload(api)
    pid, wid = created["project_id"], created["workspace_id"]
    assert created["expires_at"] is not None
    workspace.set_clock(lambda: time.time() + 3600)
    response = api.get(f"/api/workshop/projects/{pid}/files")
    assert (response.status_code, response.json()["code"]) == (404, "workspace_not_found")
    assert not (Path(settings.workspace_dir) / wid).exists()
    assert _count("workspaces") == 0
    # The analysis survives expiry; the Workshop then asks for a reimport.
    assert api.get(f"/api/projects/{pid}/analysis").status_code == 200
    assert api.get(f"/api/workshop/projects/{pid}").json()["code"] == "reimport_required"


def test_cleanup_ignores_unexpired_and_ttl_disabled_workspaces(store, monkeypatch):
    wid = _make()  # local mode: TTL disabled
    assert workspace.run_cleanup_pass(now=time.time() + 10**9) == {"deleted": 0, "busy": 0, "pending": 0, "bytes": 0}
    monkeypatch.setattr(settings, "workspace_ttl_seconds", 3600)
    assert workspace.run_cleanup_pass() == {"deleted": 0, "busy": 0, "pending": 0, "bytes": 0}
    assert (Path(settings.workspace_dir) / wid).is_dir() and _count("workspaces") == 1


def test_pending_deletion_retried_until_directory_is_gone(store, monkeypatch):
    monkeypatch.setattr(workspace, "_RETRY_SLEEP", 0)
    wid = _make()
    root = Path(settings.workspace_dir) / wid
    real_remove = workspace._remove_tree

    def locked(path):
        raise PermissionError("held by another process")

    monkeypatch.setattr(workspace, "_remove_tree", locked)
    assert workspace.delete_workspace(wid) is False
    conn = storage._connect()
    status = conn.execute("SELECT status FROM workspaces WHERE id = ?", (wid,)).fetchone()["status"]
    conn.close()
    assert status == "pending_deletion" and root.is_dir()
    assert _code_of(lambda: workspace.ensure_not_expired(wid)) == (404, "workspace_not_found")

    # A pass while the directory is still locked defers again and keeps the row.
    assert workspace.run_cleanup_pass() == {"deleted": 0, "busy": 0, "pending": 1, "bytes": 0}
    assert _count("workspaces", f"id = '{wid}'") == 1 and root.is_dir()

    # The lock clears: the next pass removes the directory first, then the row.
    monkeypatch.setattr(workspace, "_remove_tree", real_remove)
    result = workspace.run_cleanup_pass()
    assert result["deleted"] == 1 and result["pending"] == 0 and result["bytes"] == 30
    assert not root.exists() and _count("workspaces") == 0
    assert _count("workspace_locks") == 0 and _count("reservations") == 0


def _code_of(call):
    with pytest.raises(HTTPException) as exc:
        call()
    return exc.value.status_code, exc.value.detail["code"]


# -- Concurrency --


def _run_threads(count, target):
    barrier = threading.Barrier(count)
    outcomes = [None] * count

    def runner(i):
        barrier.wait()
        try:
            outcomes[i] = ("ok", target(i))
        except HTTPException as exc:
            outcomes[i] = ("err", exc.detail["code"])
        except BaseException as exc:  # noqa: BLE001
            outcomes[i] = ("crash", repr(exc))

    peak = {"bytes": 0, "workspaces": 0}
    stop = threading.Event()

    def monitor():
        while not stop.is_set():
            usage = sessions.quota_usage()
            peak["bytes"] = max(peak["bytes"], usage["committed_bytes"] + usage["reserved_bytes"])
            # Rows only: between the row insert and the reservation release, a workspace is briefly\n            # counted twice by quota_usage (row + pending reservation). That over-counts, never under-counts.\n            peak["workspaces"] = max(peak["workspaces"], usage["workspaces"])

    watcher = threading.Thread(target=monitor)
    watcher.start()
    threads = [threading.Thread(target=runner, args=(i,)) for i in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    stop.set()
    watcher.join()
    assert not [o for o in outcomes if o[0] == "crash"], outcomes
    return outcomes, peak


def _new_sessions(count):
    for i in range(count):
        storage.create_session(f"s{i}")


def test_concurrent_creates_never_exceed_global_storage(store, monkeypatch):
    monkeypatch.setattr(settings, "global_storage_bytes", 45)  # three 15-byte workspaces
    _new_sessions(10)
    outcomes, peak = _run_threads(10, lambda i: workspace.create_workspace("p", f"s{i}", dict(FILES), _snap()))
    assert [o[0] for o in outcomes].count("ok") == 3
    assert {o[1] for o in outcomes if o[0] == "err"} == {"global_storage_exceeded"}
    assert peak["bytes"] <= 45
    assert sessions.quota_usage() == {"committed_bytes": 45, "reserved_bytes": 0, "workspaces": 3, "pending_workspaces": 0}
    assert _count("reservations") == 0 and len(_ws_dirs()) == 3


def test_concurrent_creates_never_exceed_max_workspaces(store, monkeypatch):
    monkeypatch.setattr(settings, "max_workspaces", 4)
    _new_sessions(10)
    outcomes, peak = _run_threads(10, lambda i: workspace.create_workspace("p", f"s{i}", dict(FILES), _snap()))
    assert [o[0] for o in outcomes].count("ok") == 4
    assert {o[1] for o in outcomes if o[0] == "err"} == {"workspace_capacity_reached"}
    assert peak["workspaces"] <= 4
    assert _count("reservations") == 0 and _count("workspaces") == 4 and len(_ws_dirs()) == 4


def test_failed_concurrent_creates_release_reservations(store, monkeypatch):
    monkeypatch.setattr(settings, "global_storage_bytes", 75)  # five workspaces
    _new_sessions(12)
    bad = {"file_hashes": {**_snap()["file_hashes"], "a.py": "0" * 64}}

    def create(i):
        return workspace.create_workspace("p", f"s{i}", dict(FILES), bad if i % 3 == 0 else _snap())

    outcomes, peak = _run_threads(12, create)
    ok = [o for o in outcomes if o[0] == "ok"]
    assert 1 <= len(ok) <= 5
    assert {o[1] for o in outcomes if o[0] == "err"} <= {"source_integrity_error", "global_storage_exceeded"}
    assert all(outcomes[i][0] == "err" for i in range(0, 12, 3))  # every tampered snapshot failed
    assert peak["bytes"] <= 75
    assert _count("reservations") == 0
    assert _count("workspaces") == len(ok) == len(_ws_dirs())
    assert sessions.quota_usage()["committed_bytes"] == 15 * len(ok)


def test_concurrent_api_uploads_respect_global_limit(store, monkeypatch):
    monkeypatch.setattr(settings, "global_storage_bytes", 30)  # two uploads
    sessions.reset_rate_limits()
    body = archive_bytes(FILES)
    with TestClient(app) as base:
        clients = [TestClient(app) for _ in range(6)]
        try:
            outcomes, peak = _run_threads(
                6, lambda i: clients[i].post("/api/workshop/workspace?name=w", content=body, headers=ZIP).status_code
            )
        finally:
            for c in clients:
                c.close()
        del base
    codes = [o[1] for o in outcomes]
    assert codes.count(201) == 2 and set(codes) <= {201, 413}
    assert peak["bytes"] <= 30
    assert _count("reservations") == 0 and _count("workspaces") == 2
    assert _project_count() == 2 and len(_ws_dirs()) == 2


# -- Source immutability, integrity and reimport --


def _tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(Path(root).rglob("*")) if p.is_file()}


def test_reimport_creates_new_project_and_leaves_old_source_identical(api):
    old = _upload(api, "old")
    old_root = Path(settings.workspace_dir) / old["workspace_id"]
    analysis_before = api.get(f"/api/projects/{old['project_id']}/analysis").content
    source_before = _tree(old_root)

    # Attaching new source to the existing project is refused and changes nothing.
    refused = api.post(f"/api/workshop/projects/{old['project_id']}/workspace", content=archive_bytes(FILES), headers=ZIP)
    assert (refused.status_code, refused.json()["code"]) == (409, "source_immutable")

    new = _upload(api, "new", {"a.py": b"print('changed')\n", "extra.py": b"y = 3\n"})
    assert new["project_id"] != old["project_id"] and new["workspace_id"] != old["workspace_id"]
    assert api.get(f"/api/projects/{old['project_id']}/analysis").content == analysis_before
    assert _tree(old_root) == source_before
    assert api.get(f"/api/workshop/projects/{new['project_id']}/files/extra.py").json()["content"] == "y = 3\n"
    assert api.get(f"/api/workshop/projects/{old['project_id']}/files/extra.py").status_code == 404
    assert _count("workspaces") == 2


def test_legacy_project_reimport_required_then_reimport_leaves_legacy_untouched(api):
    legacy = api.post("/api/projects?name=legacy", content=archive_bytes(FILES), headers=ZIP).json()["id"]
    analysis_before = api.get(f"/api/projects/{legacy}/analysis").content
    blocked = api.get(f"/api/workshop/projects/{legacy}/files")
    assert (blocked.status_code, blocked.json()["code"]) == (409, "reimport_required")
    new = _upload(api, "reimported")
    assert new["project_id"] != legacy
    assert api.get(f"/api/projects/{legacy}/analysis").content == analysis_before
    assert api.get(f"/api/workshop/projects/{legacy}").json()["code"] == "reimport_required"
    assert _count("workspaces", f"project_id = '{legacy}'") == 0


def test_api_snapshot_hash_tamper_is_source_integrity_error(api, monkeypatch):
    from app.routers import workshop as workshop_router

    real = workshop_router.analyze

    def tampered(files):
        analysis = real(files)
        analysis["snapshot"]["file_hashes"]["a.py"] = "f" * 64
        return analysis

    monkeypatch.setattr(workshop_router, "analyze", tampered)
    response = _upload_raw(api, archive_bytes(FILES))
    assert (response.status_code, response.json()["code"]) == (409, "source_integrity_error")
    _assert_nothing_left()


def test_snapshot_with_missing_or_extra_path_is_source_integrity_error(store):
    for hashes in (
        {k: v for k, v in _snap()["file_hashes"].items() if k != "pkg/b.py"},
        {**_snap()["file_hashes"], "ghost.py": "0" * 64},
    ):
        with pytest.raises(HTTPException) as exc:
            workspace.create_workspace("p", "sess", dict(FILES), {"file_hashes": hashes})
        assert _code(exc) == (409, "source_integrity_error")
    _assert_nothing_left_workspace_level()


def _assert_nothing_left_workspace_level():
    assert _count("workspaces") == 0 and _count("reservations") == 0 and _ws_dirs() == []


def test_original_tampered_on_disk_before_verification_is_source_integrity_error(store, monkeypatch):
    real_split = workspace._split_relpath

    def tampering_split(rel):
        if rel == "pkg/b.py":  # a.py is already stored by now; corrupt it before verification
            (next(Path(settings.workspace_dir).iterdir()) / "original" / "a.py").write_bytes(b"print('evil')\n")
        return real_split(rel)

    monkeypatch.setattr(workspace, "_split_relpath", tampering_split)
    with pytest.raises(HTTPException) as exc:
        _make()
    assert _code(exc) == (409, "source_integrity_error")
    _assert_nothing_left_workspace_level()


# -- Public vs local mode deletion --


@pytest.mark.parametrize("mode", ["local", "public"])
def test_project_delete_removes_workspace_directory_in_both_modes(api, monkeypatch, mode):
    monkeypatch.setattr(settings, "deployment_mode", mode)
    monkeypatch.setattr(settings, "session_secret", SecretStr("s" * 32))
    monkeypatch.setattr(settings, "public_uploads_enabled", True)  # public mode disables uploads by default
    created = _upload(api)
    root = Path(settings.workspace_dir) / created["workspace_id"]
    assert root.is_dir()
    assert (created["expires_at"] is not None) == (mode == "public")  # public mode defaults to a 24 h TTL
    assert api.delete(f"/api/projects/{created['project_id']}").status_code == 204
    assert not root.exists()
    _assert_nothing_left()


# -- Windows and hostile-name cases through real ZIPs --


def _upload_names(client, *names):
    return _upload_raw(client, zip_of(*names))


@pytest.mark.parametrize(
    "name",
    [
        "con.py", "NUL", "pkg/aux.py", "COM1.py",  # reserved device names
        "bad.py.", "pkg./a.py", "pkg /a.py", "a.py ",  # trailing dots and spaces
        "a.py:stream", "a.py::$DATA", "C:/x.py",  # alternate data streams and drive letters
        "PROGRA~1/a.py", "abc~12.py",  # 8.3 short names
        "//?/C:/x.py", "\\\\?\\C:\\x.py", "/abs.py", "../x.py",  # extended prefix, absolute, traversal
    ],
)
def test_upload_rejects_windows_hostile_names_without_side_effects(api, name):
    response = _upload_names(api, name)
    assert (response.status_code, response.json()["code"]) == (400, "invalid_name")
    _assert_nothing_left()


def test_upload_case_insensitive_collision_and_long_path(api, monkeypatch):
    response = _upload_names(api, "pkg/a.py", "PKG/A.PY")
    assert (response.status_code, response.json()["code"]) == (400, "name_collision")
    monkeypatch.setattr(settings, "max_path_length", 20)
    response = _upload_names(api, "d" * 25 + "/a.py")
    assert (response.status_code, response.json()["code"]) == (400, "path_too_long")
    _assert_nothing_left()


def _zip_with(members):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def test_read_archive_file_count_and_uncompressed_size_limits():
    three = _zip_with({"a.py": b"a = 1\n", "b.py": b"b = 1\n", "c.py": b"c = 1\n"})
    assert len(read_archive(three, 3, 1000)) == 3
    with pytest.raises(UnsafeArchive) as too_many:
        read_archive(three, 2, 1000)
    assert too_many.value.code == "archive_too_many_files"
    bomb = _zip_with({"big.py": b"#" * 1_000_000})  # compresses to roughly 1 KiB
    assert len(bomb) < 10_000
    with pytest.raises(UnsafeArchive) as too_big:
        read_archive(bomb, 10, 100_000)
    assert too_big.value.code == "archive_uncompressed_too_large"
    assert len(read_archive(bomb, 10, 1_000_000)["big.py"]) == 1_000_000


def test_upload_archive_limits_via_api_leave_nothing_behind(api, monkeypatch):
    monkeypatch.setattr(settings, "max_archive_files", 2)
    response = _upload_raw(api, _zip_with({"a.py": b"a = 1\n", "b.py": b"b = 1\n", "c.py": b"c = 1\n"}))
    assert response.status_code == 413 and response.json()["code"] == "archive_too_many_files" and "detail" in response.json()
    monkeypatch.setattr(settings, "max_archive_files", 1000)
    monkeypatch.setattr(settings, "max_uncompressed_bytes", 100)
    response = _upload_raw(api, _zip_with({"big.py": b"#" * 5000}))
    assert response.status_code == 413 and response.json()["code"] == "archive_uncompressed_too_large"
    _assert_nothing_left()


def test_read_hostile_names_via_api_never_succeeds_or_500s(api):
    pid = _upload(api)["project_id"]
    base = f"/api/workshop/projects/{pid}/files/"
    for hostile in ["a.py:stream", "a.py::$DATA", "%5C%5C%3F%5CC%3A%5Cx.py", "a.py.", "a.py%20", "con.py", "nul", "PROGRA~1", "A.PY%2e"]:
        response = api.get(base + hostile)
        assert response.status_code in (400, 404), (hostile, response.status_code, response.text)
    assert api.get(base + "a.py").status_code == 200


def _same_file_on_case_insensitive_fs(tmp_path):
    probe = tmp_path / "CaseProbe.txt"
    probe.write_text("x")
    return (tmp_path / "caseprobe.txt").exists()


def test_filesystem_case_collision_is_rejected_at_storage_layer(store):
    if not _same_file_on_case_insensitive_fs(store):
        pytest.skip("case-sensitive filesystem: A.py and a.py can coexist")
    files = {"a.py": b"x = 1\n", "A.py": b"x = 2\n"}  # bypasses archive validation on purpose
    with pytest.raises(HTTPException) as exc:
        workspace.create_workspace("p", "sess", files, _snap(files))
    assert _code(exc) == (409, "source_integrity_error")
    _assert_nothing_left_workspace_level()


# -- Junctions and reparse points (Windows) --


def _junction(link, target):
    if os.name != "nt":
        pytest.skip("directory junctions exist only on Windows")
    result = subprocess.run(  # noqa: S603 - fixed argv, test-controlled paths, no shell
        ["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True, timeout=30
    )
    if result.returncode != 0 or not os.path.lexists(link):
        pytest.skip(f"mklink /J unavailable: {(result.stderr or result.stdout).strip()}")


@pytest.fixture
def outside(tmp_path):
    target = tmp_path / "outside"
    target.mkdir()
    (target / "sentinel.txt").write_text("keep me")
    (target / "secret.py").write_text("SECRET = 1\n")
    return target


def test_junction_in_working_tree_is_a_reparse_point_and_rejected(store, outside):
    wid = _make()
    link = Path(settings.workspace_dir) / wid / "working" / "linkdir"
    _junction(link, outside)
    assert workspace._is_link(link) and not workspace._is_link(outside)
    for rel in ("linkdir", "linkdir/secret.py", "linkdir/new.py"):
        with pytest.raises(workspace.WorkspacePathError) as exc:
            workspace.resolve_path(wid, rel)
        assert _code(exc) == (400, "invalid_path")
    with pytest.raises(workspace.WorkspacePathError):
        workspace.list_working_files(wid)
    with pytest.raises(workspace.WorkspacePathError):
        workspace.read_working_file(wid, "linkdir/secret.py")
    with pytest.raises(workspace.WorkspacePathError):
        with workspace.workspace_mutation(wid) as handle:
            workspace.atomic_write(handle, "linkdir/secret.py", b"pwned\n")
    assert (outside / "secret.py").read_text() == "SECRET = 1\n"
    assert not (outside / "new.py").exists()


def test_junction_via_api_is_rejected_and_target_never_read(api, outside):
    created = _upload(api)
    link = Path(settings.workspace_dir) / created["workspace_id"] / "working" / "linkdir"
    _junction(link, outside)
    base = f"/api/workshop/projects/{created['project_id']}/files"
    response = api.get(f"{base}/linkdir/secret.py")
    assert (response.status_code, response.json()["code"]) == (400, "invalid_path")
    assert "SECRET" not in response.text
    response = api.get(base)
    assert (response.status_code, response.json()["code"]) == (400, "invalid_path")


def test_working_directory_replaced_by_junction_is_rejected(store, outside):
    wid = _make()
    root = Path(settings.workspace_dir) / wid
    (root / "working").rename(root / "working_real")
    _junction(root / "working", outside)
    for call in (
        lambda: workspace.resolve_path(wid, "secret.py"),
        lambda: workspace.read_working_file(wid, "secret.py"),
        lambda: workspace.list_working_files(wid),
    ):
        with pytest.raises(workspace.WorkspacePathError) as exc:
            call()
        assert _code(exc) == (400, "invalid_path")


@pytest.mark.parametrize("how", ["delete_workspace", "cleanup_pass", "project_delete_api"])
def test_cleanup_of_workspace_with_junction_keeps_junction_target(api, outside, monkeypatch, how):
    created = _upload(api)
    wid = created["workspace_id"]
    root = Path(settings.workspace_dir) / wid
    _junction(root / "working" / "linkdir", outside)
    _junction(root / "original" / "linkdir", outside)
    sentinel = outside / "sentinel.txt"
    if how == "delete_workspace":
        assert workspace.delete_workspace(wid) is True
    elif how == "cleanup_pass":
        monkeypatch.setattr(settings, "workspace_ttl_seconds", 10)
        assert workspace.run_cleanup_pass(now=time.time() + 3600)["deleted"] == 1
    else:
        assert api.delete(f"/api/projects/{created['project_id']}").status_code == 204
    assert not root.exists() and _count("workspaces") == 0
    assert sentinel.read_text() == "keep me"
    assert (outside / "secret.py").read_text() == "SECRET = 1\n"
