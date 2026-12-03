import sqlite3

import pytest

from app import storage
from app.config import settings

NEW_TABLES = {"sessions", "ownership", "workspaces", "reservations", "workspace_locks", "repairs", "operation_journal", "ai_validation_failures"}
OLD_COLUMNS = {
    "projects": ["id", "name", "created_at", "analysis"],
    "recovery_plans": ["id", "project_id", "created_at", "content", "completed_ids"],
    "repository_versions": ["project_id", "parent_id", "root_id"],
}


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "projects.sqlite3"
    monkeypatch.setattr(settings, "database_path", str(path))
    return path


def tables(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_tables_created_and_old_columns_unchanged(db):
    conn = storage._connect()
    try:
        assert NEW_TABLES <= tables(conn)
        for table, cols in OLD_COLUMNS.items():
            assert [r["name"] for r in conn.execute(f"PRAGMA table_info({table})")] == cols
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        ws = {r["name"] for r in conn.execute("PRAGMA table_info(workspaces)")}
        assert {"reserved_bytes", "lease_epoch", "next_apply_seq"} <= ws
        assert {"lease_owner", "lease_epoch", "needs_attention", "state"} <= {r["name"] for r in conn.execute("PRAGMA table_info(operation_journal)")}
    finally:
        conn.close()


def test_old_schema_database_opens_with_row_intact(db):
    raw = sqlite3.connect(db)
    raw.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), analysis TEXT NOT NULL)")
    raw.execute("CREATE TABLE recovery_plans (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), content TEXT NOT NULL, completed_ids TEXT NOT NULL DEFAULT '[]')")
    raw.execute("CREATE TABLE repository_versions (project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE, parent_id TEXT REFERENCES projects(id) ON DELETE SET NULL, root_id TEXT NOT NULL)")
    raw.execute("INSERT INTO projects (id, name, analysis) VALUES ('legacy-1', 'Legacy', '{\"score\": {\"value\": 7}}')")
    raw.commit()
    raw.close()

    project = storage.get_project("legacy-1")
    assert project["name"] == "Legacy" and project["analysis"] == {"score": {"value": 7}}
    assert [p["id"] for p in storage.list_projects()] == ["legacy-1"]
    conn = storage._connect()
    try:
        assert NEW_TABLES <= tables(conn)
    finally:
        conn.close()
    assert storage.get_owner("project", "legacy-1") is None


def test_ownership_and_session_round_trip(db):
    a = storage.create_session("hash-a")
    assert storage.create_session("hash-a")["created_at"] == a["created_at"]
    storage.create_session("hash-b")
    assert storage.get_session("missing") is None
    assert storage.touch_session("hash-a") and not storage.touch_session("missing")

    p1 = storage.create_project("One", {"score": {"value": 1}})["id"]
    p2 = storage.create_project("Two", {"score": {"value": 2}})["id"]
    p3 = storage.create_project("Three", {"score": {"value": 3}})["id"]
    storage.set_owner("project", p1, "hash-a")
    storage.set_owner("project", p2, "hash-b")
    assert storage.get_owner("project", p1) == "hash-a"
    assert storage.get_owner("project", p3) is None
    storage.set_owner("project", p2, "hash-a")  # replace
    assert storage.get_owner("project", p2) == "hash-a"
    assert storage.list_owned_ids("project", "hash-a") == {p1, p2}
    assert storage.list_owned_ids("project", "hash-b") == set()
    assert {p["id"] for p in storage.list_projects_by_owner("hash-a")} == {p1, p2}
    assert len(storage.list_projects()) == 3
