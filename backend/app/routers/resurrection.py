"""Phase 3C versioning, comparison and exports implemented by Codex."""
import io
import json
import zipfile
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response

from app import ownership, sessions, storage
from app.analysis import analyze
from app.archive import UnsafeArchive, read_archive
from app.comparison import compare_snapshots, snapshot_ready
from app.config import settings
from app.resurrection_reports import export_report, markdown_report
from app.routers.projects import ArchiveRejected, read_repository_upload
from app.sessions import require_session

router = APIRouter()
DEMO = Path(__file__).resolve().parents[2] / 'demo' / 'resurrection'


@router.post('/projects/{project_id}/versions', status_code=201)
async def upload_version(project_id: str, request: Request, name: str = Query(min_length=1, max_length=120), _isolation: None = Depends(sessions.require_isolation_healthy), _uploads: None = Depends(sessions.require_uploads_enabled), original: dict = Depends(ownership.require_owned_project), session_hash: str = Depends(require_session)) -> dict:
    if not snapshot_ready(original['analysis']):
        raise HTTPException(409, "Original snapshot lacks comparison metadata. Reimport the original repository first.")
    files = await read_repository_upload(request)
    try:
        version = storage.create_version(project_id, name, analyze(files))
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    ownership.record_project_owner(version['id'], session_hash)
    return version


@router.get('/projects/{project_id}/versions')
def versions(project_id: str, project: dict = Depends(ownership.require_owned_project), session_hash: str = Depends(require_session)) -> dict:
    history = storage.version_history(project_id)
    visible = ownership.visible_project_ids_filter(session_hash)
    return {**history, 'versions': [version for version in history['versions'] if visible(version['id'])]}


@router.get('/projects/{original_id}/comparisons/{recovered_id}')
def comparison(original_id: str, recovered_id: str, include_progress: bool = False, session_hash: str = Depends(require_session)) -> dict:
    result = build_comparison(original_id, recovered_id, session_hash, include_progress)
    progress = result["comparison"].pop("resurrection_progress", None)
    return {**result, "resurrection_progress": progress} if include_progress else result


def build_comparison(original_id: str, recovered_id: str, session_hash: str, include_progress: bool = False) -> dict:
    original = ownership.get_owned_project(original_id, session_hash)
    recovered = ownership.get_owned_project(recovered_id, session_hash)
    if storage.version_root(original_id) != storage.version_root(recovered_id):
        raise HTTPException(409, "Select snapshots from the same repository version family")
    metadata = lambda project: {key: project[key] for key in ('id', 'name', 'created_at')}
    return {"original": metadata(original), "recovered": metadata(recovered), "comparison": compare_snapshots(original['analysis'], recovered['analysis'], include_progress)}


@router.get('/projects/{original_id}/comparisons/{recovered_id}/report')
def report(original_id: str, recovered_id: str, format: Literal['json', 'markdown'] = 'json', session_hash: str = Depends(require_session)) -> Response:
    safe = export_report(build_comparison(original_id, recovered_id, session_hash))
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
        if exc.code:
            raise ArchiveRejected(str(exc), exc.code) from exc
        raise HTTPException(400, str(exc)) from exc
    return analyze(files)


@router.post('/demo/resurrection', status_code=201)
def demonstrate(session_hash: str = Depends(require_session)) -> dict:
    original_analysis, recovered_analysis = demo_snapshot('original'), demo_snapshot('recovered')
    original = storage.create_project('Resurrection demo · original', original_analysis)
    ownership.record_project_owner(original['id'], session_hash)
    try:
        recovered = storage.create_version(original['id'], 'Resurrection demo · recovered', recovered_analysis)
    except Exception:
        storage.delete_project(original['id'])
        ownership.forget_project(original['id'])
        raise
    ownership.record_project_owner(recovered['id'], session_hash)
    return build_comparison(original['id'], recovered['id'], session_hash)
