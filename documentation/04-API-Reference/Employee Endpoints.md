---
title: Employee Endpoints
tags:
  - api
aliases:
  - Employee Data & Request Endpoints
---

# Employee Data & Change Request Endpoints

Back to [[Home]] | Related: [[Authentication & Tenant Isolation]], [[Brand Change Request Lifecycle]], [[Admin Change Requests Endpoints]]

All `/api/v1/employee/*` endpoints require an active **Employee Token** (`Authorization: Bearer brnd_emp_...`). Every authenticated call updates `employees.last_used_at`. These endpoints are the intended targets for a future MCP server.

---

## `GET /api/v1/employee/brand`
Returns the company's brand identity, typography, colors, story, target customers, and values (`404 Not Found` if unset).

**Response `200 OK`:**
```json
{
  "name": "Acme Corporation",
  "font": "Inter",
  "primary_color": "#0F172A",
  "secondary_color": "#38BDF8",
  "story": "Founded in Berlin to simplify enterprise workflows.",
  "target_customers": "Mid-market and enterprise B2B SaaS teams.",
  "values": "Clarity, Craftsmanship, Customer Obsession",
  "updated_at": "2026-11-28T16:50:00Z"
}
```

---

## `GET /api/v1/employee/logos`
Returns the company's logos ordered by `created_at ASC`. Supports optional case-insensitive substring search `?q=` on `description` (`ILIKE` with `%`, `_`, and `\` escaped).

**Response `200 OK`:**
```json
[
  {
    "id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
    "description": "Primary dark-mode horizontal wordmark (SVG)",
    "url": "https://cdn.acme.com/brand/logo-dark.svg"
  }
]
```

---

## `GET /api/v1/employee/context`
Convenience endpoint returning `company_username`, `brand` (`null` if unset), and `logos` in a single round-trip.

**Response `200 OK`:**
```json
{
  "company_username": "acme-corp",
  "brand": {
    "name": "Acme Corporation",
    "font": "Inter",
    "primary_color": "#0F172A",
    "secondary_color": "#38BDF8",
    "story": "Founded in Berlin to simplify enterprise workflows.",
    "target_customers": "Mid-market and enterprise B2B SaaS teams.",
    "values": "Clarity, Craftsmanship, Customer Obsession"
  },
  "logos": [
    {
      "id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
      "description": "Primary dark-mode horizontal wordmark (SVG)",
      "url": "https://cdn.acme.com/brand/logo-dark.svg"
    }
  ]
}
```

---

## `POST /api/v1/employee/requests`
Submits a brand change request into the `requests` table for manager approval. See [[Brand Change Request Lifecycle]] for allowed `label` values and validation rules.

**Request Body:**
```json
{
  "label": "values",
  "new_value": "Clarity, Craftsmanship, Speed"
}
```

**Response `201 Created`:**
```json
{
  "id": "4e8c9d20-1a2b-4c3d-9e8f-112233445566",
  "company_id": "550e8400-e29b-41d4-a716-446655440000",
  "employee_id": "1c4a9c10-7b2e-4f13-9d1a-88b02e6a1122",
  "label": "values",
  "new_value": "Clarity, Craftsmanship, Speed",
  "created_at": "2026-11-28T17:10:00Z"
}
```

---

## `GET /api/v1/employee/requests`
Lists pending brand change requests submitted by the authenticated employee (`company_id` and `employee_id` derived from token), ordered by `created_at ASC`.
