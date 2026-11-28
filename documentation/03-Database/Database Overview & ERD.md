---
title: Database Overview & ERD
tags:
  - database
aliases:
  - Database Schema
  - ERD
---

# Database Overview & ERD

Back to [[Home]] | Related: [[System Architecture]], [[Accounts & Credentials Schema]], [[Brand & Logos Schema]], [[Employees & Change Requests Schema]]

The database runs on **PostgreSQL 16** (`postgres:16-alpine`), modeled in `api/app/models.py` with **SQLModel**.

---

## Entity-Relationship Diagram

```mermaid
erDiagram
    COMPANY_ACCOUNTS ||--|| COMPANY_PASSWORDS : "has credentials"
    COMPANY_ACCOUNTS ||--o| COMPANY_BRANDS : "configures"
    COMPANY_ACCOUNTS ||--o{ COMPANY_LOGOS : "owns"
    COMPANY_ACCOUNTS ||--o{ EMPLOYEES : "issues tokens"
    COMPANY_ACCOUNTS ||--o{ REQUESTS : "scopes"
    EMPLOYEES ||--o{ REQUESTS : "submits"

    COMPANY_ACCOUNTS {
        uuid id PK
        string username UK
        string email UK
        timestamptz created_at
    }
    COMPANY_PASSWORDS {
        uuid company_id PK,FK
        string password_hash
        timestamptz updated_at
    }
    COMPANY_BRANDS {
        uuid company_id PK,FK
        string name
        string font
        string primary_color
        string secondary_color
        text story
        text target_customers
        text values
        timestamptz updated_at
    }
    COMPANY_LOGOS {
        uuid id PK
        uuid company_id FK
        string description
        string url
        timestamptz created_at
    }
    EMPLOYEES {
        uuid id PK
        uuid company_id FK
        string name
        string token_prefix
        string token_hash UK
        timestamptz created_at
        timestamptz last_used_at
        timestamptz revoked_at
    }
    REQUESTS {
        uuid id PK
        uuid company_id FK
        uuid employee_id FK
        string label
        text new_value
        timestamptz created_at
    }
```

---

## Global Schema Conventions

1. **Native UUIDs:** Primary and foreign keys use SQLAlchemy `Uuid(as_uuid=True)` generated server-side via `uuid4`.
2. **UTC Timestamps:** All timestamps use `TIMESTAMP WITH TIME ZONE` (`DateTime(timezone=True)`) populated by `utc_now()` (`datetime.now(timezone.utc)`).
3. **Cascading Deletes:** All child foreign keys specify `ON DELETE CASCADE` to `company_accounts.id` (and `employees.id` on `requests`).
4. **Table Notes:**
   - [[Accounts & Credentials Schema]] (`company_accounts`, `company_passwords`)
   - [[Brand & Logos Schema]] (`company_brands`, `company_logos`)
   - [[Employees & Change Requests Schema]] (`employees`, `requests`)
