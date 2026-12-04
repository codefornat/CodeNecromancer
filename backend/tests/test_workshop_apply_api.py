"""Concurrency and API tests for the apply endpoints (task 4.11)."""
import threading
from dataclasses import replace
from unittest import mock

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import TestClient as PlainClient

from app import storage, workspace
from app.analysis import analyze
from app.config import settings
from app.main import app
from app.repairs import engine, store
from app.repairs.models import RepairStatus
from tests.test_workshop_properties_apply import workshop_env

MISSING = "00000000-0000-4000-8000-000000000000"


@pytest.fixture
def env():
    with workshop_env() as e:
        e.client.post(f"/api/workshop/projects/{e.project_id}/repairs/generate")
        yield e


@pytest.fixture
def other():
    with TestClient(app) as client:
        yield client


def pick(env, kind, file):
    return next(r for r in env.repairs(RepairStatus.PROPOSED) if r.kind.value == kind and r.file == file)


def post(env, repair, action, **kwargs):
    return env.client.post(f"/api/workshop/repairs/{repair.id}/{action}", **kwargs)


def code(response):
    return response.status_code, response.json()["code"]


def read(env, name):
    return env.working.joinpath(name).read_bytes()


# --- concurrency -----------------------------------------------------------------------------

def run_in_threads(calls):
    barrier, results = threading.Barrier(len(calls)), [None] * len(calls)

    def run(i, call):
        barrier.wait()
        results[i] = call()

    threads = [threading.Thread(target=run, args=(i, c)) for i, c in enumerate(calls)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    return results


def assert_consistent(env, accepted_ids):
    """Working files, repair rows and the journal agree after concurrent applies."""
    rows = [r for r in env.repairs() if r.status is RepairStatus.ACCEPTED]
    assert sorted(r.id for r in rows) == sorted(accepted_ids)
    assert len({r.apply_seq for r in rows}) == len(rows)
    for r in rows:
        assert workspace._sha256(read(env, r.file)) in {r.post_sha256} | {
            x.post_sha256 for x in rows if x.file == r.file and x.apply_seq > r.apply_seq}
    conn = storage._connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM operation_journal WHERE state IN ('pending','file_replaced')").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM workspace_locks").fetchone()[0] == 0
    finally:
        conn.close()


def test_two_threads_accepting_different_files(env):
    first, second = pick(env, "final_newline", "b.py"), pick(env, "unused_import", "a.py")
    results = run_in_threads([
        lambda: post(env, first, "accept"),
        lambda: post(env, second, "accept", json={"confirm_behaviour_impact": True}),
    ])
    outcomes = [(r.status_code, None if r.status_code == 200 else r.json()["code"]) for r in results]
    assert all(o in {(200, None), (409, "workspace_busy")} for o in outcomes), outcomes
    ok = [repair for repair, o in zip((first, second), outcomes) if o[0] == 200]
    assert ok, outcomes
    assert_consistent(env, [r.id for r in ok])
    expected = {"b.py": b"x = 1\n" if first in ok else b"x = 1", "a.py": b"x = 1\n" if second in ok else env.files["a.py"]}
    assert {n: read(env, n) for n in expected} == expected
    for repair in (first, second):
        if repair not in ok:
            assert store.find_repair(repair.id).status is RepairStatus.PROPOSED


def test_two_threads_accepting_repairs_on_the_same_file(env):
    one, two = [r for r in env.repairs(RepairStatus.PROPOSED) if r.file == "d.py"][:2]
    before = env.files["d.py"]
    results = run_in_threads([lambda: post(env, one, "accept", json={"confirm_behaviour_impact": True}),
                              lambda: post(env, two, "accept", json={"confirm_behaviour_impact": True})])
    outcomes = sorted((r.status_code, None if r.status_code == 200 else r.json()["code"]) for r in results)
    # Exactly one wins: the loser sees the changed file (stale) or a busy workspace, never a double apply.
    assert outcomes[0] == (200, None) and outcomes[1] in {(409, "stale"), (409, "workspace_busy")}, outcomes
    winner = next(r for r, res in zip((one, two), results) if res.status_code == 200)
    assert_consistent(env, [winner.id])
    assert read(env, "d.py") != before


def test_busy_workspace_returns_409_and_changes_nothing(env, monkeypatch):
    real = workspace.workspace_mutation
    monkeypatch.setattr(workspace, "workspace_mutation", lambda wid, **kw: real(wid, **{"wait_seconds": 0.05, **kw}))
    repair = pick(env, "final_newline", "b.py")
    with real(env.workspace_id):
        for action in ("accept", "reject"):
            assert code(post(env, repair, action)) == (409, "workspace_busy")
    assert read(env, "b.py") == b"x = 1"
    assert store.find_repair(repair.id).status is RepairStatus.PROPOSED
    assert post(env, repair, "accept").status_code == 200


# --- accept ----------------------------------------------------------------------------------

def test_accept_success(env):
    repair = pick(env, "final_newline", "b.py")
    response = post(env, repair, "accept")
    assert response.status_code == 200 and response.json()["status"] == "accepted"
    assert read(env, "b.py") == b"x = 1\n"


def test_accept_validation_failed_leaves_file(env):
    repair = pick(env, "final_newline", "b.py")
    real = engine._rebuild
    with mock.patch.object(engine, "_rebuild", lambda r, s: replace(real(r, s), new_bytes=b"def (:\n")):
        response = post(env, repair, "accept")
    assert code(response) == (422, "validation_failed")
    assert read(env, "b.py") == b"x = 1"


def test_accept_confirmation_required(env):
    repair = pick(env, "unused_import", "a.py")
    assert code(post(env, repair, "accept")) == (422, "confirmation_required")
    assert code(post(env, repair, "accept", json={"confirm_behaviour_impact": False})) == (422, "confirmation_required")
    assert read(env, "a.py") == env.files["a.py"]
    assert post(env, repair, "accept", json={"confirm_behaviour_impact": True}).status_code == 200


def test_accept_stale(env):
    repair = pick(env, "final_newline", "b.py")
    env.modify("b.py", b"x = 2")
    assert code(post(env, repair, "accept")) == (409, "stale")
    assert code(post(env, repair, "accept")) == (409, "stale")  # stays stale
    assert read(env, "b.py") == b"x = 2"


def test_accept_cross_session_404_identical_to_missing(env, other):
    repair = pick(env, "final_newline", "b.py")
    for action in ("accept", "reject", "rollback"):
        foreign = other.post(f"/api/workshop/repairs/{repair.id}/{action}")
        missing = other.post(f"/api/workshop/repairs/{MISSING}/{action}")
        assert foreign.status_code == missing.status_code == 404 and foreign.json() == missing.json(), action
    assert read(env, "b.py") == b"x = 1"
    assert store.find_repair(repair.id).status is RepairStatus.PROPOSED


@pytest.mark.parametrize("action", ["accept", "reject", "rollback"])
def test_csrf_failure_blocks_repair_actions(env, action):
    repair = pick(env, "final_newline", "b.py")
    url = f"/api/workshop/repairs/{repair.id}/{action}"
    plain = PlainClient(app).post(url)  # no session, no token
    assert code(plain) == (403, "csrf_failed")
    assert code(env.client.post(url, headers={"X-CSRF-Token": "0" * 64})) == (403, "csrf_failed")
    assert read(env, "b.py") == b"x = 1" and store.find_repair(repair.id).status is RepairStatus.PROPOSED


def test_csrf_failure_blocks_regenerate_stale(env):
    url = f"/api/workshop/projects/{env.project_id}/repairs/regenerate-stale"
    assert code(PlainClient(app).post(url)) == (403, "csrf_failed")


def test_quota_exceeded_leaves_everything_unchanged(env, monkeypatch):
    repair = pick(env, "final_newline", "b.py")
    monkeypatch.setattr(settings, "workspace_max_bytes", 1)
    assert code(post(env, repair, "accept")) == (413, "workspace_quota_exceeded")
    assert read(env, "b.py") == b"x = 1" and store.find_repair(repair.id).status is RepairStatus.PROPOSED
    monkeypatch.undo()
    assert post(env, repair, "accept").status_code == 200  # reservations were released


def test_degraded_workspace_blocks_all_mutations(env):
    done = pick(env, "final_newline", "b.py")
    assert post(env, done, "accept").status_code == 200
    target = pick(env, "unused_import", "a.py")
    conn = storage._connect()
    with conn:
        conn.execute("UPDATE workspaces SET degraded = 1 WHERE id = ?", (env.workspace_id,))
    conn.close()
    for repair, action in ((target, "accept"), (target, "reject"), (done, "rollback")):
        assert code(post(env, repair, action)) == (409, "workspace_degraded"), action
    for suffix in ("generate", "regenerate-stale"):
        response = env.client.post(f"/api/workshop/projects/{env.project_id}/repairs/{suffix}")
        assert code(response) == (409, "workspace_degraded"), suffix
    assert read(env, "b.py") == b"x = 1\n"


# --- reject ----------------------------------------------------------------------------------

def test_reject_success_and_repeat_is_invalid_state(env):
    repair = pick(env, "final_newline", "b.py")
    response = post(env, repair, "reject")
    assert response.status_code == 200 and response.json()["status"] == "rejected"
    assert read(env, "b.py") == b"x = 1"
    assert code(post(env, repair, "reject")) == (409, "invalid_state")
    assert code(post(env, repair, "accept")) == (409, "invalid_state")


def test_reject_stale_repair_is_refused(env):
    repair = pick(env, "final_newline", "b.py")
    env.modify("b.py", b"x = 2")
    env.client.post(f"/api/workshop/projects/{env.project_id}/repairs/regenerate-stale")
    assert code(post(env, repair, "reject")) == (409, "stale")


# --- rollback --------------------------------------------------------------------------------

def test_rollback_success_validation_and_stale_states(env):
    repair = pick(env, "final_newline", "b.py")
    assert code(post(env, repair, "rollback")) == (409, "invalid_state")  # not accepted yet
    post(env, repair, "accept")
    response = post(env, repair, "rollback")
    assert response.status_code == 200 and response.json()["status"] == "rolled_back"
    assert read(env, "b.py") == b"x = 1"
    assert code(post(env, repair, "rollback")) == (409, "invalid_state")


def test_rollback_conflict_and_dependents(env):
    first = pick(env, "final_newline", "b.py")
    post(env, first, "accept")
    env.client.post(f"/api/workshop/projects/{env.project_id}/repairs/regenerate-stale")
    second = pick(env, "docstring_stub", "b.py")
    assert post(env, second, "accept").status_code == 200
    blocked = post(env, first, "rollback")
    assert code(blocked) == (409, "dependent_repairs") and blocked.json()["dependents"] == [second.id]
    env.modify("b.py", b"other\n")
    assert code(post(env, second, "rollback")) == (409, "rollback_conflict")
    assert read(env, "b.py") == b"other\n"


def test_rollback_blocked_by_quota_and_works_afterwards(env, monkeypatch):
    repair = pick(env, "final_newline", "b.py")
    post(env, repair, "accept")
    monkeypatch.setattr(settings, "workspace_max_bytes", 1)
    assert code(post(env, repair, "rollback")) == (413, "workspace_quota_exceeded")
    assert read(env, "b.py") == b"x = 1\n"
    monkeypatch.undo()
    assert post(env, repair, "rollback").status_code == 200 and read(env, "b.py") == b"x = 1"


# --- regenerate-stale ------------------------------------------------------------------------

def test_regenerate_stale_success_then_accept(env):
    old = pick(env, "final_newline", "b.py")
    env.modify("b.py", b"x = 2")
    response = env.client.post(f"/api/workshop/projects/{env.project_id}/repairs/regenerate-stale")
    assert response.status_code == 201, response.text
    body = response.json()
    fresh = next(r for r in body["repairs"] if r["kind"] == "final_newline" and r["file"] == "b.py")
    assert body["summary"]["regenerated"] >= 1 and fresh["id"] != old.id and fresh["status"] == "proposed"
    assert store.find_repair(old.id).status is RepairStatus.STALE
    assert env.client.post(f"/api/workshop/repairs/{fresh['id']}/accept").status_code == 200
    assert read(env, "b.py") == b"x = 2\n"


def test_regenerate_stale_drops_repair_whose_finding_is_gone(env):
    old = pick(env, "final_newline", "b.py")
    env.modify("b.py", b"x = 1\n")
    response = env.client.post(f"/api/workshop/projects/{env.project_id}/repairs/regenerate-stale")
    assert response.status_code == 201
    assert response.json()["summary"]["dropped_no_finding"] >= 1
    assert store.find_repair(old.id).status is RepairStatus.STALE
    assert read(env, "b.py") == b"x = 1\n"


def test_regenerate_stale_reimport_required_for_legacy_project(env):
    legacy = storage.create_project("legacy", analyze({"a.py": b"x = 1\n"}))["id"]
    response = env.client.post(f"/api/workshop/projects/{legacy}/repairs/regenerate-stale")
    assert code(response) == (409, "reimport_required")


def test_regenerate_stale_cross_session_404_identical_to_missing(env, other):
    foreign = other.post(f"/api/workshop/projects/{env.project_id}/repairs/regenerate-stale")
    missing = other.post(f"/api/workshop/projects/{MISSING}/repairs/regenerate-stale")
    assert foreign.status_code == missing.status_code == 404 and foreign.json() == missing.json()
