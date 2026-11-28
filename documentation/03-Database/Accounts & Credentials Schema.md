---
title: Accounts & Credentials Schema
tags:
  - database
  - auth
aliases:
  - company_accounts
  - company_passwords
---

# Accounts & Credentials Schema

Back to [[Database Overview & ERD]] | Related: [[Authentication & Tenant Isolation]], [[Auth Endpoints]]

> [!info] Credential Isolation
> `company_passwords` is kept as its own 1-to-1 table so queries against `CompanyAccount` never accidentally load or serialize Argon2id password hashes.

---

## PostgreSQL DDL

```sql
CREATE TABLE company_accounts (
    id UUID NOT NULL PRIMARY KEY,
    username VARCHAR(100) NOT NULL,
    email VARCHAR(255) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL
);
CREATE UNIQUE INDEX ix_company_accounts_username ON company_accounts (username);
CREATE UNIQUE INDEX ix_company_accounts_email ON company_accounts (email);


CREATE TABLE company_passwords (
    company_id UUID NOT NULL PRIMARY KEY
        REFERENCES company_accounts (id) ON DELETE CASCADE,
    password_hash VARCHAR NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL
);
```

---

## Column Reference

| Table | Column | PostgreSQL Type | Constraints & Notes |
| :--- | :--- | :--- | :--- |
| `company_accounts` | `id` | `UUID` | Primary key (`uuid4` default). |
| | `username` | `VARCHAR(100)` | `UNIQUE`, `NOT NULL`, indexed. Trimmed, min 2 chars. |
| | `email` | `VARCHAR(255)` | `UNIQUE`, `NOT NULL`, indexed. Trimmed and lowercased on input. |
| | `created_at` | `TIMESTAMPTZ` | `NOT NULL`, UTC timestamp. |
| `company_passwords` | `company_id` | `UUID` | Primary key & FK → `company_accounts.id` (`ON DELETE CASCADE`). |
| | `password_hash` | `VARCHAR` | `NOT NULL`. Argon2id PHC string (`$argon2id$v=19$...`). |
| | `updated_at` | `TIMESTAMPTZ` | `NOT NULL`, UTC timestamp. |
