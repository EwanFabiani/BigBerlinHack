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

> [!warning] Idempotent Startup Migrations (No Alembic Yet)
> `api/app/db.py` initializes tables via `SQLModel.metadata.create_all(engine)` followed by `_migrate_existing_tables()` during FastAPI `lifespan` startup.
> - `create_all` **creates newly added tables** (e.g., `requests`) automatically.
> - `_migrate_existing_tables()` runs idempotent `ALTER TABLE company_brands ADD COLUMN IF NOT EXISTS` statements on PostgreSQL for `name`, `story`, `target_customers`, and `"values"`.
> - For any **future** column additions or type changes, either append a new idempotent `ALTER TABLE` statement in `_BRAND_COLUMN_MIGRATIONS`, introduce Alembic, or reset your local volume:
> ```bash
> docker compose down -v && docker compose up -d --build
> ```

> [!tip] Static Frontend Lives in `api/app/static/`
> `api/app/main.py` mounts `api/app/static/` (`index.html`, `dashboard.html`, `api.js`, `style.css` — see [[Web Frontend]]) at `/` after all API routers.
> Whenever you add new backend endpoints, check whether `dashboard.html` and `api.js` should expose UI controls for them.

> [!info] Windows Sandbox / ConPTY Note
> When running local Python checks on Windows inside restricted environments, `SQLite` shared in-memory URIs (`mode=memory&cache=shared`) can lock across FastAPI sessions; prefer a file-backed temporary SQLite path for `TestClient` runs.

---

## Completed & Next Steps

1. **Web Frontend & Admin Dashboard (Done — see [[Web Frontend]]):**
   - Full dashboard in `api/app/static/dashboard.html` supporting brand setup (`PUT`) & per-field inline editing (`PATCH`), logo management, one-shot employee onboarding invites, visual change request diffs + approve/reject, and an interactive Employee API playground.
2. **MCP Server & One-Shot Onboarding (Done — see [[MCP Server]]):**
   - Implemented in `mcp_server/` (`get_brand_context`, `get_brand_guidelines`, `propose_brand_change`, `list_my_change_requests`), supporting both local `stdio` and containerized `streamable-http` (`:8001`), paired with `GET /skills/BRAND.md`.
3. **Database Migrations:**
   - Introduce **Alembic** once production or persistent staging data must be preserved across complex schema changes.
