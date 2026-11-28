---
title: Agent Handoff & Next Steps
tags:
  - operations
  - overview
aliases:
  - Handoff
  - Caveats
  - Next Steps
---

# Agent Handoff & Next Steps

Back to [[Home]] | Related: [[Local Development & Testing]], [[System Architecture]], [[Project Vision & Roles]]

Read these caveats before modifying database schemas, deploying, or adding new features.

---

## Critical Operational Caveats

> [!warning] No Alembic Migrations Configured Yet
> `api/app/db.py` initializes tables via `SQLModel.metadata.create_all(engine)` during FastAPI `lifespan` startup.
> - `create_all` **creates newly added tables** (e.g., `requests`) automatically.
> - `create_all` **does NOT alter existing tables** if columns are added or changed on an existing `pgdata` Docker volume.
>
> During local development after modifying columns on an existing table, reset the volume:
> ```bash
> docker compose down -v && docker compose up -d --build
> ```

> [!tip] Static Frontend Lives in `api/app/static/`
> `api/app/main.py` mounts `api/app/static/` (`index.html`, `dashboard.html`, `api.js`, `style.css`) at `/` after all API routers.
> Whenever you add new backend endpoints (such as the `requests` workflow), verify whether `dashboard.html` and `api.js` should also expose UI controls for them.

> [!info] Windows Sandbox / ConPTY Note
> When running local Python checks on Windows inside restricted environments, `SQLite` shared in-memory URIs (`mode=memory&cache=shared`) can lock across FastAPI sessions; prefer a file-backed temporary SQLite path for `TestClient` runs.

---

## Recommended Next Steps

1. **Manager Request Review UI (`api/app/static/dashboard.html`):**
   - Display pending employee brand change requests from `GET /api/v1/admin/requests` (`employee_name`, `label`, `new_value`, `created_at`) with **Approve** (`POST /api/v1/admin/requests/{id}/approve`) and **Reject** (`POST /api/v1/admin/requests/{id}/reject`) buttons.
   - Ensure `dashboard.html` also edits/displays the newer `company_brands` fields (`name`, `story`, `target_customers`, `values`).
2. **MCP Server Integration (Done — see [[MCP Server]]):**
   - Implemented in `mcp_server/` (`get_brand_context`, `get_brand_guidelines`, `propose_brand_change`, `list_my_change_requests`), supporting both local `stdio` and containerized `streamable-http` (`:8001`).
3. **Database Migrations:**
   - Introduce **Alembic** once production or persistent staging data must be preserved across schema changes.
