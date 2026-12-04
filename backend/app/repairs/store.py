"""Repair row persistence. Uses the existing ``repairs`` table; all queries are parameterised."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from collections.abc import Iterator, Sequence

from app import storage
from app.repairs.models import KIND_BY_RULE, Repair, RepairStatus, _utc_now

ALLOWED_TRANSITIONS: dict[RepairStatus, frozenset[RepairStatus]] = {
    RepairStatus.PROPOSED: frozenset({RepairStatus.ACCEPTED, RepairStatus.REJECTED, RepairStatus.STALE}),
    RepairStatus.ACCEPTED: frozenset({RepairStatus.ROLLED_BACK}),
    RepairStatus.REJECTED: frozenset(),
    RepairStatus.STALE: frozenset(),
    RepairStatus.ROLLED_BACK: frozenset(),
}
_DECIDED = {RepairStatus.ACCEPTED, RepairStatus.REJECTED, RepairStatus.ROLLED_BACK}
_CHUNK = 500


class InvalidTransition(ValueError):
    """Raised when a status change is not in ALLOWED_TRANSITIONS."""


@contextmanager
def _db() -> Iterator[sqlite3.Connection]:
    conn = storage._connect()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _to_repair(row: sqlite3.Row) -> Repair:
    return Repair.model_validate(
        {
            "id": row["id"],
            "workspace_id": row["workspace_id"],
            "rule_id": row["rule_id"],
            "symbol_id": row["symbol_id"],
            "file": row["file"],
            "line": row["line"],
            "kind": _kind(row["rule_id"]),
            "original_code": row["original_code"],
            "proposed_code": row["proposed_code"],
            "explanation": row["explanation"],
            "risk": row["risk"],
            "expected_benefit": row["expected_benefit"],
            "behaviour_impact": row["behaviour_impact"],
            "validation": {
                "syntax": row["syntax_validation"],
                "structural": row["structural_validation"],
                "runtime": row["runtime_verification"],
            },
            "source": row["source"],
            "status": row["status"],
            "base_sha256": row["base_sha256"],
            "post_sha256": row["post_sha256"],
            "apply_seq": row["apply_seq"],
            "documentation_stub": bool(row["documentation_stub"]),
            "ai_generated": bool(row["ai_generated"]),
            "created_at": row["created_at"],
            "decided_at": row["decided_at"],
        }
    )


def _kind(rule_id: str) -> str:
    kind = KIND_BY_RULE.get(rule_id)
    if kind is None:
        raise ValueError(f"no repair kind is defined for rule_id {rule_id!r}")
    return kind.value


def _sort_key(repair: Repair) -> tuple[str, int, str, str]:
    return (repair.file, repair.line or 0, repair.kind.value, repair.id)


def insert_repair(repair: Repair) -> Repair:
    """Insert one row and return it as stored. Raises sqlite3.IntegrityError for an unknown workspace or a duplicate id."""
    with _db() as conn:
        conn.execute(
            """INSERT INTO repairs (id, workspace_id, rule_id, symbol_id, file, line, original_code, proposed_code,
                   explanation, risk, behaviour_impact, expected_benefit, syntax_validation, structural_validation,
                   runtime_verification, source, status, base_sha256, post_sha256, apply_seq, documentation_stub,
                   ai_generated, created_at, decided_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                repair.id, repair.workspace_id, repair.rule_id, repair.symbol_id, repair.file, repair.line,
                repair.original_code, repair.proposed_code, repair.explanation, repair.risk.value,
                repair.behaviour_impact.value, repair.expected_benefit, repair.validation.syntax.value,
                repair.validation.structural.value, repair.validation.runtime, repair.source.value,
                repair.status.value, repair.base_sha256, repair.post_sha256, repair.apply_seq,
                int(repair.documentation_stub), int(repair.ai_generated), repair.created_at, repair.decided_at,
            ),
        )
    stored = get_repair(repair.workspace_id, repair.id)
    assert stored is not None
    return stored


def get_repair(workspace_id: str, repair_id: str) -> Repair | None:
    """The repair, or None when it does not exist in that workspace (404-style)."""
    with _db() as conn:
        row = conn.execute("SELECT * FROM repairs WHERE workspace_id = ? AND id = ?", (workspace_id, repair_id)).fetchone()
    return _to_repair(row) if row else None


def list_repairs(workspace_id: str, status: RepairStatus | str | None = None) -> list[Repair]:
    """Repairs of a workspace ordered by (file, line, kind, id), optionally filtered by status."""
    sql, params = "SELECT * FROM repairs WHERE workspace_id = ?", [workspace_id]
    if status is not None:
        sql += " AND status = ?"
        params.append(RepairStatus(status).value)
    with _db() as conn:
        rows = conn.execute(sql, params).fetchall()
    return sorted((_to_repair(r) for r in rows), key=_sort_key)


def mark_stale(repair_ids: Sequence[str]) -> int:
    """Move the given repairs from proposed to stale. Other statuses are left untouched. Returns the number changed."""
    ids = list(dict.fromkeys(repair_ids))
    changed = 0
    with _db() as conn:
        for start in range(0, len(ids), _CHUNK):
            chunk = ids[start : start + _CHUNK]
            marks = ",".join("?" * len(chunk))
            changed += conn.execute(
                f"UPDATE repairs SET status = ?, decided_at = COALESCE(decided_at, ?) "  # noqa: S608 - placeholders only
                f"WHERE status = ? AND id IN ({marks})",
                [RepairStatus.STALE.value, _utc_now(), RepairStatus.PROPOSED.value, *chunk],
            ).rowcount
    return changed


def set_status(workspace_id: str, repair_id: str, new_status: RepairStatus | str) -> Repair | None:
    """Apply an allowed transition and return the updated Repair; None if not found in the workspace.

    Raises InvalidTransition for a forbidden change. The update is compare-and-set on the current status.
    """
    target = RepairStatus(new_status)
    with _db() as conn:
        row = conn.execute("SELECT status FROM repairs WHERE workspace_id = ? AND id = ?", (workspace_id, repair_id)).fetchone()
        if row is None:
            return None
        current = RepairStatus(row["status"])
        if target not in ALLOWED_TRANSITIONS[current]:
            raise InvalidTransition(f"{current.value} -> {target.value} is not allowed")
        decided_at = _utc_now() if target in _DECIDED else None
        updated = conn.execute(
            "UPDATE repairs SET status = ?, decided_at = COALESCE(?, decided_at) WHERE workspace_id = ? AND id = ? AND status = ?",
            (target.value, decided_at, workspace_id, repair_id, current.value),
        ).rowcount
    if not updated:
        raise InvalidTransition(f"{current.value} -> {target.value} lost a concurrent update")
    return get_repair(workspace_id, repair_id)


def find_repair(repair_id: str) -> Repair | None:
    """The repair by id alone (the caller resolves ownership through its workspace)."""
    with _db() as conn:
        row = conn.execute("SELECT * FROM repairs WHERE id = ?", (repair_id,)).fetchone()
    return _to_repair(row) if row else None


def dependents(workspace_id: str, file: str, apply_seq: int) -> list[str]:
    """Accepted repairs on the same file applied after ``apply_seq``, in reverse apply order."""
    with _db() as conn:
        rows = conn.execute(
            "SELECT id FROM repairs WHERE workspace_id = ? AND file = ? AND status = 'accepted' AND apply_seq > ? "
            "ORDER BY apply_seq DESC", (workspace_id, file, apply_seq),
        ).fetchall()
    return [r["id"] for r in rows]


def get_backup(workspace_id: str, repair_id: str) -> tuple[str | None, str | None]:
    """``(backup_ref, backup_sha256)`` recorded when the repair was accepted."""
    with _db() as conn:
        row = conn.execute("SELECT backup_ref, backup_sha256 FROM repairs WHERE workspace_id = ? AND id = ?",
                           (workspace_id, repair_id)).fetchone()
    return (row["backup_ref"], row["backup_sha256"]) if row else (None, None)


def reject(workspace_id: str, repair_id: str) -> Repair | None:
    """proposed -> rejected (status and decided_at only)."""
    return set_status(workspace_id, repair_id, RepairStatus.REJECTED)


def count_by_status(workspace_id: str, status: RepairStatus) -> int:
    with _db() as conn:
        return conn.execute("SELECT COUNT(*) FROM repairs WHERE workspace_id = ? AND status = ?",
                            (workspace_id, status.value)).fetchone()[0]


def history(workspace_id: str) -> list[dict]:
    """Change history ordered by time: one entry per decision.

    Rejections and stale marks come from the repair row; accepts and rollbacks come from committed
    journal rows, so an accepted-then-rolled-back repair shows both events.
    """
    events: list[dict] = []
    with _db() as conn:
        repairs = {r["id"]: r for r in conn.execute(
            "SELECT id, file, rule_id, status, decided_at, apply_seq FROM repairs WHERE workspace_id = ?",
            (workspace_id,)).fetchall()}
        journal = conn.execute(
            "SELECT repair_ids, op_type, apply_seq, committed_at FROM operation_journal "
            "WHERE workspace_id = ? AND state = 'committed' AND committed_at IS NOT NULL", (workspace_id,),
        ).fetchall()
    for r in repairs.values():
        if r["status"] in ("rejected", "stale") and r["decided_at"]:
            events.append({"repair_id": r["id"], "file": r["file"], "kind": _kind(r["rule_id"]),
                           "decision": r["status"], "at": r["decided_at"], "apply_seq": r["apply_seq"]})
    for j in journal:
        for rid in json.loads(j["repair_ids"]):
            r = repairs.get(rid)
            if r is None:
                continue
            events.append({"repair_id": rid, "file": r["file"], "kind": _kind(r["rule_id"]),
                           "decision": "accepted" if j["op_type"] == "apply" else "rolled_back",
                           "at": j["committed_at"], "apply_seq": j["apply_seq"] if j["op_type"] == "apply" else r["apply_seq"]})
    events.sort(key=lambda e: (e["at"], e["apply_seq"] or 0, e["repair_id"]))
    return events


__all__ = [
    "ALLOWED_TRANSITIONS", "InvalidTransition", "count_by_status", "dependents", "find_repair", "get_backup",
    "get_repair", "history", "insert_repair", "list_repairs", "mark_stale", "reject", "set_status",
]
