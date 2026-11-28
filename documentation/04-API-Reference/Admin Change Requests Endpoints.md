---
title: Admin Change Requests Endpoints
tags:
  - api
  - workflows
aliases:
  - Manager Requests Endpoints
---

# Admin — Employee Brand Change Requests

Back to [[Home]] | Related: [[Brand Change Request Lifecycle]], [[Employees & Change Requests Schema]], [[Employee Endpoints]]

Requires **Company Admin JWT**. Enables managers to inspect, approve, or reject change requests submitted by employees into the `requests` table.

---

## `GET /api/v1/admin/requests`
Lists all pending brand change requests for the authenticated company (ordered oldest first by `created_at ASC`), joined with `Employee.name` (`employee_name`).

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

## `POST /api/v1/admin/requests/{request_id}/approve`
Approves a pending change request in a single database transaction:
1. Verifies the request exists within the company's tenant scope (`404 Not Found` otherwise).
2. Fetches `CompanyBrand` (`409 Conflict` if the company has not initialized its brand via `PUT /api/v1/admin/brand` yet).
3. Sets `brand.<label> = request.new_value` and refreshes `brand.updated_at`.
4. Deletes the resolved row from `requests` and commits.

**Response `200 OK`:** Updated `AdminBrandResponse` (same schema as `PUT /api/v1/admin/brand`).

---

## `POST /api/v1/admin/requests/{request_id}/reject`
*(Alias: `DELETE /api/v1/admin/requests/{request_id}`)*

Rejects a pending change request by deleting it from the `requests` table without modifying `company_brands`.

**Response:** `204 No Content` (or `404 Not Found` if `request_id` does not belong to this company).
