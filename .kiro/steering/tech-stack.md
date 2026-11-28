# Technology Stack

## Runtime Versions (Phase 1, verified)

| Tool | Version | Notes |
|---|---|---|
| Python | 3.15.2 | Installed as default `python` |
| Node.js | v26.13.1 | Installed as default `node` |
| npm | bundled with Node.js | Use `npm.cmd` on Windows if PowerShell blocks |

## Backend Dependencies (pinned)

| Package | Version | Purpose |
|---|---|---|
| fastapi | 0.165.0 | Web framework |
| uvicorn[standard] | 0.54.0 | ASGI server |
| pydantic | 2.14.4 | Data validation (v2 only — v1 not compatible with Python 3.15) |
| pydantic-settings | 2.16.3 | Config from env vars / .env files |
| httpx | 0.28.1 | Required by FastAPI TestClient |
| pytest | 9.2.0 | Test runner |
| hypothesis | 6.170.0 | Property-based testing (Phase 2+) |

## Frontend Dependencies

| Package | Purpose |
|---|---|
| React 19 + TypeScript 7 | UI framework |
| Vite 8 | Build tool and dev server |
| Tailwind CSS v4 | Utility-first CSS (CSS-first config via `@tailwindcss/vite`) |
| react-router-dom v7 | Client-side routing |
| @fontsource/inter | Inter font, locally bundled |
| @fontsource/jetbrains-mono | JetBrains Mono font, locally bundled |

## Windows Notes

- Use `backend\.venv\Scripts\activate.bat` (cmd) or `backend\.venv\Scripts\Activate.ps1` (PowerShell) to activate the venv.
- Use `npm.cmd` instead of `npm` if PowerShell blocks npm scripts. Do not modify system execution policies.
- Path separators: use `\` in Windows commands, `/` in code and config files.
