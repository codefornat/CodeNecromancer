"""Property 13 (journal reconciliation is idempotent) and lease fencing tests (task 4.10)."""
import threading
import time
from uuid import uuid4

import pytest
from fastapi import HTTPException
from hypothesis import HealthCheck, assume, given, settings as hsettings, strategies as st

from app import storage, workspace
from app.config import settings
from app.repairs import engine, store
from app.repairs.models import RepairStatus
from tests.test_workshop_recovery import EXPIRED, Env, isolated, make_env, snapshot  # noqa: F401 (fixture)

PRE = b"x = 1"


def lock_row():
    conn = storage._connect()
    try:
        return conn.execute("SELECT * FROM workspace_locks").fetchone()
    finally:
        conn.close()


def sql(statement: str, params: tuple = ()) -> None:
    conn = storage._connect()
    try:
        with conn:
            conn.execute(statement, params)
    finally:
        conn.close()


def expire() -> None:
    sql("UPDATE workspace_locks SET expires_at = ?", (EXPIRED,))


def journal_states(env: Env) -> list[str]:
    return [row[1] for row in snapshot(env)["journal"]]


def new_bytes(env: Env) -> bytes:
    return engine._rebuild(store.find_repair(env.rid), PRE).new_bytes


def open_journal(handle, env: Env) -> str:
    """A pending journal row for applying the env's repair, with a real backup (no file change)."""
    op_id = str(uuid4())
    ref, backup_sha = workspace.write_backup(handle, op_id, PRE)
    return workspace.begin_journal(
        handle, "apply", [env.rid], "m.py", workspace._sha256(PRE), workspace._sha256(new_bytes(env)),
        ref, backup_sha, op_id,
    )


def code_of(exc: pytest.ExceptionInfo) -> str:
    return exc.value.detail["code"]


# --- Property 13 ---------------------------------------------------------------------------

# Feature: resurrection-workshop, Property 13: Journal reconciliation is idempotent
# Validates: Requirements 4.20, 4.21, 4.35, 10.8
@hsettings(max_examples=100, deadline=None, suppress_health_check=list(HealthCheck))
@given(
    file_class=st.sampled_from(["pre", "post", "other"]),
    state=st.sampled_from(["pending", "file_replaced", "committed", "aborted"]),
    status=st.sampled_from(["proposed", "accepted", "stale"]),
    runs=st.integers(1, 4),
    other=st.binary(max_size=48),
)
def test_property_13_reconciliation_is_idempotent(file_class, state, status, runs, other):
    env = make_env(PRE)
    post = new_bytes(env)
    assume(other not in (PRE, post))
    with workspace.workspace_mutation(env.wid) as handle:
        journal_id = open_journal(handle, env)
    sql("UPDATE operation_journal SET state = ? WHERE id = ?", (state, journal_id))
    sql("UPDATE repairs SET status = ? WHERE id = ?", (status, env.rid))
    data = {"pre": PRE, "post": post, "other": other}[file_class]
    env.path.write_bytes(data)
    opened = state in ("pending", "file_replaced")

    workspace.reconcile_workspace(env.wid)
    once = snapshot(env)
    for _ in range(runs - 1):
        workspace.reconcile_workspace(env.wid)
    assert snapshot(env) == once  # state after one run == state after N runs

    assert env.path.read_bytes() == data  # reconciliation never writes the working file
    degraded, _, _ = once["workspace"]
    journal = once["journal"][0]
    if not opened:
        assert journal[1] == state and degraded == 0 and journal[2] == 0
        return
    if file_class == "other":
        assert degraded == 1 and journal[1] == state and journal[2] == 1  # quarantined, still open
    elif file_class == "post" and status != "stale":
        assert journal[1] == "committed" and degraded == 0
        assert store.find_repair(env.rid).status is RepairStatus.ACCEPTED
    elif file_class == "pre":
        assert journal[1] == "aborted" and degraded == 0
        assert store.find_repair(env.rid).status is not RepairStatus.ACCEPTED or status == "stale"
    else:  # post file with a repair status that fits neither side
        assert degraded == 1 and journal[2] == 1


# --- Fencing -------------------------------------------------------------------------------

def test_stale_epoch_holder_cannot_write_or_commit(monkeypatch):
    env = make_env(PRE)
    monkeypatch.setattr(workspace, "reconcile_hook", lambda workspace_id: None)  # keep the row pending
    old = workspace.acquire_lease(env.wid, "old")
    journal_id = open_journal(old, env)
    expire()
    new = workspace.acquire_lease(env.wid, "new")
    assert new.epoch == old.epoch + 1
    before = snapshot(env)

    for call in (
        lambda: workspace.check_epoch(old),
        lambda: workspace.atomic_write(old, "m.py", b"stolen = 1\n"),
        lambda: workspace.commit_journal(journal_id, old),
        lambda: workspace.write_backup(old, str(uuid4()), b"z"),
        lambda: workspace.begin_journal(old, "apply", [env.rid], "m.py", "a", "b", "r", "s"),
    ):
        with pytest.raises(HTTPException) as exc:
            call()
        assert (exc.value.status_code, code_of(exc)) == (409, "lease_lost")

    assert snapshot(env) == before
    assert before["journal"][0][1] == "pending"
    assert store.find_repair(env.rid).status is RepairStatus.PROPOSED
    assert [p for p in env.path.parent.iterdir() if p.name != "m.py"] == []  # no temp file left
    assert workspace.release_lease(old) is False  # cannot delete the new holder's row
    workspace.check_epoch(new)


def test_lease_lost_between_journal_and_replace_changes_nothing(monkeypatch):
    env = make_env(PRE)
    real = workspace.begin_journal

    def begin_then_lose(*args, **kwargs):
        result = real(*args, **kwargs)
        sql("UPDATE workspace_locks SET lease_epoch = lease_epoch + 1, holder_token = 'thief'")
        return result

    with monkeypatch.context() as m:
        m.setattr(workspace, "begin_journal", begin_then_lose)
        with pytest.raises(HTTPException) as exc:
            engine.accept_repair(env.rid, "s")
    assert (exc.value.status_code, code_of(exc)) == (409, "lease_lost")
    assert env.path.read_bytes() == PRE and snapshot(env)["files"] == ["m.py"]
    assert store.find_repair(env.rid).status is RepairStatus.PROPOSED
    assert journal_states(env) == ["pending"]
    expire()
    workspace.reconcile_workspace(env.wid)  # takeover reconciles the leftover row
    assert journal_states(env) == ["aborted"] and env.path.read_bytes() == PRE


def test_lease_lost_before_journal_leaves_no_backup(monkeypatch):
    env = make_env(PRE)
    real = workspace.write_backup

    def backup_then_lose(*args, **kwargs):
        result = real(*args, **kwargs)
        sql("UPDATE workspace_locks SET lease_epoch = lease_epoch + 1, holder_token = 'thief'")
        return result

    monkeypatch.setattr(workspace, "write_backup", backup_then_lose)
    with pytest.raises(HTTPException) as exc:
        engine.accept_repair(env.rid, "s")
    assert code_of(exc) == "lease_lost"
    assert env.path.read_bytes() == PRE and journal_states(env) == []
    backups = env.path.parent.parent / ".journal" / "backups"
    assert not backups.exists() or list(backups.iterdir()) == []


@pytest.mark.parametrize("replaced", [False, True])
def test_takeover_happens_only_after_reconciliation(monkeypatch, replaced):
    env = make_env(PRE)
    old = workspace.acquire_lease(env.wid, "old")
    journal_id = open_journal(old, env)
    if replaced:
        env.path.write_bytes(new_bytes(env))
    expire()
    events: list[str] = []
    original_hook = workspace.reconcile_hook

    def recorder(workspace_id: str) -> None:
        events.append("reconcile")
        row = lock_row()
        assert row["holder_token"] == "new" and row["lease_epoch"] == old.epoch + 1  # new holder already owns it
        assert workspace._try_acquire(workspace_id, "third") is None  # nobody else can slip in
        assert journal_states(env) == ["pending"]
        original_hook(workspace_id)

    monkeypatch.setattr(workspace, "reconcile_hook", recorder)
    new = workspace.acquire_lease(env.wid, "new")
    events.append("acquired")
    assert events == ["reconcile", "acquired"]
    assert journal_states(env) == ["committed" if replaced else "aborted"]
    assert store.find_repair(env.rid).status is (RepairStatus.ACCEPTED if replaced else RepairStatus.PROPOSED)
    workspace.check_epoch(new)
    del journal_id


def test_reconciliation_skipped_while_another_holder_has_the_lock(monkeypatch):
    env = make_env(PRE)
    outcomes: list[str] = []
    real = workspace.reconcile_workspace

    def recording(workspace_id, wait_seconds=5):
        try:
            real(workspace_id, wait_seconds)
        except HTTPException as exc:
            outcomes.append(exc.detail["code"])
            raise

    with workspace.workspace_mutation(env.wid) as handle:
        open_journal(handle, env)
        with monkeypatch.context() as m:
            m.setattr(workspace, "reconcile_workspace", recording)
            result = workspace.recover_interrupted_operations()
        assert result["skipped_busy"] == [env.wid] and result["recovered"] == []
        assert outcomes == ["workspace_busy"]
        with pytest.raises(HTTPException) as exc:
            workspace.reconcile_workspace(env.wid, wait_seconds=0.05)
        assert code_of(exc) == "workspace_busy"
        assert journal_states(env) == ["pending"]  # untouched while the holder works
    workspace.retry_pending_recovery()  # the remembered workspace is reconciled once the lock is free
    assert journal_states(env) == ["aborted"]


def test_heartbeat_keeps_lease_alive_past_timeout(monkeypatch):
    env = make_env(PRE)
    monkeypatch.setattr(settings, "lease_timeout_seconds", 1)
    with workspace.workspace_mutation(env.wid) as handle:
        first = lock_row()["expires_at"]
        start = time.monotonic()
        while time.monotonic() - start < 2.4:  # more than twice the lease timeout
            assert workspace._try_acquire(env.wid, "rival") is None
            workspace.check_epoch(handle)
            time.sleep(0.1)
        assert lock_row()["expires_at"] > first and not handle.lost.is_set()


def test_lost_lease_flag_aborts_the_mutation(monkeypatch):
    env = make_env(PRE)
    monkeypatch.setattr(settings, "lease_timeout_seconds", 1)
    with workspace.workspace_mutation(env.wid) as handle:
        sql("UPDATE workspace_locks SET lease_epoch = lease_epoch + 1, holder_token = 'thief'")
        deadline = time.monotonic() + 3
        while not handle.lost.is_set() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert handle.lost.is_set()
        with pytest.raises(HTTPException) as exc:
            workspace.atomic_write(handle, "m.py", b"y = 2\n")
        assert code_of(exc) == "lease_lost"
    assert env.path.read_bytes() == PRE and snapshot(env)["files"] == ["m.py"]


def test_flag_alone_fences_even_when_the_row_still_matches():
    env = make_env(PRE)
    with workspace.workspace_mutation(env.wid) as handle:
        handle.lost.set()
        with pytest.raises(HTTPException) as exc:
            workspace.check_epoch(handle)
        assert code_of(exc) == "lease_lost"


def test_expired_lease_cannot_permit_overlapping_mutations(monkeypatch):
    env = make_env(PRE)
    monkeypatch.setattr(settings, "lease_timeout_seconds", 1)
    monkeypatch.setattr(workspace, "_heartbeat_interval", lambda: 1000.0)  # stalled holder: never renews
    spans: dict[str, list[float]] = {}

    def run(name: str, delay: float, hold: float) -> None:
        time.sleep(delay)
        with workspace.workspace_mutation(env.wid, name, wait_seconds=10):
            spans[name] = [time.monotonic()]
            time.sleep(hold)
            spans[name].append(time.monotonic())

    first = threading.Thread(target=run, args=("A", 0.0, 1.8))  # outlives its 1 s lease
    second = threading.Thread(target=run, args=("B", 0.3, 0.1))
    first.start(); second.start(); first.join(15); second.join(15)
    assert spans["B"][0] >= spans["A"][1]  # B only starts after A has finished


def test_second_process_takeover_after_expiry_fences_the_stalled_holder(monkeypatch):
    env = make_env(PRE)
    monkeypatch.setattr(settings, "lease_timeout_seconds", 1)
    monkeypatch.setattr(workspace, "_heartbeat_interval", lambda: 1000.0)
    with workspace.workspace_mutation(env.wid, "stalled") as handle:
        with pytest.raises(HTTPException) as busy:  # live lease: a second process cannot acquire
            workspace.acquire_lease(env.wid, "other-process", wait_seconds=0.05)
        assert code_of(busy) == "workspace_busy"
        time.sleep(1.3)  # the lease expires while the holder is stalled
        other = workspace.acquire_lease(env.wid, "other-process", wait_seconds=1)  # no process lock involved
        assert other.epoch == handle.epoch + 1
        with pytest.raises(HTTPException) as exc:  # the stalled holder wakes up and tries to write
            workspace.atomic_write(handle, "m.py", b"late = 1\n")
        assert code_of(exc) == "lease_lost"
        assert env.path.read_bytes() == PRE
        workspace.check_epoch(other)
    assert workspace.release_lease(other) is True
