# Design Document

## Overview

CodeNecromancer Phase 1 builds the foundational scaffold for an AI-powered Python codebase resurrection platform. This phase delivers no analysis or AI features; it wires together a React/TypeScript/Vite/Tailwind frontend and a FastAPI backend, verifies they can communicate through a Vite dev proxy, and renders honest UI states (loading, empty, error) where future analysis output will appear.

**Research findings — Python 3.15 dependency compatibility:**

> The installed Python version is **3.15.2** (not 3.14 as originally scoped). All selected dependencies are confirmed compatible with Python 3.15.

| Package | Pinned version | Python 3.15 notes |
|---|---|---|
| fastapi | 0.165.0 | ✅ Python 3.15 support added in 0.16x series |
| uvicorn[standard] | 0.54.0 | ✅ compatible |
| pydantic | 2.14.4 | ✅ Python 3.15 support added in v2.14.0 (Oct 2026) |
| pydantic-settings | 2.16.3 | ✅ compatible |
| httpx | 0.28.1 | ✅ compatible; required by FastAPI TestClient |
| pytest | 9.2.0 | ✅ compatible |
| hypothesis | 6.170.0 | ✅ compatible |

> **Note:** Pydantic v1 is **not** compatible with Python 3.15. All code must use Pydantic v2 patterns.
> **Note:** Python 3.15.2 is installed as the default `python` on this machine. No side-by-side install is needed.
> **Windows note:** PowerShell may block `npm.ps1` scripts if the execution policy is `Restricted`. Before running npm commands, run once: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`. Alternatively, use `cmd /c npm run dev` or the Node.js Command Prompt.

---

## Architecture

The system is a two-process stack during development. The Vite dev server proxies `/api` requests to the FastAPI process, eliminating CORS configuration in development.

```mermaid
graph LR
    Browser -->|HTTP| ViteDev[Vite Dev Server\nlocalhost:5173]
    ViteDev -->|/api proxy| FastAPI[FastAPI / Uvicorn\nlocalhost:8000]
    FastAPI --> Config[pydantic-settings\nSettings]
    FastAPI --> HealthRouter[GET /api/health]

    Browser -->|React Router| Layout[Layout.tsx]
    Layout --> Sidebar[Sidebar.tsx]
    Layout --> Pages[LandingPage | DashboardPage]
    Pages --> APIClient[api/client.ts]
    APIClient -->|fetch| ViteDev
```

In production, the built `dist/` is served by any static file server (Nginx, Caddy) with appropriate security headers, and the frontend reads `VITE_API_BASE_URL` to call the backend directly. The static file server **must** be configured with a SPA fallback rule so that direct navigation to `/dashboard` and browser refreshes do not return 404. Example for Nginx:

```nginx
location / {
    try_files $uri $uri/ /index.html;
}
```

For Vite's `preview` server (`npm run preview`), the fallback is handled automatically. `vite.config.ts` must set `base: "/"` explicitly to ensure correct asset paths on all routes.

---

## Components and Interfaces

### Backend

**`app/main.py`** — FastAPI application factory.

- Creates the `FastAPI` instance and mounts the health router under `/api`.
- Registers two middleware layers in order: CORS middleware (dev origins from `Settings.cors_origins`), then a custom `CSPMiddleware` that sets the following headers on all responses:

```
Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'
```

Rationale for relaxations:
- `style-src 'unsafe-inline'`: Tailwind CSS generates inline style attributes in some utility classes; removing this would break the UI.
- `font-src 'self'`: allows locally bundled fonts served from the same origin.
- `img-src data:`: allows inline SVG icons encoded as data URIs.
- `connect-src 'self'`: allows `fetch()` calls to the same origin (backend via proxy in dev; in production, `connect-src` must be updated to include the `VITE_API_BASE_URL` host).
- Registers a global exception handler that catches **only** `Exception` instances that are **not** `starlette.exceptions.HTTPException`. `HTTPException` instances (e.g., 404, 405) are handled by FastAPI's built-in handler and pass through unchanged. The global handler logs the full stack trace via Python's `logging` module at `ERROR` level, and returns `{"error": "Internal server error"}` with HTTP 500.
- Entry point for Uvicorn: `uvicorn app.main:app --reload` (from `backend/`).

**`app/config.py`** — Configuration.

```python
class Settings(BaseSettings):
    app_version: str = "0.1.0"
    cors_origins: list[str] = ["http://localhost:5173"]
    log_level: str = "info"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")
```

Instantiated once at module level as `settings = Settings()`. If a required field (should one be added in future phases) is missing, pydantic-settings raises `ValidationError` before the app starts.

**`app/routers/health.py`** — Health endpoint.

```python
class HealthResponse(BaseModel):
    status: str
    version: str

@router.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    return HealthResponse(status="ok", version=settings.app_version)
```

**`tests/test_health.py`** — Backend tests using `TestClient` (requires `httpx`).

Covers: HTTP 200 response, correct JSON shape, response time under 500 ms, and Hypothesis-driven property tests (see Correctness Properties).

### Frontend

**`src/api/client.ts`** — Typed fetch wrapper.

- Strips a trailing slash from `VITE_API_BASE_URL` before concatenating.
- Ensures `path` always starts with `/`.
- Adds a 10-second timeout using `AbortController`.

```typescript
const BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");

export async function apiFetch<T>(path: string, timeoutMs = 10_000): Promise<T> {
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const controller = new AbortController();
  const id = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(`${BASE}${normalizedPath}`, { signal: controller.signal });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res.json() as Promise<T>;
  } finally {
    clearTimeout(id);
  }
}
```

`CORS_ORIGINS` is documented in `backend/.env.example` with an inline comment explaining it accepts a comma-separated or JSON list for production multi-origin configuration.

**`src/components/layout/Layout.tsx`** — Root layout. Renders `<Sidebar>` and a `<main>` area containing a React Router `<Outlet>`. Passes hamburger open/closed state down to Sidebar.

**`src/components/layout/Sidebar.tsx`** — Navigation panel.
- Uses `NavLink` from `react-router-dom` for active-link highlighting.
- Tracks `isOpen: boolean` via `useState`; controlled by parent Layout on mobile.
- "Coming Soon" items are `<span>` elements with `aria-disabled="true"`, visually greyed (`text-neutral-500 cursor-not-allowed`).
- Wraps links in `<nav aria-label="Main navigation">`.

**`src/components/ui/`** — Stateless display components.
- `LoadingState.tsx`: spinner + "Connecting to backend…" text.
- `EmptyState.tsx`: icon + "Repository analysis coming in a future phase" message.
- `ErrorState.tsx`: error icon + message prop + instructions to start the backend.

**`src/pages/LandingPage.tsx`** — Hero section with the platform name, tagline, a phase status table (live vs. planned features), and a `<Link to="/dashboard">` CTA button. No fabricated data or placeholder percentages.

**`src/pages/DashboardPage.tsx`** — On mount, calls `apiFetch<HealthResponse>("/api/health")`. Manages three states:

```
mounting → LoadingState
  ↳ success → EmptyState
  ↳ error   → ErrorState
```

**`src/App.tsx`** — Wraps `<BrowserRouter>` with two routes: `/` → `LandingPage`, `/dashboard` → `DashboardPage`, both rendered inside `Layout`.

---

## Data Models

### Backend (Pydantic v2)

```python
# Health response (read-only, no DB)
class HealthResponse(BaseModel):
    status: str   # always "ok"
    version: str  # e.g. "0.1.0"

# HTTP 500 error envelope
class ErrorResponse(BaseModel):
    error: str
```

### Frontend (TypeScript)

```typescript
interface HealthResponse {
  status: string;
  version: string;
}

type FetchState<T> =
  | { status: "loading" }
  | { status: "success"; data: T }
  | { status: "error"; message: string };
```

---

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Settings validation rejects missing required fields

*For any* `Settings` subclass that declares a field without a default value, constructing an instance without supplying that field SHALL raise a `pydantic.ValidationError`.

**Validates: Requirements 2.5**

### Property 2: Global exception handler returns HTTP 500 for unexpected server errors

*For any* exception type (excluding `HTTPException`) raised by a route handler during request processing, the global exception handler SHALL return a response with HTTP status 500 and a JSON body containing a non-empty `"error"` key.

**Implementation note:** The test SHALL add a **test-only route** registered on the `TestClient`'s app instance within the test module itself — not in production code. This route raises a generated exception so the handler can be exercised without polluting `app/main.py`.

**Validates: Requirements 3.4**

### Property 3: CSP header present on all responses

*For any* valid HTTP request to any registered endpoint, the response SHALL contain a `Content-Security-Policy` header.

**Validates: Requirements 10.3**

### Note: Property 4 Deferred

> **Property 4 (deferred):** Schema validation behaviour (HTTP 422) will be tested when request-body endpoints are introduced in future phases. `GET /api/health` accepts no request body, making Hypothesis-driven validation testing non-meaningful in Phase 1.

### Property 5: API client URL construction

*For any* non-empty string value of `VITE_API_BASE_URL` and any path string, `apiFetch` SHALL construct a request URL equal to `VITE_API_BASE_URL + path`. When `VITE_API_BASE_URL` is absent or empty, the constructed URL SHALL equal `path` alone (a relative URL routed through the Vite proxy).

**Validates: Requirements 5.5**

---

## Error Handling

| Scenario | Handling |
|---|---|
| Unhandled exception in route | Global handler → HTTP 500 `{"error": "Internal server error"}` + stack trace logged |
| Intentional `HTTPException` (404, 405, etc.) | FastAPI built-in handler → appropriate HTTP status and detail |
| Pydantic validation failure | FastAPI built-in → HTTP 422 with field-level error detail |
| Missing env var at startup | `pydantic-settings` raises `ValidationError` before app binds |
| Backend unreachable (frontend) | `apiFetch` aborts after 10 s; `DashboardPage` catches and renders `ErrorState` |
| Non-200 HTTP status (frontend) | `apiFetch` throws `Error("HTTP {status}")`; caller handles |
| Request timeout (frontend) | `AbortController` fires after 10 s; `apiFetch` throws `AbortError`; caller handles as error state |

The backend never surfaces raw Python exceptions to the client. The frontend never surfaces raw `fetch` errors to the user — they always pass through `ErrorState`.

---

## Testing Strategy

Phase 1 uses a backend-only testing approach. No frontend unit tests are written in this phase; the frontend is verified by ESLint and a successful `npm run build`.

### Backend — pytest + Hypothesis

**Example-based tests** (`tests/test_health.py`):
- `GET /api/health` returns HTTP 200 with `{"status": "ok", "version": "0.1.0"}`.
- `GET /api/health` completes in under 500 ms.
- An unhandled exception in a test route returns HTTP 500 with `{"error": ...}`.

**Property-based tests** (Hypothesis, minimum 100 iterations per property):

Each test references its design property in a comment using the format:
`# Feature: code-necromancer-phase1, Property N: <property_text>`

- **Property 1** — Generate `Settings` instances with missing required fields using `hypothesis.strategies`; assert `ValidationError` is raised every time.
- **Property 2** — Add a **test-only route** to the `TestClient`'s app instance within the test module (not in production code); inject `hypothesis`-generated exceptions (varying type and message) through it; assert all responses are HTTP 500 with a non-empty `error` field. `HTTPException` subclasses are excluded from generation.
- **Property 3** — Call each registered endpoint with generated request data; assert every response has a `Content-Security-Policy` header.
- **Property 4 (deferred):** Schema validation behaviour (HTTP 422) will be tested when request-body endpoints are introduced in future phases.

**Frontend — ESLint only:**
- `npm run lint` must exit 0 with no errors.
- TypeScript strict mode catches type errors at build time.

### Test infrastructure

```
backend/
  tests/
    conftest.py        # TestClient fixture (httpx transport)
    test_health.py     # example + property tests
```

No test database, no external services — `TestClient` runs the ASGI app in-process.

---

---

## Manual Browser Verification Checklist

After both servers are running, verify the following in a browser:

**Navigation**
- [ ] `http://localhost:5173/` loads the Landing Page without console errors
- [ ] Clicking "Go to Dashboard" (or equivalent CTA) navigates to `/dashboard` without a full page reload
- [ ] Browser back/forward buttons navigate correctly between `/` and `/dashboard`

**Responsiveness**
- [ ] At ≥768 px viewport width, the Sidebar is visible on the left
- [ ] At <768 px viewport width, the Sidebar is hidden; a hamburger toggle is visible
- [ ] Tapping the hamburger toggle opens and closes the Sidebar

**Loading state**
- [ ] On first load of `/dashboard`, a loading indicator is briefly visible (may be fast if backend is local)

**Backend connectivity**
- [ ] With the backend running (`uvicorn app.main:app --reload` from `backend/`), `/dashboard` eventually shows the empty state ("Repository analysis coming in a future phase" or equivalent)
- [ ] Stop the backend (`Ctrl+C`); refresh `/dashboard` — an error state appears with instructions to start the backend
- [ ] Restart the backend; refresh `/dashboard` — the empty state returns

**Error state content**
- [ ] The error state message is actionable (e.g., includes the `uvicorn app.main:app --reload` start command)
- [ ] No fabricated metrics, percentages, or placeholder analysis results appear anywhere

**Accessibility spot-check**
- [ ] Tab through interactive elements — all have visible focus indicators
- [ ] Sidebar uses a `<nav>` landmark (verify in browser DevTools → Accessibility tree)

---

## Steering Documents

Six steering documents will be created under `.kiro/steering/`:

1. **`product-vision.md`** — Platform purpose ("Bringing Dead Code Back to Life"), tagline, Phase 1 scope, and the phase roadmap toward analysis and AI features.
2. **`tech-stack.md`** — Exact dependency versions, rationale for each choice, Windows-specific notes (PowerShell commands, path separators, virtual-env activation).
3. **`project-structure.md`** — Directory layout, file naming conventions (`kebab-case` for files, `PascalCase` for components), and import path conventions.
4. **`coding-standards.md`** — TypeScript strict mode, Python type hints on all public functions, ESLint config, Ruff for Python linting/formatting, no `any` without justification.
5. **`security.md`** — No code execution from imported repos, no secrets in VCS, full CSP directive set on all responses (including `style-src 'unsafe-inline'` for Tailwind, `font-src 'self'`, `img-src data:`, `connect-src 'self'`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, path-traversal prevention pattern for future phases.
6. **`testing.md`** — pytest + Hypothesis for backend, ESLint for frontend, test file locations, Hypothesis `settings` decorator for reproducible runs.
