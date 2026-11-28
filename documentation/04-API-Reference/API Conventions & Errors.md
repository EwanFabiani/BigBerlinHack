---
title: API Conventions & Errors
tags:
  - api
aliases:
  - Conventions
  - Error Format
---

# API Conventions & Errors

Back to [[Home]] | Related: [[Authentication & Tenant Isolation]]

- **Base URL:** `http://localhost:8000`
- **Interactive Swagger UI:** `http://localhost:8000/docs`
- **Content-Type:** `application/json`

---

## Timestamp Serialization

All datetime fields in JSON responses use `UTCDatetime` / `OptionalUTCDatetime` (`api/app/schemas.py`), normalizing naive or offset-aware timestamps to UTC ISO-8601 format with a trailing `Z`:

```text
2026-11-28T16:50:00Z
```

---

## Standard Error Format

All HTTP error responses return a JSON payload with a `detail` field (or Pydantic validation error array on `422`):

```json
{
  "detail": "Invalid or revoked employee token"
}
```

### Status Codes

| Status Code | Meaning |
| :--- | :--- |
| `200 OK` | Successful read, login, brand upsert, or request approval. |
| `201 Created` | Resource created (`register`, `logos`, `employees`, `employee/requests`). |
| `204 No Content` | Deletion, token revocation, or change request rejection succeeded. |
| `400 Bad Request` | Malformed request or unsupported change request label. |
| `401 Unauthorized` | Missing, expired, invalid, revoked, or wrong-scheme Bearer token. |
| `404 Not Found` | Resource missing or belongs to another tenant; brand not yet configured. |
| `409 Conflict` | Duplicate `email` or `username` on register; approving request before brand exists. |
| `422 Unprocessable Entity` | Pydantic schema or field validation failure (e.g., invalid change request `label`). |
| `503 Service Unavailable` | Database health check failed on `GET /health`. |

---

## Endpoint Groups
- [[Auth Endpoints]]
- [[Admin Brand & Logos Endpoints]]
- [[Admin Employees Endpoints]]
- [[Admin Change Requests Endpoints]]
- [[Employee Endpoints]]
