# Design Spec: Brand Updating System (`brand-updating`)

**Date:** 2026-11-28  
**Branch:** `feat/brand-updating`  
**Isolated Directory:** `C:\Projekte\privat\bigberlin_hackathon\BigBerlinHack\brand-updating\`  
**Status:** Approved (v2)

---

## 1. Intent & Why

This module is the **Brand Updating** subsystem for the BigBerlinHack platform (*"The living home for a company's brand and design system: the one place every agent reads to make anything the outside world gets to see, feel unmistakably like your company"*).

While another team/system owns the central Brand DB, Brand Catching/Onboarding identity (`brand_name`, domains, handles), Agent Skills, MCP server, and main consumption API, brands evolve continuously: leadership announces strategic pivots (e.g., *"AI-first"*), intranet pages or changelogs announce messaging updates, internal mailing lists (`bot@...`) share company-wide shifts, and social channels (Instagram/TikTok) & news reflect emerging brand cues.

**Brand Updating** keeps the company's internal brand truth current without manual copy-pasting, without hardcoding fixed source types, and without race conditions or unverified social rumors corrupting canonical brand state.

---

## 2. Scope: Goals, Non-Goals, Anti-Goals

### Goals
1. **Central `BrandContext` via Adapter (`fetch_brand_context`):** `brand_name`, `canonical_domains`, `social_handles`, and current versioned `dimensions` are NOT configured locally in `.env`. They are fetched from the central system through `BrandSyncAdapter.fetch_brand_context()`.
2. **Open-Ended Dynamic Information Sources (`0..N`):** No hardcoded `"official_blog"` or `"ceo_post"` enums. Companies register any number (`0..N`) of `InformationSource` records (`tavily_query`, `url_feed`, `email_inbox`, `inbound_webhook`) — covering blogs, intranet pages, changelogs, internal mailers, Instagram/TikTok Tavily queries, or news — or push events directly via `POST /api/ingest/events` and `POST /api/ingest/email`.
3. **Generic Dynamic Trust Rules:** Trust is never tied to a fixed role label like `"CEO"`. Dynamic `TrustRule` records (`url_prefix`, `url_domain`, `email_domain`, `source_id`) determine `is_trusted_source`, gated strictly by verified provenance (`provenance_verified`).
4. **Race-Condition-Safe Concurrency:**
   - SQLite `WAL` mode + `busy_timeout=5000` + `BEGIN IMMEDIATE` write transactions.
   - Atomic deduplication via `UNIQUE(content_hash)` (`INSERT ... ON CONFLICT(content_hash) DO NOTHING`).
   - Single-Flight Cycle Lock (`asyncio.Lock`) preventing overlapping cycle runs (`409 Conflict`).
   - Optimistic Concurrency Control (`base_version` + per-dimension live comparison): concurrent updates to *different* dimensions rebase cleanly; concurrent updates to the *same* modified dimension never overwrite blindly and instead route to `pending_review` with `conflict_detected=True`.
   - SQL Compare-and-Swap (`WHERE status = ...` checking `rowcount == 1`) on Approve/Reject/Undo (`409 Conflict` on races/double-clicks).
5. **Two-Stage AI Pipeline (Reliability -> Risk & Summarizer) + Risk-Based Governance:**
   - `reliability_score < 0.50` -> `filtered_unreliable` (logged, never applied).
   - `is_trusted_source == True` AND `risk_level == "low"` AND `reliability_score >= 0.80` AND `not conflict_detected` -> **Auto-Apply** immediately via `BrandSyncAdapter.push_brand_update(...)`.
   - All medium/high risk shifts (e.g., *"AI-first"* positioning pivot), external/untrusted sources (news, Instagram, TikTok, unverified webhooks), or conflicting updates -> **`pending_review`** in the Dashboard.
6. **Immutable Audit Log & 1-Click Undo:** Every state transition records `before_snapshot` and `after_snapshot`. Undo reverts an applied update via `BrandSyncAdapter.revert_brand_update(...)` (guarding against silent overwrite if a newer update already changed that dimension unless `force=True`).
7. **High-Taste Editorial Dashboard:** React/Vite UI with Cycle Bar, Review Queue (Diff Cards + Conflict indicator + Inline Edit + Approve/Reject), Dynamic Sources & Trust Rules manager, Live Brand Context preview (`v{n}`), Signal/`bot@...` Simulator modal, and Responsive Audit Timeline with 1-Click Undo.

### Non-Goals
- Public impression/reach/follower analytics.
- Alignment linting or Boosting workflows.
- Building the central Brand Asset DB, Agent Skills, or MCP server.
- Inventing a speculative external HTTP schema for the partner API.

### Anti-Goals
- Storing company identity (`brand_name`, social handles) locally as static config instead of reading from central `BrandContext`.
- Assuming every company has a blog or fixed source list.
- Silent Lost Updates when background cycles, webhooks, and human approvals overlap.

---

## 3. Approaches Considered & Selection

- **Approach 1 (Selected): Python FastAPI + React/Vite + SQLite (WAL/CAS)** — Persistent Python process cleanly runs scheduled cycles, `bot@...` listeners, single-flight locks, atomic SQLite transactions, and clean Python `BrandSyncAdapter` functions, while Vite serves an editorial React dashboard (and FastAPI can serve `frontend/dist` on a single port).
- **Approach 2 (Rejected): Next.js Fullstack + SQLite** — Dev HMR interferes with background schedulers; weaker Python/IMAP/feed ergonomics.
- **Approach 3 (Rejected): Redis + Multi-Worker Queue** — Unnecessary infrastructure complexity for hackathon scale.

---

## 4. Architecture, Interfaces & Concurrency Model

### 4.1 Folder Layout
```text
brand-updating/
├── .gitignore
├── README.md
├── docs/superpowers/
│   ├── specs/2026-11-28-brand-updating-design.md
│   └── plans/2026-11-28-brand-updating-plan.md
├── backend/
│   ├── pyproject.toml
│   ├── .env.example
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── db.py
│   │   ├── models.py
│   │   ├── schemas.py
│   │   ├── scheduler.py
│   │   ├── adapters/brand_sync.py
│   │   ├── ingestion/{dedup.py,trust.py,connectors.py,email_listener.py}
│   │   ├── pipeline/{prompts.py,evaluator.py,routing_policy.py}
│   │   ├── services/{cycle_runner.py,governance.py}
│   │   └── api/routes.py
│   └── tests/
└── frontend/
    ├── package.json
    ├── vite.config.ts
    └── src/
```

### 4.2 Domain Types & Dynamic Registries
- `BrandDimension`: `"positioning"` | `"tone_of_voice"` | `"messaging_pillars"` | `"visual_social_style"` | `"claims_and_facts"` | `"dos_and_donts"`
- `ConnectorKind`: `"tavily_query"` | `"url_feed"` | `"email_inbox"` | `"inbound_webhook"`
- `TrustRuleKind`: `"url_prefix"` | `"url_domain"` | `"email_domain"` | `"source_id"`
- `RiskLevel`: `"low"` | `"medium"` | `"high"`
- `UpdateStatus`: `"pending_review"` | `"auto_applied"` | `"approved"` | `"rejected"` | `"reverted"` | `"filtered_unreliable"`

### 4.3 `BrandSyncAdapter` Protocol (No Hardcoded External API)
```python
class BrandSyncAdapter(Protocol):
    async def fetch_brand_context(self) -> BrandContextSnapshot: ...
    async def push_brand_update(
        self,
        dimension: BrandDimension,
        new_value: str,
        expected_version: int,
        expected_before_value: str,
        metadata: dict[str, Any],
    ) -> BrandSyncResult: ...
    async def revert_brand_update(
        self,
        update_id: str,
        dimension: BrandDimension,
        restore_value: str,
        expected_current_value: str,
        force: bool = False,
        reason: str = "",
    ) -> BrandSyncResult: ...
```
- `LocalStubBrandSyncAdapter` seeds and persists central `stub_brand_context` (using neutral `.example` data such as `Klangwerk`, `klangwerk.example`, `@klangwerk_hq`) and enforces versioned OCC inside `BEGIN IMMEDIATE`.
- `PartnerBrandSyncAdapterTemplate` documents the three hook methods raising `NotImplementedError` for partner team drop-in.

### 4.4 SQLite Schema & Concurrency Controls
- Pragmas on every connection: `PRAGMA journal_mode=WAL;`, `PRAGMA busy_timeout=5000;`, `PRAGMA foreign_keys=ON;`.
- Tables: `information_sources`, `trust_rules`, `raw_signals` (`content_hash TEXT UNIQUE`), `brand_updates` (`base_version INTEGER`, `conflict_detected INTEGER`, `source_id TEXT`), `audit_logs` (immutable), `cycle_runs`, `stub_brand_context`.
- State transitions (`approve`, `reject`, `undo`) execute inside `BEGIN IMMEDIATE` with `UPDATE brand_updates SET ... WHERE id = ? AND status = ?` (checking `rowcount == 1`, raising `409 Conflict` otherwise).

---

## 5. Klare Aufgabenverteilung (5 Parallel-Ready Modules)

1. **Modul A (`backend/app/db.py`, `models.py`, `schemas.py`, `adapters/brand_sync.py`):** SQLite WAL/CAS layer, dynamic `InformationSource` & `TrustRule` CRUD, `BrandSyncAdapter` protocol, `LocalStubBrandSyncAdapter` with OCC, and `PartnerBrandSyncAdapterTemplate`.
2. **Modul B (`backend/app/ingestion/*`):** Atomic dedup (`ON CONFLICT DO NOTHING`), `TrustEvaluator` (with `provenance_verified` anti-spoofing and exact host/subdomain checks), pluggable `ConnectorRegistry` (`tavily_query`, `url_feed`, `email_inbox`, custom runtime connectors), and `bot@...` email normalizer/IMAP helper.
3. **Modul C (`backend/app/pipeline/*`):** Two-stage AI Reliability Check & Summarizer/Risk Scorer (Gemini/OpenAI HTTP JSON mode + deterministic mock fallback) and `decide_route()` policy.
4. **Modul D (`backend/app/services/*`, `scheduler.py`, `api/routes.py`, `main.py`):** Single-flight `CycleRunner` (per-source fault isolation + OCC conflict detection), race-safe `GovernanceService` (CAS Approve/Edit/Reject/Undo + immutable `audit_logs`), background scheduler, and FastAPI endpoints + static SPA mount.
5. **Modul E (`frontend/src/*`):** Editorial Brand-Updating Dashboard implementing `modern-web-guidance` standards (`<dialog closedby="any">` + pointerdown/up fallback, responsive `@container` audit table, accessible `[role="tablist"]` tabs) with Cycle Bar, Diff Review Queue, Dynamic Sources & Trust Rules manager, Live Brand Context preview, Demo Simulator, and 1-Click Undo.
