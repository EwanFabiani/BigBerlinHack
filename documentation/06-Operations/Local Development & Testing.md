---
title: Local Development & Testing
tags:
  - operations
aliases:
  - Running Locally
  - Testing
---

# Local Development & Testing

Back to [[Home]] | Related: [[System Architecture]], [[Agent Handoff & Next Steps]]

---

## 1. Running with Docker Compose

Ensure **Docker Desktop** is running, then initialize `.env` and start the containers:

```bash
cp .env.example .env
docker compose up -d --build
```

- **Web Frontend & API:** `http://localhost:8000`
- **Swagger UI:** `http://localhost:8000/docs`
- **Health Check:** `http://localhost:8000/health`
- **PostgreSQL:** `localhost:5432` (credentials configured in `.env`)

Because `./api:/app` is bind-mounted with `uvicorn --reload`, edits inside `api/app/` reload automatically.

---

## 2. Live HTTP Smoke Test (`scripts/smoke_test.py`)

With the API running on `http://localhost:8000` (override via `API_BASE_URL`), run:

```bash
python scripts/smoke_test.py
```

The smoke test verifies 13 end-to-end scenarios:
1. Health check (`GET /health`)
2. Company registration (`201`) & duplicate `409 Conflict`
3. Login (`200`, `expires_in=86400`)
4. Profile fetch (`GET /api/v1/auth/me`)
5. Brand `404` before setup, then `PUT` & `GET /api/v1/admin/brand`
6. Creating and listing 2 company logos
7. Minting an employee token (`brnd_emp_...`)
8. Cross-scheme `401` isolation (employee token rejected on admin routes; admin JWT rejected on employee routes)
9. Employee reads (`/brand`, `/logos`, `/logos?q=dark`, `/context`)
10. `last_used_at` tracking on `GET /api/v1/admin/employees`
11. Employee submitting change requests (`POST /api/v1/employee/requests`, invalid label `422`, label normalization `"target customers"` → `"target_customers"`) and manager listing `GET /api/v1/admin/requests`
12. Cross-tenant `404` isolation using a second registered company
13. Manager approving request #1 (updates brand & deletes request), rejecting request #2 (deletes request without altering brand), deleting a logo, and revoking the employee token (`401` afterward)

---

## 3. In-Process Testing Without Docker (`SQLite`)

`api/app/db.py` checks `settings.database_url.startswith("sqlite")` and automatically supplies `connect_args={"check_same_thread": False}`. This allows running `fastapi.testclient.TestClient(app)` directly in Python against a temporary SQLite file when Docker Desktop is unavailable.
