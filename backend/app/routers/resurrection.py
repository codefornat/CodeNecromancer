"""Phase 3C versioning, comparison and exports implemented by Codex."""
import io
import json
import zipfile
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response

from app import storage
from app.analysis import analyze
from app.archive import UnsafeArchive, read_archive
from app.comparison import compare_snapshots, snapshot_ready
from app.config import settings
from app.resurrection_reports import export_report, markdown_report
from app.routers.projects import read_repository_upload

router = APIRouter()
DEMO = Path(__file__).resolve().parents[2] / 'demo' / 'resurrection'


def require_project(project_id: str) -> dict:
    project = storage.get_project(project_id)
    if project is None:
        raise HTTPException(404, "Project not found")
    return project


@router.post('/projects/{project_id}/versions', status_code=201)
async def upload_version(project_id: str, request: Request, name: str = Query(min_length=1, max_length=120)) -> dict:
    original = require_project(project_id)
    if not snapshot_ready(original['analysis']):
        raise HTTPException(409, "Original snapshot lacks comparison metadata. Reimport the original repository first.")
    files = await read_repository_upload(request)
    try:
        return storage.create_version(project_id, name, analyze(files))
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get('/projects/{project_id}/versions')
def versions(project_id: str) -> dict:
    require_project(project_id)
    return storage.version_history(project_id)


@router.get('/projects/{original_id}/comparisons/{recovered_id}')
def comparison(original_id: str, recovered_id: str) -> dict:
    original = require_project(original_id)
    recovered = require_project(recovered_id)
    if storage.version_root(original_id) != storage.version_root(recovered_id):
        raise HTTPException(409, "Select snapshots from the same repository version family")
    metadata = lambda project: {key: project[key] for key in ('id', 'name', 'created_at')}
    return {"original": metadata(original), "recovered": metadata(recovered), "comparison": compare_snapshots(original['analysis'], recovered['analysis'])}


@router.get('/projects/{original_id}/comparisons/{recovered_id}/report')
def report(original_id: str, recovered_id: str, format: Literal['json', 'markdown'] = 'json') -> Response:
    safe = export_report(comparison(original_id, recovered_id))
    if not safe['available']:
        raise HTTPException(409, safe['message'])
    content = json.dumps(safe, indent=2, sort_keys=True) if format == 'json' else markdown_report(safe)
    extension = 'json' if format == 'json' else 'md'
    return Response(content, media_type='application/json' if format == 'json' else 'text/markdown', headers={'Content-Disposition': f'attachment; filename="resurrection-report.{extension}"', 'Cache-Control': 'no-store'})


def demo_snapshot(version: str) -> dict:
    output = io.BytesIO()
    root = DEMO / version
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(root.rglob('*')):
            if path.is_file():
                archive.writestr(path.relative_to(root).as_posix(), path.read_bytes())
    data = output.getvalue()
    if len(data) > settings.max_compressed_bytes:
        raise HTTPException(413, "Demo exceeds configured ZIP size limit")
    try:
        files = read_archive(data, settings.max_archive_files, settings.max_uncompressed_bytes)
    except UnsafeArchive as exc:
        raise HTTPException(400, str(exc)) from exc
    return analyze(files)


@router.post('/demo/resurrection', status_code=201)
def demonstrate() -> dict:
    original_analysis, recovered_analysis = demo_snapshot('original'), demo_snapshot('recovered')
    original = storage.create_project('Resurrection demo · original', original_analysis)
    try:
        recovered = storage.create_version(original['id'], 'Resurrection demo · recovered', recovered_analysis)
    except Exception:
        storage.delete_project(original['id'])
        raise
    return comparison(original['id'], recovered['id'])
