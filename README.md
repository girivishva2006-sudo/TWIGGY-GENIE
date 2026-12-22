# TWIGGY-GENIE

Phase 2 provides FastAPI authentication, profiles, delivery addresses and a blank React/TypeScript/Vite scaffold.
Run these PowerShell commands from the repository root with Python 3.12:

```powershell
# Only if the virtual environment does not already exist:
py -3.12 -m venv venv

.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe -m pytest -q backend/tests
.\venv\Scripts\python.exe -m alembic upgrade head --sql
```

Tests migrate a fresh in-memory SQLite database. The SQL preview above is offline;
neither command needs Neon credentials.

## Configuration and migrations

Copy [.env.example](.env.example) to `.env` only if missing. Set DATABASE_URL to
your PostgreSQL connection string (Neon pooled endpoint with TLS for the app).
For a pooled URL set MIGRATION_DATABASE_URL to the direct URL for the **same**
database and branch, with TLS. Keep credentials out of Git and shell history.
Set JWT_SECRET once per environment; keep it stable across workers. To populate
the blank placeholder in a fresh copy without printing a key:

```powershell
.\venv\Scripts\python.exe -c "from pathlib import Path; import secrets; p=Path('.env'); s=p.read_bytes(); assert b'JWT_SECRET=' in s.splitlines(); p.write_bytes(s.replace(b'JWT_SECRET=', b'JWT_SECRET='+secrets.token_urlsafe(48).encode(), 1))"
```

TOKEN_MINUTES defaults to 60. Rotating the key invalidates existing tokens.
Only after confirming the target and obtaining migration approval, run:

```powershell
.\venv\Scripts\python.exe -m alembic upgrade head
```

Start the API with `.\venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload`.
[GET /health](http://127.0.0.1:8000/health) checks liveness, not database readiness.

## Authentication

Use [Swagger UI](http://127.0.0.1:8000/docs). POST JSON to `/api/auth/signup`
with name, email, password (8-256 characters), city and diet. Log in at
`POST /api/auth/login` with email and password. Both return a token. Paste its
value into Authorize, or send `Authorization: Bearer <token>` over HTTPS.

- Public `POST /api/eval/token` accepts e.g.
  `{"diet":"veg","allergens":["peanut"],"city":"Bangalore","budget":500}`.
  Each call creates a new credential-free account and returns only `{"token":"..."}`.
- GET `/api/auth/me` or `/api/profile`; PATCH `/api/profile` with changed fields only.
  Diet: veg, jain, eggetarian or nonveg. Optional allergens: peanut, tree_nut,
  dairy, gluten, soy, egg, shellfish. Optional budget is positive whole INR;
  null clears it.
- GET or POST `/api/addresses` (address, city, optional latitude and longitude).
  PATCH or DELETE `/api/addresses/{address_id}` using an ID from your list.

Optional frontend check (Node.js 22.12+ and npm):

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend run dev
```

The page is intentionally blank. See [architecture](ARCHITECTURE.md) for future responsibilities.
