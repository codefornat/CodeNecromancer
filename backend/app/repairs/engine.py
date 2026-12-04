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

from app import sessions, storage, workspace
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
        workspace.require_not_degraded(workspace_id)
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
        workspace.require_not_degraded(workspace_id)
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


# --- accept, reject, rollback (task 4.4) ------------------------------------------------------
#
# The repairs table stores only the changed region (original_code / proposed_code), not the full new
# file. Accept therefore REGENERATES the new bytes deterministically from the CURRENT file with
# ``find_candidates`` for that one finding and requires the result to equal the stored regions;
# otherwise the repair is marked stale (409). Because the file hash already equals ``base_sha256``,
# this reproduces exactly the bytes that were validated when the repair was proposed.

class DependentRepairs(HTTPException):
    """409 dependent_repairs; ``dependents`` lists repair ids in reverse apply order."""

    def __init__(self, dependents: list[str]) -> None:
        super().__init__(409, detail={"code": "dependent_repairs",
                                      "message": "Later accepted repairs on this file must be rolled back first."})
        self.dependents = dependents


def _err(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def find_repair(repair_id: str) -> Repair:
    repair = store.find_repair(repair_id)
    if repair is None:
        raise _err(404, "repair_not_found", "Repair not found.")
    return repair


def _fresh(repair_id: str) -> Repair:
    """Re-read the repair under the lock (state may have changed while waiting for it)."""
    return find_repair(repair_id)


def _current_bytes(repair: Repair) -> bytes | None:
    path = workspace.resolve_path(repair.workspace_id, repair.file)  # reparse-point and confinement checks
    return path.read_bytes() if path.is_file() else None


def _mark_stale(repair: Repair, message: str) -> HTTPException:
    store.mark_stale([repair.id])
    return _err(409, "stale", message)


def _require_proposed(repair: Repair) -> None:
    if repair.status is RepairStatus.STALE:
        raise _err(409, "stale", "This repair is stale; regenerate it against the current file.")
    if repair.status is not RepairStatus.PROPOSED:
        raise _err(409, "invalid_state", f"The repair is {repair.status.value}, not proposed.")


def _rebuild(repair: Repair, source: bytes) -> Candidate | None:
    finding = {"file": repair.file, "rule_id": repair.rule_id, "symbol_id": repair.symbol_id}
    for cand in find_candidates(repair.file, source, [finding]):
        if (cand.rule_id, cand.symbol_id, cand.kind) == (repair.rule_id, repair.symbol_id, repair.kind) \
                and cand.original_code == repair.original_code and cand.proposed_code == repair.proposed_code:
            return cand
    return None


def preview_new_bytes(repair: Repair, source: bytes) -> bytes | None:
    """The bytes ``accept_repair`` would write for ``source``, or None when it cannot be rebuilt.

    Read only: no lock, journal, backup or file write. The caller decides whether the hash must match.
    """
    cand = _rebuild(repair, source)
    return cand.new_bytes if cand is not None else None


def _replace_file(
    handle: workspace.LeaseHandle, session_hash: str, op_type: str, repair: Repair, old: bytes, new: bytes
) -> None:
    """Quota -> backup -> journal -> temp write -> epoch check -> os.replace -> file_replaced -> DB commit.

    A failure leaves the journal row open on purpose: reconciliation (next lease acquisition or
    startup) finishes or aborts it from the file hash, so no failure point can leave a half state.
    """
    wid, delta, op_id = handle.workspace_id, len(new) - len(old), str(uuid.uuid4())
    held, committed = [], False
    try:
        for kind, size in (("growth", max(0, delta)), ("backup", len(old)), ("journal", workspace.JOURNAL_ROW_BYTES)):
            held.append(sessions.reserve(session_hash, kind, size, 0, wid))
        ref, backup_sha = workspace.write_backup(handle, op_id, old)
        pre, post = workspace._sha256(old), workspace._sha256(new)
        try:
            journal_id = workspace.begin_journal(handle, op_type, [repair.id], repair.file, pre, post, ref, backup_sha, op_id)
        except BaseException:
            workspace.delete_backup(wid, op_id)
            raise
        written = workspace.atomic_write(handle, repair.file, new)  # re-checks the epoch before os.replace
        if written != post:
            raise _err(500, "write_mismatch", "The written file does not match the expected hash.")
        workspace.mark_file_replaced(journal_id)
        workspace.commit_journal(journal_id, handle, bytes_adjust=min(0, delta))
        committed = True
    finally:
        for reservation in held:
            sessions.release(reservation.id, committed)


def accept_repair(repair_id: str, session_hash: str, confirm_behaviour_impact: bool = False) -> Repair:
    """Apply one proposed repair atomically. Order: lease, reconcile, degraded check, path, hash, confirmation,
    validation, quota, backup, journal, temp write, epoch check, replace, journal, DB commit."""
    workspace_id = find_repair(repair_id).workspace_id
    with workspace.workspace_mutation(workspace_id) as handle:  # lease, then reconcile pending operations
        workspace.require_not_degraded(workspace_id)
        repair = _fresh(repair_id)
        _require_proposed(repair)
        source = _current_bytes(repair)
        if source is None or workspace._sha256(source) != repair.base_sha256:
            raise _mark_stale(repair, "The file changed since this repair was proposed.")
        if repair.behaviour_impact is BehaviourImpact.POTENTIALLY_CHANGING and confirm_behaviour_impact is not True:
            raise _err(422, "confirmation_required", "This repair may change behaviour; explicit confirmation is required.")
        cand = _rebuild(repair, source)
        if cand is None:
            raise _mark_stale(repair, "The repair can no longer be reproduced from the current file.")
        result = validate_candidate(cand, source)
        if not result["ok"]:
            raise _err(422, "validation_failed", "The repair failed syntax or structural validation; the file is unchanged.")
        _replace_file(handle, session_hash, "apply", repair, source, cand.new_bytes)
        _touch(workspace_id)
    logger.info("repair accepted workspace=%s repair=%s", workspace_id, repair_id)
    return _fresh(repair_id)


def reject_repair(repair_id: str, session_hash: str) -> Repair:
    """proposed -> rejected. No file is read or written."""
    del session_hash
    workspace_id = find_repair(repair_id).workspace_id
    with workspace.workspace_mutation(workspace_id):
        workspace.require_not_degraded(workspace_id)
        _require_proposed(_fresh(repair_id))
        store.reject(workspace_id, repair_id)
        _touch(workspace_id)
    return _fresh(repair_id)


def rollback_repair(repair_id: str, session_hash: str) -> Repair:
    """Restore the exact backup bytes of an accepted repair (no decoding)."""
    workspace_id = find_repair(repair_id).workspace_id
    with workspace.workspace_mutation(workspace_id) as handle:
        workspace.require_not_degraded(workspace_id)
        repair = _fresh(repair_id)
        if repair.status is not RepairStatus.ACCEPTED or repair.apply_seq is None:
            raise _err(409, "invalid_state", f"The repair is {repair.status.value}, not accepted.")
        later = store.dependents(workspace_id, repair.file, repair.apply_seq)
        if later:
            raise DependentRepairs(later)
        current = _current_bytes(repair)
        if current is None or workspace._sha256(current) != repair.post_sha256:
            raise _err(409, "rollback_conflict", "The file changed after this repair was applied; nothing was written.")
        ref, backup_sha = store.get_backup(workspace_id, repair_id)
        prior = workspace.read_backup(workspace_id, ref or "", backup_sha or "")
        _replace_file(handle, session_hash, "rollback", repair, current, prior)
        _touch(workspace_id)
    logger.info("repair rolled back workspace=%s repair=%s", workspace_id, repair_id)
    return _fresh(repair_id)


__all__ = [
    "DependentRepairs", "GenerationResult", "accept_repair", "bulk_acceptable", "classify_risk", "find_repair",
    "generate_repairs", "reject_repair", "regenerate_stale", "rollback_repair",
]
