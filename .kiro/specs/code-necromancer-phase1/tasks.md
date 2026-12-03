# Implementation Plan: CodeNecromancer Phase 1

## Overview

Build the foundational scaffold for the CodeNecromancer platform: a FastAPI backend with a health endpoint and a React/TypeScript/Vite/Tailwind frontend, wired together via a Vite dev proxy. No analysis or AI features are included. The result is a running two-process stack with verified tests, a lint-clean frontend build, and all repository hygiene files in place.

**Windows note:** If PowerShell blocks npm commands, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or prefix npm commands with `cmd /c` (e.g. `cmd /c npm run dev`).

---

## Tasks

- [x] 1. Verify environment and create Python virtual environment
  - Confirm `python --version` reports 3.15.x and `node --version` reports 26.x
  - From the repo root, run `python -m venv backend/.venv`
  - Activate with `backend\.venv\Scripts\Activate.ps1` (PowerShell) or `backend\.venv\Scripts\activate.bat` (cmd)
  - Confirm `pip --version` resolves to the venv pip
  - _Requirements: 3.1_

- [x] 2. Create repository hygiene files
  - [x] 2.1 Create `README.md` at the repository root
    - Include: project title "CodeNecromancer", one-sentence description, prerequisites (Python 3.15.2, Node.js 26.x), backend setup steps (venv creation + activation + `pip install -r requirements.txt` + `uvicorn app.main:app --reload`), frontend setup steps (`npm install` + `npm run dev`), and example Nginx SPA fallback config (`try_files $uri $uri/ /index.html;`) with the security headers block (`Content-Security-Policy`, `X-Content-Type-Options`, `X-Frame-Options`)
    - _Requirements: 1.1, 10.3_
  - [x] 2.2 Create `LICENSE` with MIT licence text (copyright holder: project author, year: current year)
    - _Requirements: 1.2_
  - [x] 2.3 Create `.gitignore` at the repository root
    - Exclude: `node_modules/`, `.venv/`, `venv/`, `__pycache__/`, `*.pyc`, `.env`, `.env.local`, `dist/`, `.DS_Store`
    - Do NOT exclude `.kiro/` or any subdirectory under it
    - _Requirements: 1.3, 1.5_
  - [x] 2.4 Create `KIRO_USAGE.md` at the repository root
    - Record: specification workflow used (requirements-first), steering documents created, agent sessions used for research and scaffolding
    - _Requirements: 1.4_

- [x] 3. Initialize and configure the FastAPI backend
  - [x] 3.1 Create `backend/` directory structure and `requirements.txt`
    - Directory layout: `backend/app/__init__.py`, `backend/app/main.py`, `backend/app/config.py`, `backend/app/routers/__init__.py`, `backend/app/routers/health.py`, `backend/tests/__init__.py`, `backend/tests/conftest.py`, `backend/tests/test_health.py`
    - Pin in `requirements.txt`: `fastapi==0.165.0`, `uvicorn[standard]==0.54.0`, `pydantic==2.14.4`, `pydantic-settings==2.16.3`, `httpx==0.28.1`, `pytest==9.2.0`, `hypothesis==6.170.0`
    - _Requirements: 3.5_
  - [x] 3.2 Implement `app/config.py`
    - Define `Settings(BaseSettings)` with fields: `app_version: str = "0.1.0"`, `cors_origins: list[str] = ["http://localhost:5173"]`, `log_level: str = "info"`
    - Set `model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")`
    - Instantiate `settings = Settings()` at module level
    - _Requirements: 2.1, 2.5_
  - [x] 3.3 Implement `app/routers/health.py`
    - Define `HealthResponse(BaseModel)` with `status: str` and `version: str`
    - Implement `GET /health` returning `HealthResponse(status="ok", version=settings.app_version)`
    - _Requirements: 3.2, 3.3_
  - [x] 3.4 Implement `app/main.py`
    - Create `FastAPI` instance and mount the health router under prefix `/api`
    - Add `CORSMiddleware` with `allow_origins=settings.cors_origins`, `allow_methods=["*"]`, `allow_headers=["*"]`
    - Add `CSPMiddleware` (custom `BaseHTTPMiddleware` subclass) that appends `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'` to every response; register CORS before CSP so CSP wraps all responses
    - Register a global exception handler (`@app.exception_handler(Exception)`) that: excludes `starlette.exceptions.HTTPException` (re-raises it), logs the full stack trace at `ERROR` level via `logging`, and returns `JSONResponse({"error": "Internal server error"}, status_code=500)`
    - _Requirements: 3.1, 3.4, 10.3_
  - [x] 3.5 Create `backend/.env.example`
    - Document: `APP_VERSION`, `CORS_ORIGINS` (comma-separated or JSON list; example shows production multi-origin), `LOG_LEVEL`
    - Include inline comments explaining each variable
    - _Requirements: 2.3, 2.6_

- [x] 4. Write backend tests (pytest + Hypothesis)
  - [x] 4.1 Create `tests/conftest.py` with a `TestClient` fixture
    - Import `TestClient` from `fastapi.testclient` with `httpx` transport
    - Yield the client so teardown is handled automatically
    - _Requirements: 11.3_
  - [x] 4.2 Write example-based tests in `tests/test_health.py`
    - Test: `GET /api/health` returns HTTP 200 with body `{"status": "ok", "version": "0.1.0"}`
    - Test: response time under 500 ms (measure with `time.perf_counter`)
    - Test: global exception handler returns HTTP 500 with a non-empty `error` field when a non-HTTPException is raised (use a test-only route registered on the app within the test module — do not modify `app/main.py`)
    - _Requirements: 3.2, 3.3, 3.4_
  - [ ]* 4.3 Write Property 1 test: Settings rejects missing required fields
    - Use `hypothesis.strategies` to generate `Settings` subclasses with a required field (no default); assert `pydantic.ValidationError` is raised on construction
    - Annotate: `# Feature: code-necromancer-phase1, Property 1: Settings validation rejects missing required fields`
    - Run with `@settings(max_examples=100)`
    - **Property 1: Settings validation rejects missing required fields**
    - **Validates: Requirements 2.5**
  - [ ]* 4.4 Write Property 2 test: global handler returns HTTP 500 for all non-HTTPException types
    - Register a test-only route in the test module that raises a Hypothesis-generated exception (varying type and message string); exclude `HTTPException` subclasses from generation
    - Assert every response is HTTP 500 with a non-empty `error` field
    - Annotate: `# Feature: code-necromancer-phase1, Property 2: Global exception handler returns HTTP 500 for unexpected server errors`
    - Run with `@settings(max_examples=100)`
    - **Property 2: Global exception handler returns HTTP 500 for unexpected server errors**
    - **Validates: Requirements 3.4**
  - [ ]* 4.5 Write Property 3 test: every response has a Content-Security-Policy header
    - Generate requests to each registered endpoint; assert all responses contain a `Content-Security-Policy` header
    - Annotate: `# Feature: code-necromancer-phase1, Property 3: CSP header present on all responses`
    - Run with `@settings(max_examples=100)`
    - **Property 3: CSP header present on all responses**
    - **Validates: Requirements 10.3**

- [x] 5. Checkpoint — backend passes all tests
  - Run `python -m pytest backend/` from the repo root (with the virtual env active); ensure exit code 0.
  - Ensure all tests pass, ask the user if questions arise.

- [x] 6. Initialize the React/TypeScript/Vite frontend
  - [x] 6.1 Scaffold the Vite + React + TypeScript project
    - From the repo root: `npm create vite@latest frontend -- --template react-ts`
    - Install Tailwind CSS: `npm install -D tailwindcss @tailwindcss/vite` inside `frontend/`
    - Configure `vite.config.ts`: add `@tailwindcss/vite` plugin and set `base: "/"`
    - Add `@import "tailwindcss";` to `src/index.css` (Tailwind v4 CSS-first config)
    - _Requirements: 4.1_
  - [x] 6.2 Install fonts and configure `frontend/package.json` scripts
    - Install `@fontsource/inter` and `@fontsource/jetbrains-mono`
    - Import both in `src/main.tsx`: `import "@fontsource/inter"` and `import "@fontsource/jetbrains-mono"`
    - Extend Tailwind theme in `vite.config.ts` (or a CSS layer) with font-family tokens for `Inter` and `JetBrains Mono`
    - Confirm `package.json` has scripts: `dev`, `build`, `preview`, `lint`
    - _Requirements: 4.4, 4.5_
  - [x] 6.3 Configure the Vite dev proxy and environment variables
    - In `vite.config.ts`, add `server.proxy`: `{ "/api": { target: "http://localhost:8000", changeOrigin: true } }`
    - Create `frontend/.env.example` documenting `VITE_API_BASE_URL=https://api.example.com` with an inline comment
    - _Requirements: 5.1, 5.5, 2.4_

- [x] 7. Implement the API client (`src/api/client.ts`)
  - Implement `apiFetch<T>(path, timeoutMs = 10_000)` exactly as specified in the design:
    - Strip trailing slash from `import.meta.env.VITE_API_BASE_URL ?? ""`
    - Normalize `path` to start with `/`
    - Use `AbortController` with `setTimeout(timeoutMs)` and `clearTimeout` in `finally`
    - Throw `Error(\`HTTP ${res.status}\`)` for non-OK responses
    - Return `res.json() as Promise<T>`
  - Export the `HealthResponse` TypeScript interface (`{ status: string; version: string }`)
  - Export the `FetchState<T>` discriminated union (`loading | success | error`)
  - _Requirements: 5.3, 5.4, 5.5_

- [x] 8. Implement Layout, Sidebar, and routing
  - [x] 8.1 Set up React Router and `App.tsx`
    - Install `react-router-dom` in `frontend/`
    - In `src/App.tsx`, wrap the app in `<BrowserRouter>` with routes: `/` → `LandingPage` and `/dashboard` → `DashboardPage`, both rendered inside `<Layout>`
    - _Requirements: 6.4_
  - [x] 8.2 Implement `src/components/layout/Layout.tsx`
    - Render `<Sidebar>` and a `<main>` area with `<Outlet>`
    - Track hamburger `isOpen: boolean` via `useState`; pass open state and toggle handler down to `<Sidebar>`
    - Apply design tokens via Tailwind classes: background `#09090F`, surface `#12121C`, primary accent `#8B5CF6`, success `#22C55E`, error `#EF4444`, text `#F8FAFC` (add to Tailwind theme config if not already defined)
    - _Requirements: 6.1, 6.5_
  - [x] 8.3 Implement `src/components/layout/Sidebar.tsx`
    - Use `<nav aria-label="Main navigation">` as the wrapper
    - Use `NavLink` from `react-router-dom` for active-link highlighting on Home (`/`) and Dashboard (`/dashboard`)
    - Render "Coming Soon" items as `<span aria-disabled="true">` with `text-neutral-500 cursor-not-allowed` classes
    - Collapse/show based on `isOpen` prop below 768 px; show permanently at ≥768 px via Tailwind responsive classes
    - All interactive elements must have visible focus indicators (Tailwind `focus:ring` or equivalent)
    - _Requirements: 6.2, 6.3, 6.4, 6.6, 12.5_

- [x] 9. Implement shared UI state components
  - Create `src/components/ui/LoadingState.tsx`: spinner animation + text "Connecting to backend…"
  - Create `src/components/ui/EmptyState.tsx`: icon + text "Repository analysis coming in a future phase"
  - Create `src/components/ui/ErrorState.tsx`: error icon + `message` prop + instruction text "Start the backend with: `uvicorn app.main:app --reload` (from `backend/`)"
  - _Requirements: 8.3, 8.4, 8.5_

- [x] 10. Implement LandingPage and DashboardPage
  - [x] 10.1 Implement `src/pages/LandingPage.tsx`
    - Display "CodeNecromancer" and tagline "Bringing Dead Code Back to Life"
    - Include a brief description of the platform's purpose (Python codebase diagnosis/modernization)
    - Display a phase status table: live features (project scaffolding, health check) vs. planned features (repository analysis, AI recovery, visualization)
    - Include a `<Link to="/dashboard">` CTA button
    - No fabricated metrics, placeholder percentages, or mock analysis results
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5_
  - [x] 10.2 Implement `src/pages/DashboardPage.tsx`
    - On mount, call `apiFetch<HealthResponse>("/api/health")` via `useEffect`
    - Manage `FetchState<HealthResponse>` in `useState`, initialized to `{ status: "loading" }`
    - Render `<LoadingState>` while loading, `<EmptyState>` on success, `<ErrorState message="…">` on error
    - Display page title "Dashboard"
    - No fabricated metrics or simulated results
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6_

- [x] 11. Create steering documents under `.kiro/steering/`
  - Create six Markdown files, each with a top-level heading and at least one substantive section:
    - `product-vision.md`: platform purpose, tagline, Phase 1 scope, phase roadmap
    - `tech-stack.md`: pinned dependency versions with rationale, Windows-specific notes (PowerShell execution policy, venv activation, path separators)
    - `project-structure.md`: directory layout, file naming conventions (`kebab-case` for files, `PascalCase` for components), import path conventions
    - `coding-standards.md`: TypeScript strict mode, Python type hints on all public functions, ESLint config, Ruff for Python linting/formatting, no `any` without justification
    - `security.md`: no code execution from imported repos, no secrets in VCS, full CSP directive set (including `style-src 'unsafe-inline'`, `font-src 'self'`, `img-src data:`, `connect-src 'self'`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, path-traversal prevention note for future phases
    - `testing.md`: pytest + Hypothesis for backend (test file locations, `@settings` decorator usage), ESLint for frontend, Hypothesis `settings` decorator for reproducible runs
  - _Requirements: 9.1, 9.2_

- [x] 12. Checkpoint — full stack build and test verification
  - Run `python -m pytest backend/` — must exit 0
  - Run `npm run build` in `frontend/` — must exit 0, producing `dist/`
  - Run `npm run lint` in `frontend/` — must exit 0 with no errors
  - Ensure all tests pass, ask the user if questions arise.

- [x] 13. Git setup and `.kiro` tracking verification
  - Initialize `git init` at the repo root if not already done
  - Stage and verify: `git ls-files .kiro` lists the spec and steering docs
  - Run `git check-ignore -v .kiro/` — no output expected (`.kiro/` must not be ignored)
  - Stage `README.md`, `LICENSE`, `.gitignore`, `KIRO_USAGE.md`, `backend/`, `frontend/`, `.kiro/`
  - Create the initial commit: `git commit -m "feat: Phase 1 scaffold"`
  - _Requirements: 1.5, 9.3, 9.4_

---

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP; Properties 1–3 are still strongly recommended before closing Phase 1.
- Property 4 (schema validation via Hypothesis) is deferred to a future phase — no task created for it.
- Property 5 (`apiFetch` URL construction) is enforced by TypeScript strict mode at build time; a dedicated unit test is deferred to a future phase.
- Task 5 and Task 12 are checkpoints. Run them manually — they are not automated by the agent.
- Backend tests must run with the virtual environment active (`backend\.venv\Scripts\Activate.ps1`).
- If PowerShell blocks npm, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or use `cmd /c npm run build` etc.
- Each task references specific requirements for traceability.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2.1", "2.2", "2.3", "2.4"] },
    { "id": 2, "tasks": ["3.1"] },
    { "id": 3, "tasks": ["3.2", "3.3"] },
    { "id": 4, "tasks": ["3.4", "3.5"] },
    { "id": 5, "tasks": ["4.1"] },
    { "id": 6, "tasks": ["4.2"] },
    { "id": 7, "tasks": ["4.3", "4.4", "4.5"] },
    { "id": 8, "tasks": ["5"] },
    { "id": 9, "tasks": ["6.1"] },
    { "id": 10, "tasks": ["6.2", "6.3"] },
    { "id": 11, "tasks": ["7"] },
    { "id": 12, "tasks": ["8.1"] },
    { "id": 13, "tasks": ["8.2", "8.3", "9"] },
    { "id": 14, "tasks": ["10.1", "10.2"] },
    { "id": 15, "tasks": ["11"] },
    { "id": 16, "tasks": ["12"] },
    { "id": 17, "tasks": ["13"] }
  ]
}
```
