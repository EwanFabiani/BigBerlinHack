---
title: Auth Endpoints
tags:
  - api
  - auth
aliases:
  - System & Auth Endpoints
---

# System & Company Authentication Endpoints

Back to [[Home]] | Related: [[API Conventions & Errors]], [[Authentication & Tenant Isolation]], [[Accounts & Credentials Schema]]

---

## `GET /health`
Checks API and PostgreSQL connectivity (`SELECT 1`). No authentication required.

**Response `200 OK`:**
```json
{
  "status": "ok",
  "database": "connected"
}
```

---

## `POST /api/v1/auth/register`
Creates a `CompanyAccount` and `CompanyPassword` (Argon2id) record, returning an Admin JWT immediately. Returns `409 Conflict` if `email` or `username` already exists.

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

## `POST /api/v1/auth/login`
Authenticates an existing company account via lowercased `email` and Argon2id `password` verification. Returns `401 Unauthorized` on mismatch.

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

## `GET /api/v1/auth/me`
Returns the authenticated company's profile.
- **Auth:** Company Admin JWT (`Authorization: Bearer <jwt>`)

**Response `200 OK`:**
```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "username": "acme-corp",
  "email": "admin@acme.com",
  "created_at": "2026-11-28T16:45:00Z"
}
```
