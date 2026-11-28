# CodeNecromancer

> Bringing Dead Code Back to Life

AI-powered platform for diagnosing, understanding and modernizing abandoned Python codebases.

---

## Prerequisites

- Python 3.15.2
- Node.js v26.13.1
- Git

---

## Project Structure

```
code-necromancer/
├── backend/      # FastAPI backend
├── frontend/     # React/TypeScript/Vite frontend
├── .kiro/        # Kiro spec and steering documents
├── README.md
├── LICENSE
└── .gitignore
```

---

## Backend Setup

```bat
cd backend
python -m venv .venv
.venv\Scripts\activate.bat        # Windows cmd
# or: .venv\Scripts\Activate.ps1  # Windows PowerShell
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Backend runs at http://localhost:8000

---

## Frontend Setup

```bat
cd frontend
npm.cmd install       # use npm.cmd on Windows if PowerShell blocks npm
npm.cmd run dev
```

Frontend runs at http://localhost:5173

> **Windows PowerShell note:** If `npm` is blocked by PowerShell (`npm.ps1 cannot be loaded`), use `npm.cmd` instead. Do not modify system execution policies.

---

## Running Both Services

Start the backend first, then the frontend in a separate terminal.

---

## Available npm Scripts

| Command | Description |
|---|---|
| `npm.cmd run dev` | Start dev server |
| `npm.cmd run build` | Production build |
| `npm.cmd run preview` | Preview production build |
| `npm.cmd run lint` | Run ESLint |

---

## Environment Variables

- **Backend:** copy `backend/.env.example` to `backend/.env` and edit
- **Frontend:** copy `frontend/.env.example` to `frontend/.env.local` and edit

---

## Production Deployment

The frontend `dist/` output requires a SPA fallback rule so direct navigation to `/dashboard` and refreshes work. Example Nginx config:

```nginx
server {
    root /path/to/dist;
    index index.html;

    location / {
        try_files $uri $uri/ /index.html;
    }

    # Security headers
    add_header Content-Security-Policy "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "DENY" always;
}
```

---

## Manual Browser Verification Checklist (Phase 1)

- [ ] http://localhost:5173/ loads without console errors
- [ ] "Go to Dashboard" CTA navigates to /dashboard without full page reload
- [ ] Browser back/forward buttons work between / and /dashboard
- [ ] Sidebar visible at ≥768px; hamburger toggle visible at <768px
- [ ] With backend running: /dashboard shows backend status (e.g. "Backend: ok · v0.1.0") and empty state
- [ ] With backend stopped: /dashboard shows error state with startup instructions
- [ ] No fabricated metrics or placeholder results appear anywhere

---

## Status

**Phase 1**

- ✅ Project scaffold
- ✅ FastAPI backend with health endpoint
- ✅ React/TypeScript/Vite/Tailwind frontend
- ✅ Frontend-to-backend communication via Vite proxy
- ✅ Responsive layout with sidebar navigation
- 🔜 Repository import and analysis (Phase 2)
- 🔜 AI-powered recovery recommendations (Phase 2+)
- 🔜 Architecture visualization (Phase 2+)

---

## License

MIT — see [LICENSE](LICENSE).
