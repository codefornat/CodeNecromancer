"""Repository upload and stored analysis API."""

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.analysis import analyze
from app.archive import UnsafeArchive, read_archive
from app.config import settings
from app import ownership, sessions, storage, workspace
from app.sessions import require_session


router = APIRouter()
logger = logging.getLogger(__name__)


ARCHIVE_LIMIT_CODES_STATUS = {"archive_too_many_files": 413, "archive_uncompressed_too_large": 413}


class ArchiveRejected(HTTPException):
    """400 (413 for size-limit codes) whose body also carries the machine-readable archive error code."""

    def __init__(self, message: str, code: str | None) -> None:
        super().__init__(ARCHIVE_LIMIT_CODES_STATUS.get(code or "", 400), message)
        self.code = code
DEMO_PATH = Path(__file__).resolve().parents[2] / "demo" / "flawed_project"


async def read_repository_upload(request: Request) -> dict[str, bytes]:
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/zip":
        raise HTTPException(415, "Upload a ZIP with Content-Type: application/zip")
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > settings.max_compressed_bytes:
            raise HTTPException(413, "Uploaded archive exceeds compressed size limit")
    try:
        return read_archive(bytes(data), settings.max_archive_files, settings.max_uncompressed_bytes)
    except UnsafeArchive as exc:
        if exc.code:
            raise ArchiveRejected(str(exc), exc.code) from exc
        raise HTTPException(400, str(exc)) from exc


@router.post("/projects", status_code=201)
async def upload_project(request: Request, name: str = Query(min_length=1, max_length=120), _isolation: None = Depends(sessions.require_isolation_healthy), _uploads: None = Depends(sessions.require_uploads_enabled), session_hash: str = Depends(require_session)) -> dict:
    files = await read_repository_upload(request)
    project = storage.create_project(name, analyze(files))
    ownership.record_project_owner(project["id"], session_hash)
    return {"id": project["id"], "name": project["name"], "created_at": project["created_at"]}


@router.get("/projects")
def list_projects(session_hash: str = Depends(require_session)) -> list[dict]:
    visible = ownership.visible_project_ids_filter(session_hash)
    return [project for project in storage.list_projects() if visible(project["id"])]


@router.get("/projects/{project_id}/analysis")
def get_analysis(project: dict = Depends(ownership.require_owned_project)) -> dict:
    return project


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: str, project: dict = Depends(ownership.require_owned_project)) -> None:
    stored = workspace.get_workspace(project_id)
    if stored is not None:
        # Best effort: files first (needs the workspace row), then the project. The project row
        # delete cascades the workspace row, so the workspace owner row is removed explicitly.
        try:
            workspace.delete_workspace(stored["id"])
        except Exception:
            logger.warning("workspace delete failed id=%s", stored["id"])
    if not storage.delete_project(project_id):
        raise HTTPException(404, "Project not found")
    ownership.forget_project(project_id)
    if stored is not None:
        storage.delete_owner("workspace", stored["id"])


@router.get("/projects/{project_id}/architecture")
def get_architecture(project: dict = Depends(ownership.require_owned_project)) -> dict:
    architecture = project["analysis"].get("architecture")
    return {"id": project["id"], "name": project["name"], "available": architecture is not None,
            "architecture": architecture,
            "message": "Static architecture available" if architecture is not None else "Architecture was not stored for this analysis. Reimport the repository to generate it; source files are not retained for reanalysis."}


@router.get("/demo/analysis")
def demo_analysis() -> dict:
    files = {path.relative_to(DEMO_PATH).as_posix(): path.read_bytes() for path in DEMO_PATH.rglob("*") if path.is_file()}
    return {"name": "Intentionally flawed demo", "analysis": analyze(files)}
