---
title: System Architecture
tags:
  - architecture
aliases:
  - Architecture
  - Docker Compose Topology
---

# System Architecture

Back to [[Home]] | Related: [[Repository Structure]], [[Authentication & Tenant Isolation]]

The system runs as a three-container **Docker Compose** stack (`db` + `api` + `mcp`) with an embedded static web frontend served directly from FastAPI.

```mermaid
flowchart LR
    Admin["Company Admin / Browser"] -->|"Static UI (/) & JWT Bearer"| API["FastAPI Container (:8000)"]
    Emp["Employee / MCP Client"] -->|"MCP (stdio or :8001)"| MCP["MCP Server Container (:8001)"]
    MCP -->|"Bearer brnd_emp_... -> /api/v1/employee/*"| API
    API -->|"psycopg3 (db:5432)"| DB[("PostgreSQL 16 (:5432)")]
    DB --- Vol[("pgdata volume")]
```

---

## Container Topology (`docker-compose.yml`)

| Service | Image / Build | Port | Purpose |
| :--- | :--- | :--- | :--- |
| `db` | `postgres:16-alpine` | `5432:5432` | Persistent relational storage (`pgdata:/var/lib/postgresql/data`) with `pg_isready` healthcheck every `3s`. |
| `api` | `./api/Dockerfile` (`python:3.12-slim`) | `8000:8000` | FastAPI + Uvicorn with `./api:/app` bind mount and `--reload` hot reloading; waits on `db: service_healthy`. |
| `mcp` | `./mcp_server/Dockerfile` (`python:3.12-slim`) | `8001:8001` | 4-tool `FastMCP` server (`streamable-http`), calling `http://api:8000` (`[[MCP Server]]`). |

---

## FastAPI Application Lifecycle (`api/app/main.py`)

1. **Lifespan Startup:** Calls `init_db()` (`SQLModel.metadata.create_all(engine)` followed by `_migrate_existing_tables()` for idempotent PostgreSQL `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` migrations). See [[Agent Handoff & Next Steps]].
2. **CORS Middleware:** Configured with dev-friendly `allow_origins=["*"]`, `allow_methods=["*"]`, `allow_headers=["*"]` so the frontend works even when opened from a separate origin.
3. **Health, Onboarding & Routers:**
   - `GET /health` executes `SELECT 1` to verify PostgreSQL connectivity.
   - `GET /skills/BRAND.md` serves the templated Markdown agent bootstrapper (`api/app/onboarding.py`).
   - Registers `auth_router` (`/api/v1/auth`), `admin_router` (`/api/v1/admin`), and `employee_router` (`/api/v1/employee`).
4. **Static Frontend Mount:** `StaticFiles(directory=Path(__file__).parent / "static", html=True)` is mounted at `/` **last** so API routes, `/health`, and `/skills/BRAND.md` always take precedence over static files (`[[Web Frontend]]`).

---

## Environment Configuration (`api/app/config.py`)

Loaded via `pydantic-settings` (`BaseSettings`) from `.env` and cached via `@lru_cache` (`get_settings()`):

| Variable | Default / Example | Description |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql+psycopg://brand_user:...@db:5432/brand_db` | SQLAlchemy connection string (also supports `sqlite:///...` for local tests). |
| `JWT_SECRET_KEY` | 64-char hex string in `.env` | Symmetric signing key for Company Admin JWTs. |
| `JWT_ALGORITHM` | `HS256` | JWT signing algorithm. |
| `JWT_EXPIRE_SECONDS` | `86400` | Admin JWT lifetime in seconds (24 hours). |
