from uuid import uuid4

import pytest
from pydantic import ValidationError

from app import storage
from app.config import settings
from app.repairs import store
from app.repairs.models import DISCLAIMER, Repair, RepairKind, RepairStatus

S = RepairStatus
ALLOWED = {(S.PROPOSED, S.ACCEPTED), (S.PROPOSED, S.REJECTED), (S.PROPOSED, S.STALE), (S.ACCEPTED, S.ROLLED_BACK)}


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "projects.sqlite3"))
    return make_workspace()


def make_workspace() -> str:
    project = storage.create_project("p", {})["id"]
    wid = str(uuid4())
    with storage._connect() as conn:
        conn.execute("INSERT INTO workspaces (id, project_id, original_sha256_manifest) VALUES (?, ?, '{}')", (wid, project))
    return wid


def data(ws: str, **over) -> dict:
    base = dict(
        id=str(uuid4()), workspace_id=ws, rule_id="import.unused", symbol_id="os", file="a.py", line=1,
        kind="unused_import", original_code="import os\n", proposed_code="", explanation="unused",
        risk="medium", expected_benefit="cleaner", behaviour_impact="potentially_changing",
        validation={"syntax": "passed", "structural": "passed"}, source="deterministic",
        base_sha256="a" * 64,
    )
    base.update(over)
    return base


def make(ws: str, **over) -> Repair:
    return Repair.model_validate(data(ws, **over))


@pytest.mark.parametrize("over", [
    {"risk": "critical"}, {"status": "done"}, {"behaviour_impact": "maybe"}, {"source": "human"},
    {"validation": {"syntax": "passed", "structural": "passed", "runtime": "passed"}},
    {"validation": {"syntax": "ok", "structural": "passed"}},
    {"id": "not-a-uuid"}, {"kind": "docstring_stub"}, {"rule_id": "quality.long_function"},
    {"disclaimer": "runtime verified"},
])
def test_invalid_values_rejected(over):
    with pytest.raises(ValidationError):
        make(str(uuid4()), **over)


def test_defaults_and_disclaimer():
    r = make(str(uuid4()))
    assert r.status is S.PROPOSED and r.validation.runtime == "not_verified"
    assert r.disclaimer == DISCLAIMER == Repair.DISCLAIMER and "do not guarantee" in DISCLAIMER
    assert r.documentation_stub is False and r.created_at.endswith("Z")
    assert make(str(uuid4()), validation={"syntax": "passed", "structural": "passed", "runtime_verification": "not_verified"})


def test_round_trip(ws):
    r = make(ws, rule_id="docstring.missing_function", kind="docstring_stub", documentation_stub=True, line=None)
    stored = store.insert_repair(r)
    assert stored == r and stored.kind is RepairKind.DOCSTRING_STUB and stored.documentation_stub is True
    assert store.get_repair(ws, r.id) == r
    assert store.list_repairs(ws) == [r]


def test_other_workspace_returns_none(ws):
    r = store.insert_repair(make(ws))
    other = make_workspace()
    assert store.get_repair(other, r.id) is None
    assert store.list_repairs(other) == []
    assert store.set_status(other, r.id, S.REJECTED) is None
    assert store.get_repair(ws, r.id).status is S.PROPOSED
    assert store.get_repair(ws, str(uuid4())) is None


def test_list_ordering_and_status_filter(ws):
    ids = sorted(str(uuid4()) for _ in range(2))
    rows = [
        make(ws, file="b.py", line=1),
        make(ws, file="a.py", line=5, rule_id="format.trailing_whitespace", kind="trailing_whitespace"),
        make(ws, file="a.py", line=5, rule_id="import.unused", kind="unused_import", id=ids[1]),
        make(ws, file="a.py", line=5, rule_id="import.unused", kind="unused_import", id=ids[0]),
        make(ws, file="a.py", line=2),
    ]
    for r in reversed(rows):
        store.insert_repair(r)
    got = store.list_repairs(ws)
    assert [(r.file, r.line, r.kind.value, r.id) for r in got] == sorted(
        (r.file, r.line, r.kind.value, r.id) for r in rows
    )
    assert got == store.list_repairs(ws)
    store.set_status(ws, rows[0].id, S.REJECTED)
    assert [r.id for r in store.list_repairs(ws, S.REJECTED)] == [rows[0].id]
    assert len(store.list_repairs(ws, "proposed")) == 4


@pytest.mark.parametrize("src", list(S))
@pytest.mark.parametrize("dst", list(S))
def test_transitions(ws, src, dst):
    r = store.insert_repair(make(ws, status=src.value))
    if (src, dst) in ALLOWED:
        updated = store.set_status(ws, r.id, dst)
        assert updated.status is dst
        assert (updated.decided_at is not None) == (dst is not S.STALE)
    else:
        with pytest.raises(store.InvalidTransition):
            store.set_status(ws, r.id, dst)
        assert store.get_repair(ws, r.id).status is src


def test_mark_stale_only_touches_proposed(ws):
    a, b, c = (store.insert_repair(make(ws, status=s)) for s in ("proposed", "accepted", "rejected"))
    assert store.mark_stale([a.id, b.id, c.id, a.id, str(uuid4())]) == 1
    assert [store.get_repair(ws, r.id).status for r in (a, b, c)] == [S.STALE, S.ACCEPTED, S.REJECTED]
    assert store.mark_stale([]) == 0
