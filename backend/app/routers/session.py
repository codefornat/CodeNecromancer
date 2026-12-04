from fastapi import APIRouter, Depends

from app import sessions
from app.config import settings

router = APIRouter()


@router.get("/session")
def get_session(session_hash: str = Depends(sessions.require_session)) -> dict:
    return {
        "csrf_token": sessions.derive_csrf_token(session_hash),
        "isolation_healthy": sessions.isolation_healthy(),
        "deployment_mode": settings.deployment_mode,
        "uploads_enabled": settings.uploads_enabled,
    }
