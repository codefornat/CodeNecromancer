"""Diff endpoint for a single repair. Read only; nothing is applied or executed."""

import io
import tokenize

from fastapi import APIRouter, Depends, HTTPException

from app import ownership, sessions, storage, workspace
from app.repairs import engine
from app.repairs import store as repair_store
from app.repairs.diff import diff_rows, full_text_rows
from app.repairs.models import Repair, RepairStatus

router = APIRouter(dependencies=[Depends(sessions.require_isolation_healthy)])


def _workspace_row(repair_id: str) -> dict | None:
    conn = storage._connect()
    try:
        row = conn.execute(
            "SELECT w.id AS id, w.project_id AS project_id FROM repairs r JOIN workspaces w ON w.id = r.workspace_id WHERE r.id = ?",
            (repair_id,),
        ).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def _text(data: bytes) -> str:
    """Decode with the file's own encoding (BOM / PEP 263); replacement characters are display only."""
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
        return data.decode(encoding, errors="replace")
    except (SyntaxError, LookupError):
        return data.decode("utf-8", errors="replace")


def _read(workspace_id: str, path: str) -> bytes | None:
    try:
        return workspace.read_working_file(workspace_id, path)
    except HTTPException:
        return None


def _full_texts(repair: Repair) -> tuple[str, str, bool] | None:
    """``(left, right, current_file_differs)`` from whole files, or None to fall back to the region only."""
    current = _read(repair.workspace_id, repair.file)
    if current is None:
        return None
    if repair.status in (RepairStatus.PROPOSED, RepairStatus.STALE):
        if repair.status is RepairStatus.PROPOSED and workspace._sha256(current) != repair.base_sha256:
            return None
        try:
            new = engine.preview_new_bytes(repair, current)
        except Exception:  # an unparsable or odd file simply cannot be previewed
            return None
        return (_text(current), _text(new), False) if new is not None else None
    if repair.status is RepairStatus.ACCEPTED:
        ref, backup_sha = repair_store.get_backup(repair.workspace_id, repair.id)
        try:
            prior = workspace.read_backup(repair.workspace_id, ref or "", backup_sha or "")
        except HTTPException:
            return None
        return _text(prior), _text(current), workspace._sha256(current) != repair.post_sha256
    return None


@router.get("/workshop/repairs/{repair_id}/diff")
def get_repair_diff(repair_id: str, session_hash: str = Depends(sessions.require_session)) -> dict:
    row = _workspace_row(repair_id)
    if row is None:
        raise ownership.not_found()
    ownership.get_owned_project(row["project_id"], session_hash)  # identical 404 when foreign
    repair = repair_store.get_repair(row["id"], repair_id)
    if repair is None:
        raise ownership.not_found()
    pair = _full_texts(repair)
    body: dict = {"repair_id": repair.id, "file": repair.file}
    if pair is None:
        rows, truncated = diff_rows(repair.original_code, repair.proposed_code, repair.line or 1)
        body["region_only"] = True
    else:
        rows, truncated = full_text_rows(pair[0], pair[1])
        if pair[2]:
            body["current_file_differs"] = True
            body["note"] = "The file changed after this repair was applied."
    body.update(rows=rows, truncated=truncated)
    return body
