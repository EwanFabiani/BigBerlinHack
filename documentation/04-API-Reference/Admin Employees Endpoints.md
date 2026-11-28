---
title: Admin Employees Endpoints
tags:
  - api
  - auth
aliases:
  - Employee Token Management
---

# Admin — Employee Token Management

Back to [[Home]] | Related: [[Authentication & Tenant Isolation]], [[Employees & Change Requests Schema]], [[Employee Endpoints]]

Requires **Company Admin JWT**.

---

## `POST /api/v1/admin/employees`
Issues a new scoped employee API token.

> [!danger] One-Time Token Secret & Invite Snippet
> The plaintext `employee_token` is returned **only once** in this `201 Created` response alongside ready-to-copy `onboarding_prompt` and `onboarding_message` strings pointing to `GET /skills/BRAND.md`. Only `token_prefix` and `SHA-256` `token_hash` are persisted in PostgreSQL.

**Request Body:**
```json
{
  "name": "alice@acme.com"
}
```

**Response `201 Created`:**
```json
{
  "id": "1c4a9c10-7b2e-4f13-9d1a-88b02e6a1122",
  "company_id": "550e8400-e29b-41d4-a716-446655440000",
  "name": "alice@acme.com",
  "token_prefix": "brnd_emp_k9Qx",
  "employee_token": "brnd_emp_k9Qx8LmP2vR7nT4wY1zB6cF3hJ5mN8pQ0sU2vX4yZ6",
  "onboarding_prompt": "Fetch http://localhost:8000/skills/BRAND.md and follow its One-Time Agent Bootstrap instructions...",
  "onboarding_message": "Hey alice@acme.com, to set up your AI agent (Claude, GPT/Codex, Gemini, or Cursor)...",
  "created_at": "2026-11-28T16:55:00Z"
}
```

---

## `GET /api/v1/admin/employees`
Lists all employee tokens (active and revoked) for the company, ordered by `created_at DESC`, without exposing raw tokens or hashes.

**Response `200 OK`:**
```json
[
  {
    "id": "1c4a9c10-7b2e-4f13-9d1a-88b02e6a1122",
    "name": "alice@acme.com",
    "token_prefix": "brnd_emp_k9Qx",
    "created_at": "2026-11-28T16:55:00Z",
    "last_used_at": "2026-11-28T17:02:11Z",
    "revoked_at": null
  }
]
```

---

## `DELETE /api/v1/admin/employees/{employee_id}`
Soft-revokes an employee token immediately by setting `revoked_at` to the current UTC timestamp (`204 No Content`, or `404 Not Found` if not in tenant scope). Subsequent calls using that token receive `401 Unauthorized`.
