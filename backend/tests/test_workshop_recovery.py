"""Property 10: crash-safe atomic apply (task 4.9).

A crash is simulated by raising ``Crash`` (a BaseException) from the patched step, with the cleanup a
surviving process would run (reservation release, lease release) disabled. "Restart" then expires the
dead holder's lease, clears the in-process lock registry and stale reservations, and reconciles.
"""
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings as hsettings, strategies as st

from app import sessions, storage, workspace
from app.config import settings
from app.main import app
from app.repairs import engine, store
from app.repairs.models import RepairStatus
from tests.test_phase2a import archive_bytes

ZIP = {"Content-Type": "application/zip"}
POINTS = (1, 2, 3, 4)
EXPIRED = "1970-01-01T00:00:00.000000Z"


class Crash(BaseException):
    """Simulated process death."""


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "projects.sqlite3"))
    monkeypatch.setattr(settings, "workspace_dir", str(tmp_path / "ws"))
    monkeypatch.setattr(settings, "max_workspaces", 100000)
    sessions.reset_rate_limits()
    with TestClient(app):  # lifespan creates the schema
        yield
    workspace._registry.clear()


class Env:
    def __init__(self, workspace_id: str, repair_id: str, content: bytes) -> None:
        self.wid, self.rid, self.content = workspace_id, repair_id, content

    @property
    def path(self) -> Path:
        return Path(settings.workspace_dir, self.wid, "working", "m.py")


def make_env(content: bytes) -> Env:
    """A fresh workspace (own session) holding m.py=content with its final_newline repair proposed."""
    sessions.reset_rate_limits()
    client = TestClient(app)  # no lifespan: no startup recovery; own cookie jar = own session
    response = client.post("/api/workshop/workspace?name=w", content=archive_bytes({"m.py": content}), headers=ZIP)
    assert response.status_code == 201, response.text
    created = response.json()
    client.post(f"/api/workshop/projects/{created['project_id']}/repairs/generate")
    repair = next(r for r in store.list_repairs(created["workspace_id"], RepairStatus.PROPOSED)
                  if r.kind.value == "final_newline")
    return Env(created["workspace_id"], repair.id, content)


def snapshot(env: Env) -> dict:
    conn = storage._connect()
    try:
        return {
            "repairs": [tuple(r) for r in conn.execute(
                "SELECT id, status, apply_seq, post_sha256 FROM repairs WHERE workspace_id = ? ORDER BY id", (env.wid,))],
            "journal": [tuple(r) for r in conn.execute(
                "SELECT id, state, needs_attention, apply_seq FROM operation_journal WHERE workspace_id = ? "
                "ORDER BY started_at, id", (env.wid,))],
            "workspace": tuple(conn.execute(
                "SELECT degraded, bytes_used, next_apply_seq FROM workspaces WHERE id = ?", (env.wid,)).fetchone()),
            "file": env.path.read_bytes(),
            "files": workspace.list_working_files(env.wid),
        }
    finally:
        conn.close()


def inject(point: int) -> ExitStack:
    """Patch the step for ``point`` to raise Crash and disable survivor cleanup."""
    stack = ExitStack()

    def boom(*args, **kwargs):
        raise Crash

    stack.enter_context(patch.object(sessions, "release", lambda *a, **k: None))
    stack.enter_context(patch.object(workspace, "release_lease", lambda handle: False))
    if point == 1:
        stack.enter_context(patch.object(workspace, "_replace_with_retry", boom))
    elif point == 2:
        stack.enter_context(patch.object(workspace, "mark_file_replaced", boom))
    elif point == 3:
        stack.enter_context(patch.object(workspace, "commit_journal", boom))
    else:
        real = workspace.commit_journal

        def commit_then_die(*args, **kwargs):
            real(*args, **kwargs)
            raise Crash

        stack.enter_context(patch.object(workspace, "commit_journal", commit_then_die))
    return stack


def simulate_restart(env: Env) -> None:
    conn = storage._connect()
    try:
        with conn:
            conn.execute("UPDATE workspace_locks SET expires_at = ?", (EXPIRED,))
    finally:
        conn.close()
    workspace._registry.clear()
    sessions.clear_stale_reservations()


def temp_files(env: Env) -> list[str]:
    return [p.name for p in env.path.parent.iterdir() if p.name.startswith(".tmp-")]


def exercise(point: int, op: str, content: bytes) -> None:
    env = make_env(content)
    original = env.path.read_bytes()
    assert original == content
    new = engine._rebuild(store.find_repair(env.rid), original).new_bytes
    assert new != original
    if op == "apply":
        prior, target, before, after = original, new, RepairStatus.PROPOSED, RepairStatus.ACCEPTED
        action = engine.accept_repair
    else:
        engine.accept_repair(env.rid, "s")
        assert env.path.read_bytes() == new
        prior, target, before, after = new, original, RepairStatus.ACCEPTED, RepairStatus.ROLLED_BACK
        action = engine.rollback_repair

    with inject(point), pytest.raises(Crash):
        action(env.rid, "s")
    if point == 1:  # the dying process leaves its temp file behind
        (env.path.parent / ".tmp-deadbeef").write_bytes(b"partial")

    simulate_restart(env)
    runs = []
    for _ in range(2):
        result = workspace.recover_interrupted_operations()
        assert env.wid not in result["degraded"] and env.wid not in result["failed"]
        runs.append(snapshot(env))
    workspace.reconcile_workspace(env.wid)
    runs.append(snapshot(env))
    assert runs[0] == runs[1] == runs[2]  # (c) the second and later runs change nothing
    final = runs[0]

    replaced = point >= 2
    assert final["file"] in (prior, target)  # (a) entirely prior or entirely new
    assert final["file"] == (target if replaced else prior)
    assert temp_files(env) == [] and final["files"] == ["m.py"]  # no temp leftovers
    status = store.find_repair(env.rid).status  # (b) status agrees with the file
    assert status is (after if replaced else before)
    assert all(row[1] in ("committed", "aborted") and row[2] == 0 for row in final["journal"])  # (c)
    assert final["journal"][-1][1] == ("committed" if replaced else "aborted")
    assert final["workspace"][0] == 0  # not degraded
    assert sessions.quota_usage()["reserved_bytes"] == 0  # (d)
    assert final["workspace"][1] >= 0
    followup(env, op, replaced, original, new)  # (e)


def followup(env: Env, op: str, replaced: bool, original: bytes, new: bytes) -> None:
    if op == "apply":
        if replaced:
            engine.rollback_repair(env.rid, "s")
            assert env.path.read_bytes() == original
        else:
            engine.accept_repair(env.rid, "s")
            assert env.path.read_bytes() == new
    elif replaced:  # rolled back: propose again against the restored file, then accept
        engine.generate_repairs(env.wid, "s")
        again = next(r for r in store.list_repairs(env.wid, RepairStatus.PROPOSED) if r.kind.value == "final_newline")
        engine.accept_repair(again.id, "s")
        assert env.path.read_bytes() == new
    else:
        engine.rollback_repair(env.rid, "s")
        assert env.path.read_bytes() == original
    assert snapshot(env)["workspace"][0] == 0


@pytest.mark.parametrize("op", ["apply", "rollback"])
@pytest.mark.parametrize("point", POINTS)
def test_crash_point_recovers_to_consistent_state(point, op):
    exercise(point, op, b"x = 1")


def test_temp_leftover_from_crash_before_replace_is_removed():
    env = make_env(b"x = 1")
    with inject(1), pytest.raises(Crash):
        engine.accept_repair(env.rid, "s")
    leftover = env.path.parent / ".tmp-cafebabe"
    leftover.write_bytes(b"half written")
    assert ".tmp-cafebabe" in workspace.list_working_files(env.wid)  # visible until reconciled
    simulate_restart(env)
    workspace.recover_interrupted_operations()
    assert not leftover.exists()
    assert workspace.list_working_files(env.wid) == ["m.py"]
    assert env.path.read_bytes() == b"x = 1"


def _content(n: int, eol: bytes, unicode_comment: bool) -> bytes:
    lines = [f"v{i} = {i}".encode() for i in range(n)]
    if unicode_comment:
        lines.insert(0, "# caf\u00e9 \u2603".encode("utf-8"))
    return eol.join(lines)


# Feature: resurrection-workshop, Property 10: Crash-safe atomic apply
# Validates: Requirements 4.13, 4.20, 4.21, 10.8, 10.15
@hsettings(max_examples=100, deadline=None, suppress_health_check=list(HealthCheck))
@given(
    point=st.sampled_from(POINTS),
    op=st.sampled_from(["apply", "rollback"]),
    content=st.builds(_content, st.integers(1, 40), st.sampled_from([b"\n", b"\r\n"]), st.booleans()),
)
def test_property_10_crash_safe_atomic_apply(point, op, content):
    exercise(point, op, content)
