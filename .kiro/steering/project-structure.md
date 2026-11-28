# Project Structure

## Directory Layout

```
code-necromancer/
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py          # FastAPI app, middleware, exception handler
│   │   ├── config.py        # pydantic-settings Settings
│   │   └── routers/
│   │       ├── __init__.py
│   │       └── health.py    # GET /api/health
│   ├── tests/
│   │   ├── __init__.py
│   │   ├── conftest.py      # TestClient fixture
│   │   └── test_health.py
│   ├── .env.example
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/
│   │   │   └── client.ts    # apiFetch, HealthResponse, FetchState
│   │   ├── components/
│   │   │   ├── layout/
│   │   │   │   ├── Layout.tsx
│   │   │   │   └── Sidebar.tsx
│   │   │   └── ui/
│   │   │       ├── LoadingState.tsx
│   │   │       ├── EmptyState.tsx
│   │   │       └── ErrorState.tsx
│   │   ├── pages/
│   │   │   ├── LandingPage.tsx
│   │   │   └── DashboardPage.tsx
│   │   ├── App.tsx
│   │   ├── main.tsx
│   │   └── index.css
│   ├── .env.example
│   ├── index.html
│   ├── package.json
│   ├── tsconfig.json
│   └── vite.config.ts
├── .kiro/
│   ├── specs/code-necromancer-phase1/
│   └── steering/
├── .gitignore
├── LICENSE
├── README.md
└── KIRO_USAGE.md
```

## Naming Conventions

- **Files:** `kebab-case` for config, `PascalCase.tsx` for React components
- **Components:** `PascalCase`
- **Utilities/hooks:** `camelCase`
- **CSS variables:** `--color-*` prefix (defined in `index.css`)
