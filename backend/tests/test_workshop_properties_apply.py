"""Property tests for apply, reject and stale handling (tasks 4.6 and 4.7).

Properties 1, 3, 4 and 5 of the resurrection-workshop design. One workspace is built once per module
and reset between Hypothesis examples. Analysed source is only parsed, never executed.
"""
import hashlib
import shutil
import sqlite3
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from unittest import mock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings as hsettings, strategies as st

from app import sessions, storage, workspace
from app.config import settings
from app.main import app
from app.repairs import engine, store
from app.repairs.models import RepairStatus
from tests.test_phase2a import archive_bytes

ZIP = {"Content-Type": "application/zip"}
FILES = {
    "a.py": b"import os\nx = 1\n",
    "b.py": b"x = 1",
    "c.py": b'"""Doc."""\n',
    "d.py": b"def f():\n    return 1  \n\nx = 2",
}
SESSION = "s"
PBT = hsettings(
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)


def tree_hash(root: Path) -> str:
    """One digest over every file (relative path and content) under ``root``."""
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


@dataclass
class Env:
    client: TestClient
    project_id: str
    workspace_id: str
    files: dict[str, bytes]

    @property
    def root(self) -> Path:
        return Path(settings.workspace_dir, self.workspace_id)

    @property
    def working(self) -> Path:
        return self.root / "working"

    def working_hash(self) -> str:
        return tree_hash(self.working)

    def original_hash(self) -> str:
        return tree_hash(self.root / "original")

    def set_working(self, files: dict[str, bytes]) -> None:
        """Replace the whole working tree directly (test setup only), and clear all repair state."""
        for path in [p for p in self.working.rglob("*") if p.is_file()]:
            path.unlink()
        for name, data in files.items():
            target = self.working / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        conn = storage._connect()
        try:
            with conn:
                conn.execute("DELETE FROM repairs WHERE workspace_id = ?", (self.workspace_id,))
                conn.execute("DELETE FROM operation_journal WHERE workspace_id = ?", (self.workspace_id,))
                conn.execute("UPDATE workspaces SET next_apply_seq = 1, degraded = 0 WHERE id = ?", (self.workspace_id,))
        finally:
            conn.close()

    def reset(self) -> None:
        self.set_working(self.files)

    def repairs(self, status: RepairStatus | None = None) -> list:
        return store.list_repairs(self.workspace_id, status)

    def generate(self) -> None:
        engine.generate_repairs(self.workspace_id, SESSION)

    def regenerate(self) -> None:
        engine.regenerate_stale(self.workspace_id, SESSION)

    def modify(self, name: str, data: bytes) -> None:
        with workspace.workspace_mutation(self.workspace_id) as handle:
            workspace.atomic_write(handle, name, data)


@contextmanager
def workshop_env(files: dict[str, bytes] = FILES):
    """Isolated database and workspace directory plus one imported workspace."""
    tmp = tempfile.mkdtemp(prefix="workshop-")
    patch = pytest.MonkeyPatch()
    patch.setattr(settings, "database_path", str(Path(tmp, "projects.sqlite3")))
    patch.setattr(settings, "workspace_dir", str(Path(tmp, "ws")))
    sessions.reset_rate_limits()
    real_connect = storage._connect

    initialised: set[str] = set()

    def fast_connect() -> sqlite3.Connection:
        """Skip the per-connection DDL once the throwaway database exists. Durability is irrelevant here."""
        if settings.database_path not in initialised:
            initialised.add(settings.database_path)
            conn = real_connect()
        else:
            conn = sqlite3.connect(settings.database_path)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA synchronous = OFF")
        return conn

    patch.setattr(storage, "_connect", fast_connect)
    try:
        with TestClient(app) as client:
            response = client.post("/api/workshop/workspace?name=w", content=archive_bytes(files), headers=ZIP)
            assert response.status_code == 201, response.text
            created = response.json()
            yield Env(client, created["project_id"], created["workspace_id"], dict(files))
    finally:
        patch.undo()
        shutil.rmtree(tmp, ignore_errors=True)


@pytest.fixture(scope="module")
def env():
    with workshop_env() as e:
        yield e


def attempt(call, *args, **kwargs):
    """Run an engine call; return (ok, error code). Only HTTP errors are an expected outcome."""
    try:
        call(*args, **kwargs)
        return True, None
    except HTTPException as exc:
        return False, exc.detail["code"] if isinstance(exc.detail, dict) else None


OPS = ["generate", "accept", "reject", "rollback", "regenerate", "modify"]


# Feature: resurrection-workshop, Property 1: Original_Copy immutability
@PBT
@given(st.lists(st.tuples(st.sampled_from(OPS), st.integers(0, 12), st.booleans()), min_size=1, max_size=6))
def test_property_1_original_copy_is_immutable(env, sequence):
    """**Validates: Requirements 2.2, 4.2**"""
    env.reset()
    before = env.original_hash()
    for op, index, confirm in sequence:
        if op == "generate":
            attempt(env.generate)
        elif op == "regenerate":
            attempt(env.regenerate)
        elif op == "modify":
            attempt(env.modify, "b.py", env.working.joinpath("b.py").read_bytes() + b"\n# touched\n")
        else:
            status = {"accept": RepairStatus.PROPOSED, "reject": RepairStatus.PROPOSED, "rollback": RepairStatus.ACCEPTED}[op]
            rows = env.repairs(status)
            if not rows:
                continue
            row = rows[index % len(rows)]
            if op == "accept":
                attempt(engine.accept_repair, row.id, SESSION, confirm)
            elif op == "reject":
                attempt(engine.reject_repair, row.id, SESSION)
            else:
                attempt(engine.rollback_repair, row.id, SESSION)
        assert env.original_hash() == before
    assert env.original_hash() == before
    for name, data in FILES.items():
        assert env.root.joinpath("original", name).read_bytes() == data


# Feature: resurrection-workshop, Property 3: Rejection leaves the Working_Copy unchanged
@PBT
@given(st.lists(st.integers(0, 30), min_size=1, max_size=4))
def test_property_3_rejection_leaves_working_copy_unchanged(env, picks):
    """**Validates: Requirements 4.8**"""
    env.reset()
    env.generate()
    before = env.working_hash()
    rows = env.repairs(RepairStatus.PROPOSED)
    assert rows
    for pick in picks:
        proposed = env.repairs(RepairStatus.PROPOSED)
        if not proposed:
            break
        chosen = proposed[pick % len(proposed)]
        engine.reject_repair(chosen.id, SESSION)
        assert store.find_repair(chosen.id).status is RepairStatus.REJECTED
        assert env.working_hash() == before
    assert env.working_hash() == before


UNPARSABLE = [b"def (:\n", b"x = (\n", b"class :\n", b"\xff\xfe\x00 = 1\n", b"if True\n    pass\n"]


# Feature: resurrection-workshop, Property 4: Unparsable proposals never reach disk
@PBT
@given(st.integers(0, 30), st.sampled_from(UNPARSABLE), st.booleans())
def test_property_4_unparsable_proposals_never_reach_disk(env, pick, bad_bytes, confirm):
    """**Validates: Requirements 4.5, 4.6**"""
    env.reset()
    env.generate()
    rows = env.repairs(RepairStatus.PROPOSED)
    row = rows[pick % len(rows)]
    before = env.working_hash()
    real = engine._rebuild

    def tampered(repair, source):
        cand = real(repair, source)
        assert cand is not None
        return replace(cand, new_bytes=bad_bytes)

    with mock.patch.object(engine, "_rebuild", tampered):
        with pytest.raises(HTTPException) as exc:
            engine.accept_repair(row.id, SESSION, True)
    assert exc.value.status_code == 422 and exc.value.detail["code"] == "validation_failed"
    assert env.working_hash() == before
    assert store.find_repair(row.id).status is RepairStatus.PROPOSED


# Feature: resurrection-workshop, Property 5: Stale base hash blocks application
@PBT
@given(st.integers(0, 30), st.binary(min_size=0, max_size=40), st.booleans())
def test_property_5_changed_file_blocks_accept_and_marks_stale(env, pick, new_data, confirm):
    """**Validates: Requirements 4.3, 4.4, 4.22**"""
    env.reset()
    env.generate()
    rows = env.repairs(RepairStatus.PROPOSED)
    row = rows[pick % len(rows)]
    current = env.working.joinpath(row.file).read_bytes()
    if new_data == current:
        new_data += b"\n# changed\n"
    env.modify(row.file, new_data)
    before = env.working_hash()
    with pytest.raises(HTTPException) as exc:
        engine.accept_repair(row.id, SESSION, True)
    assert exc.value.status_code == 409 and exc.value.detail["code"] == "stale"
    assert store.find_repair(row.id).status is RepairStatus.STALE
    assert env.working_hash() == before
    assert env.working.joinpath(row.file).read_bytes() == new_data
