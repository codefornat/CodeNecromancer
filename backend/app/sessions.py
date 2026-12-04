"""Anonymous sessions, cookies, CSRF tokens, isolation health and rate limits.

Only the SHA-256 of the session token is ever stored or used as an identifier.
Tokens, secrets and hashes are never logged.

CSRF secret: ``NECROMANCER_SESSION_SECRET`` when set. Otherwise a random
per-process secret generated at import time is used (local mode convenience:
CSRF tokens then stop validating after a server restart, and ``GET /api/session``
issues a fresh one). In public mode a missing or short secret makes
``isolation_healthy()`` false.
"""

import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator, Literal
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, Response

from app import storage
from app.config import settings

SESSION_COOKIE = "session"
CSRF_HEADER = "X-CSRF-Token"
REQUESTED_WITH_HEADER = "X-Requested-With"
REQUESTED_WITH_VALUE = "XMLHttpRequest"
STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
MIN_SECRET_BYTES = 32
RATE_WINDOW_SECONDS = 3600

Bucket = Literal["upload", "ai", "export"]

# Per-process fallback secret (see module docstring).
_PROCESS_SECRET = secrets.token_bytes(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _is_https(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    return request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower() == "https"


def bootstrap_session(request: Request, response: Response) -> str:
    """Return the session token hash, creating a session (and cookie) if needed."""
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        token_hash = hash_token(token)
        if storage.touch_session(token_hash):
            return token_hash
    token = secrets.token_urlsafe(32)
    token_hash = hash_token(token)
    storage.create_session(token_hash)
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        samesite="lax",
        secure=_is_https(request),
        path="/",
    )
    # Make the new session visible to later dependencies in the same request.
    request.scope["necromancer_session_hash"] = token_hash
    return token_hash


def require_session(request: Request, response: Response) -> str:
    """FastAPI dependency: the caller's session hash (created if absent)."""
    cached = request.scope.get("necromancer_session_hash")
    if cached:
        return cached
    token_hash = bootstrap_session(request, response)
    request.scope["necromancer_session_hash"] = token_hash
    return token_hash


def _secret_bytes() -> bytes:
    secret = settings.session_secret
    if secret is not None:
        value = secret.get_secret_value().encode("utf-8")
        if value:
            return value
    return _PROCESS_SECRET


def derive_csrf_token(session_hash: str) -> str:
    return hmac.new(_secret_bytes(), session_hash.encode("utf-8"), hashlib.sha256).hexdigest()


def _csrf_failed() -> HTTPException:
    return HTTPException(status_code=403, detail={"code": "csrf_failed", "message": "CSRF validation failed"})


def _origin_of(url: str) -> str | None:
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}".lower()


def _allowed_origins(request: Request) -> set[str]:
    allowed = {o.rstrip("/").lower() for o in settings.cors_origins}
    own = f"{request.url.scheme}://{request.url.netloc}".lower()
    allowed.add(own)
    return allowed


def verify_csrf(request: Request) -> None:
    """Raise 403 csrf_failed unless a state-changing request carries a valid token."""
    if request.method.upper() not in STATE_CHANGING_METHODS:
        return
    if request.headers.get(REQUESTED_WITH_HEADER) != REQUESTED_WITH_VALUE:
        raise _csrf_failed()
    cookie = request.cookies.get(SESSION_COOKIE)
    if not cookie:
        raise _csrf_failed()
    session_hash = hash_token(cookie)
    if storage.get_session(session_hash) is None:
        raise _csrf_failed()
    supplied = request.headers.get(CSRF_HEADER, "")
    expected = derive_csrf_token(session_hash)
    if not hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8")):
        raise _csrf_failed()
    origin = request.headers.get("origin")
    if origin is not None:
        if origin.rstrip("/").lower() not in _allowed_origins(request):
            raise _csrf_failed()
    else:
        referer = request.headers.get("referer")
        if referer is not None and _origin_of(referer) not in _allowed_origins(request):
            raise _csrf_failed()


def isolation_problems(cfg=None) -> list[str]:
    """Secret-free descriptions of every public-mode isolation problem (empty when healthy).

    Single source of truth for ``isolation_healthy`` and startup validation. Never
    includes the secret value or its length beyond "too short".
    """
    cfg = cfg or settings
    problems: list[str] = []
    secret = cfg.session_secret
    if secret is None or not secret.get_secret_value():
        problems.append("NECROMANCER_SESSION_SECRET is missing")
    elif len(secret.get_secret_value().encode("utf-8")) < MIN_SECRET_BYTES:
        problems.append(f"NECROMANCER_SESSION_SECRET is too short (minimum {MIN_SECRET_BYTES} bytes)")
    origins = [o.strip() for o in cfg.cors_origins]
    if not any(origins):
        problems.append("CORS origins are empty; configure an explicit origin list")
    if "*" in origins:
        problems.append("CORS origins contain '*'; configure an explicit origin list")
    try:
        storage.get_session(hash_token("health-probe"))
    except Exception:
        problems.append("the database is unreachable")
    return problems


def isolation_healthy() -> bool:
    if settings.deployment_mode != "public":
        return True
    return not isolation_problems()


def require_isolation_healthy() -> None:
    """FastAPI dependency: 503 isolation_unavailable in public mode when isolation is unhealthy.

    No effect in local mode. Used by upload, workspace and AI routes (fail closed).
    """
    if settings.deployment_mode == "public" and not isolation_healthy():
        raise HTTPException(
            status_code=503,
            detail={"code": "isolation_unavailable", "message": "Session isolation is unavailable; this endpoint is disabled."},
        )


def require_uploads_enabled() -> None:
    """FastAPI dependency: 403 uploads_disabled on routes that accept user-supplied archives.

    Not applied to the guided demo endpoints.
    """
    if not settings.uploads_enabled:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "uploads_disabled",
                "message": "Uploading repositories is disabled on this public deployment. Use the guided demo.",
            },
        )


# --- In-memory sliding-window rate limiter (single worker only) ---

_clock = time.monotonic  # replaceable in tests
_rate_lock = threading.Lock()
_rate_events: dict[tuple[str, str], deque[float]] = {}


def _bucket_limit(bucket: str) -> int:
    return {
        "upload": settings.rate_limit_uploads_per_hour,
        "ai": settings.rate_limit_ai_per_hour,
        "export": settings.rate_limit_exports_per_hour,
    }[bucket]


def enforce_rate_limit(session_hash: str, bucket: Bucket) -> None:
    """Record one event or raise 429 with Retry-After when the hourly limit is hit."""
    limit = _bucket_limit(bucket)
    now = _clock()
    with _rate_lock:
        events = _rate_events.setdefault((session_hash, bucket), deque())
        while events and now - events[0] >= RATE_WINDOW_SECONDS:
            events.popleft()
        if len(events) >= limit:
            retry_after = max(1, int(events[0] + RATE_WINDOW_SECONDS - now) + 1)
            raise HTTPException(
                status_code=429,
                detail={"code": "rate_limited", "message": "Rate limit exceeded"},
                headers={"Retry-After": str(retry_after)},
            )
        events.append(now)


def reset_rate_limits() -> None:
    with _rate_lock:
        _rate_events.clear()


# --- Atomic quotas (reservations) ---
#
# Every operation that can grow disk use calls ``reserve`` before writing a byte.
# Accounting model (all inside one BEGIN IMMEDIATE transaction):
#   committed bytes  = SUM(workspaces.bytes_used) over non-expired workspaces
#   reserved bytes   = SUM(reservations.bytes)    (outstanding, not yet released)
#   global usage     = committed + reserved
#   workspace count  = non-expired workspaces + outstanding new-workspace reservations
# ``release(..., committed=True)`` folds a reservation on an existing workspace into
# ``bytes_used``/``file_count``. A new-workspace (upload) reservation has no workspace row
# yet; pass ``workspace_id`` to ``release`` to fold it into the row the caller created.

RESERVATION_KINDS = frozenset({"upload", "growth", "backup", "journal", "regeneration"})
_BUSY_TIMEOUT_MS = 15_000


@dataclass
class Reservation:
    id: str
    session_hash: str
    kind: str
    bytes: int
    files: int
    workspace_id: str | None
    commit: bool = True  # outcome applied by the ``reservation`` context manager on normal exit


def _quota_error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


@contextmanager
def _quota_tx() -> Iterator[sqlite3.Connection]:
    """Dedicated connection, ``BEGIN IMMEDIATE``, commit on success, rollback on error, always closed."""
    conn = storage._connect()
    try:
        conn.execute(f"PRAGMA busy_timeout = {_BUSY_TIMEOUT_MS}")
        conn.isolation_level = None  # explicit transaction control
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
    finally:
        conn.close()


def _scalar(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> int:
    return int(conn.execute(sql, params).fetchone()[0] or 0)


def reserve(session_hash: str, kind: str, bytes: int, files: int = 0, workspace_id: str | None = None) -> Reservation:  # noqa: A002
    """Check every limit and record a reservation in one ``BEGIN IMMEDIATE`` transaction.

    ``kind='upload'`` requires ``workspace_id=None`` (a new project and workspace). Other kinds
    (growth, backup, journal, regeneration) require the target ``workspace_id``.
    Raises HTTPException 413 archive_too_large / workspace_quota_exceeded / global_storage_exceeded,
    503 workspace_capacity_reached, 429 session_quota_exceeded. Nothing is written on failure.
    """
    if kind not in RESERVATION_KINDS:
        raise ValueError(f"unknown reservation kind: {kind}")
    if bytes < 0 or files < 0:
        raise ValueError("bytes and files must be non-negative")
    is_upload = kind == "upload"
    if is_upload != (workspace_id is None):
        raise ValueError("upload reservations take no workspace_id; other kinds require one")
    ws_code = "archive_too_large" if is_upload else "workspace_quota_exceeded"

    with _quota_tx() as c:
        # 1. per-workspace bytes / files
        if is_upload:
            ws_bytes, ws_files = 0, 0
        else:
            row = c.execute("SELECT bytes_used, file_count, owner_session_hash FROM workspaces WHERE id = ? AND status != 'expired'", (workspace_id,)).fetchone()
            if row is None:
                raise _quota_error(404, "workspace_not_found", "Workspace not found")
            pending = c.execute("SELECT COALESCE(SUM(bytes),0), COALESCE(SUM(files),0) FROM reservations WHERE workspace_id = ?", (workspace_id,)).fetchone()
            ws_bytes, ws_files = row[0] + pending[0], row[1] + pending[1]
            # Bytes committed on release land in the workspace, so charge the OWNER, not the caller.
            session_hash = row[2] or session_hash
        if ws_bytes + bytes > settings.workspace_max_bytes or ws_files + files > settings.workspace_max_files:
            raise _quota_error(413, ws_code, "Workspace size or file limit exceeded")
        # 2. global storage: committed workspace bytes + outstanding reservations
        committed = _scalar(c, "SELECT COALESCE(SUM(bytes_used),0) FROM workspaces WHERE status != 'expired'")
        reserved = _scalar(c, "SELECT COALESCE(SUM(bytes),0) FROM reservations")
        if committed + reserved + bytes > settings.global_storage_bytes:
            raise _quota_error(413, "global_storage_exceeded", "Global storage limit exceeded")
        # 3. workspace count, including pending new-workspace reservations
        if is_upload:
            count = _scalar(c, "SELECT COUNT(*) FROM workspaces WHERE status != 'expired'")
            count += _scalar(c, "SELECT COUNT(*) FROM reservations WHERE workspace_id IS NULL")
            if count + 1 > settings.max_workspaces:
                raise _quota_error(503, "workspace_capacity_reached", "Workspace capacity reached")
        # 4. per-session projects / workspaces / bytes (including this session's reservations)
        s_bytes = _scalar(c, "SELECT COALESCE(SUM(bytes_used),0) FROM workspaces WHERE owner_session_hash = ? AND status != 'expired'", (session_hash,))
        s_bytes += _scalar(c, "SELECT COALESCE(SUM(bytes),0) FROM reservations WHERE session_hash = ?", (session_hash,))
        over = s_bytes + bytes > settings.session_max_bytes
        if is_upload and not over:
            pending_new = _scalar(c, "SELECT COUNT(*) FROM reservations WHERE session_hash = ? AND workspace_id IS NULL", (session_hash,))
            projects = _scalar(c, "SELECT COUNT(*) FROM ownership WHERE record_type = 'project' AND owner_session_hash = ?", (session_hash,)) + pending_new
            workspaces = _scalar(c, "SELECT COUNT(*) FROM workspaces WHERE owner_session_hash = ? AND status != 'expired'", (session_hash,)) + pending_new
            over = projects + 1 > settings.session_max_projects or workspaces + 1 > settings.session_max_workspaces
        if over:
            raise _quota_error(429, "session_quota_exceeded", "Session quota exceeded")
        rid = secrets.token_hex(16)
        c.execute(
            "INSERT INTO reservations (id, session_hash, workspace_id, bytes, files) VALUES (?, ?, ?, ?, ?)",
            (rid, session_hash, workspace_id, bytes, files),
        )
    return Reservation(rid, session_hash, kind, bytes, files, workspace_id)


def release(reservation_id: str, committed: bool, workspace_id: str | None = None) -> None:
    """Remove a reservation; idempotent. Safe to call from a ``finally`` block.

    When ``committed`` the reserved bytes/files are added to the workspace's ``bytes_used`` and
    ``file_count`` in the same transaction that deletes the row, so the total never drops.
    For an upload reservation pass the new ``workspace_id`` to fold into; without it the row is
    just deleted (the caller records usage itself).
    """
    with _quota_tx() as c:
        row = c.execute("SELECT workspace_id, bytes, files FROM reservations WHERE id = ?", (reservation_id,)).fetchone()
        if row is None:
            return
        c.execute("DELETE FROM reservations WHERE id = ?", (reservation_id,))
        target = row[0] or workspace_id
        if committed and target:
            c.execute(
                "UPDATE workspaces SET bytes_used = bytes_used + ?, file_count = file_count + ? WHERE id = ?",
                (row[1], row[2], target),
            )


@contextmanager
def reservation(session_hash: str, kind: str, bytes: int, files: int = 0, workspace_id: str | None = None) -> Iterator[Reservation]:  # noqa: A002
    """``reserve`` then release on every exit path: commit on normal exit, abort on exception.

    Set ``handle.commit = False`` inside the block to abort without raising.
    """
    handle = reserve(session_hash, kind, bytes, files, workspace_id)
    ok = False
    try:
        yield handle
        ok = handle.commit
    finally:
        release(handle.id, ok)


def clear_stale_reservations() -> int:
    """Delete every reservation row (single-worker startup: no request can be in flight)."""
    with _quota_tx() as c:
        return c.execute("DELETE FROM reservations").rowcount


def quota_usage(session_hash: str | None = None) -> dict[str, int]:
    """Accounted totals (committed + reserved), global or for one session."""
    with _quota_tx() as c:
        if session_hash is None:
            committed = _scalar(c, "SELECT COALESCE(SUM(bytes_used),0) FROM workspaces WHERE status != 'expired'")
            reserved = _scalar(c, "SELECT COALESCE(SUM(bytes),0) FROM reservations")
            workspaces = _scalar(c, "SELECT COUNT(*) FROM workspaces WHERE status != 'expired'")
            pending = _scalar(c, "SELECT COUNT(*) FROM reservations WHERE workspace_id IS NULL")
        else:
            committed = _scalar(c, "SELECT COALESCE(SUM(bytes_used),0) FROM workspaces WHERE owner_session_hash = ? AND status != 'expired'", (session_hash,))
            reserved = _scalar(c, "SELECT COALESCE(SUM(bytes),0) FROM reservations WHERE session_hash = ?", (session_hash,))
            workspaces = _scalar(c, "SELECT COUNT(*) FROM workspaces WHERE owner_session_hash = ? AND status != 'expired'", (session_hash,))
            pending = _scalar(c, "SELECT COUNT(*) FROM reservations WHERE session_hash = ? AND workspace_id IS NULL", (session_hash,))
    return {"committed_bytes": committed, "reserved_bytes": reserved, "workspaces": workspaces, "pending_workspaces": pending}
