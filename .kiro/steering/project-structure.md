# Project Structure

## Directory Layout

```
code-necromancer/
├── backend/
│   ├── app/
│   │   ├── main.py                 # App, middleware (size limit, CSRF, headers, CORS), startup validation, SPA serving
│   │   ├── config.py               # pydantic-settings Settings (NECROMANCER_* for Workshop)
│   │   ├── analysis.py, architecture.py, archive.py, comparison.py
│   │   ├── planner.py, providers.py, resurrection_reports.py, storage.py   # Phases 2-3
│   │   ├── sessions.py             # Anonymous sessions, cookies, CSRF, quotas, rate limits
│   │   ├── ownership.py            # Per-session ownership, uniform 404
│   │   ├── workspace.py            # Workspaces, resolve_path, leases, journal, atomic writes
│   │   ├── export.py               # Deterministic ZIP export of the working copy
│   │   ├── demo_workshop.py        # Guided demo workspace
│   │   ├── repairs/                # models, deterministic, engine, diff, validator, store
│   │   └── routers/                # health, projects, recovery, resurrection, session,
│   │                               # workshop, workshop_diff, workshop_verify
│   ├── demo/                       # Demo repository used by the guided demo
│   ├── tests/                      # pytest + Hypothesis (see testing.md)
│   ├── .env.example
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/client.ts           # apiFetch, session and CSRF handling, typed API calls
│   │   ├── components/
│   │   │   ├── layout/             # Layout, Sidebar
│   │   │   ├── ui/                 # LoadingState, EmptyState, ErrorState
│   │   │   ├── analysis/           # AnalysisDashboard, UploadPanel
│   │   │   ├── architecture/       # ModuleGraph
│   │   │   └── workshop/           # FileExplorer, RepairList, DiffViewer, ChangeHistory,
│   │   │                           # ValidationBadges, RiskBadge, VerifiedPanel, GuidedDemoFlow,
│   │   │                           # ProjectSelector, ReimportRequiredBanner,
│   │   │                           # ConfirmBehaviourImpactDialog, pythonHighlight.ts, repairRules.ts
│   │   ├── pages/                  # LandingPage, DashboardPage, RecoveryPage, SoftwareDNAPage,
│   │   │                           # VerifiedResurrectionPage, WorkshopPage
│   │   ├── App.tsx                 # Routes: /, /dashboard, /recovery, /architecture, /resurrection, /workshop
│   │   ├── main.tsx
│   │   └── index.css
│   ├── .env.example
│   ├── package.json
│   └── vite.config.ts
├── docs/DEPLOYMENT.md              # Render and Docker deployment, env table, limitations
├── Dockerfile                      # Node build stage + python:3.15-slim runtime, one worker
├── render.yaml                     # Render Blueprint
├── .kiro/
│   ├── specs/code-necromancer-phase1/
│   ├── specs/resurrection-workshop/   # requirements.md, design.md, tasks.md
│   ├── steering/
│   └── hooks/                      # Agent hooks (PostFileSave)
├── README.md
├── KIRO_USAGE.md
├── LICENSE
└── .gitignore
```

`ai_repairs.py` appears in the design but does not exist (Milestone 7 skipped). The `data/` directory (SQLite database, workspaces) is created at runtime and is git-ignored.

## Naming Conventions

- **Files:** `kebab-case` for config, `PascalCase.tsx` for React components, `snake_case.py` for Python modules
- **Components:** `PascalCase`
- **Utilities/hooks:** `camelCase`
- **CSS variables:** `--color-*` prefix (defined in `index.css`)
