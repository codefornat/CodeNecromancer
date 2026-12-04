import asyncio
import json
import logging
import os
import re
import sys
import traceback
from collections.abc import Mapping, Sequence
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from app import sessions, workspace
from app.config import settings
from app.routers import health, projects, recovery, resurrection, session, workshop
from app.routers import workshop_diff
from app.routers.projects import ArchiveRejected

logger = logging.getLogger(__name__)

WORKER_ENV_VARS = ("WEB_CONCURRENCY", "NECROMANCER_WORKERS")
_WORKERS_ARG = re.compile(r"^--workers(?:=(.*))?$")


def detect_worker_count(env: Mapping[str, str], argv: Sequence[str]) -> int:
    """Largest worker count requested via WEB_CONCURRENCY, NECROMANCER_WORKERS or --workers.

    Unparseable values are ignored. Returns 1 when nothing is configured.
    """
    counts = [1]
    for name in WORKER_ENV_VARS:
        try:
            counts.append(int(str(env.get(name, "")).strip()))
        except ValueError:
            pass
    args = list(argv)
    for i, arg in enumerate(args):
        match = _WORKERS_ARG.match(arg)
        if not match:
            continue
        value = match.group(1)
        if value is None and i + 1 < len(args):
            value = args[i + 1]
        try:
            counts.append(int((value or "").strip()))
        except ValueError:
            pass
    return max(counts)


def check_worker_count(mode: str, env: Mapping[str, str], argv: Sequence[str]) -> int:
    """Refuse to start in public mode with more than one worker; warn in local mode.

    Shared locking and shared rate limiting are not implemented in Phase 4A, so
    the refusal is unconditional.
    """
    workers = detect_worker_count(env, argv)
    if workers > 1:
        if mode == "public":
            raise RuntimeError(
                f"Refusing to start in public mode with {workers} workers: the in-memory rate "
                "limiter and workspace locks are only correct for a single worker. "
                "Run with --workers 1 and unset WEB_CONCURRENCY / NECROMANCER_WORKERS."
            )
        logger.warning(
            "%d workers detected; rate limiting and locking are per-process. Use a single worker.",
            workers,
        )
    return workers


def validate_cors_origins(origins: Sequence[str], allow_credentials: bool = True) -> list[str]:
    """Explicit origin list only. A wildcard is refused when credentials are enabled."""
    if allow_credentials and any(o.strip() == "*" for o in origins):
        raise ValueError("CORS wildcard origin '*' is not allowed when credentials are enabled")
    return list(origins)


def validate_public_startup(cfg, env: Mapping[str, str], argv: Sequence[str]) -> None:
    """Fail closed in public mode; only log warnings in local mode.

    Messages never contain the session secret value.
    """
    problems = sessions.isolation_problems(cfg)
    workers = detect_worker_count(env, argv)
    if workers > 1:
        problems.append(f"{workers} workers configured; the in-memory rate limiter and workspace locks require a single worker")
    if cfg.deployment_mode == "public":
        if problems:
            raise RuntimeError("Refusing to start in public mode: " + "; ".join(problems) + ".")
        return
    for problem in problems:
        logger.warning("Local mode startup check: %s", problem)


async def _cleanup_loop() -> None:
    """One cleanup pass at startup, then one every ``workspace_cleanup_interval_seconds``."""
    while True:
        try:
            await asyncio.to_thread(workspace.run_cleanup_pass)
        except Exception:
            logger.exception("workspace cleanup pass failed")
        await asyncio.sleep(settings.workspace_cleanup_interval_seconds)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    validate_public_startup(settings, os.environ, sys.argv)
    sessions.clear_stale_reservations()
    try:  # finish or abort interrupted apply/rollback operations before the first request
        await asyncio.to_thread(workspace.recover_interrupted_operations)
    except Exception:
        logger.exception("workspace recovery failed")
    cleanup_task = asyncio.create_task(_cleanup_loop())
    try:
        yield
    finally:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="CodeNecromancer",
    version=settings.app_version,
    description="AI-powered platform for diagnosing and modernizing abandoned Python codebases.",
    lifespan=lifespan,
)

# Middleware order: add_middleware makes the last one added the outermost.
# Added innermost to outermost: size limit, CSRF, security headers, CORS.
# CORS is outermost so that 403/413 responses and preflights carry CORS headers.


class RequestSizeLimitMiddleware:
    """Pure ASGI middleware rejecting oversize bodies with 413 ``request_too_large``.

    Checks Content-Length first, then counts streamed bytes and stops reading as
    soon as the limit is exceeded. The upload route keeps its own checks.
    """

    def __init__(self, app, max_bytes_getter=lambda: settings.max_request_bytes):
        self.app = app
        self._max_bytes = max_bytes_getter

    @staticmethod
    async def _reject(send) -> None:
        body = json.dumps({"detail": "Request body too large", "code": "request_too_large"}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"connection", b"close"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = self._max_bytes()
        for name, value in scope["headers"]:
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    break
                if declared > limit:
                    await self._reject(send)
                    return
                break

        total = 0
        rejected = False

        async def counting_receive():
            nonlocal total, rejected
            if rejected:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                total += len(message.get("body", b""))
                if total > limit:
                    rejected = True
                    await self._reject(send)
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message):
            if not rejected:
                await send(message)

        try:
            await self.app(scope, counting_receive, guarded_send)
        except Exception:
            if not rejected:
                raise


class CSRFMiddleware(BaseHTTPMiddleware):
    """Verify CSRF on POST, PUT, PATCH and DELETE via ``sessions.verify_csrf``.

    Exempt: safe methods (GET, HEAD, OPTIONS), which includes ``GET /api/session``
    (the endpoint that issues the token). Nothing else is exempt.
    """

    async def dispatch(self, request: Request, call_next):
        if request.method.upper() in sessions.STATE_CHANGING_METHODS:
            try:
                sessions.verify_csrf(request)
            except HTTPException as exc:
                return _error_response(exc)
        return await call_next(request)


def _error_response(exc: StarletteHTTPException) -> JSONResponse:
    detail = exc.detail
    if isinstance(detail, dict) and "code" in detail and "message" in detail:
        content = {"detail": detail["message"], "code": detail["code"]}
    else:
        content = {"detail": detail}
    return JSONResponse(status_code=exc.status_code, content=content, headers=exc.headers)


app.add_middleware(RequestSizeLimitMiddleware)
app.add_middleware(CSRFMiddleware)

class CSPMiddleware(BaseHTTPMiddleware):
    """Add security headers to every response."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        # style-src 'unsafe-inline' required for Tailwind CSS
        # font-src 'self' allows locally bundled fonts
        # img-src data: allows SVG data URIs
        # connect-src 'self' allows fetch() to same origin
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "font-src 'self'; "
            "img-src 'self' data:; "
            "connect-src 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response


app.add_middleware(CSPMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=validate_cors_origins(settings.cors_origins, allow_credentials=True),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Accept", "X-CSRF-Token", "X-Requested-With"],
)


@app.exception_handler(ArchiveRejected)
async def archive_rejected_handler(request: Request, exc: ArchiveRejected) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail, "code": exc.code})


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler_with_code(request: Request, exc: StarletteHTTPException):
    """Dict details with code/message serialise as {"detail": message, "code": code}."""
    detail = exc.detail
    if isinstance(detail, dict) and "code" in detail and "message" in detail:
        return _error_response(exc)
    return await http_exception_handler(request, exc)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """
    Catch unexpected exceptions (not HTTPException) and return HTTP 500.
    HTTPException instances are handled by FastAPI's built-in handler.
    """
    if isinstance(exc, StarletteHTTPException):
        raise exc
    logger.error(
        "Unhandled exception on %s %s:\n%s",
        request.method,
        request.url.path,
        traceback.format_exc(),
    )
    return JSONResponse(
        status_code=500,
        content={"error": "Internal server error"},
    )


# Mount routers
app.include_router(health.router, prefix="/api")
app.include_router(projects.router, prefix="/api")
app.include_router(recovery.router, prefix="/api")
app.include_router(resurrection.router, prefix="/api")
app.include_router(session.router, prefix="/api")
app.include_router(workshop.router, prefix="/api")
from app.routers import workshop_verify  # noqa: E402
app.include_router(workshop_verify.router, prefix="/api")
app.include_router(workshop_diff.router, prefix="/api")


def register_frontend(target: FastAPI, dist_dir: Path) -> None:
    """Serve the built SPA from ``dist_dir`` on the same origin as the API.

    A catch-all GET/HEAD route (registered last, so /api/*, /docs, /redoc and
    /openapi.json keep precedence) returns real files from ``dist_dir`` and
    falls back to ``index.html`` for client-side routes. Paths are confined to
    ``dist_dir``; /api/* never falls back to the SPA and stays a JSON 404.
    """
    root = dist_dir.resolve()
    index = root / "index.html"

    @target.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def spa(full_path: str) -> FileResponse:
        parts = full_path.split("/")
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        if ".." in parts or "\\" in full_path or "\x00" in full_path:
            raise HTTPException(status_code=404, detail="Not Found")
        if full_path:
            candidate = (root / full_path).resolve()
            if candidate.is_relative_to(root) and candidate.is_file():
                headers = {}
                if parts[0] == "assets":  # Vite fingerprints asset file names
                    headers["Cache-Control"] = "public, max-age=31536000, immutable"
                return FileResponse(candidate, headers=headers)
            if parts[0] == "assets" or "." in parts[-1]:  # missing file, not a route
                raise HTTPException(status_code=404, detail="Not Found")
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


_frontend_dist = Path(os.environ.get("NECROMANCER_FRONTEND_DIST", "/app/frontend/dist"))
if (_frontend_dist / "index.html").is_file():
    register_frontend(app, _frontend_dist)
    logger.info("Serving frontend from %s", _frontend_dist)

