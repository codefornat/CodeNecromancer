"""Phase 3A recovery API, implemented by Codex. Checklist state is self-reported."""
import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app import ownership, sessions, storage
from app.planner import RecoveryPlan, generate_plan
from app.providers import Availability, OllamaProvider

router = APIRouter()


def get_provider() -> OllamaProvider:
    return OllamaProvider()


@router.get("/ai/availability", response_model=Availability)
def availability() -> Availability:
    return get_provider().availability()


@router.post("/projects/{project_id}/recovery-plan", response_model=RecoveryPlan, status_code=201)
def create_plan(project_id: str, _isolation: None = Depends(sessions.require_isolation_healthy), project: dict = Depends(ownership.require_owned_project)) -> dict:
    content = generate_plan(project["analysis"], get_provider())
    try:
        return storage.save_plan(project_id, content.model_dump())
    except sqlite3.IntegrityError as exc:
        raise HTTPException(404, "Project was deleted during plan generation") from exc


@router.get("/projects/{project_id}/recovery-plan", response_model=RecoveryPlan)
def latest_plan(project_id: str, project: dict = Depends(ownership.require_owned_project)) -> dict:
    plan = storage.get_plan(project_id)
    if plan is None:
        raise HTTPException(404, "No recovery plan yet")
    return plan


class ProgressUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    completed_ids: list[str] = Field(max_length=10000)


@router.post("/projects/{project_id}/recovery-plan/{plan_id}/progress", response_model=RecoveryPlan)
def update_progress(project_id: str, plan_id: str, body: ProgressUpdate, project: dict = Depends(ownership.require_owned_project)) -> dict:
    plan = storage.get_plan(project_id, plan_id)
    if plan is None:
        raise HTTPException(404, "Recovery plan not found")
    allowed = {item["id"] for item in plan["recommendations"]}
    if len(body.completed_ids) != len(set(body.completed_ids)) or not set(body.completed_ids) <= allowed:
        raise HTTPException(422, "Checklist contains duplicate or unknown recommendation IDs")
    if not storage.update_plan_progress(project_id, plan_id, body.completed_ids):
        raise HTTPException(404, "Recovery plan was deleted")
    updated = storage.get_plan(project_id, plan_id)
    if updated is None:
        raise HTTPException(404, "Recovery plan was deleted")
    return updated
