# Technology Stack

## Runtime Versions (verified)

| Tool | Version | Notes |
|---|---|---|
| Python | 3.15.2 | Installed as default `python` |
| Node.js | v26.13.1 | Installed as default `node` (`C:\Program Files\nodejs`) |
| npm | bundled with Node.js | Use `npm.cmd` on Windows if PowerShell blocks |

## Backend Dependencies (pinned in `backend/requirements.txt`)

| Package | Version | Purpose |
|---|---|---|
| fastapi | 0.165.0 | Web framework |
| uvicorn[standard] | 0.54.0 | ASGI server |
| pydantic | 2.14.4 | Data validation (v2 only) |
| pydantic-settings | 2.16.3 | Config from env vars / .env files |
| httpx | 0.28.1 | FastAPI TestClient and the Ollama provider |
| pytest | 9.2.0 | Test runner |
| hypothesis | 6.170.0 | Property-based testing |

**No new pip packages were added in Phase 4A (Resurrection Workshop).** Diffing uses `difflib`, ZIP export uses `zipfile`, session tokens use `secrets`/`hmac`/`hashlib`, and storage uses `sqlite3`, all from the standard library.

## Backend Modules Added in Phase 4A

`sessions.py`, `ownership.py`, `workspace.py`, `export.py`, `demo_workshop.py`, the `repairs/` package (`models`, `deterministic`, `engine`, `diff`, `validator`, `store`) and routers `session.py`, `workshop.py`, `workshop_diff.py`, `workshop_verify.py`. Settings use the `NECROMANCER_` prefix (see `backend/.env.example`). `ai_repairs.py` is specified in the design but **not implemented** (Milestone 7 skipped).

## Frontend Dependencies (`frontend/package.json`)

| Package | Version range | Purpose |
|---|---|---|
| react, react-dom | ^19.3.1 | UI framework |
| react-router-dom | ^7.18.7 | Client-side routing |
| @fontsource/inter, @fontsource/jetbrains-mono | ^5.3.0 | Locally bundled fonts |
| vite | ^8.4.0 | Build tool and dev server |
| @vitejs/plugin-react | ^6.3.0 | React plugin |
| tailwindcss, @tailwindcss/vite | ^4.3.5 | Tailwind CSS v4 (CSS-first config) |
| typescript | ~7.0.2 | Strict mode |
| oxlint | ^1.94.0 | Linter (`npm.cmd run lint`) |

No syntax-highlighting or diff library was added. Python highlighting is a small hand-rolled tokenizer in `frontend/src/components/workshop/pythonHighlight.ts`.

## Measured Bundle Size (final build, 2026-12-04)

| Asset | Raw | Gzip |
|---|---|---|
| JavaScript | 385.91 kB | 114.31 kB |
| CSS | 49.70 kB | 17.31 kB |

These figures come from `npm.cmd run build` after the guided demo loop change. Later UI changes can move them; re-measure with `npm.cmd run build` before quoting them.

## Packaging

`Dockerfile` (two stages: Node 26 build, `python:3.15-slim` runtime, one uvicorn worker) and `render.yaml` at the repo root. See `docs/DEPLOYMENT.md`. The image has not been built in this environment.

## Windows Notes

- Use `backend\.venv\Scripts\activate.bat` (cmd) or `backend\.venv\Scripts\Activate.ps1` (PowerShell) to activate the venv.
- Use `npm.cmd` instead of `npm` if PowerShell blocks npm scripts. Do not modify system execution policies.
- Path separators: use `\` in Windows commands, `/` in code and config files.
