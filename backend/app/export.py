"""Deterministic ZIP export of a workspace's working tree.

The caller must hold ``workspace.workspace_mutation`` for the whole call so the tree cannot
change while it is read. Only ``working/`` is read; ``original/`` and ``.journal/`` never are.
Bytes are read and compressed, never executed.
"""
import io
import logging
import zipfile

from fastapi import HTTPException

from app import storage, workspace
from app.config import settings

logger = logging.getLogger(__name__)

FIXED_DATE = (1980, 1, 1, 0, 0, 0)
_EXCLUDED_PREFIXES = (".journal/", "original/")
_TEMP_PREFIX = ".tmp-"


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def is_degraded(workspace_id: str) -> bool:
    conn = storage._connect()
    try:
        row = conn.execute("SELECT degraded, status FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise _error(404, "workspace_not_found", "Workspace not found.")
    return bool(row["degraded"]) or row["status"] in ("degraded", "needs_attention")


def _exportable(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    if path.startswith(_EXCLUDED_PREFIXES) or name.startswith(_TEMP_PREFIX):
        return False
    try:
        workspace._split_relpath(path)  # no absolute, drive, backslash or '..' entries
    except HTTPException:
        return False
    return True


def build_zip(workspace_id: str) -> bytes:
    """Byte-identical ZIP of the working tree, or 409 workspace_degraded / 413 archive_too_large."""
    workspace_id = workspace._valid_id(workspace_id)
    if is_degraded(workspace_id):
        raise _error(409, "workspace_degraded", "This workspace needs attention. A recovered repository cannot be exported.")
    names = [p for p in workspace.list_working_files(workspace_id) if _exportable(p)]
    if len(names) > settings.max_archive_files:
        raise _error(413, "archive_too_large", "The recovered repository is too large to export.")
    total = 0
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in names:  # list_working_files is sorted
            data = workspace.read_working_file(workspace_id, name)
            total += len(data)
            if total > settings.max_uncompressed_bytes:
                raise _error(413, "archive_too_large", "The recovered repository is too large to export.")
            info = zipfile.ZipInfo(name, FIXED_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, data)
    result = buffer.getvalue()
    if len(result) > settings.max_compressed_bytes:
        raise _error(413, "archive_too_large", "The recovered repository is too large to export.")
    logger.info("workspace export id=%s entries=%d bytes=%d", workspace_id, len(names), len(result))
    return result
