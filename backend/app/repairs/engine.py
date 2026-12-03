"""Repair generation and stale regeneration (Requirements 3.1, 3.2, 3.4, 3.9, 3.10, 3.14, 4.22-4.24).

Both operations run inside ``workspace_mutation`` for their whole duration. They read only the
working copy (never ``original/``), only parse source (never execute it) and only propose
repairs. No file is written. AI repairs are not implemented in this milestone.

Limits: at most ``MAX_FINDINGS`` repairable findings are considered per run, and at most
``MAX_PROPOSED_REPAIRS`` repairs may be in status ``proposed`` per workspace. Work beyond a limit
is skipped and reported as ``truncated``.
"""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass

from fastapi import HTTPException

from app import storage, workspace
from app.analysis import analyze
from app.config import settings
from app.repairs import store
from app.repairs.deterministic import Candidate, find_candidates
from app.repairs.models import (
    KIND_BY_RULE,
    BehaviourImpact,
    Repair,
    RepairSource,
    RepairStatus,
    Risk,
    Validation,
)
from app.repairs.validator import validate_candidate

logger = logging.getLogger(__name__)

MAX_FINDINGS = 500
MAX_PROPOSED_REPAIRS = 500

Key = tuple[str, str, str | None, str]  # (file, rule_id, symbol_id, kind)


class GenerationResult(list):
    """The newly stored repairs, with counters describing the run."""

    validation_failures: int = 0
    skipped_existing: int = 0
    marked_stale: int = 0
    truncated: bool = False

    def summary(self) -> dict:
        return {
            "created": len(self),
            "validation_failures": self.validation_failures,
            "skipped_existing": self.skipped_existing,
            "marked_stale": self.marked_stale,
            "truncated": self.truncated,
            "max_proposed_repairs": MAX_PROPOSED_REPAIRS,
        }


# --- risk and bulk rules ---------------------------------------------------------------------

def classify_risk(candidate: Candidate, control_flow_change: bool = False, signature_change: bool = False) -> Risk:
    """``high`` for any control-flow or signature change. Otherwise the generator's risk, but a
    potentially behaviour-changing repair is never below ``medium``."""
    if control_flow_change or signature_change:
        return Risk.HIGH
    if candidate.behaviour_impact is BehaviourImpact.POTENTIALLY_CHANGING and candidate.risk is Risk.LOW:
        return Risk.MEDIUM
    return candidate.risk


def bulk_acceptable(repair: Repair) -> bool:
    """False for ``potentially_changing`` and ``high`` risk repairs (Requirement 3.14)."""
    return repair.behaviour_impact is not BehaviourImpact.POTENTIALLY_CHANGING and repair.risk is not Risk.HIGH


# --- helpers ---------------------------------------------------------------------------------

def _reject_ai(use_ai: bool) -> None:
    if use_ai:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "ai_repairs_unavailable",
                "message": "AI repair generation is not available in this release. Only deterministic repairs are generated.",
            },
        )


def _read_working(workspace_id: str) -> dict[str, bytes]:
    return {p: workspace.read_working_file(workspace_id, p) for p in workspace.list_working_files(workspace_id)}


def _key(repair: Repair) -> Key:
    return (repair.file, repair.rule_id, repair.symbol_id, repair.kind.value)


def _cand_key(c: Candidate) -> Key:
    return (c.file, c.rule_id, c.symbol_id, c.kind.value)


def _touch(workspace_id: str) -> None:
    """Record activity: last_activity_at (and expires_at when a TTL applies)."""
    now = workspace._clock()
    ttl = settings.effective_workspace_ttl_seconds
    conn = storage._connect()
    try:
        with conn:
            if ttl:
                conn.execute(
                    "UPDATE workspaces SET last_activity_at = ?, expires_at = ? WHERE id = ?",
                    (workspace._iso_ms(now), workspace._iso_ms(now + ttl), workspace_id),
                )
            else:
                conn.execute("UPDATE workspaces SET last_activity_at = ? WHERE id = ?", (workspace._iso_ms(now), workspace_id))
    finally:
        conn.close()


def _mark_changed_stale(workspace_id: str, hashes: dict[str, str]) -> int:
    """Proposed repairs whose file no longer has their base hash become stale."""
    changed = [r.id for r in store.list_repairs(workspace_id, RepairStatus.PROPOSED) if hashes.get(r.file) != r.base_sha256]
    return store.mark_stale(changed) if changed else 0


def _candidates(files: dict[str, bytes]) -> tuple[list[Candidate], set[tuple[str, str, str | None]], int, bool]:
    """Validated candidates (deterministic order), genuine finding keys, validation failures, truncated flag."""
    analysis = analyze(files)  # parses only; never imports or executes the source
    relevant = sorted(
        (f for f in analysis["findings"] if f.get("file") in files and f.get("rule_id") in KIND_BY_RULE),
        key=lambda f: (f["file"], f.get("line") or 0, f["rule_id"], f.get("symbol_id") or ""),
    )
    truncated = len(relevant) > MAX_FINDINGS
    relevant = relevant[:MAX_FINDINGS]
    finding_keys = {(f["file"], f["rule_id"], f.get("symbol_id")) for f in relevant}
    by_file: dict[str, list[dict]] = defaultdict(list)
    for f in relevant:
        by_file[f["file"]].append(f)
    valid: list[Candidate] = []
    failures = 0
    for path in sorted(by_file):
        if not path.endswith(".py"):
            continue
        for cand in find_candidates(path, files[path], by_file[path]):
            if validate_candidate(cand, files[path])["ok"]:
                valid.append(cand)
            else:
                failures += 1  # dropped, never stored
    return valid, finding_keys, failures, truncated


def _build(workspace_id: str, cand: Candidate, source: bytes) -> Repair:
    result = validate_candidate(cand, source)
    return Repair(
        id=str(uuid.uuid4()),
        workspace_id=workspace_id,
        rule_id=cand.rule_id,
        symbol_id=cand.symbol_id,
        file=cand.file,
        line=cand.line,
        kind=cand.kind,
        original_code=cand.original_code,
        proposed_code=cand.proposed_code,
        explanation=cand.explanation,
        risk=classify_risk(cand),
        expected_benefit=cand.expected_benefit,
        behaviour_impact=cand.behaviour_impact,
        validation=Validation(syntax=result["syntax"], structural=result["structural"]),
        source=RepairSource.DETERMINISTIC,
        status=RepairStatus.PROPOSED,
        base_sha256=workspace._sha256(source),
        documentation_stub=cand.documentation_stub,
    )


def _store_new(
    workspace_id: str, handle: workspace.LeaseHandle, candidates: list[Candidate], files: dict[str, bytes],
    blocked: set[tuple[Key, str]], out: GenerationResult,
) -> None:
    """Insert candidates not already present. ``blocked`` holds (key, base_sha256) pairs to skip."""
    workspace.check_epoch(handle)
    proposed = len(store.list_repairs(workspace_id, RepairStatus.PROPOSED))
    for cand in candidates:
        marker = (_cand_key(cand), cand.base_sha256)
        if marker in blocked:
            out.skipped_existing += 1
            continue
        if proposed >= MAX_PROPOSED_REPAIRS:
            out.truncated = True
            continue
        out.append(store.insert_repair(_build(workspace_id, cand, files[cand.file])))
        blocked.add(marker)
        proposed += 1


# --- public API ------------------------------------------------------------------------------

def generate_repairs(workspace_id: str, session_hash: str, use_ai: bool = False) -> GenerationResult:
    """Propose deterministic repairs for the working copy. Idempotent. Writes no working file."""
    del session_hash  # ownership is enforced by the caller; reserved for AI attribution
    _reject_ai(use_ai)
    with workspace.workspace_mutation(workspace_id) as handle:
        files = _read_working(workspace_id)
        hashes = {p: workspace._sha256(d) for p, d in files.items()}
        out = GenerationResult()
        out.marked_stale = _mark_changed_stale(workspace_id, hashes)
        candidates, _, out.validation_failures, out.truncated = _candidates(files)
        existing = {(_key(r), r.base_sha256) for r in store.list_repairs(workspace_id, RepairStatus.PROPOSED)}
        _store_new(workspace_id, handle, candidates, files, existing, out)
        _touch(workspace_id)
    logger.info("repairs generated workspace=%s created=%d failures=%d", workspace_id, len(out), out.validation_failures)
    return out


def regenerate_stale(workspace_id: str, session_hash: str) -> dict:
    """Create new rows against the current base hash for stale repairs whose finding still exists.

    Superseded rows stay ``stale``. Returns ``{regenerated, still_stale, dropped_no_finding, ...}``
    and the new repairs under ``repairs``.
    """
    del session_hash
    with workspace.workspace_mutation(workspace_id) as handle:
        files = _read_working(workspace_id)
        hashes = {p: workspace._sha256(d) for p, d in files.items()}
        out = GenerationResult()
        out.marked_stale = _mark_changed_stale(workspace_id, hashes)
        stale_keys = sorted({_key(r) for r in store.list_repairs(workspace_id, RepairStatus.STALE)}, key=lambda k: (k[0], k[1], k[2] or "", k[3]))
        candidates, finding_keys, out.validation_failures, out.truncated = _candidates(files)
        # A row at the current hash that is live or decided (not stale/rolled back) is already current.
        live = {RepairStatus.PROPOSED, RepairStatus.ACCEPTED, RepairStatus.REJECTED}
        blocked = {(_key(r), r.base_sha256) for r in store.list_repairs(workspace_id) if r.status in live}
        by_key = {_cand_key(c): c for c in candidates}
        wanted = [by_key[k] for k in stale_keys if k in by_key]
        _store_new(workspace_id, handle, wanted, files, blocked, out)
        dropped = still = 0
        for key in stale_keys:
            if key in by_key:
                continue
            if (key[0], key[1], key[2]) in finding_keys:
                still += 1  # finding exists but no valid candidate could be produced
            else:
                dropped += 1
        _touch(workspace_id)
    result = {
        "regenerated": len(out),
        "still_stale": still,
        "dropped_no_finding": dropped,
        "validation_failures": out.validation_failures,
        "truncated": out.truncated,
        "repairs": list(out),
    }
    logger.info("repairs regenerated workspace=%s regenerated=%d still_stale=%d dropped=%d", workspace_id, len(out), still, dropped)
    return result


__all__ = ["GenerationResult", "bulk_acceptable", "classify_risk", "generate_repairs", "regenerate_stale"]
