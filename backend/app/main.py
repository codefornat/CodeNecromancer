import logging
import traceback

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from app.config import settings
from app.routers import health, projects, recovery, resurrection

logger = logging.getLogger(__name__)

app = FastAPI(
    title="CodeNecromancer",
    version=settings.app_version,
    description="AI-powered platform for diagnosing and modernizing abandoned Python codebases.",
)

# CORS middleware — must be added before CSP so it handles preflight requests
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Accept"],
)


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
