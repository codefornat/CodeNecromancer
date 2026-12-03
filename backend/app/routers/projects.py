"""Repository upload and stored analysis API."""

from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request

from app.analysis import analyze
from app.archive import UnsafeArchive, read_archive
from app.config import settings
from app import storage


router = APIRouter()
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
        raise HTTPException(400, str(exc)) from exc


@router.post("/projects", status_code=201)
async def upload_project(request: Request, name: str = Query(min_length=1, max_length=120)) -> dict:
    files = await read_repository_upload(request)
    project = storage.create_project(name, analyze(files))
    return {"id": project["id"], "name": project["name"], "created_at": project["created_at"]}


@router.get("/projects")
def list_projects() -> list[dict]:
    return storage.list_projects()


@router.get("/projects/{project_id}/analysis")
def get_analysis(project_id: str) -> dict:
    project = storage.get_project(project_id)
    if project is None:
        raise HTTPException(404, "Project not found")
    return project


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: str) -> None:
    if not storage.delete_project(project_id):
        raise HTTPException(404, "Project not found")


@router.get("/projects/{project_id}/architecture")
def get_architecture(project_id: str) -> dict:
    project = storage.get_project(project_id)
    if project is None:
        raise HTTPException(404, "Project not found")
    architecture = project["analysis"].get("architecture")
    return {"id": project["id"], "name": project["name"], "available": architecture is not None,
            "architecture": architecture,
            "message": "Static architecture available" if architecture is not None else "Architecture was not stored for this analysis. Reimport the repository to generate it; source files are not retained for reanalysis."}


@router.get("/demo/analysis")
def demo_analysis() -> dict:
    files = {path.relative_to(DEMO_PATH).as_posix(): path.read_bytes() for path in DEMO_PATH.rglob("*") if path.is_file()}
    return {"name": "Intentionally flawed demo", "analysis": analyze(files)}
