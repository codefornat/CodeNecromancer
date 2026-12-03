# Baseline Results (Task 1.1)

Run date/time: 2026-12-03, 04:38:59 to 04:39:14 (+02:00, machine clock). Branch: `master`. HEAD: `043f322 feat: Phase 1 scaffold` (only commit).

## Commands executed

Git (read-only): `git branch --show-current`, `git log --oneline -n 5`, `git status`, `git status --short --untracked-files=all`, `git ls-files`, `git diff --cached --name-only`, `git check-ignore -v backend/data/projects.sqlite3 backend/.venv node_modules frontend/node_modules`.

Regression (from repo root; PATH prefixed with `C:\Program Files\nodejs`; run through a temp script that logs `$LASTEXITCODE`):
- `backend\.venv\Scripts\python.exe -m pytest backend/tests -q`
- in `frontend`: `npm.cmd run build`
- in `frontend`: `npm.cmd run lint`

## Git state

### Staged
None.

### Unstaged (tracked, modified: 12)
- `.kiro/specs/code-necromancer-phase1/tasks.md`
- `.kiro/specs/code-necromancer-phase1/tasks.meta.json`
- `backend/.env.example`, `backend/app/config.py`, `backend/app/main.py`
- `frontend/src/App.tsx`, `frontend/src/api/client.ts`, `frontend/src/components/layout/Layout.tsx`, `frontend/src/components/layout/Sidebar.tsx`, `frontend/src/index.css`, `frontend/src/pages/DashboardPage.tsx`, `frontend/src/pages/LandingPage.tsx`

### Untracked (with `--untracked-files=all`)
- Spec: `.kiro/specs/resurrection-workshop/` (`.config.kiro`, `_secA.md`, `_secB.md`, `design.md`, `requirements.md`, `tasks.md`, `tasks.meta.json`)
- Backend docs: `backend/PHASE2A.md`, `PHASE3A.md`, `PHASE3B.md`, `PHASE3C.md`
- Backend source: `backend/app/{analysis,architecture,archive,comparison,planner,providers,resurrection_reports,storage}.py`, `backend/app/routers/{projects,recovery,resurrection}.py`
- Backend tests/config: `backend/pytest.ini`, `backend/tests/{test_architecture,test_phase2a,test_recovery,test_resurrection}.py`
- Backend demo: `backend/demo/flawed_project/**` (9 files), `backend/demo/resurrection/**` (12 files)
- Frontend: `frontend/src/components/analysis/{AnalysisDashboard,UploadPanel}.tsx`, `frontend/src/components/architecture/ModuleGraph.tsx`, `frontend/src/{dashboard,dna,resurrection}.css`, `frontend/src/pages/{RecoveryPage,SoftwareDNAPage,VerifiedResurrectionPage}.tsx`
- Root: `package.json`, `package-lock.json`, `pytest_output.txt`
- Data: `backend/data/projects.sqlite3`

### Flagged items
- **TRACKED sensitive/generated files: none.** `git ls-files` (47 paths) has no `.env*` other than `backend/.env.example` and `frontend/.env.example`, no keys/credentials, no `*.db`/`*.sqlite*`, no `backend/data/`, `.venv`, `node_modules`, `__pycache__`, `.pytest_cache`, `dist/`, `pytest_output.txt`, root `package.json` or `package-lock.json`.
- **UNTRACKED and NOT ignored (would be picked up by a broad add):**
  - `backend/data/projects.sqlite3`: SQLite database with local project data. Not ignored by current `.gitignore`. Handled in task 1.2.
  - `pytest_output.txt` (repo root): generated test output. Not ignored.
  - `package.json` and `package-lock.json` (repo root): `package.json` contains only `{"dependencies": {"react-router-dom": "^7.18.7"}}`. The real frontend manifest is `frontend/package.json`, so this looks accidental (a stray `npm install` at the root), not intentional. Not deleted. User decision needed.
  - `.kiro/specs/resurrection-workshop/_secA.md`, `_secB.md`: scratch files that task 1.3 says not to stage.
- Ignored as expected (`git check-ignore -v`): `backend/.venv` (`.gitignore:5`), `node_modules` (`.gitignore:2`), `frontend/node_modules` (`frontend/.gitignore:10`). `__pycache__`, `.pytest_cache` and `dist/` do not appear in untracked output, so they are ignored somewhere.
- Note: the root `.gitignore` has no rule for `backend/data/` or `pytest_output.txt`.

## Regression results

### pytest
Command: `backend\.venv\Scripts\python.exe -m pytest backend/tests -q` (works from repo root).
```
........................................................                 [100%]
============================== warnings summary ===============================
backend\.venv\Lib\site-packages\fastapi\testclient.py:1
  ...StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
56 passed, 1 warning in 3.28s
```
Exit code: **0** (56 passed, 0 failed).

### Frontend build (`npm.cmd run build` = `tsc -b && vite build`)
`vite v8.4.0`, 39 modules transformed, `dist/assets/index-ELhLPV5h.js` 327.83 kB (gzip 99.55 kB), `dist/assets/index-DqM1kfmd.css` 46.66 kB, `built in 1.37s`.
Exit code: **0**.

### Frontend lint (`npm.cmd run lint` = `oxlint`)
No diagnostics printed.
Exit code: **0**.

## Stop conditions
- Backend test failure: no.
- Build failure: no.
- Lint failure: no.
- Sensitive/generated file tracked: no.

Items for the user before task 1.3: the stray root `package.json`, `package-lock.json` and `pytest_output.txt`, and the untracked `backend/data/projects.sqlite3` (task 1.2 should ignore it).

## Task 1.2 results

Edited `.gitignore` (appended rules: `.env.*`, `!.env.example`, `*.pem`, `*.key`, `credentials*`, `secrets*`, `*.db`, `*.sqlite`, `*.sqlite3`, `*.sqlite-wal`, `*.sqlite-shm`, `backend/data/`, `.pytest_cache/`, `pytest_output.txt`) and `backend/.env.example` (commented Milestone 2 placeholders only). Existing entries are unchanged.

Command: `git check-ignore -v backend/data/projects.sqlite3 backend/data/workspaces/x backend/.venv pytest_output.txt backend/.env frontend/.env.local` (exit 0)

```
.gitignore:53:backend/data/	backend/data/projects.sqlite3
.gitignore:53:backend/data/	backend/data/workspaces/x
.gitignore:5:.venv/	backend/.venv
.gitignore:57:pytest_output.txt	pytest_output.txt
.gitignore:16:.env	backend/.env
frontend/.gitignore:13:*.local	frontend/.env.local
```

Command: `git check-ignore -v .kiro/specs/resurrection-workshop/tasks.md .kiro/steering/security.md` -> no output, exit 1.

Command: `git check-ignore backend/.env.example frontend/.env.example` -> no output, exit 1. (With `-v`, git also prints the `!.env.example` negation rule `.gitignore:36`, which means the files are re-included, not ignored.)

`git status --short --untracked-files=all` filtered for `sqlite|pytest_output`: no lines. `backend/data/projects.sqlite3` and `pytest_output.txt` no longer appear as untracked. `.gitignore` and `backend/.env.example` show as modified (` M`).

`git diff --numstat` against HEAD: `.gitignore` 25 added, 0 removed; `backend/.env.example` 26 added, 0 removed. The `.env.example` total includes uncommitted changes made before this task; Task 1.2 added 10 lines to it.

## Task 1.3 results

The baseline commit `chore: Phase 4A baseline` was created by task 1.3. Before committing, `git ls-files` and `git diff --stat` were re-checked and showed no tracked secrets, databases, virtual environments or `node_modules`. Only explicitly named source, docs, tests, spec and config paths were staged. Not staged: root `package.json` and `package-lock.json` (awaiting a user decision), `_secA.md`, `_secB.md`, `node_modules`, `backend/data/` and `pytest_output.txt`. The commit hash is not recorded here, to keep the tree clean.
