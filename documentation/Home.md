---
title: B2B Company Brand API — Knowledge Vault
tags:
  - overview
aliases:
  - Home
  - Index
  - MOC
---

# B2B Company Brand API — Documentation Vault

> [!info] Vault Purpose
> This Obsidian vault documents the **B2B Company Brand API** (FastAPI + SQLModel + PostgreSQL 16 + static web UI). Every note is atomic, cross-linked via wikilinks, and structured for both human developers and AI agents continuing work on this codebase.

---

## Agent Orientation Checklist

If you are an AI agent or developer picking up this repository for the first time, read these notes in order:
1. [[Agent Handoff & Next Steps]] — Critical caveats (`create_all` vs migrations, frontend mount, next priorities)
2. [[Project Vision & Roles]] — Product context, user roles, and v1 boundaries
3. [[Authentication & Tenant Isolation]] — Dual Bearer token schemes and strict tenant rules
4. [[Database Overview & ERD]] — All 6 PostgreSQL tables and `ON DELETE CASCADE` relationships
5. [[Brand Change Request Lifecycle]] — How employees propose brand edits and managers approve/reject them

---

## Map of Content

### 01 — Overview
- [[Project Vision & Roles]] — Multi-tenant B2B goals, Admin vs Employee/MCP Client roles, scope boundaries
- [[Repository Structure]] — Full repo file tree and module-by-module responsibilities

### 02 — Architecture
- [[System Architecture]] — Docker Compose topology, FastAPI lifespan, CORS, and static frontend mount
- [[Web Frontend]] — Landing page, 6-section admin dashboard, and Employee API playground
- [[Authentication & Tenant Isolation]] — Argon2id, Admin JWTs, SHA-256 `brnd_emp_...` tokens, and tenant guards
- [[MCP Server]] — 4-tool Employee MCP server (`stdio` & `streamable-http` on `:8001`)

### 03 — Database (PostgreSQL 16)
- [[Database Overview & ERD]] — Full Mermaid ERD across all 6 tables
- [[Accounts & Credentials Schema]] — `company_accounts` & `company_passwords`
- [[Brand & Logos Schema]] — `company_brands` & `company_logos`
- [[Employees & Change Requests Schema]] — `employees` & `requests`

### 04 — API Reference
- [[API Conventions & Errors]] — Base URL, UTC timestamps, standard error payloads, status codes
- [[Auth Endpoints]] — `/health`, `/api/v1/auth/register`, `/login`, `/me`
- [[Admin Brand & Logos Endpoints]] — `/api/v1/admin/brand` & `/api/v1/admin/logos`
- [[Admin Employees Endpoints]] — `/api/v1/admin/employees`
- [[Admin Change Requests Endpoints]] — `/api/v1/admin/requests` (list, approve, reject/delete)
- [[Employee Endpoints]] — `/api/v1/employee/brand`, `/logos`, `/context`, `/requests`

### 05 — Workflows
- [[Brand Change Request Lifecycle]] — Sequence diagram, label normalization/aliases, and transactional approval/rejection

### 06 — Operations
- [[Local Development & Testing]] — Docker Compose startup, `scripts/smoke_test.py`, and SQLite `TestClient` notes
- [[Agent Handoff & Next Steps]] — Schema reset caveats, static UI sync, and recommended next milestones

---

## Quick Start

```bash
cp .env.example .env
docker compose up -d --build
python scripts/smoke_test.py
```

- **API & Web UI:** `http://localhost:8000`
- **Swagger UI:** `http://localhost:8000/docs`
- **Health Check:** `http://localhost:8000/health`
