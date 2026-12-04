"""Per-session guided demo workspace.

The read-only demo under ``backend/demo/flawed_project`` is copied into a normal workspace
(``workspace.create_workspace``), so quotas, reservations and expiry apply as for any upload.
The demo sources are only read, never modified or executed.
"""

import logging
import threading
from collections.abc import Callable
from pathlib import Path

from fastapi import HTTPException

from app import ownership, storage, workspace
from app.analysis import analyze

logger = logging.getLogger(__name__)

DEMO_DIR = Path(__file__).resolve().parents[1] / "demo" / "flawed_project"
DEMO_PROJECT_NAME = "Guided demo"

_create_lock = threading.Lock()  # single worker: serialises find-or-create per process


def load_demo_files() -> dict[str, bytes]:
    """Relative POSIX path -> bytes for every demo file (read only)."""
    return {
        path.relative_to(DEMO_DIR).as_posix(): path.read_bytes()
        for path in sorted(DEMO_DIR.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


def _live_demo_project(session_hash: str) -> str | None:
    """Id of the session's demo project with a live workspace; stale demo projects are removed."""
    for project in storage.list_projects_by_owner(session_hash):
        if project["name"] != DEMO_PROJECT_NAME:
            continue
        row = workspace.get_workspace(project["id"])
        if row is not None:
            try:
                workspace.ensure_not_expired(row["id"])
                return project["id"]
            except HTTPException:
                pass  # expired: recreate below
        storage.delete_project(project["id"])
        ownership.forget_project(project["id"])
    return None


def ensure_demo_workspace(session_hash: str, before_create: Callable[[], None] | None = None) -> tuple[str, bool]:
    """Return ``(project_id, created)`` for the session's demo workspace, creating it if needed.

    ``before_create`` runs only when a new workspace is about to be created (rate limiting).
    """
    with _create_lock:
        existing = _live_demo_project(session_hash)
        if existing is not None:
            return existing, False
        if before_create is not None:
            before_create()
        files = load_demo_files()
        analysis = analyze(files)
        project = storage.create_project(DEMO_PROJECT_NAME, analysis)
        try:
            workspace.create_workspace(project["id"], session_hash, files, analysis["snapshot"])
        except BaseException:
            storage.delete_project(project["id"])  # no project without its source
            raise
        ownership.record_project_owner(project["id"], session_hash)
        logger.info("demo workspace created project=%s", project["id"])
        return project["id"], True
