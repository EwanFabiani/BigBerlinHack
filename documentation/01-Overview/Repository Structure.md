---
title: Repository Structure
tags:
  - overview
  - architecture
aliases:
  - Repo Structure
  - Directory Structure
---

# Repository Structure

Back to [[Home]] | Related: [[System Architecture]]

```text
BerlinHackathon/
├── .env.example              # Template environment variables
├── .env                      # Local dev environment variables (gitignored)
├── .gitignore
├── docker-compose.yml        # Orchestrates db (postgres:16-alpine) + api (FastAPI)
├── API_DOCS.md               # Concise flat HTTP reference
├── README.md                 # Repo quick-start
├── documentation/            # Obsidian documentation vault (you are here)
│   ├── .obsidian/            # Vault configuration & Graph View color groups
│   ├── Home.md               # Vault Map of Content
│   ├── 01-Overview/
│   ├── 02-Architecture/
│   ├── 03-Database/
│   ├── 04-API-Reference/
│   ├── 05-Workflows/
│   └── 06-Operations/
├── scripts/
│   └── smoke_test.py         # Live HTTP end-to-end smoke test against :8000
├── mcp_server/               # 4-tool Employee MCP server (FastMCP)
│   ├── Dockerfile            # Python 3.12-slim container image (:8001)
│   ├── requirements.txt      # mcp SDK + httpx
│   ├── __init__.py
│   ├── client.py             # Async HTTP wrapper for /api/v1/employee/*
│   └── server.py             # FastMCP server (stdio & streamable-http)
└── api/
    ├── Dockerfile            # Python 3.12-slim container image
    ├── requirements.txt      # Pinned Python dependencies
    └── app/
        ├── __init__.py
        ├── config.py         # pydantic-settings config (DATABASE_URL, JWT_*)
        ├── db.py             # SQLModel engine, init_db(), get_session()
        ├── models.py         # 6 SQLModel PostgreSQL tables
        ├── schemas.py        # Pydantic v2 request/response models & validators
        ├── auth.py           # Argon2id hashing, Admin JWT & SHA-256 employee token auth
        ├── onboarding.py     # /skills/BRAND.md template & employee one-shot invite builder
        ├── main.py           # FastAPI app, lifespan init_db(), CORS, /health, /skills/BRAND.md, static mount
        ├── routers/
        │   ├── __init__.py
        │   ├── auth.py       # /api/v1/auth/* (register, login, me)
        │   ├── admin.py      # /api/v1/admin/* (brand, logos, employees, requests)
        │   └── employee.py   # /api/v1/employee/* (brand, logos, context, requests)
        └── static/           # Frontend landing page & dashboard mounted at "/"
            ├── api.js
            ├── dashboard.html
            ├── index.html
            └── style.css
```

---

## Module Responsibilities

| File | Responsibility |
| :--- | :--- |
| `api/app/config.py` | `Settings` (`BaseSettings`) loaded from `.env` with `@lru_cache` `get_settings()`. Holds `database_url`, `jwt_secret_key`, `jwt_algorithm` (`HS256`), and `jwt_expire_seconds` (`86400`). |
| `api/app/db.py` | Builds SQLModel `engine` (`pool_pre_ping=True`; adds `check_same_thread=False` for `sqlite` test URLs). Exposes `init_db()` (calls `create_all` + `_migrate_existing_tables()`) and `get_session()`. |
| `api/app/models.py` | Defines the 6 SQLModel tables (`[[Database Overview & ERD]]`). |
| `api/app/schemas.py` | Pydantic v2 validation, email lowercasing, `http`/`https` URL checking, `UTCDatetime` `Z` formatting, partial brand patch (`BrandPatchRequest`), and change request validators. |
| `api/app/auth.py` | Argon2id password hashing, JWT encoding/decoding (`CurrentCompany`), and SHA-256 employee token verification + `last_used_at` tracking (`CurrentEmployee`). See [[Authentication & Tenant Isolation]]. |
| `api/app/onboarding.py` | Renders `GET /skills/BRAND.md` and builds per-employee `onboarding_prompt` / `onboarding_message` invites. |
| `api/app/main.py` | Initializes DB in `lifespan`, registers CORS, exposes `/health` and `/skills/BRAND.md`, attaches all 3 routers, and mounts `api/app/static` at `/`. |
| `api/app/routers/auth.py` | Company registration, login, and `/me` (`[[Auth Endpoints]]`). |
| `api/app/routers/admin.py` | Brand upsert/patch/read, logo CRUD, employee token lifecycle, and change request approval/rejection. |
| `api/app/routers/employee.py` | Brand/logo/context reads and brand change request submission (`[[Employee Endpoints]]`). |
| `api/app/static/` | Static HTML/CSS/JS frontend (`index.html`, `dashboard.html`, `api.js`, `style.css` — see [[Web Frontend]]). |
| `mcp_server/client.py` | Async `BrandApiClient` calling `/api/v1/employee/*` with `Bearer brnd_emp_...`. |
| `mcp_server/server.py` | `FastMCP` entrypoint registering strictly 4 tools (`[[MCP Server]]`). |
