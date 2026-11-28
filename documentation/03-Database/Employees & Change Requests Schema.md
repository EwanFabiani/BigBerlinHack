---
title: Employees & Change Requests Schema
tags:
  - database
  - auth
  - workflows
aliases:
  - employees
  - requests
---

# Employees & Change Requests Schema

Back to [[Database Overview & ERD]] | Related: [[Authentication & Tenant Isolation]], [[Admin Employees Endpoints]], [[Admin Change Requests Endpoints]], [[Brand Change Request Lifecycle]]

---

## PostgreSQL DDL

```sql
CREATE TABLE employees (
    id UUID NOT NULL PRIMARY KEY,
    company_id UUID NOT NULL
        REFERENCES company_accounts (id) ON DELETE CASCADE,
    name VARCHAR(255) NOT NULL,
    token_prefix VARCHAR(32) NOT NULL,
    token_hash VARCHAR(64) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    last_used_at TIMESTAMP WITH TIME ZONE NULL,
    revoked_at TIMESTAMP WITH TIME ZONE NULL
);
CREATE INDEX ix_employees_company_id ON employees (company_id);
CREATE UNIQUE INDEX ix_employees_token_hash ON employees (token_hash);


CREATE TABLE requests (
    id UUID NOT NULL PRIMARY KEY,
    company_id UUID NOT NULL
        REFERENCES company_accounts (id) ON DELETE CASCADE,
    employee_id UUID NOT NULL
        REFERENCES employees (id) ON DELETE CASCADE,
    label VARCHAR(64) NOT NULL,
    new_value TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL
);
CREATE INDEX ix_requests_company_id ON requests (company_id);
CREATE INDEX ix_requests_employee_id ON requests (employee_id);
```

---

## Column Reference

| Table | Column | PostgreSQL Type | Constraints & Notes |
| :--- | :--- | :--- | :--- |
| `employees` | `id` | `UUID` | Primary key (`uuid4`). |
| | `company_id` | `UUID` | Indexed FK → `company_accounts.id` (`ON DELETE CASCADE`). |
| | `name` | `VARCHAR(255)` | `NOT NULL`. Human label/email identifying the token owner. |
| | `token_prefix` | `VARCHAR(32)` | `NOT NULL`. Display prefix (first 13 chars, e.g., `brnd_emp_k9Qx`). |
| | `token_hash` | `VARCHAR(64)` | `UNIQUE`, `NOT NULL`, indexed. SHA-256 hex digest of raw token. |
| | `created_at` | `TIMESTAMPTZ` | `NOT NULL`, UTC timestamp. |
| | `last_used_at` | `TIMESTAMPTZ` | `NULL`. Updated on every valid `/api/v1/employee/*` call. |
| | `revoked_at` | `TIMESTAMPTZ` | `NULL`. Populated on soft revoke; non-null blocks authentication (`401`). |
| `requests` | `id` | `UUID` | Primary key (`uuid4`). |
| | `company_id` | `UUID` | Indexed FK → `company_accounts.id` (`ON DELETE CASCADE`). |
| | `employee_id` | `UUID` | Indexed FK → `employees.id` (`ON DELETE CASCADE`). |
| | `label` | `VARCHAR(64)` | `NOT NULL`. Normalized `company_brands` field name (`name`, `font`, `primary_color`, `secondary_color`, `story`, `target_customers`, `values`). |
| | `new_value` | `TEXT` | `NOT NULL`. Proposed replacement value for `label`. |
| | `created_at` | `TIMESTAMPTZ` | `NOT NULL`, UTC timestamp. Row is deleted upon manager approval or rejection. |
