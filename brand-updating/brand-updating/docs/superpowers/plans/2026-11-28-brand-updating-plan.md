# Brand Updating Implementation Plan

> **For agentic workers:** Follow TDD (`RED -> GREEN -> REFACTOR`) strictly per task inside `C:\Projekte\privat\bigberlin_hackathon\BigBerlinHack\brand-updating\`.

**Goal:** Build the concurrency-safe Brand Updating backend (FastAPI + SQLite WAL/CAS + dynamic `0..N` sources & trust rules + AI reliability/risk pipeline + adapter seam) and editorial React/Vite dashboard.

**Architecture:** Python 3.12 FastAPI service running a single-flight cycle scheduler, pluggable connectors (`tavily_query`, `url_feed`, `email_inbox`, `inbound_webhook`), generic `TrustEvaluator`, two-stage AI evaluator, and OCC/CAS governance + undo over SQLite WAL, paired with a React/TypeScript Vite SPA.

**Tech Stack:** Python 3.12, `uv`, FastAPI, Pydantic v2, SQLite (`sqlite3` WAL), `httpx`, `feedparser`, `pytest`, React 18, TypeScript, Vite, Vitest, Testing Library.

**Spec:** [2026-11-28-brand-updating-design.md](../specs/2026-11-28-brand-updating-design.md)

## Global Constraints
- All files stay strictly inside `C:\Projekte\privat\bigberlin_hackathon\BigBerlinHack\brand-updating\`.
- No hardcoded external partner Brand API schema (`BrandSyncAdapter` protocol + `LocalStubBrandSyncAdapter` + `PartnerBrandSyncAdapterTemplate` only).
- Central `BrandContext` (`brand_name`, domains, handles, dimensions, `version`) comes strictly from `BrandSyncAdapter.fetch_brand_context()`, never local `.env`.
- Zero secrets or real private domains in tracked files (use `.example` RFC domains in fixtures/tests).
- Frontend overlays, responsive tables, and tabs follow `modern-web-guidance` (`dialog`, `light-dismiss-a-dialog`, `responsive-table`, `tabs`).

## Review Focus
1. **Stale Read / Lost Update:** Concurrent cycle + webhook touching the same `BrandDimension` during AI latency routes stale candidate to `pending_review` with `conflict_detected=True` instead of overwriting.
2. **Atomic Deduplication:** Concurrent/repeated ingestion of identical URLs or content hashes creates at most one `raw_signals` row (`ON CONFLICT(content_hash) DO NOTHING`).
3. **Spoofing Guard:** Unverified HTTP webhook spoofing a trusted `url_domain` or `email_domain` without `provenance_verified` is downgraded (`is_trusted_source=False` -> `pending_review`).
4. **CAS Double-Action Guard:** Concurrent double `Approve` or double `Undo` resolves `{200, 409}` and executes adapter mutation once.
5. **Undo Overwrite Guard:** Reverting an older update after a newer update changed the same dimension returns `409 Conflict` unless `force=True`.

---

### Task 1 (Modul A): Core Domain, SQLite WAL/CAS & `BrandSyncAdapter`
- **Files:** `backend/pyproject.toml`, `backend/.env.example`, `backend/app/config.py`, `backend/app/models.py`, `backend/app/schemas.py`, `backend/app/db.py`, `backend/app/adapters/brand_sync.py`, `backend/tests/test_db_and_adapter.py`
- **Produces:** `Database` helper (`WAL`, `immediate_transaction`), `BrandSyncAdapter`, `LocalStubBrandSyncAdapter`, `PartnerBrandSyncAdapterTemplate`, CRUD for `information_sources` & `trust_rules`.

### Task 2 (Modul B): Dynamic Ingestion (`0..N`), Generic Trust Evaluator & Atomic Dedup
- **Files:** `backend/app/ingestion/dedup.py`, `backend/app/ingestion/trust.py`, `backend/app/ingestion/connectors.py`, `backend/app/ingestion/email_listener.py`, `backend/tests/test_ingestion.py`
- **Produces:** `insert_raw_signal_if_new`, `TrustEvaluator`, `ConnectorRegistry`, `parse_inbound_email`.

### Task 3 (Modul C): AI Reliability Check, Summarizer & Risk Routing Policy
- **Files:** `backend/app/pipeline/prompts.py`, `backend/app/pipeline/evaluator.py`, `backend/app/pipeline/routing_policy.py`, `backend/tests/test_pipeline_and_routing.py`
- **Produces:** `BrandSignalEvaluator`, `decide_route`.

### Task 4 (Modul D): Cycle Runner, Race-Safe Governance/Undo, Scheduler & FastAPI Routes
- **Files:** `backend/app/services/governance.py`, `backend/app/services/cycle_runner.py`, `backend/app/scheduler.py`, `backend/app/api/routes.py`, `backend/app/main.py`, `backend/tests/test_api_and_concurrency.py`
- **Produces:** Complete REST API, single-flight cycle execution, OCC/CAS approve/reject/undo, immutable audit log, SPA static serving.

### Task 5 (Modul E): Editorial Brand-Updating Dashboard (`frontend/`)
- **Files:** `frontend/*`, `README.md`, `frontend/src/__tests__/App.test.tsx`
- **Produces:** Accessible editorial React dashboard (`CycleBar`, `ReviewQueue`, `DiffCard`, `SourcesAndTrustPanel`, `BrandStatePreview`, `AuditTimeline`, `SignalSimulatorDialog`).
