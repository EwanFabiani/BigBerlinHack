---
title: Brand & Logos Schema
tags:
  - database
aliases:
  - company_brands
  - company_logos
---

# Brand & Logos Schema

Back to [[Database Overview & ERD]] | Related: [[Admin Brand & Logos Endpoints]], [[Employee Endpoints]], [[Brand Change Request Lifecycle]]

Each company owns at most **one** `company_brands` row (`company_id` is both `PK` and `FK`) and **zero or more** `company_logos` rows.

---

## PostgreSQL DDL

```sql
CREATE TABLE company_brands (
    company_id UUID NOT NULL PRIMARY KEY
        REFERENCES company_accounts (id) ON DELETE CASCADE,
    name VARCHAR(255) NOT NULL,
    font VARCHAR(120) NOT NULL,
    primary_color VARCHAR(32) NOT NULL,
    secondary_color VARCHAR(32) NOT NULL,
    story TEXT NOT NULL,
    target_customers TEXT NOT NULL,
    values TEXT NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL
);


CREATE TABLE company_logos (
    id UUID NOT NULL PRIMARY KEY,
    company_id UUID NOT NULL
        REFERENCES company_accounts (id) ON DELETE CASCADE,
    description VARCHAR(500) NOT NULL,
    url VARCHAR(2048) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL
);
CREATE INDEX ix_company_logos_company_id ON company_logos (company_id);
```

---

## Column Reference

| Table | Column | PostgreSQL Type | Constraints & Notes |
| :--- | :--- | :--- | :--- |
| `company_brands` | `company_id` | `UUID` | Primary key & FK → `company_accounts.id` (`ON DELETE CASCADE`). |
| | `name` | `VARCHAR(255)` | `NOT NULL`. Official company / brand display name. |
| | `font` | `VARCHAR(120)` | `NOT NULL`. Brand typography family (e.g., `Inter`). |
| | `primary_color` | `VARCHAR(32)` | `NOT NULL`. Primary hex/CSS color (e.g., `#0F172A`). |
| | `secondary_color` | `VARCHAR(32)` | `NOT NULL`. Secondary hex/CSS color (e.g., `#38BDF8`). |
| | `story` | `TEXT` | `NOT NULL` (defaults to `""` on upsert if omitted). |
| | `target_customers` | `TEXT` | `NOT NULL` (defaults to `""` on upsert if omitted). |
| | `values` | `TEXT` | `NOT NULL` (defaults to `""` on upsert if omitted). |
| | `updated_at` | `TIMESTAMPTZ` | `NOT NULL`. Updated on `PUT /api/v1/admin/brand` and request approval. |
| `company_logos` | `id` | `UUID` | Primary key (`uuid4`). |
| | `company_id` | `UUID` | Indexed FK → `company_accounts.id` (`ON DELETE CASCADE`). |
| | `description` | `VARCHAR(500)` | `NOT NULL`. Searchable via `ILIKE` on `GET /api/v1/employee/logos?q=`. |
| | `url` | `VARCHAR(2048)` | `NOT NULL`. Validated as `http` or `https` URL with non-empty host. |
| | `created_at` | `TIMESTAMPTZ` | `NOT NULL`, UTC timestamp. |
