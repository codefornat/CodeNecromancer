"""Repair row persistence. Uses the existing ``repairs`` table; all queries are parameterised."""

from __future__ import annotations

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
                f"UPDATE repairs SET status = ? WHERE status = ? AND id IN ({marks})",  # noqa: S608 - placeholders only
                [RepairStatus.STALE.value, RepairStatus.PROPOSED.value, *chunk],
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


__all__ = [
    "ALLOWED_TRANSITIONS", "InvalidTransition",
    "get_repair", "insert_repair", "list_repairs", "mark_stale", "set_status",
]
