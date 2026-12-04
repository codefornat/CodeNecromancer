"""Workshop verification routes: reanalyse, repository export and verified report.

Reads stored workspace bytes only. Nothing analysed or exported is ever executed.
"""
import json
import logging
import re
from pathlib import PurePosixPath
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from app import export, ownership, sessions, storage, workspace
from app.analysis import analyze
from app.archive import TEXT_NAMES
from app.repairs import store as repair_store
from app.repairs.models import DISCLAIMER, RepairStatus
from app.resurrection_reports import export_report, markdown_report
from app.routers.resurrection import build_comparison

logger = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(sessions.require_isolation_healthy)])

VERIFICATION_TYPE = "static_verification"
WHAT_WAS_VERIFIED = [
    "Static analysis findings were re-run on the repaired tree and compared with the original findings.",
    "Python syntax was validated for each repaired file.",
    "Structure was validated for each repair kind (for example, imports removed were unused and no code lines changed for whitespace repairs).",
]
WHAT_WAS_NOT_VERIFIED = [
    "Tests were not run.",
    "Runtime behaviour was not verified.",
    "Dependencies were not installed.",
    "Import side effects were not evaluated.",
    "The imported code was never executed.",
]
DOCUMENTATION_STUB_STATEMENT = "Documentation stubs count docstring presence, not documentation quality."
PROGRESS_LABEL = "Resurrection Progress (findings addressed)"
PROGRESS_NOTE = "Counts addressed findings. Not the Health Score."


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _require_workspace(project_id: str) -> dict:
    row = workspace.get_workspace(project_id)
    if row is None:
        raise _error(409, "reimport_required", "This project has no stored source copy. Reimport the repository as a new project to use the Workshop.")
    workspace.ensure_not_expired(row["id"])
    return row


def _is_text_source(path: str) -> bool:
    base = PurePosixPath(path).name.lower()
    return base.endswith(".py") or base in TEXT_NAMES


def _read_tree(workspace_id: str) -> dict[str, bytes]:
    files = {}
    for path in workspace.list_working_files(workspace_id):
        if _is_text_source(path):
            data = workspace.read_working_file(workspace_id, path)
            if b"\x00" not in data:
                files[path] = data
    return files


@router.post("/workshop/projects/{project_id}/reanalyze", status_code=201)
def reanalyze(project: dict = Depends(ownership.require_owned_project), session_hash: str = Depends(sessions.require_session)) -> dict:
    row = _require_workspace(project["id"])
    with workspace.workspace_mutation(row["id"]):
        if export.is_degraded(row["id"]):
            raise _error(409, "workspace_degraded", "This workspace needs attention and cannot be presented as recovered.")
        if not repair_store.list_repairs(row["id"], RepairStatus.ACCEPTED):
            raise _error(409, "no_accepted_repairs", "Accept and apply at least one repair before reanalysing.")
        files = _read_tree(row["id"])
    if not files:
        raise _error(409, "no_accepted_repairs", "The workspace has no analysable files.")
    analysis = analyze(files)
    try:
        version = storage.create_version(project["id"], f"{project['name']} · recovered"[:120], analysis)
    except ValueError as exc:
        raise HTTPException(404, ownership.NOT_FOUND) from exc
    ownership.record_project_owner(version["id"], session_hash)
    logger.info("workspace reanalyse id=%s files=%d", row["id"], len(files))
    return {"recovered_project_id": version["id"]}


def _safe_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.")[:60]
    return cleaned or "project"


@router.get("/workshop/projects/{project_id}/export")
def export_repository(project: dict = Depends(ownership.require_owned_project), session_hash: str = Depends(sessions.require_session)) -> Response:
    """Download the working tree as a ZIP. A degraded workspace is refused (no diagnostic export is offered)."""
    row = _require_workspace(project["id"])
    sessions.enforce_rate_limit(session_hash, "export")
    with workspace.workspace_mutation(row["id"]):
        data = export.build_zip(row["id"])
    filename = f"{_safe_name(project['name'])}-recovered.zip"
    return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"})


def build_verified_report(original_id: str, recovered_id: str, session_hash: str) -> dict:
    comparison = build_comparison(original_id, recovered_id, session_hash, include_progress=True)
    report = export_report(comparison)
    if not report["available"]:
        raise HTTPException(409, report["message"])
    score = comparison["comparison"]["score"]
    report.update({
        "verification_type": VERIFICATION_TYPE,
        "what_was_verified": list(WHAT_WAS_VERIFIED),
        "what_was_not_verified": list(WHAT_WAS_NOT_VERIFIED),
        "repair_disclaimer": DISCLAIMER,
        "documentation_stub_statement": DOCUMENTATION_STUB_STATEMENT,
        "health_score": {"original": score["before"], "recovered": score["after"], "delta": score["delta"] if score["available"] else None},
        "resurrection_progress": {**comparison["comparison"]["resurrection_progress"], "label": PROGRESS_LABEL, "note": PROGRESS_NOTE},
    })
    return report


def _markdown(report: dict) -> str:
    score, progress = report["health_score"], report["resurrection_progress"]
    lines = [markdown_report(report).rstrip("\n"), "", "## Verification type", "", "Static_Verification", "",
             "## Health Score", "", f"Original: {score['original']}. Recovered: {score['recovered']}. Delta: {score['delta']}.", "",
             f"## {PROGRESS_LABEL}", "", PROGRESS_NOTE, ""]
    lines += [f"- {key}: {progress.get(key)}" for key in ("status", "resolved", "persistent", "new_findings", "percent", "net_findings_delta")]
    lines += ["", "## What was verified", ""] + [f"- {item}" for item in report["what_was_verified"]]
    lines += ["", "## What was NOT verified", ""] + [f"- {item}" for item in report["what_was_not_verified"]]
    lines += ["", "## Notes", "", report["repair_disclaimer"], "", report["documentation_stub_statement"], ""]
    return "\n".join(lines)


@router.get("/workshop/projects/{project_id}/report")
def verified_report(recovered_id: str = Query(min_length=1, max_length=64), format: Literal["json", "markdown"] = "json",
                    project: dict = Depends(ownership.require_owned_project), session_hash: str = Depends(sessions.require_session)) -> Response:
    report = build_verified_report(project["id"], recovered_id, session_hash)
    if format == "json":
        content, media, ext = json.dumps(report, indent=2, sort_keys=True), "application/json", "json"
    else:
        content, media, ext = _markdown(report), "text/markdown", "md"
    return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="verified-resurrection-report.{ext}"', "Cache-Control": "no-store"})
