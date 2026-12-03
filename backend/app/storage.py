"""SQLite storage for immutable analysis snapshots."""

import json
import sqlite3
from pathlib import Path
from uuid import uuid4

from app.config import settings


def _connect() -> sqlite3.Connection:
    path = Path(settings.database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("""CREATE TABLE IF NOT EXISTS projects (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
        analysis TEXT NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS recovery_plans (
        id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
        content TEXT NOT NULL, completed_ids TEXT NOT NULL DEFAULT '[]')""")
    conn.execute("""CREATE TABLE IF NOT EXISTS repository_versions (
        project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
        parent_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
        root_id TEXT NOT NULL)""")
    return conn


def create_project(name: str, analysis: dict) -> dict:
    project_id = str(uuid4())
    with _connect() as conn:
        conn.execute("INSERT INTO projects (id, name, analysis) VALUES (?, ?, ?)", (project_id, name, json.dumps(analysis, sort_keys=True)))
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    return dict(row)


def list_projects() -> list[dict]:
    with _connect() as conn:
        rows = conn.execute("SELECT id, name, created_at FROM projects ORDER BY created_at DESC, id DESC").fetchall()
    return [dict(row) for row in rows]


def get_project(project_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["analysis"] = json.loads(result["analysis"])
    return result


def delete_project(project_id: str) -> bool:
    with _connect() as conn:
        deleted = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,)).rowcount
    return bool(deleted)


def save_plan(project_id: str, content: dict) -> dict:
    plan_id = str(uuid4())
    with _connect() as conn:
        conn.execute("INSERT INTO recovery_plans (id, project_id, content) VALUES (?, ?, ?)", (plan_id, project_id, json.dumps(content)))
    return get_plan(project_id, plan_id)


def get_plan(project_id: str, plan_id: str | None = None) -> dict | None:
    with _connect() as conn:
        if plan_id:
            row = conn.execute("SELECT * FROM recovery_plans WHERE project_id = ? AND id = ?", (project_id, plan_id)).fetchone()
        else:
            row = conn.execute("SELECT * FROM recovery_plans WHERE project_id = ? ORDER BY rowid DESC LIMIT 1", (project_id,)).fetchone()
    if row is None:
        return None
    return {**json.loads(row["content"]), "id": row["id"], "project_id": row["project_id"], "created_at": row["created_at"], "completed_ids": json.loads(row["completed_ids"])}


def update_plan_progress(project_id: str, plan_id: str, completed_ids: list[str]) -> bool:
    with _connect() as conn:
        return bool(conn.execute("UPDATE recovery_plans SET completed_ids = ? WHERE project_id = ? AND id = ?", (json.dumps(completed_ids), project_id, plan_id)).rowcount)


def version_root(project_id: str) -> str:
    with _connect() as conn:
        row = conn.execute("SELECT root_id FROM repository_versions WHERE project_id = ?", (project_id,)).fetchone()
    return row["root_id"] if row else project_id


def create_version(parent_id: str, name: str, analysis: dict) -> dict:
    project_id = str(uuid4())
    with _connect() as conn:
        if conn.execute("SELECT id FROM projects WHERE id = ?", (parent_id,)).fetchone() is None:
            raise ValueError("Original project no longer exists")
        parent = conn.execute("SELECT root_id FROM repository_versions WHERE project_id = ?", (parent_id,)).fetchone()
        root_id = parent["root_id"] if parent else parent_id
        conn.execute("INSERT INTO projects (id, name, analysis) VALUES (?, ?, ?)", (project_id, name, json.dumps(analysis, sort_keys=True)))
        conn.execute("INSERT INTO repository_versions (project_id, parent_id, root_id) VALUES (?, ?, ?)", (project_id, parent_id, root_id))
        row = conn.execute("SELECT id, name, created_at FROM projects WHERE id = ?", (project_id,)).fetchone()
    return {**dict(row), "parent_id": parent_id, "root_id": root_id}


def version_history(project_id: str) -> dict:
    root_id = version_root(project_id)
    with _connect() as conn:
        rows = conn.execute("""SELECT p.id, p.name, p.created_at, v.parent_id, p.analysis
            FROM projects p LEFT JOIN repository_versions v ON p.id = v.project_id
            WHERE p.id = ? OR v.root_id = ? ORDER BY p.rowid""", (root_id, root_id)).fetchall()
    return {"root_id": root_id, "versions": [{"id": row["id"], "name": row["name"], "created_at": row["created_at"], "parent_id": row["parent_id"], "health_score": json.loads(row["analysis"])["score"]["value"], "snapshot_available": "snapshot" in json.loads(row["analysis"])} for row in rows]}
