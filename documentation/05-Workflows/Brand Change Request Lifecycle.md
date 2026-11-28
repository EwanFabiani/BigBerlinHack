---
title: Brand Change Request Lifecycle
tags:
  - workflows
  - api
  - database
aliases:
  - Change Requests Workflow
  - Requests Lifecycle
---

# Brand Change Request Lifecycle

Back to [[Home]] | Related: [[Employee Endpoints]], [[Admin Change Requests Endpoints]], [[Employees & Change Requests Schema]]

Employees do not mutate `company_brands` directly. Instead, they submit change proposals to the `requests` table, which the company's manager reviews and either approves or rejects.

```mermaid
sequenceDiagram
    participant Emp as Employee (Bearer brnd_emp_...)
    participant API as FastAPI Backend
    participant DB as PostgreSQL (requests & company_brands)
    participant Mgr as Manager / Admin (JWT)

    Emp->>API: POST /api/v1/employee/requests {label, new_value}
    API->>API: Normalize & validate label + max length
    API->>DB: INSERT INTO requests (company_id, employee_id, label, new_value)
    API-->>Emp: 201 Created

    Mgr->>API: GET /api/v1/admin/requests
    API->>DB: SELECT requests JOIN employees ON employee_id
    API-->>Mgr: Pending requests (with employee_name)

    alt Manager Approves
        Mgr->>API: POST /api/v1/admin/requests/{id}/approve
        API->>DB: UPDATE company_brands SET <label>=new_value, updated_at=now()
        API->>DB: DELETE FROM requests WHERE id={id}
        API-->>Mgr: 200 OK (updated AdminBrandResponse)
    else Manager Rejects
        Mgr->>API: POST /api/v1/admin/requests/{id}/reject
        API->>DB: DELETE FROM requests WHERE id={id}
        API-->>Mgr: 204 No Content
    end
```

---

## Label Normalization & Validation (`api/app/schemas.py`)

`ChangeRequestCreateRequest` restricts `label` strictly to mutable columns on `company_brands`:

1. **Normalization:** `label` is stripped, lowercased, and spaces/hyphens (`" "`, `"-"`) are replaced with `"_"`.
2. **Aliases (`BRAND_LABEL_ALIASES`):**
   - `company_name`, `companyname` → `name`
   - `primarycolor` → `primary_color`
   - `secondarycolor` → `secondary_color`
   - `targetcustomers` → `target_customers`
3. **Allowed Canonical Labels (`BRAND_FIELD_MAX_LENGTHS`):**

| Canonical `label` | `new_value` Max Length | Target Column |
| :--- | :--- | :--- |
| `name` | `255` | `company_brands.name` |
| `font` | `120` | `company_brands.font` |
| `primary_color` | `32` | `company_brands.primary_color` |
| `secondary_color` | `32` | `company_brands.secondary_color` |
| `story` | Unlimited (`TEXT`) | `company_brands.story` |
| `target_customers` | Unlimited (`TEXT`) | `company_brands.target_customers` |
| `values` | Unlimited (`TEXT`) | `company_brands.values` |

- Unrecognized labels or empty/over-length `new_value` strings fail with **`422 Unprocessable Entity`**.

---

## Approval & Rejection Semantics

- **Approve (`POST /api/v1/admin/requests/{request_id}/approve`):**
  - Requires `CompanyBrand` to exist first; if the admin has not run `PUT /api/v1/admin/brand` yet, returns **`409 Conflict`**.
  - Updates `CompanyBrand.<label>`, refreshes `updated_at`, and deletes the `requests` row atomically in the same database commit.
- **Reject (`POST /api/v1/admin/requests/{request_id}/reject` or `DELETE /api/v1/admin/requests/{request_id}`):**
  - Deletes the `requests` row from PostgreSQL without modifying `company_brands`, returning **`204 No Content`**.
- **Tenant Guard:** Approving or rejecting a request belonging to another company returns **`404 Not Found`**.
