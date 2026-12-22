# TWIGGY-GENIE

Phase 1 provides a FastAPI liveness endpoint and a blank React/TypeScript/Vite scaffold.
Run these PowerShell commands from the repository root with Python 3.12:

```powershell
# Only if the virtual environment does not already exist:
py -3.12 -m venv venv

.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe -m pytest -q backend/tests
.\venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload
```

[GET /health](http://127.0.0.1:8000/health) returns HTTP 200 and `{"status":"ok"}`.
No running PostgreSQL instance is needed. To override defaults, copy [.env.example](.env.example)
to `.env` in the repository root or set environment variables directly.

Optional frontend check (Node.js 22.12+ and npm):

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend run dev
```

The page is intentionally blank. See [architecture](ARCHITECTURE.md) for future responsibilities.
