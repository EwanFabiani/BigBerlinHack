---
title: Admin Brand & Logos Endpoints
tags:
  - api
aliases:
  - Admin Brand Endpoints
  - Admin Logos Endpoints
---

# Admin — Brand & Logo Management

Back to [[Home]] | Related: [[API Conventions & Errors]], [[Brand & Logos Schema]], [[Authentication & Tenant Isolation]]

> [!info] Authentication
> All `/api/v1/admin/*` endpoints require a valid **Company Admin JWT**. Employee tokens are rejected with `401 Unauthorized`.

---

## Brand Management

### `PUT /api/v1/admin/brand`
Creates or updates (upserts) the company's single `CompanyBrand` configuration. `story`, `target_customers`, and `values` default to `""` if omitted.

**Request Body:**
```json
{
  "name": "Acme Corporation",
  "font": "Inter",
  "primary_color": "#0F172A",
  "secondary_color": "#38BDF8",
  "story": "Founded in Berlin to simplify enterprise workflows.",
  "target_customers": "Mid-market and enterprise B2B SaaS teams.",
  "values": "Clarity, Craftsmanship, Customer Obsession"
}
```

**Response `200 OK`:**
```json
{
  "company_id": "550e8400-e29b-41d4-a716-446655440000",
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

### `PATCH /api/v1/admin/brand`
Partially updates the existing brand configuration (`BrandPatchRequest`). Only fields present in the JSON body are updated; omitted fields keep their existing values.

- Requires at least one field (`422 Unprocessable Entity` on an empty body `{}` or if any provided field is `null`).
- `name`, `font`, `primary_color`, and `secondary_color` must be non-empty strings; `story`, `target_customers`, and `values` may be set to `""` to clear them.
- Returns `404 Not Found` (`"Brand configuration not found. Create it first with PUT /api/v1/admin/brand"`) if no brand exists yet.

**Request Body (example — update font only):**
```json
{
  "font": "DM Sans"
}
```

**Response `200 OK`:** Same full `AdminBrandResponse` schema as `PUT /api/v1/admin/brand`.

### `GET /api/v1/admin/brand`
Fetches the company's brand configuration (`404 Not Found` if not configured yet). Returns the same schema as `PUT /api/v1/admin/brand`.

---

## Logo Management

### `POST /api/v1/admin/logos`
Adds a logo entry to the company's catalog. `url` must be a valid `http` or `https` URL.

**Request Body:**
```json
{
  "description": "Primary dark-mode horizontal wordmark (SVG)",
  "url": "https://cdn.acme.com/brand/logo-dark.svg"
}
```

**Response `201 Created`:**
```json
{
  "id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "company_id": "550e8400-e29b-41d4-a716-446655440000",
  "description": "Primary dark-mode horizontal wordmark (SVG)",
  "url": "https://cdn.acme.com/brand/logo-dark.svg",
  "created_at": "2026-11-28T16:52:00Z"
}
```

### `GET /api/v1/admin/logos`
Lists all logos belonging to the authenticated company, ordered by `created_at ASC`.

### `DELETE /api/v1/admin/logos/{logo_id}`
Deletes a logo owned by the authenticated company (`204 No Content`, or `404 Not Found` if missing or owned by another tenant).
