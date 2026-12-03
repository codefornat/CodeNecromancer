"""Session ownership checks for projects, versions, plans and comparisons.

Cross-session and non-existent records produce the identical 404. Legacy
records (no owner row) are visible to every session in local mode and hidden
in public mode. Recovery plans are only addressable through their project, so
they inherit its ownership; comparisons require both projects to be visible.
"""
from fastapi import Depends, HTTPException

from app import storage
from app.config import settings
from app.sessions import require_session

PROJECT = "project"
NOT_FOUND = "Project not found"


def not_found() -> HTTPException:
    return HTTPException(404, NOT_FOUND)


def get_owner(record_type: str, record_id: str) -> str | None:
    return storage.get_owner(record_type, record_id)


def set_owner(record_type: str, record_id: str, session_hash: str) -> None:
    storage.set_owner(record_type, record_id, session_hash)


def is_project_visible(project_id: str, session_hash: str) -> bool:
    owner = storage.get_owner(PROJECT, project_id)
    if owner is None:
        return settings.deployment_mode != "public"
    return owner == session_hash


def owned_project_ids(session_hash: str) -> set[str]:
    """Project ids the session owns (legacy records are not included)."""
    return storage.list_owned_ids(PROJECT, session_hash)


def visible_project_ids_filter(session_hash: str):
    """Return a predicate telling whether a project id is visible to the session in list responses."""
    mine = owned_project_ids(session_hash)
    if settings.deployment_mode == "public":
        return mine.__contains__
    owned_by_anyone = storage.list_all_owned_ids(PROJECT)
    return lambda project_id: project_id in mine or project_id not in owned_by_anyone


def get_owned_project(project_id: str, session_hash: str) -> dict:
    project = storage.get_project(project_id)
    if project is None or not is_project_visible(project_id, session_hash):
        raise not_found()
    return project


def require_owned_project(project_id: str, session_hash: str = Depends(require_session)) -> dict:
    """FastAPI dependency: the project, or the generic 404 if absent or not visible to the caller."""
    return get_owned_project(project_id, session_hash)


def record_project_owner(project_id: str, session_hash: str) -> None:
    storage.set_owner(PROJECT, project_id, session_hash)


def forget_project(project_id: str) -> None:
    storage.delete_project_owners(project_id)
