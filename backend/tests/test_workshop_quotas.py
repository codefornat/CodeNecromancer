import tempfile
import threading
from uuid import uuid4

import pytest
from fastapi import HTTPException
from hypothesis import HealthCheck, given, settings as hsettings, strategies as st

from app import sessions, storage
from app.config import settings

LIMITS = dict(
    workspace_max_bytes=100,
    workspace_max_files=10,
    global_storage_bytes=1000,
    max_workspaces=50,
    session_max_projects=50,
    session_max_workspaces=50,
    session_max_bytes=1000,
)


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "projects.sqlite3"))
    for key, value in LIMITS.items():
        monkeypatch.setattr(settings, key, value)
    return tmp_path


def seed_workspace(session: str, bytes_used: int = 0, files: int = 0) -> str:
    storage.create_session(session)
    project = storage.create_project("p", {})["id"]
    storage.set_owner("project", project, session)
    ws = str(uuid4())
    with storage._connect() as conn:
        conn.execute(
            "INSERT INTO workspaces (id, project_id, owner_session_hash, original_sha256_manifest, bytes_used, file_count)"
            " VALUES (?, ?, ?, '{}', ?, ?)",
            (ws, project, session, bytes_used, files),
        )
    return ws


def error_of(**kwargs):
    with pytest.raises(HTTPException) as info:
        sessions.reserve(**kwargs)
    return info.value.status_code, info.value.detail["code"]


def test_upload_too_large_is_archive_too_large(db):
    assert error_of(session_hash="s", kind="upload", bytes=101) == (413, "archive_too_large")
    assert error_of(session_hash="s", kind="upload", bytes=1, files=11) == (413, "archive_too_large")
    assert sessions.quota_usage()["reserved_bytes"] == 0


@pytest.mark.parametrize("kind", ["growth", "backup", "journal"])
def test_workspace_growth_kinds_raise_workspace_quota_exceeded(db, kind):
    ws = seed_workspace("s", bytes_used=90)
    assert error_of(session_hash="s", kind=kind, bytes=11, workspace_id=ws) == (413, "workspace_quota_exceeded")
    held = sessions.reserve("s", kind, 10, workspace_id=ws)
    assert error_of(session_hash="s", kind=kind, bytes=1, workspace_id=ws) == (413, "workspace_quota_exceeded")
    sessions.release(held.id, True)
    assert sessions.quota_usage()["committed_bytes"] == 100


def test_global_storage_exceeded_counts_commits_and_reservations(db, monkeypatch):
    monkeypatch.setattr(settings, "global_storage_bytes", 150)
    seed_workspace("a", bytes_used=100)
    sessions.reserve("b", "upload", 40)
    assert error_of(session_hash="c", kind="upload", bytes=11) == (413, "global_storage_exceeded")
    sessions.reserve("c", "upload", 10)


def test_workspace_capacity_includes_reservations(db, monkeypatch):
    monkeypatch.setattr(settings, "max_workspaces", 2)
    seed_workspace("a")
    held = sessions.reserve("b", "upload", 1)
    assert error_of(session_hash="c", kind="upload", bytes=1) == (503, "workspace_capacity_reached")
    sessions.release(held.id, False)
    sessions.reserve("c", "upload", 1)


def test_session_quota_projects_workspaces_bytes(db, monkeypatch):
    monkeypatch.setattr(settings, "session_max_projects", 2)
    seed_workspace("s")
    sessions.reserve("s", "upload", 1)
    assert error_of(session_hash="s", kind="upload", bytes=1) == (429, "session_quota_exceeded")
    sessions.reserve("other", "upload", 1)  # another session is unaffected

    monkeypatch.setattr(settings, "session_max_projects", 50)
    monkeypatch.setattr(settings, "session_max_workspaces", 2)
    assert error_of(session_hash="s", kind="upload", bytes=1) == (429, "session_quota_exceeded")

    monkeypatch.setattr(settings, "session_max_workspaces", 50)
    monkeypatch.setattr(settings, "session_max_bytes", 50)
    sessions.reserve("s", "upload", 48)
    assert error_of(session_hash="s", kind="upload", bytes=2) == (429, "session_quota_exceeded")


def test_release_commit_folds_into_workspace_and_abort_does_not(db):
    ws = seed_workspace("s", bytes_used=10, files=1)
    sessions.release(sessions.reserve("s", "growth", 5, 2, workspace_id=ws).id, False)
    sessions.release(sessions.reserve("s", "backup", 7, 1, workspace_id=ws).id, True)
    with storage._connect() as conn:
        row = conn.execute("SELECT bytes_used, file_count FROM workspaces WHERE id = ?", (ws,)).fetchone()
    assert (row[0], row[1]) == (17, 2)
    assert sessions.quota_usage()["reserved_bytes"] == 0


def test_upload_commit_folds_into_new_workspace(db):
    held = sessions.reserve("s", "upload", 30, 3)
    ws = seed_workspace("s")
    sessions.release(held.id, True, workspace_id=ws)
    assert sessions.quota_usage()["committed_bytes"] == 30


def test_double_release_is_safe(db):
    ws = seed_workspace("s")
    held = sessions.reserve("s", "growth", 5, 1, workspace_id=ws)
    sessions.release(held.id, True)
    sessions.release(held.id, True)
    sessions.release(held.id, False)
    sessions.release("does-not-exist", True)
    assert sessions.quota_usage()["committed_bytes"] == 5


def test_context_manager_releases_on_exception_and_commits_on_success(db):
    ws = seed_workspace("s")
    with pytest.raises(RuntimeError):
        with sessions.reservation("s", "growth", 9, workspace_id=ws):
            assert sessions.quota_usage()["reserved_bytes"] == 9
            raise RuntimeError("request failed")
    usage = sessions.quota_usage()
    assert (usage["reserved_bytes"], usage["committed_bytes"]) == (0, 0)
    with sessions.reservation("s", "growth", 9, workspace_id=ws):
        pass
    usage = sessions.quota_usage()
    assert (usage["reserved_bytes"], usage["committed_bytes"]) == (0, 9)


def test_startup_cleanup_removes_stale_rows(db):
    sessions.reserve("s", "upload", 5)
    sessions.reserve("t", "upload", 6)
    assert sessions.clear_stale_reservations() == 2
    assert sessions.quota_usage()["reserved_bytes"] == 0


def test_lifespan_clears_stale_reservations(db):
    from fastapi.testclient import TestClient

    from app.main import app

    sessions.reserve("s", "upload", 5)
    with TestClient(app):
        assert sessions.quota_usage()["reserved_bytes"] == 0


def test_invalid_arguments(db):
    with pytest.raises(ValueError):
        sessions.reserve("s", "bogus", 1)
    with pytest.raises(ValueError):
        sessions.reserve("s", "growth", 1)
    with pytest.raises(ValueError):
        sessions.reserve("s", "upload", 1, workspace_id="x")


def test_concurrent_reservations_never_exceed_limits(db, monkeypatch):
    monkeypatch.setattr(settings, "global_storage_bytes", 300)
    monkeypatch.setattr(settings, "max_workspaces", 7)
    monkeypatch.setattr(settings, "session_max_workspaces", 3)
    monkeypatch.setattr(settings, "session_max_bytes", 150)
    sess = [f"s{i}" for i in range(4)]
    for s in sess:
        storage.create_session(s)
    threads_n = 24
    barrier = threading.Barrier(threads_n)
    granted: list[sessions.Reservation] = []
    codes: list[str] = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def worker(i: int) -> None:
        try:
            barrier.wait()
            for _ in range(3):
                try:
                    r = sessions.reserve(sess[i % 4], "upload", 30 + (i % 3) * 10, 1)
                    with lock:
                        granted.append(r)
                except HTTPException as exc:
                    with lock:
                        codes.append(exc.detail["code"])
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(threads_n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert len(granted) + len(codes) == threads_n * 3
    total = sessions.quota_usage()
    assert total["reserved_bytes"] == sum(r.bytes for r in granted) <= 300
    assert total["pending_workspaces"] == len(granted) <= 7
    for s in sess:
        mine = [r for r in granted if r.session_hash == s]
        assert len(mine) <= 3 and sum(r.bytes for r in mine) <= 150
    assert codes and set(codes) <= {"global_storage_exceeded", "workspace_capacity_reached", "session_quota_exceeded"}


op_strategy = st.lists(
    st.one_of(
        st.tuples(st.just("reserve"), st.sampled_from(["a", "b"]), st.sampled_from([None, 0, 1]), st.integers(0, 60), st.integers(0, 6)),
        st.tuples(st.just("release"), st.integers(0, 30), st.booleans()),
    ),
    max_size=30,
)


@hsettings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(ops=op_strategy)
def test_accounting_matches_live_reservations(ops):
    saved = {k: getattr(settings, k) for k in [*LIMITS, "database_path"]}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        try:
            settings.database_path = f"{tmp}/projects.sqlite3"
            for key, value in {**LIMITS, "global_storage_bytes": 220, "max_workspaces": 4, "session_max_workspaces": 3, "session_max_bytes": 150, "workspace_max_bytes": 80}.items():
                setattr(settings, key, value)
            ws_ids = [seed_workspace("a", 10, 1), seed_workspace("b", 20, 2)]
            committed = {ws_ids[0]: 10, ws_ids[1]: 20}
            files = {ws_ids[0]: 1, ws_ids[1]: 2}
            live: list[sessions.Reservation] = []
            for op in ops:
                if op[0] == "reserve":
                    _, s, target, nbytes, nfiles = op
                    ws = None if target is None else ws_ids[target]
                    kind = "upload" if ws is None else "growth"
                    try:
                        live.append(sessions.reserve(s, kind, nbytes, nfiles, workspace_id=ws))
                    except HTTPException:
                        pass
                elif live:
                    r = live.pop(op[1] % len(live))
                    sessions.release(r.id, op[2], workspace_id=None)
                    if op[2] and r.workspace_id:
                        committed[r.workspace_id] += r.bytes
                        files[r.workspace_id] += r.files
                usage = sessions.quota_usage()
                assert usage["committed_bytes"] == sum(committed.values())
                assert usage["reserved_bytes"] == sum(r.bytes for r in live)
                assert usage["pending_workspaces"] == sum(1 for r in live if r.workspace_id is None)
                assert usage["committed_bytes"] + usage["reserved_bytes"] <= settings.global_storage_bytes
                assert usage["workspaces"] + usage["pending_workspaces"] <= settings.max_workspaces
                for s in ("a", "b"):
                    su = sessions.quota_usage(s)
                    assert su["committed_bytes"] + su["reserved_bytes"] <= settings.session_max_bytes
                    assert su["workspaces"] + su["pending_workspaces"] <= settings.session_max_workspaces
                for ws in ws_ids:
                    held = sum(r.bytes for r in live if r.workspace_id == ws)
                    assert committed[ws] + held <= settings.workspace_max_bytes
        finally:
            for key, value in saved.items():
                setattr(settings, key, value)
