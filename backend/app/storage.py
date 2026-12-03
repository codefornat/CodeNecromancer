"""SQLite storage for immutable analysis snapshots."""

import json
import sqlite3
from pathlib import Path
from uuid import uuid4

from app.config import settings


_WORKSHOP_DDL = (
    """CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    last_seen_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
)""",
    """CREATE TABLE IF NOT EXISTS ownership (
    record_type TEXT NOT NULL,              -- 'project' | 'workspace' | 'recovery_plan' | 'comparison_report'
    record_id TEXT NOT NULL,
    owner_session_hash TEXT NOT NULL REFERENCES sessions(token_hash) ON DELETE CASCADE,
    PRIMARY KEY (record_type, record_id)
)""",
    """CREATE TABLE IF NOT EXISTS workspaces (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    owner_session_hash TEXT REFERENCES sessions(token_hash) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'active',   -- active | pending_deletion | expired
    original_sha256_manifest TEXT NOT NULL,  -- JSON {path: sha256} at import time
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    last_activity_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    expires_at TEXT,                          -- NULL when TTL disabled (local mode)
    bytes_used INTEGER NOT NULL DEFAULT 0,
    file_count INTEGER NOT NULL DEFAULT 0,
    reserved_bytes INTEGER NOT NULL DEFAULT 0,   -- backups + journal + growth reservations (Req 2.33)
    lease_epoch INTEGER NOT NULL DEFAULT 0,      -- monotonic fencing counter, never reset
    next_apply_seq INTEGER NOT NULL DEFAULT 1,   -- monotonic, advanced only under the lease
    degraded INTEGER NOT NULL DEFAULT 0,         -- Degraded_Workspace flag (Req 4.35)
    source_manifest_sha256 TEXT NOT NULL DEFAULT ''  -- hash of snapshot.file_hashes the source is bound to
)""",
    """CREATE TABLE IF NOT EXISTS reservations (
    id TEXT PRIMARY KEY,
    session_hash TEXT NOT NULL,
    workspace_id TEXT,
    bytes INTEGER NOT NULL,
    files INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
)""",
    """CREATE TABLE IF NOT EXISTS workspace_locks (
    workspace_id TEXT PRIMARY KEY REFERENCES workspaces(id) ON DELETE CASCADE,
    holder_token TEXT NOT NULL,
    lease_epoch INTEGER NOT NULL,               -- value of workspaces.lease_epoch at acquisition
    acquired_at TEXT NOT NULL,
    heartbeat_at TEXT NOT NULL,
    expires_at TEXT NOT NULL                     -- default now + 60 s, extended by heartbeat
)""",
    """CREATE TABLE IF NOT EXISTS repairs (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    rule_id TEXT NOT NULL,
    symbol_id TEXT,
    file TEXT NOT NULL,
    line INTEGER,
    original_code TEXT NOT NULL,
    proposed_code TEXT NOT NULL,
    explanation TEXT NOT NULL,
    risk TEXT NOT NULL,                       -- low | medium | high
    behaviour_impact TEXT NOT NULL,           -- none_expected | potentially_changing
    expected_benefit TEXT NOT NULL,
    syntax_validation TEXT NOT NULL,          -- passed | failed
    structural_validation TEXT NOT NULL,      -- passed | failed
    runtime_verification TEXT NOT NULL DEFAULT 'not_verified',
    source TEXT NOT NULL,                     -- deterministic | ai
    status TEXT NOT NULL DEFAULT 'proposed',  -- proposed | accepted | rejected | rolled_back | stale
    base_sha256 TEXT NOT NULL,                -- file hash when generated; apply requires equality
    post_sha256 TEXT,                         -- file hash right after apply; rollback requires equality
    apply_seq INTEGER,                        -- per-workspace monotonic, assigned under the lease on apply
    backup_ref TEXT,                          -- durable backup of exact prior bytes
    backup_sha256 TEXT,
    documentation_stub INTEGER NOT NULL DEFAULT 0,
    ai_generated INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    decided_at TEXT
)""",
    """CREATE TABLE IF NOT EXISTS operation_journal (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    repair_ids TEXT NOT NULL,                 -- JSON array of repair identifiers
    op_type TEXT NOT NULL,                    -- apply | rollback
    file TEXT NOT NULL,
    prior_sha256 TEXT NOT NULL,               -- expected pre-hash
    new_sha256 TEXT NOT NULL,                 -- expected post-hash
    backup_ref TEXT NOT NULL,
    backup_sha256 TEXT NOT NULL,
    status_from TEXT NOT NULL,                -- intended transition: proposed->accepted or accepted->rolled_back
    status_to TEXT NOT NULL,
    apply_seq INTEGER,
    lease_owner TEXT NOT NULL,
    lease_epoch INTEGER NOT NULL,
    needs_attention INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL DEFAULT 'pending',    -- pending | file_replaced | committed | aborted
    started_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at TEXT,
    committed_at TEXT
)""",
    """CREATE TABLE IF NOT EXISTS ai_validation_failures (
    workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (workspace_id)
)""",
)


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
    for statement in _WORKSHOP_DDL:
        conn.execute(statement)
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


# --- Workshop sessions and ownership (additive) ---

def create_session(token_hash: str) -> dict:
    """Insert a session row (idempotent) and return it."""
    with _connect() as conn:
        conn.execute("INSERT OR IGNORE INTO sessions (token_hash) VALUES (?)", (token_hash,))
        row = conn.execute("SELECT * FROM sessions WHERE token_hash = ?", (token_hash,)).fetchone()
    return dict(row)


def get_session(token_hash: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM sessions WHERE token_hash = ?", (token_hash,)).fetchone()
    return dict(row) if row else None


def touch_session(token_hash: str) -> bool:
    """Update last_seen_at; returns False if the session does not exist."""
    with _connect() as conn:
        return bool(conn.execute("UPDATE sessions SET last_seen_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE token_hash = ?", (token_hash,)).rowcount)


def set_owner(record_type: str, record_id: str, owner_session_hash: str) -> None:
    """Record (or replace) the owner of a record. The session row must exist."""
    with _connect() as conn:
        conn.execute("""INSERT INTO ownership (record_type, record_id, owner_session_hash) VALUES (?, ?, ?)
            ON CONFLICT(record_type, record_id) DO UPDATE SET owner_session_hash = excluded.owner_session_hash""",
            (record_type, record_id, owner_session_hash))


def get_owner(record_type: str, record_id: str) -> str | None:
    with _connect() as conn:
        row = conn.execute("SELECT owner_session_hash FROM ownership WHERE record_type = ? AND record_id = ?", (record_type, record_id)).fetchone()
    return row["owner_session_hash"] if row else None


def list_owned_ids(record_type: str, owner_session_hash: str) -> set[str]:
    with _connect() as conn:
        rows = conn.execute("SELECT record_id FROM ownership WHERE record_type = ? AND owner_session_hash = ?", (record_type, owner_session_hash)).fetchall()
    return {row["record_id"] for row in rows}


def list_projects_by_owner(owner_session_hash: str) -> list[dict]:
    """Same shape and ordering as list_projects, restricted to projects owned by the session."""
    with _connect() as conn:
        rows = conn.execute("""SELECT p.id, p.name, p.created_at FROM projects p
            JOIN ownership o ON o.record_type = 'project' AND o.record_id = p.id
            WHERE o.owner_session_hash = ? ORDER BY p.created_at DESC, p.id DESC""", (owner_session_hash,)).fetchall()
    return [dict(row) for row in rows]


def list_all_owned_ids(record_type: str) -> set[str]:
    """Ids of every record of the type that has an owner row (any session)."""
    with _connect() as conn:
        rows = conn.execute("SELECT record_id FROM ownership WHERE record_type = ?", (record_type,)).fetchall()
    return {row["record_id"] for row in rows}


def delete_owner(record_type: str, record_id: str) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM ownership WHERE record_type = ? AND record_id = ?", (record_type, record_id))


def delete_project_owners(project_id: str) -> None:
    """Remove the project's owner row (call after deleting the project)."""
    with _connect() as conn:
        conn.execute("DELETE FROM ownership WHERE record_type = 'project' AND record_id = ?", (project_id,))
