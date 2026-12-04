# CodeNecromancer

> Bringing Dead Code Back to Life

CodeNecromancer diagnoses, explains and repairs abandoned Python codebases. It imports a repository, analyses it statically, scores its health, plans a recovery, and lets you review and apply small deterministic repairs in a Resurrection Workshop. It then re-analyses the result and reports the measured difference.

## Kiroween 2026: Resurrection category

The project targets the Resurrection category: bringing abandoned Python codebases back to a maintainable state. The application itself was built with Kiro spec-driven development: requirements, design and task lists live under `.kiro/specs/`, project conventions under `.kiro/steering/`, and agent hooks under `.kiro/hooks/`. See [Kiro integration](#kiro-integration).

## Implemented features

- **Repository import:** upload a ZIP archive (size, file-count and path limits apply).
- **Code Autopsy:** static analysis with AST-based findings.
- **Health Score:** computed from the findings; components that cannot be computed are shown as unavailable.
- **Software DNA:** module and dependency structure derived from imports.
- **Resurrection Planner:** a deterministic rule-based recovery plan. Ollama (local, optional) can assist; without it the deterministic plan is used.
- **Verified Resurrection comparison:** compares two analysed versions and produces a report.
- **Resurrection Workshop:** per-session workspace with an immutable original copy and a working copy; deterministic repairs (for example missing docstring stubs and trailing whitespace); risk and behaviour-impact labels; diff review; accept, reject and rollback with stale-content detection; reanalysis of the repaired workspace as a new version; ZIP export and verified report.
- **Guided demo:** a 10-step walkthrough on a bundled demo repository.
- **Session isolation:** anonymous sessions, CSRF protection and per-session quotas. One session cannot read another session's records.

### Not implemented

- AI-generated repairs (Milestone 7 of the Workshop spec was skipped). The Workshop uses deterministic rules only.
- Running or testing repaired code. Verification is static: syntax parsing and re-running the static analysis.
- Automatic regeneration of stale repairs. An explicit `regenerate-stale` endpoint exists; nothing calls it automatically.
- Authentication beyond anonymous sessions.

## Resurrection Workshop usage

1. Open **Workshop** (`/workshop`).
2. Create a workspace from an analysed project or an uploaded ZIP, or start the guided demo. (Uploads can be disabled; see [Deployment configuration](#deployment-configuration).)
3. Select **Generate repairs**. Each repair shows its rule, risk and behaviour-impact label, and validation status.
4. Open a repair to read its diff. Repairs marked as potentially behaviour-changing or high risk need individual confirmation and are excluded from bulk accept.
5. **Accept** applies the change to the working copy atomically. **Reject** leaves it unchanged. **Rollback** restores the exact previous bytes.
6. **Reanalyse** the working copy. The Verified panel shows the original and recovered Health Score, the delta and the Resurrection Progress, all computed by the backend.
7. **Download** the repaired ZIP and the report.

Documentation stubs raise the documentation component of the Health Score by docstring presence only. They do not add documentation of real behaviour, and a zero or negative score delta is reported as computed.

## Guided demonstration

The **Guided Demo** mode on the Workshop page runs these steps against the real backend. Every number shown comes from API responses.

1. Start demo workspace
2. Code Autopsy and Software Health Score
3. Software DNA
4. Resurrection Planner (deterministic rules when no local model is available)
5. Generate deterministic repairs
6. Review repairs
7. Accept selected repairs (low-risk, no expected behaviour change)
8. Reanalyse repaired repository
9. Verified Resurrection results
10. Download recovered ZIP and report

The demo endpoints work without uploads and without Ollama.

### Measured result on the bundled demo repository

Measured on 2026-12-04 by a script that drove the real backend (local mode, isolated temporary storage) through the same steps as the guided demo. The numbers come from the analysis engine at run time and may differ if the demo repository or the ruleset changes.

- Repairs generated: 20 (12 `docstring_stub`, 1 `final_newline`, 1 `trailing_whitespace`, 6 `unused_import`). 14 are low risk with no expected behaviour change.
- Accept-all-low-risk loop: 14 accept calls, 9 stale 409 responses, each followed by a regenerate-stale call and a re-list. No eligible proposed repair remained afterwards.
- One `unused_import` repair was then accepted with behaviour-impact confirmation, and the workspace was reanalysed.
- Software Health Score: 74.3 before, 87.43 after (delta +13.13).
- Resurrection Progress: 65.22 % (15 resolved, 8 persistent, 0 newly introduced findings).
- Resolved findings by rule: `docstring.missing_module` 5, `docstring.missing_function` 5, `docstring.missing_class` 2, `import.unused` 1, `format.missing_final_newline` 1, `format.trailing_whitespace` 1.
- Persistent findings by rule: `import.unused` 5, `complexity.high` 1, `syntax.error` 1, `tests.missing` 1.
- The exported ZIP (9 files) opened and matched the working files by SHA-256. `backend/demo/flawed_project` was byte-identical before and after.

These figures are static analysis results. The repaired code was not executed and no tests were run.

## Installation (Windows PowerShell)

Prerequisites: Python 3.15.2, Node.js v26.13.1 (`C:\Program Files\nodejs`), Git.

Backend:

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload
```

The backend runs at http://localhost:8000. Use a **single worker** (`--workers 1`, the default). Rate limits and workspace locks live in process memory, and public mode refuses to start with more than one worker.

Frontend (second terminal):

```powershell
cd frontend
npm.cmd install
npm.cmd run dev
```

The frontend runs at http://localhost:5173 and proxies `/api` to the backend. Use `npm.cmd` if PowerShell blocks `npm`; do not change system execution policies.

| Command | Description |
|---|---|
| `npm.cmd run dev` | Dev server |
| `npm.cmd run build` | Type-check and production build |
| `npm.cmd run preview` | Preview the production build |
| `npm.cmd run lint` | Run oxlint |

## Kiro integration

- **Specs:** `.kiro/specs/code-necromancer-phase1/` and `.kiro/specs/resurrection-workshop/`, each with `requirements.md`, `design.md` and `tasks.md`.
- **Steering:** `.kiro/steering/` (tech stack, testing, security, project structure, product vision, coding standards).
- **Correctness properties:** the Workshop design defines Properties P1 to P14. Property tests tagged `# Feature: resurrection-workshop, Property N` cover all except P11 (AI patch validation parity), which belongs to the skipped AI milestone.
- **Hooks:** `.kiro/hooks/` holds three PostFileSave hooks (focused tests on repair changes, security review on sensitive modules, API documentation check on router changes).
- **Evidence:** see [KIRO_USAGE.md](KIRO_USAGE.md) and [.kiro/specs/resurrection-workshop/hook-verification.md](.kiro/specs/resurrection-workshop/hook-verification.md).

## Security model

- **Sessions and CSRF:** anonymous `session` cookie (`HttpOnly`, `SameSite=Lax`, `Secure` over HTTPS). State-changing requests need an HMAC `X-CSRF-Token` and an allowed origin.
- **Ownership:** another session's records and missing records both return the same 404.
- **Workspace confinement:** user paths resolve through `workspace.resolve_path`; symlinks and reparse points are refused; export reads only the working copy.
- **Safe writes:** atomic replace, a base-hash check, a database lease with fencing, a journal and crash reconciliation.
- **No code execution:** repository content is parsed, never imported, executed or installed.
- **Limits:** per-workspace, per-session and global quotas, request size limit, hourly rate limits, workspace TTL in public mode.
- **Fail-closed startup:** public mode will not start without a session secret of at least 32 bytes, with more than one worker, or with an empty or wildcard CORS list.
- **Headers:** CSP, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`.

### Honest limitations

- Source redaction and the loopback-only AI client were designed but not implemented, because the AI repair milestone was skipped.
- A lease takeover window remains: a stalled holder can lose its lease before it notices. Fencing and reconciliation limit the effect.
- Tests ran on Windows only. The Linux runtime, the Docker image build and HTTPS cookie flags behind Render's proxy are unverified.
- Rate limits reset on restart and are per process.
- Render's free tier disk is ephemeral; data is lost on redeploy.
- Repaired code is never executed, so behaviour preservation is not tested.

Details: `.kiro/steering/security.md` and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Testing

```powershell
# Full backend suite: about 30 minutes because of the Hypothesis property tests
backend\.venv\Scripts\python.exe -m pytest backend/tests -q

# Quick subset
backend\.venv\Scripts\python.exe -m pytest backend/tests/test_health.py backend/tests/test_workshop_config.py backend/tests/test_workshop_startup.py backend/tests/test_workshop_main.py backend/tests/test_repairs_diff.py -q

# Frontend
cd frontend
npm.cmd run build
npm.cmd run lint
```

Final verified result: Backend: 648 passed, 2 skipped, 0 failed (pytest -q on Windows, Python 3.15.2, 1819.93 s, exit code 0; the 2 skips are symlink tests that need a privilege this account lacks); frontend `npm run build` and `npm run lint` exit 0. Test collection lists 650 tests.

See `.kiro/steering/testing.md` for the per-file list and how to run the slow property files separately.

## Deployment configuration

- **Local mode** (`NECROMANCER_DEPLOYMENT_MODE=local`, default): uploads on, no workspace expiry, configuration problems logged as warnings.
- **Public mode** (`public`): requires `NECROMANCER_SESSION_SECRET`, one worker and an explicit CORS list; failures stop startup. Uploads are **disabled by default** (`403 uploads_disabled`); the guided demo still works. Workspaces expire after 24 hours unless configured otherwise.
- Never commit secrets. Copy `backend/.env.example` to `backend/.env` and `frontend/.env.example` to `frontend/.env.local`.
- Container and hosting files: [Dockerfile](Dockerfile), [render.yaml](render.yaml), [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). The Docker image has not been built in the development environment.

### Environment variables (`backend/app/config.py`)

| Variable | Default | Purpose |
|---|---|---|
| `NECROMANCER_DEPLOYMENT_MODE` | `local` | `local` or `public` |
| `NECROMANCER_SESSION_SECRET` | none | CSRF HMAC key; required in public mode, 32+ bytes |
| `NECROMANCER_PUBLIC_UPLOADS_ENABLED` | on in local, off in public | Enables archive upload routes |
| `NECROMANCER_WORKSPACE_DIR` | `data/workspaces` | Workspace root |
| `NECROMANCER_WORKSPACE_MAX_BYTES` | 52428800 | Bytes per workspace |
| `NECROMANCER_WORKSPACE_MAX_FILES` | 2000 | Files per workspace |
| `NECROMANCER_GLOBAL_STORAGE_BYTES` | 1073741824 | Total workspace storage |
| `NECROMANCER_MAX_WORKSPACES` | 100 | Concurrent workspaces |
| `NECROMANCER_MAX_REQUEST_BYTES` | 52428800 | Request body limit |
| `NECROMANCER_WORKSPACE_TTL_SECONDS` | 86400 public, off local | Workspace expiry (0 disables) |
| `NECROMANCER_LEASE_TIMEOUT_SECONDS` | 60 | Lock lease timeout |
| `NECROMANCER_CLEANUP_INTERVAL_SECONDS` | 900 | Cleanup period |
| `NECROMANCER_MAX_PATH_LENGTH` | 240 | Relative path length limit |
| `NECROMANCER_SESSION_MAX_PROJECTS` / `_WORKSPACES` / `_BYTES` | 5 / 3 / 104857600 | Per-session quotas |
| `NECROMANCER_RATE_LIMIT_UPLOADS` / `_AI` / `_EXPORTS` | 10 / 20 / 10 | Requests per hour per session |
| `CORS_ORIGINS` | `["http://localhost:5173"]` | JSON array of allowed origins |
| `DATABASE_PATH` | `data/projects.sqlite3` | SQLite file |
| `MAX_ARCHIVE_FILES`, `MAX_COMPRESSED_BYTES`, `MAX_UNCOMPRESSED_BYTES` | 1000, 10000000, 50000000 | Archive limits |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `OLLAMA_TIMEOUT_SECONDS`, `OLLAMA_CONTEXT_TOKENS`, `PLANNER_MAX_FINDINGS` | `http://localhost:11434`, `qwen2.5:3b`, 60, 4096, 20 | Optional planner AI |
| `APP_VERSION`, `LOG_LEVEL` | `0.1.0`, `info` | Version string and log level |

Required in public mode: `NECROMANCER_SESSION_SECRET`. All others are optional. `docs/DEPLOYMENT.md` also lists `NECROMANCER_FRONTEND_DIST`, `NECROMANCER_WORKERS` and `PORT` for the container.

## API endpoints

Generated from the application's OpenAPI document. State-changing requests need the session cookie and `X-CSRF-Token` (see `GET /api/session`).

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Health check |
| GET | `/api/session` | Get or create the session; returns the CSRF token and flags |
| GET | `/api/ai/availability` | Optional Ollama availability |
| GET | `/api/demo/analysis` | Demo repository analysis |
| POST | `/api/demo/resurrection` | Demo resurrection comparison |
| POST | `/api/demo/workshop` | Create the demo Workshop workspace |
| POST | `/api/projects` | Upload and analyse a project |
| GET | `/api/projects` | List the session's projects |
| DELETE | `/api/projects/{project_id}` | Delete a project |
| GET | `/api/projects/{project_id}/analysis` | Get the analysis |
| GET | `/api/projects/{project_id}/architecture` | Get the Software DNA graph |
| POST | `/api/projects/{project_id}/recovery-plan` | Create a recovery plan |
| GET | `/api/projects/{project_id}/recovery-plan` | Latest recovery plan |
| POST | `/api/projects/{project_id}/recovery-plan/{plan_id}/progress` | Update plan progress |
| POST | `/api/projects/{project_id}/versions` | Upload a new version |
| GET | `/api/projects/{project_id}/versions` | List versions |
| GET | `/api/projects/{original_id}/comparisons/{recovered_id}` | Compare two versions |
| GET | `/api/projects/{original_id}/comparisons/{recovered_id}/report` | Comparison report |
| POST | `/api/workshop/workspace` | Create a Workshop project from an upload |
| POST | `/api/workshop/projects/{project_id}/workspace` | Attach a workspace to a project |
| GET | `/api/workshop/projects/{project_id}` | Workshop state |
| GET | `/api/workshop/projects/{project_id}/files` | List workspace files |
| GET | `/api/workshop/projects/{project_id}/files/{path}` | Read a file |
| GET | `/api/workshop/projects/{project_id}/repairs` | List repairs |
| POST | `/api/workshop/projects/{project_id}/repairs/generate` | Generate deterministic repairs |
| POST | `/api/workshop/projects/{project_id}/repairs/regenerate-stale` | Regenerate stale repairs on request |
| GET | `/api/workshop/repairs/{repair_id}/diff` | Repair diff |
| POST | `/api/workshop/repairs/{repair_id}/accept` | Accept a repair |
| POST | `/api/workshop/repairs/{repair_id}/reject` | Reject a repair |
| POST | `/api/workshop/repairs/{repair_id}/rollback` | Roll back an accepted repair |
| POST | `/api/workshop/projects/{project_id}/reanalyze` | Reanalyse the working copy |
| GET | `/api/workshop/projects/{project_id}/report` | Verified report |
| GET | `/api/workshop/projects/{project_id}/export` | Download the repaired ZIP |

Errors use the body `{"detail": "<message>", "code": "<code>"}`.

## License

MIT. See [LICENSE](LICENSE).
