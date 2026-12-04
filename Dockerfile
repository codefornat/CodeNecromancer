# syntax=docker/dockerfile:1
# One container: built React SPA + FastAPI API on the same origin.
# NOT built locally by the author (Docker was not installed); see docs/DEPLOYMENT.md.

# ---- Stage 1: build the frontend (Vite 8 needs a current Node; 26 matches the tested version) ----
FROM node:26-slim AS frontend-build
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
# Empty VITE_API_BASE_URL (default) = same-origin /api calls.
RUN npm run build

# ---- Stage 2: Python runtime (3.15.2 is the tested version; tag exists on Docker Hub) ----
FROM python:3.15-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN useradd --system --uid 10001 --create-home --shell /usr/sbin/nologin necromancer \
 && mkdir -p /app/backend /app/frontend /data/workspaces \
 && chown -R necromancer:necromancer /data

# requirements.txt also pins pytest/hypothesis; they are harmless here, httpx is a real
# runtime dependency (Ollama provider), so the file is installed whole.
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install -r /app/backend/requirements.txt

COPY backend/app /app/backend/app
COPY backend/demo /app/backend/demo
COPY --from=frontend-build /build/frontend/dist /app/frontend/dist

ENV NECROMANCER_DEPLOYMENT_MODE=public \
    NECROMANCER_WORKSPACE_DIR=/data/workspaces \
    DATABASE_PATH=/data/projects.sqlite3 \
    NECROMANCER_FRONTEND_DIST=/app/frontend/dist \
    PORT=8000

WORKDIR /app/backend
USER necromancer
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import os,urllib.request as u; u.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('PORT','8000'), timeout=4)"]

# Single worker is mandatory in public mode (in-memory rate limits and locks).
# NECROMANCER_SESSION_SECRET (>= 32 bytes) must be supplied at runtime; startup fails without it.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
