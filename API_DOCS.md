# B2B Company Brand API — Reference Documentation

- **Base URL:** `http://localhost:8000`
- **Interactive Swagger UI:** `http://localhost:8000/docs`
- **Content-Type:** `application/json`

---

## Authentication

This API uses **two separate Bearer token types** depending on the caller. Tokens cannot be used interchangeably.

| Scheme | Header | Obtained Via | Used On |
| :--- | :--- | :--- | :--- |
| **Company Admin JWT** | `Authorization: Bearer <jwt>` | `POST /api/v1/auth/login` (or `/register`) | `/api/v1/auth/me`, `/api/v1/admin/*` |
| **Employee Token** | `Authorization: Bearer brnd_emp_...` | `POST /api/v1/admin/employees` | `/api/v1/employee/*` |

> [!WARNING]
> **Tenant Isolation:** Neither Admin nor Employee endpoints accept `company_id` in URL paths or request bodies. The backend always derives `company_id` from the validated Bearer token.

---

## Standard Error Format

All errors return standard HTTP status codes with a JSON `detail` message:

```json
{
  "detail": "Invalid or revoked employee token"
}
```

Common status codes:
- `400 Bad Request` / `422 Unprocessable Entity` — Validation error
- `401 Unauthorized` — Missing, expired, invalid, or revoked token
- `404 Not Found` — Resource does not exist within this company's tenant scope
- `409 Conflict` — Duplicate `email` or `username` on registration

---

## 1. System

### `GET /health`
Checks API and PostgreSQL connectivity. No authentication required.

**Response `200 OK`:**
```json
{
  "status": "ok",
  "database": "connected"
}
```

---

### `GET /skills/BRAND.md`
Returns a public `text/markdown` bootstrapper & token-free `company-brand` `SKILL.md` template for one-shot employee agent onboarding (Claude Code, OpenAI Codex/GPT, Gemini CLI/Antigravity, Cursor), dynamically templated with `PUBLIC_API_URL` and `PUBLIC_MCP_URL`. No authentication required.

---

## 2. Company Authentication

### `POST /api/v1/auth/register`
Creates a `CompanyAccount` and `CompanyPassword` record, returning an Admin JWT immediately.

**Request Body:**
```json
{
  "username": "acme-corp",
  "email": "admin@acme.com",
  "password": "StrongPassword123!"
}
```

**Response `201 Created`:**
```json
{
  "company": {
    "id": "550e8400-e29b-41d4-a716-446655440000",
    "username": "acme-corp",
    "email": "admin@acme.com",
    "created_at": "2026-11-28T16:45:00Z"
  },
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "token_type": "bearer"
}
```

---

### `POST /api/v1/auth/login`
Authenticates an existing company account via email and password.

**Request Body:**
```json
{
  "email": "admin@acme.com",
  "password": "StrongPassword123!"
}
```

**Response `200 OK`:**
```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "token_type": "bearer",
  "expires_in": 86400
}
```

---

### `GET /api/v1/auth/me`
Returns the authenticated company's profile.
- **Auth:** Company Admin JWT

**Response `200 OK`:**
```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "username": "acme-corp",
  "email": "admin@acme.com",
  "created_at": "2026-11-28T16:45:00Z"
}
```

---

## 3. Admin — Brand Management

All `/api/v1/admin/*` endpoints require a **Company Admin JWT**.

### `PUT /api/v1/admin/brand`
Creates or updates (upserts) the company's single brand configuration.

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

---

### `PATCH /api/v1/admin/brand`
Partially updates the existing brand configuration. Only the fields included in the body are changed; omitted fields keep their current values. Returns `404 Not Found` if the brand has not been created yet via `PUT`.

- At least one field is required (`422` on an empty body).
- `name`, `font`, `primary_color`, `secondary_color` cannot be empty; `story`, `target_customers`, `values` may be set to `""` to clear them. `null` is rejected.

**Request Body (example — rename only):**
```json
{
  "name": "Acme Corp"
}
```

**Response `200 OK`:** Same payload as `PUT /api/v1/admin/brand`.

---

### `GET /api/v1/admin/brand`
Fetches the company's brand configuration (`404` if not set yet).

**Response `200 OK`:** Same payload as `PUT /api/v1/admin/brand`.

---

## 4. Admin — Logo Management

### `POST /api/v1/admin/logos`
Adds a logo entry to the company's catalog.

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

---

### `GET /api/v1/admin/logos`
Lists all logos belonging to the authenticated company.

**Response `200 OK`:**
```json
[
  {
    "id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
    "company_id": "550e8400-e29b-41d4-a716-446655440000",
    "description": "Primary dark-mode horizontal wordmark (SVG)",
    "url": "https://cdn.acme.com/brand/logo-dark.svg",
    "created_at": "2026-11-28T16:52:00Z"
  }
]
```

---

### `DELETE /api/v1/admin/logos/{logo_id}`
Deletes a logo owned by the authenticated company.

**Response:** `204 No Content` (or `404 Not Found` if `logo_id` does not belong to this company).

---

## 5. Admin — Employee Token Management

### `POST /api/v1/admin/employees`
Issues a new employee API token.

> [!CAUTION]
> The plaintext `employee_token` is returned **only once** in this creation response. Only its SHA-256 hash is persisted in PostgreSQL.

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

### `GET /api/v1/admin/employees`
Lists all employee tokens (active and revoked) for the company without exposing raw tokens.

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

### `DELETE /api/v1/admin/employees/{employee_id}`
Revokes an employee token immediately by setting `revoked_at` to the current UTC timestamp. Subsequent API calls using that token receive `401 Unauthorized`.

**Response:** `204 No Content`

---

## 6. Admin — Employee Brand Change Requests

### `GET /api/v1/admin/requests`
Lists all pending brand change requests submitted by employees of the authenticated company (ordered oldest first).

**Response `200 OK`:**
```json
[
  {
    "id": "4e8c9d20-1a2b-4c3d-9e8f-112233445566",
    "company_id": "550e8400-e29b-41d4-a716-446655440000",
    "employee_id": "1c4a9c10-7b2e-4f13-9d1a-88b02e6a1122",
    "employee_name": "alice@acme.com",
    "label": "values",
    "new_value": "Clarity, Craftsmanship, Speed",
    "created_at": "2026-11-28T17:10:00Z"
  }
]
```

---

### `POST /api/v1/admin/requests/{request_id}/approve`
Approves a pending change request: updates the corresponding `label` field on `company_brands`, deletes the request from the `requests` table, and returns the updated brand configuration. Returns `409 Conflict` if the company has not configured its initial brand via `PUT /api/v1/admin/brand` yet.

**Response `200 OK`:** Same payload as `PUT /api/v1/admin/brand`.

---

### `POST /api/v1/admin/requests/{request_id}/reject`
*(Alias: `DELETE /api/v1/admin/requests/{request_id}`)*

Rejects a pending change request by deleting it from the `requests` table without modifying `company_brands`.

**Response:** `204 No Content` (or `404 Not Found` if `request_id` does not belong to this company).

---

## 7. Employee Data & Request Endpoints (Future MCP Targets)

All `/api/v1/employee/*` endpoints require an active **Employee Token** (`Authorization: Bearer brnd_emp_...`). Data reads are tenant-isolated, and employees can also propose brand updates via `/api/v1/employee/requests`.

### `GET /api/v1/employee/brand`
Returns the company's brand identity, typography, colors, story, target customers, and values.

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

### `GET /api/v1/employee/logos`
Returns the company's logos. Supports an optional case-insensitive search filter `?q=` on `description`.

**Example:** `GET /api/v1/employee/logos?q=dark`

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

### `GET /api/v1/employee/context`
Convenience endpoint returning the company username, brand settings, and full logo list in a single round-trip.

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

### `POST /api/v1/employee/requests`
Submits a brand change request into the `requests` table for manager review.

**Allowed `label` values:** `name`, `font`, `primary_color`, `secondary_color`, `story`, `target_customers`, `values` (case-insensitive; spaces/hyphens normalize to `_`, and aliases like `company_name` → `name` are supported).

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

### `GET /api/v1/employee/requests`
Lists pending brand change requests submitted by the authenticated employee.

**Response `200 OK`:** Array of request objects matching the `POST /api/v1/employee/requests` response format.
