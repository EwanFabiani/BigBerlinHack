---
title: Authentication & Tenant Isolation
tags:
  - architecture
  - auth
aliases:
  - Authentication
  - Tenant Isolation
---

# Authentication & Tenant Isolation

Back to [[Home]] | Related: [[System Architecture]], [[Accounts & Credentials Schema]], [[Employees & Change Requests Schema]]

The API enforces **two separate, non-interchangeable Bearer token schemes** implemented in `api/app/auth.py`.

| Scheme | Header | Obtained Via | Used On |
| :--- | :--- | :--- | :--- |
| **Company Admin JWT** | `Authorization: Bearer <jwt>` | `POST /api/v1/auth/register` or `/login` | `/api/v1/auth/me`, `/api/v1/admin/*` |
| **Employee Token** | `Authorization: Bearer brnd_emp_...` | `POST /api/v1/admin/employees` | `/api/v1/employee/*` |

---

## 1. Company Admin Authentication (`CurrentCompany`)

1. **Argon2id Password Storage:**
   - Uses `pwdlib.PasswordHash.recommended()` (Argon2id with per-record embedded cryptographic salt).
   - Hashes live exclusively in `company_passwords` (`1-to-1` with `company_accounts`), preventing accidental hash exposure on company profile queries.
2. **JWT Signing & Claims:**
   - Signed with `JWT_SECRET_KEY` using `HS256` (`JWT_EXPIRE_SECONDS=86400`).
   - Payload claims: `sub = str(company_id)`, `type = "admin"`, `iat`, `exp`.
3. **Validation (`get_current_company`):**
   - Explicitly rejects tokens prefixed with `brnd_emp_` with `401 Unauthorized`.
   - Verifies JWT signature, expiration, `type == "admin"`, valid `UUID` subject, and existing `CompanyAccount` row.

---

## 2. Employee Token Authentication (`CurrentEmployee`)

1. **High-Entropy Token Generation:**
   - `generate_employee_token()` constructs `brnd_emp_` + `secrets.token_urlsafe(32)` (43 URL-safe characters).
   - Extracts display prefix `token_prefix` (first 13 chars, e.g., `brnd_emp_k9Qx`) and computes `SHA-256` hex digest (`token_hash`).
2. **One-Time Plaintext Exposure:**
   - The raw `employee_token` is returned **only once** in the `201 Created` response of `POST /api/v1/admin/employees`.
   - PostgreSQL stores only `token_prefix` and `token_hash`.
3. **Verification, Usage Tracking & Revocation (`get_current_employee`):**
   - Incoming tokens must start with `brnd_emp_`.
   - Backend hashes the incoming token (`SHA-256`), looks up `employees.token_hash`, and checks `revoked_at is None`.
   - On success, updates `employees.last_used_at` to the current UTC timestamp and commits.
   - Revoking via `DELETE /api/v1/admin/employees/{employee_id}` sets `revoked_at`, causing immediate `401 Unauthorized` on subsequent calls.

---

## 3. Strict Tenant Isolation

> [!warning] Never Accept `company_id` from Callers
> Neither Admin nor Employee endpoints accept `company_id` in URL paths or request bodies. Every query filters strictly by `current_company.id` or `current_employee.company_id` derived from the validated Bearer token.

- Cross-tenant lookups (e.g., Company B attempting to delete Company A's logo, revoke Company A's employee, or approve/reject Company A's change request) return **`404 Not Found`** so resource existence is never leaked across tenants.
- Using an Employee token on an Admin route (or vice versa) always returns **`401 Unauthorized`**.
