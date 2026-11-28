# One system: Brandit -> central Brand API -> MCP / brand-updating

Brandit (URL extraction, `brandit-onboarding/`) -> `POST /api/v1/admin/brand/import` -> `api/` (single source of truth)
-> `mcp_server` (`get_brand_context` now returns `dimensions` + `version`) and `brand-updating` (reads/writes dimensions).

## Wiring
- Brandit: set `BRAND_API_URL` and `BRAND_API_TOKEN` (admin JWT) in its environment, then `POST /api/companies/<id>/publish`.
  Without both variables nothing is sent (HTTP 503).
- brand-updating: set `BRAND_API_URL` and `BRAND_API_TOKEN`; it then uses `CentralApiBrandSyncAdapter` instead of the local SQLite stub.
- New API: `POST /admin/brand/import`, `PUT /admin/brand/dimensions/{dimension}` (optimistic concurrency, returns `conflict` on stale version).
- `company_brands` gets `dimensions` (JSON text) and `version` (int). Existing Postgres DBs are migrated by `_migrate_existing_tables`.

## Not done
- No button in the Brandit UI for publish yet (API route only).
- Dimensions come from extracted evidence only; `claims_and_facts` and `dos_and_donts` are not filled by Brandit.
- Not tested against Postgres; tested on SQLite.
