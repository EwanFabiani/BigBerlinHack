---
title: Project Vision & Roles
tags:
  - overview
aliases:
  - Vision
  - Roles
---

# Project Vision & Roles

Back to [[Home]].

The **B2B Company Brand API** is a multi-tenant backend (plus lightweight static web dashboard) built for the Berlin Hackathon. Companies store their canonical brand identity, logos, and messaging guidelines in one central database so employees and AI tooling (via a future MCP server) can query accurate brand assets and propose updates.

---

## User Roles

### 1. Company Admin / Manager (`CompanyAccount`)
- Registers and authenticates via email and password (`[[Auth Endpoints]]`).
- Holds a signed **Company Admin JWT** (`[[Authentication & Tenant Isolation]]`).
- Owns and mutates company resources:
  - Configures the single brand profile (`name`, `font`, `primary_color`, `secondary_color`, `story`, `target_customers`, `values`) via `[[Admin Brand & Logos Endpoints]]`.
  - Adds, lists, and deletes company logo entries.
  - Mints, audits (`last_used_at`), and revokes scoped employee tokens via `[[Admin Employees Endpoints]]`.
  - Reviews employee-submitted brand change requests via `[[Admin Change Requests Endpoints]]` — approving applies the edit to `company_brands` and deletes the request; rejecting deletes the request without touching brand data.

### 2. Employee / Future MCP Client (`Employee`)
- Authenticates with a scoped bearer token (`brnd_emp_...`) issued by their company's admin.
- Fetches company brand guidelines, searchable logos (`?q=`), and combined context via `[[Employee Endpoints]]`.
- Proposes updates to brand attributes by submitting change requests (`POST /api/v1/employee/requests`) into the `requests` table (`[[Brand Change Request Lifecycle]]`).

---

## Scope & Boundaries (v1)

> [!info] Full Stack Scope
> **Included in v1:** FastAPI REST API, PostgreSQL 16 persistence via SQLModel (with idempotent column migrations in `api/app/db.py`), a 4-tool Employee MCP server (`mcp_server/`, see [[MCP Server]]), one-shot agent onboarding (`GET /skills/BRAND.md`), Docker Compose orchestration, the complete static web UI (`[[Web Frontend]]` in `api/app/static/`), and end-to-end smoke testing.
>
> **Future enhancements:** Alembic migrations for zero-downtime production schema evolution. See [[Agent Handoff & Next Steps]].
