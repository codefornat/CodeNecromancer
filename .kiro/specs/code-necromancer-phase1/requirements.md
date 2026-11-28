# Requirements Document

## Introduction

CodeNecromancer Phase 1 establishes the foundational scaffolding for an AI-powered software resurrection platform that will eventually diagnose, visualize, and modernize abandoned Python codebases. Phase 1 delivers no analysis or AI functionality; it creates the project skeleton, confirms the technology stack is wired together correctly, and provides honest UI states that communicate what the system can and cannot yet do. The deliverables are: an initialized React/TypeScript/Vite/Tailwind frontend, a FastAPI backend with a health-check endpoint, verified frontend-to-backend communication, a responsive layout with sidebar navigation, a landing page, a dashboard shell with empty/loading/error states, environment-variable configuration, and standard repository hygiene files.

## Glossary

- **Platform**: The CodeNecromancer application as a whole, comprising the Frontend and the Backend.
- **Frontend**: The React/TypeScript/Vite/Tailwind CSS single-page application served to the browser.
- **Backend**: The Python FastAPI application that exposes the REST API.
- **Dev_Server**: The Vite development server that serves the Frontend during local development.
- **Build_Tool**: Vite, used to compile and bundle the Frontend for production.
- **Health_Endpoint**: The `/api/health` GET endpoint on the Backend that confirms the Backend is running.
- **Proxy**: The Vite development proxy that forwards `/api` requests from the Dev_Server to the Backend without CORS errors.
- **Layout**: The root React component that provides the persistent sidebar navigation and main content area.
- **Sidebar**: The navigation panel rendered on the left side of the Layout, containing links to all top-level routes.
- **Landing_Page**: The public-facing root route (`/`) that communicates the Platform's purpose and current phase status.
- **Dashboard**: The shell route (`/dashboard`) that will host analysis results in future phases; in Phase 1 it displays an empty state.
- **Empty_State**: A UI component displayed when a section has no data to show, explaining why and what will appear in future phases.
- **Loading_State**: A UI component displayed while an async operation is in progress.
- **Error_State**: A UI component displayed when an async operation fails, including an actionable error message.
- **ENV_File**: A `.env` or `.env.local` file that supplies environment variables to the Frontend or Backend at runtime.
- **ENV_Example**: The `.env.example` file committed to the repository that documents every required environment variable without supplying secret values.
- **KIRO_Usage_Doc**: The `KIRO_USAGE.md` file that records how Kiro was used during development.
- **Steering_Doc**: A Markdown file under `.kiro/steering/` that provides persistent context to the Kiro AI assistant.
- **Spec_Doc**: A Markdown file under `.kiro/specs/code-necromancer-phase1/` produced by Kiro's specification workflow (`requirements.md`, `design.md`, `tasks.md`).

---

## Requirements

### Requirement 1: Project Repository Hygiene

**User Story:** As a developer onboarding to the project, I want standard repository files to exist, so that I can understand the project, comply with licensing, and avoid committing unwanted files.

#### Acceptance Criteria

1. THE Platform SHALL include a `README.md` file at the repository root that contains the project title, a one-sentence description, prerequisites (Python version — including Python 3.14 compatibility notes — and Node.js version), setup instructions for the Backend and Frontend, and instructions for running both services.
2. THE Platform SHALL include a `LICENSE` file at the repository root containing the MIT licence text.
3. THE Platform SHALL include a `.gitignore` file at the repository root that excludes `node_modules/`, Python virtual-environment directories, `__pycache__/`, `*.pyc`, `.env`, `.env.local`, `dist/`, and `.DS_Store`.
4. THE Platform SHALL include a `KIRO_USAGE.md` file at the repository root that records which Kiro features (specification workflow, steering documents, agent sessions) were used during Phase 1 development.
5. THE Platform SHALL include a `.kiro/` directory containing Spec_Docs and Steering_Docs, and the `.gitignore` SHALL NOT exclude the `.kiro/` directory or any of its subdirectories.

---

### Requirement 2: Environment Variable Configuration

**User Story:** As a developer setting up the project for the first time, I want documented environment variables and example files, so that I can configure both services without reading source code.

#### Acceptance Criteria

1. THE Backend SHALL read its configuration exclusively from environment variables or an `ENV_File` located at `backend/.env`.
2. THE Frontend SHALL read its configuration exclusively from environment variables or an `ENV_File` located at `frontend/.env.local`.
3. THE Platform SHALL include a `backend/.env.example` file that lists every environment variable the Backend requires or supports, with placeholder values and inline comments explaining each variable.
4. THE Platform SHALL include a `frontend/.env.example` file that lists every environment variable the Frontend requires or supports, with placeholder values and inline comments explaining each variable.
5. IF a required environment variable is absent at Backend startup, THEN THE Backend SHALL log a descriptive error message identifying the missing variable and exit with a non-zero status code.
6. THE Platform SHALL not commit any `ENV_File` containing secret or non-placeholder values to version control.

---

### Requirement 3: Backend Initialization and Health Check

**User Story:** As a developer verifying the deployment, I want a backend health-check endpoint, so that I can confirm the Backend is running and reachable before testing any other functionality.

#### Acceptance Criteria

1. THE Backend SHALL start without error when launched with `uvicorn main:app --reload` from the `backend/` directory, given that all required environment variables are set.
2. WHEN the Backend receives a GET request to `/api/health`, THE Health_Endpoint SHALL respond with HTTP status 200 and a JSON body containing at least the fields `status` (string value `"ok"`) and `version` (string containing the application version).
3. WHEN the Backend receives a GET request to `/api/health`, THE Health_Endpoint SHALL respond within 500 milliseconds under normal operating conditions.
4. IF the Backend encounters an unhandled exception during request processing, THEN THE Backend SHALL return an HTTP 500 response with a JSON body containing an `error` field, and SHALL log the exception with a stack trace.
5. THE Backend SHALL include a `backend/requirements.txt` file that pins every direct Python dependency to a specific version. WHEN selecting dependency versions, THE Backend SHALL verify compatibility with the installed Python 3.14 environment; IF any dependency is incompatible with Python 3.14, THEN the README.md SHALL document the incompatibility and recommend a compatible Python version that can be installed alongside the existing installation without uninstalling it.

---

### Requirement 4: Frontend Initialization and Build

**User Story:** As a developer building the project, I want the Frontend to initialize, build, and start without errors, so that I can confirm the technology stack is correctly configured.

#### Acceptance Criteria

1. THE Frontend SHALL initialize using Vite with the React/TypeScript template and include Tailwind CSS configured to scan all `src/**/*.{ts,tsx}` files.
2. WHEN the Build_Tool compiles the Frontend with `npm run build`, THE Build_Tool SHALL complete without errors and produce a `dist/` directory containing at least one HTML file and at least one JavaScript bundle.
3. WHEN the Dev_Server is started with `npm run dev`, THE Dev_Server SHALL serve the Frontend on `http://localhost:5173` without errors.
4. THE Frontend SHALL include a `frontend/package.json` with scripts for `dev`, `build`, `preview`, and `lint`.
5. THE Frontend SHALL use Inter as the primary typeface and JetBrains Mono as the monospace typeface; fonts SHALL be bundled locally within the project (e.g., via npm packages or placed in `public/fonts/`) or fall back to system equivalents, and SHALL NOT be loaded from an external CDN.

---

### Requirement 5: Frontend-to-Backend Communication

**User Story:** As a developer verifying the full stack, I want the Frontend to communicate with the Backend through a configured proxy, so that API calls work in development without CORS configuration.

#### Acceptance Criteria

1. THE Frontend SHALL configure the Proxy in `vite.config.ts` so that requests to paths beginning with `/api` are forwarded to the Backend at `http://localhost:8000`.
2. WHEN the Frontend sends a GET request to `/api/health` via the Proxy, THE Frontend SHALL receive the Backend's health response and display the `status` value in the browser without a CORS error.
3. THE Frontend SHALL include a typed API client module at `frontend/src/api/client.ts` that exports functions for making HTTP requests to the Backend, using `fetch` or a lightweight HTTP library.
4. IF the Backend is unreachable when the Frontend calls `/api/health`, THEN THE Frontend SHALL display an Error_State component explaining that the Backend is offline.
5. THE Frontend API client SHALL read the backend base URL from the `VITE_API_BASE_URL` environment variable when present, falling back to an empty string (which routes through the Vite Proxy) in development; the `frontend/.env.example` SHALL document this variable with a placeholder production URL.

---

### Requirement 6: Application Layout and Navigation

**User Story:** As a user of the Platform, I want a consistent, responsive layout with sidebar navigation, so that I can move between sections of the application and understand the overall structure.

#### Acceptance Criteria

1. THE Layout SHALL render a Sidebar on the left and a main content area on the right on viewports 768 px wide and above.
2. WHILE the viewport width is below 768 px, THE Layout SHALL collapse the Sidebar into a hamburger-menu toggle so that the main content area occupies the full viewport width.
3. THE Sidebar SHALL display navigation links for at least: Home (`/`), Dashboard (`/dashboard`), and a clearly labelled section for features planned in future phases that are marked as "Coming Soon" and are non-navigable.
4. WHEN a user activates a navigation link, THE Layout SHALL update the active-link highlight in the Sidebar to indicate the current route without a full page reload.
5. THE Layout SHALL apply the design tokens defined in the Design Direction: background color `#09090F`, surface color `#12121C`, primary accent `#8B5CF6`, success color `#22C55E`, error color `#EF4444`, and text color `#F8FAFC`.
6. THE Layout SHALL be accessible: all interactive elements SHALL have visible focus indicators, all images SHALL have `alt` text, and the Sidebar navigation SHALL use a `<nav>` landmark element with an `aria-label`.

---

### Requirement 7: Landing Page

**User Story:** As a visitor to the Platform, I want a professional landing page that communicates the product's purpose and current phase status, so that I understand what CodeNecromancer does and what is available today.

#### Acceptance Criteria

1. THE Landing_Page SHALL display the Platform name "CodeNecromancer" and the tagline "Bringing Dead Code Back to Life."
2. THE Landing_Page SHALL include a brief description of the Platform's intended purpose: diagnosing, understanding, and modernizing abandoned Python codebases.
3. THE Landing_Page SHALL display a Phase 1 status indicator that communicates which features are live (project scaffolding, health check) and which are planned for future phases (repository analysis, AI recovery, visualization).
4. THE Landing_Page SHALL include a call-to-action element that navigates the user to the Dashboard route (`/dashboard`).
5. THE Landing_Page SHALL NOT display fabricated metrics, placeholder percentages, or mock analysis results.

---

### Requirement 8: Dashboard Shell

**User Story:** As a user navigating to the Dashboard, I want an honest dashboard shell that shows what will be available in future phases, so that I am not misled by fake data.

#### Acceptance Criteria

1. THE Dashboard SHALL render within the Layout and display a page title of "Dashboard".
2. WHEN the Dashboard first mounts, THE Dashboard SHALL send a GET request to `/api/health` to verify Backend connectivity.
3. WHILE the GET request to `/api/health` is in progress, THE Dashboard SHALL display a Loading_State component.
4. WHEN the GET request to `/api/health` succeeds, THE Dashboard SHALL display an Empty_State component that explains repository analysis is not yet available and indicates it will be implemented in a future phase.
5. IF the GET request to `/api/health` fails, THEN THE Dashboard SHALL display an Error_State component with a message indicating the Backend is unreachable and instructions for starting the Backend.
6. THE Dashboard SHALL NOT display fabricated metrics, placeholder percentages, or simulated analysis results.

---

### Requirement 9: Kiro Specification and Steering Documents

**User Story:** As a developer using Kiro to assist with development, I want complete steering and specification documents committed to the repository, so that the AI assistant has accurate, persistent context throughout the project.

#### Acceptance Criteria

1. THE Platform SHALL include Steering_Docs under `.kiro/steering/` covering at minimum: product vision, technology stack, project directory structure, coding standards, security constraints, and testing approach.
2. EACH Steering_Doc SHALL be a valid Markdown file with a top-level heading and at least one substantive section.
3. THE Platform SHALL include Spec_Docs at `.kiro/specs/code-necromancer-phase1/requirements.md`, `.kiro/specs/code-necromancer-phase1/design.md`, and `.kiro/specs/code-necromancer-phase1/tasks.md`.
4. THE Platform SHALL track the entire `.kiro/` directory in Git: running `git ls-files .kiro` SHALL list the Spec_Docs and Steering_Docs, the `.gitignore` SHALL contain no pattern that would exclude `.kiro/` or its contents, and no `.kiro/` file SHALL appear as ignored when `git check-ignore -v .kiro/` is run.

---

### Requirement 10: Security Baseline

**User Story:** As a security-conscious developer, I want the Platform to enforce security constraints from day one, so that unsafe patterns are not accidentally introduced as the codebase grows.

#### Acceptance Criteria

1. THE Backend SHALL treat all file paths supplied in future import requests as untrusted and SHALL NOT execute arbitrary code from imported repositories.
2. THE Platform SHALL not store credentials, API keys, or other secrets in source-controlled files; all such values SHALL be supplied through environment variables and documented in the ENV_Example files.
3. THE Backend SHALL set a `Content-Security-Policy` response header on all API responses. THE Frontend build output SHALL be deployable behind a web server configured with equivalent security headers (`Content-Security-Policy`, `X-Content-Type-Options`, `X-Frame-Options`); the README.md SHALL include example header configuration for a static file server.
4. THE Backend SHALL validate that all JSON request bodies conform to their declared Pydantic schema before processing; IF a request body fails validation, THEN THE Backend SHALL return HTTP 422 with a JSON body describing the validation errors.

---

### Requirement 11: Build and Startup Verification

**User Story:** As a developer completing Phase 1, I want build and startup checks to pass, so that I can confirm the entire stack works end-to-end before closing the phase.

#### Acceptance Criteria

1. WHEN the Backend is started and the Frontend Dev_Server is running, THE Platform SHALL serve the Frontend at `http://localhost:5173` and the Backend at `http://localhost:8000` without errors.
2. WHEN `npm run build` is executed in the `frontend/` directory, THE Build_Tool SHALL exit with code 0.
3. WHEN `python -m pytest backend/` is executed, THE Backend test suite SHALL exit with code 0 with at least one test covering the Health_Endpoint.
4. WHEN `npm run lint` is executed in the `frontend/` directory, THE Build_Tool SHALL exit with code 0 with no errors (warnings are permitted).
5. THE README.md setup instructions SHALL be accurate: following them on a clean machine SHALL produce a running Platform without requiring steps not documented in the README.md.

---

### Requirement 12: Phase 1 Scope Constraint

**User Story:** As a developer working under a deadline with limited credits, I want the Phase 1 implementation to stay strictly minimal, so that no time or resources are spent on features outside the agreed scope.

#### Acceptance Criteria

1. THE Platform SHALL NOT implement user authentication, session management, or access control in Phase 1.
2. THE Platform SHALL NOT integrate AI providers, language models, or the Ollama service in Phase 1.
3. THE Platform SHALL NOT implement repository import, file upload, or static analysis in Phase 1.
4. THE Platform SHALL NOT introduce infrastructure services beyond a single FastAPI process and a single Vite Dev_Server in Phase 1 (no message queues, caches, or external databases).
5. WHEN a future-phase feature link is present in the Sidebar or Landing_Page, THE Platform SHALL render it as visually distinct and non-navigable (e.g., greyed out, labelled "Coming Soon"), so users are not misled.
