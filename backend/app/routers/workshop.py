"""Resurrection Workshop router skeleton: workspace state, upload and file access.

Uploaded bytes are stored and read, never executed.
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi import Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from app import demo_workshop, ownership, sessions, storage, workspace
from app.analysis import analyze
from app.repairs import engine
from app.repairs import store as repair_store
from app.repairs.models import DISCLAIMER, Repair, RepairStatus
from app.routers.projects import read_repository_upload

logger = logging.getLogger(__name__)

# Every Workshop route is a workspace endpoint, so all of them fail closed.
router = APIRouter(dependencies=[Depends(sessions.require_isolation_healthy)])

MAX_READ_BYTES = 1_048_576  # per-file read cap for the file viewer


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _public(row: dict) -> dict:
    return {
        "status": "ready",
        "project_id": row["project_id"],
        "workspace_id": row["id"],
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
        "file_count": row["file_count"],
        "bytes_used": row["bytes_used"],
        "degraded": bool(row["degraded"]),
        "accepted_count": repair_store.count_by_status(row["id"], RepairStatus.ACCEPTED),
    }


def _require_workspace(project_id: str) -> dict:
    """The project's live workspace row, or 409 reimport_required. Source is never fabricated."""
    row = workspace.get_workspace(project_id)
    if row is None:
        raise _error(
            409,
            "reimport_required",
            "This project has no stored source copy. Reimport the repository as a new project to use the Workshop.",
        )
    workspace.ensure_not_expired(row["id"])
    return row


@router.get("/workshop/projects/{project_id}")
def get_workshop_state(project: dict = Depends(ownership.require_owned_project)) -> dict:
    return _public(_require_workspace(project["id"]))


@router.post("/demo/workshop")
def create_demo_workshop(
    response: Response, session_hash: str = Depends(sessions.require_session)
) -> dict:
    """Create (or reuse) this session's guided demo workspace. Works with uploads disabled."""
    project_id, created = demo_workshop.ensure_demo_workspace(
        session_hash, lambda: sessions.enforce_rate_limit(session_hash, "upload")
    )
    response.status_code = 201 if created else 200
    return {"project_id": project_id, "created": created, "state": _public(_require_workspace(project_id))}


@router.post("/workshop/workspace", status_code=201, dependencies=[Depends(sessions.require_uploads_enabled)])
async def create_workshop_project(
    request: Request,
    name: str = Query(min_length=1, max_length=120),
    session_hash: str = Depends(sessions.require_session),
) -> dict:
    """Upload a ZIP as a NEW project with its analysis and a stored workspace."""
    sessions.enforce_rate_limit(session_hash, "upload")
    files = await read_repository_upload(request)
    analysis = analyze(files)
    project = storage.create_project(name, analysis)
    try:
        workspace_id = workspace.create_workspace(project["id"], session_hash, files, analysis["snapshot"])
    except BaseException:
        storage.delete_project(project["id"])  # no project without its source
        raise
    ownership.record_project_owner(project["id"], session_hash)
    row = workspace.get_workspace(project["id"])
    return {**_public(row), "name": project["name"], "workspace_id": workspace_id}


@router.post("/workshop/projects/{project_id}/workspace", dependencies=[Depends(sessions.require_uploads_enabled)])
def attach_workspace(project: dict = Depends(ownership.require_owned_project)) -> None:
    """An existing project's source is immutable; reimporting means uploading a new project."""
    raise _error(
        409,
        "source_immutable",
        "This project's source cannot be replaced. Upload the repository as a new project with "
        "POST /api/workshop/workspace instead.",
    )


class GenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    use_ai: bool = False


def _dump(repairs: list[Repair]) -> list[dict]:
    return [r.model_dump(mode="json") for r in repairs]


@router.post("/workshop/projects/{project_id}/repairs/generate", status_code=201)
def generate(
    body: GenerateRequest | None = None,
    project: dict = Depends(ownership.require_owned_project),
    session_hash: str = Depends(sessions.require_session),
) -> dict:
    """Propose deterministic repairs. Nothing is applied. `use_ai=true` is rejected in this release."""
    row = _require_workspace(project["id"])
    result = engine.generate_repairs(row["id"], session_hash, use_ai=bool(body and body.use_ai))
    return {"repairs": _dump(result), "summary": result.summary(), "disclaimer": DISCLAIMER}


@router.get("/workshop/projects/{project_id}/repairs")
def list_repairs(
    status: RepairStatus | None = None,
    file: str | None = Query(default=None, max_length=1024),
    project: dict = Depends(ownership.require_owned_project),
) -> dict:
    row = _require_workspace(project["id"])
    repairs = repair_store.list_repairs(row["id"], status)
    if file is not None:
        repairs = [r for r in repairs if r.file == file]
    return {
        "workspace_id": row["id"],
        "repairs": _dump(repairs),
        "history": repair_store.history(row["id"]),
        "disclaimer": DISCLAIMER,
    }


class AcceptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm_behaviour_impact: bool = False


def _owned_repair(repair_id: str, session_hash: str = Depends(sessions.require_session)) -> Repair:
    """The repair, or the same 404 whether it is missing or belongs to another session."""
    repair = repair_store.find_repair(repair_id)
    project_id = workspace.project_id_of(repair.workspace_id) if repair else None
    if repair is None or project_id is None or not ownership.is_project_visible(project_id, session_hash):
        raise _error(404, "repair_not_found", "Repair not found.")
    workspace.ensure_not_expired(repair.workspace_id)
    return repair


def _decision(call, *args) -> JSONResponse | dict:
    try:
        return call(*args).model_dump(mode="json")
    except engine.DependentRepairs as exc:
        return JSONResponse(
            status_code=409,
            content={"detail": exc.detail["message"], "code": "dependent_repairs", "dependents": exc.dependents},
        )


@router.post("/workshop/repairs/{repair_id}/accept")
def accept_repair(
    body: AcceptRequest | None = None,
    repair: Repair = Depends(_owned_repair),
    session_hash: str = Depends(sessions.require_session),
) -> dict:
    """Apply one proposed repair. `potentially_changing` repairs need `confirm_behaviour_impact: true`."""
    return _decision(engine.accept_repair, repair.id, session_hash, bool(body and body.confirm_behaviour_impact))


@router.post("/workshop/repairs/{repair_id}/reject")
def reject_repair(
    repair: Repair = Depends(_owned_repair), session_hash: str = Depends(sessions.require_session)
) -> dict:
    return _decision(engine.reject_repair, repair.id, session_hash)


@router.post("/workshop/repairs/{repair_id}/rollback")
def rollback_repair(
    repair: Repair = Depends(_owned_repair), session_hash: str = Depends(sessions.require_session)
) -> dict:
    return _decision(engine.rollback_repair, repair.id, session_hash)


@router.post("/workshop/projects/{project_id}/repairs/regenerate-stale", status_code=201)
def regenerate_stale(
    project: dict = Depends(ownership.require_owned_project),
    session_hash: str = Depends(sessions.require_session),
) -> dict:
    row = _require_workspace(project["id"])
    result = engine.regenerate_stale(row["id"], session_hash)
    repairs = result.pop("repairs")
    return {"repairs": _dump(repairs), "summary": result, "disclaimer": DISCLAIMER}


@router.get("/workshop/projects/{project_id}/files")
def list_files(project: dict = Depends(ownership.require_owned_project)) -> dict:
    row = _require_workspace(project["id"])
    entries = []
    for path in workspace.list_working_files(row["id"]):
        data = workspace.read_working_file(row["id"], path)
        entries.append({"path": path, "size": len(data), "sha256": workspace._sha256(data)})
    return {"workspace_id": row["id"], "files": entries}


@router.get("/workshop/projects/{project_id}/files/{path:path}")
def read_file(path: str, project: dict = Depends(ownership.require_owned_project)) -> dict:
    row = _require_workspace(project["id"])
    data = workspace.read_working_file(row["id"], path)
    if len(data) > MAX_READ_BYTES:
        raise _error(413, "file_too_large", "File is too large to display.")
    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError:
        raise _error(415, "not_text", "Only UTF-8 text files can be displayed.") from None
    if "\x00" in content:
        raise _error(415, "not_text", "Only UTF-8 text files can be displayed.")
    return {"path": path, "size": len(data), "sha256": workspace._sha256(data), "content": content}
