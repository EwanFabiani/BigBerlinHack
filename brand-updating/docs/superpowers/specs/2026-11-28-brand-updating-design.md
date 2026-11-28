# Design Spec: Brand Updating System (`brand-updating`)

**Date:** 2026-11-28  
**Branch:** `feat/brand-updating`  
**Isolated Directory:** `C:\Projekte\privat\bigberlin_hackathon\BigBerlinHack\brand-updating\`  
**Status:** Draft for User Approval

---

## 1. Intent & Why

This module is the **Brand Updating** subsystem for the BigBerlinHack platform (*"The living home for a company's brand and design system: the one place every agent reads to make anything the outside world gets to see, feel unmistakably like your company"*).

While another team/system owns the central Brand DB, Agent Skills, MCP server, and main consumption API, brands drift in reality every week: leadership announces strategic shifts (e.g., *"AI-first"*), the company blog publishes new product narratives, internal newsletters announce positioning changes, and the brand's Instagram/TikTok presence evolves.

**Brand Updating** keeps the company's internal brand truth continuously current without manual copy-pasting and without polluting the brand with unverified public noise. It captures internal and external signals on a cycle and via live listeners, verifies source reliability, summarizes concrete brand changes with AI, routes updates through risk-based Human-in-the-Loop governance, preserves an immutable Audit Log with 1-click Undo, and forwards confirmed updates via clean adapter functions to the partner system.

---

## 2. Scope: Goals, Non-Goals, Anti-Goals

### Goals
1. **Scheduled Update Cycle + Manual Trigger:** Periodic background cycle (configurable interval, plus a `"Run Cycle Now"` trigger for live demos) that queries **Tavily API** for latest News, Company Blog (supplemented by direct RSS/URL fetch), and publicly indexed **Instagram & TikTok Brand-Catching** signals.
2. **Event-Driven Internal Listening (`mithören`):**
   - Dedicated **`bot@...` internal email** intake via inbound HTTP webhook (`POST /api/ingest/email`), optional IMAP polling configured via `.env`, and a built-in **Demo Signal / Email Simulator** in the dashboard for reliable stage demos.
   - Blog watcher listening for official company blog posts.
3. **Deduplication:** Prevent repeated cycles from creating duplicate update cards via normalized source URL and SHA-256 content hash matching.
4. **Two-Stage AI Pipeline (Reliability Check -> Risk Scoring & Summarizer):**
   - Filters unreliable rumors/spam (`reliability_score < 0.50` -> `filtered_unreliable`).
   - Extracts structured brand diffs (`dimension`, `before_value`, `after_value`, `summary`, `rationale`, `citations`) and assigns `risk_level` (`low` | `medium` | `high`).
5. **Risk-Based Human-in-the-Loop Governance:**
   - **Auto-Apply:** Trusted internal/official sources (`bot_internal_email`, `ceo_post`, `official_blog`) with `risk_level == "low"` and `reliability_score >= 0.80` apply automatically and call the sync adapter immediately.
   - **Human Review Queue:** `medium` or `high` risk updates (e.g., strategic pivot like *"AI-first"*, tone-of-voice change, conflicting facts) OR external/social sources (`news`, `instagram`, `tiktok`) land in `pending_review` on the Dashboard where a human can **Approve**, **Edit & Approve**, or **Reject**.
6. **Immutable Audit Log & 1-Click Undo:** Every state transition writes an append-only audit entry with `before_snapshot` and `after_snapshot`. Any applied update (auto or human-approved) can be reverted in one click from the Audit Log, calling the adapter's revert function and restoring the prior brand state.
7. **Decoupled Adapter Functions (No Hardcoded External API):** All communication with the partner team's future Brand DB/API goes exclusively through three async Python functions in `BrandSyncAdapter` (`fetch_brand_state`, `push_brand_update`, `revert_brand_update`), backed out of the box by a local persistent `LocalStubBrandSyncAdapter` for standalone operation and demos.
8. **High-Taste Dashboard (Frontend):** Editorial, crisp React/Vite dashboard designed to showcase *Taste* and *Wow* (live cycle bar, diff-focused Review Queue, `bot@...` / CEO / social simulator, Live Brand State Preview showing what agents read, and Audit Timeline with 1-Click Undo).

### Non-Goals
- Public impression, reach, follower, or engagement analytics/tracking.
- Implementing the "Alignment" checker or "Boosting" workflows.
- Building the central Brand Asset DB, Agent Skills, or MCP Server (owned by the partner team).
- Multi-tenant authentication/RBAC (single-company hackathon workspace).

### Anti-Goals
- Auto-applying unverified social media rumors or low-reliability news directly into the active brand state.
- Hardcoding an invented external API schema or URL that breaks late hackathon integration with the partner team.
- Black-box AI summaries without source links/citations, risk reasoning, or instant rollback.
- Generic CRUD table clutter that undermines the hackathon *Taste* (20%) criterion.

---

## 3. Constraints

- **Workspace Isolation:** All files live strictly under `C:\Projekte\privat\bigberlin_hackathon\BigBerlinHack\brand-updating\` on branch `feat/brand-updating`. Do not modify files outside this subfolder.
- **Runtime Environment (Windows):** Python 3.12 (`uv` available) for backend; Node.js + `npm` for frontend. All file paths, scripts, and process commands must work on Windows.
- **API Keys & Offline/Test Resilience:**
  - Supports real `TAVILY_API_KEY` and LLM key (`GEMINI_API_KEY` or `OPENAI_API_KEY`) via `.env`.
  - Includes a deterministic mock/fallback mode (`MOCK_EXTERNAL_APIS=true` or automatic fallback when keys are unset in dev/test) so unit tests, CI, and offline stage demos work reliably without crashing.
- **Configurable Target Brand (Builder's Call):** Live Tavily queries (`news`, `blog`, `instagram`, `tiktok`) must work for whichever real company the team demos on stage without hardcoding a single fictional name. Therefore `BRAND_NAME`, `BRAND_DOMAIN`, `BLOG_URL`, `CEO_NAME`, `TRUSTED_CEO_URLS`, `INSTAGRAM_HANDLE`, and `TIKTOK_HANDLE` are configurable via `.env` and editable at runtime via `PATCH /api/cycle/config` in the Dashboard (seeded with a configurable default profile when no real brand is set yet, and paired with domain-matched mock fixtures when `MOCK_EXTERNAL_APIS=true`).
- **Instagram & TikTok Constraint:** Instagram and TikTok restrict unauthenticated direct scraping. The ingestion layer uses **Tavily API** (`site:instagram.com`, `site:tiktok.com`, brand handle/name queries) for publicly indexed posts/mentions, supplemented by webhook/simulator ingestion for live demo posts.
- **Single-Port Production/Demo Option:** FastAPI serves `/api/*` and can optionally serve the built `frontend/dist` static bundle on the same origin (`http://localhost:8000`) for one-command demos, alongside Vite dev server (`http://localhost:5173`) with `/api` proxy during development.

---

## 4. Approaches Considered & Selection

| Approach | Summary | Trade-offs | Decision |
| :--- | :--- | :--- | :--- |
| **1. FastAPI + React/Vite + local SQLite** | Persistent Python backend handles scheduler, Tavily, `bot@` email intake, AI pipeline, and adapter functions; local SQLite stores update/audit state; React/Vite renders the editorial dashboard. | Two languages (Python + TS) and two dev servers (mitigated by one-command start or FastAPI serving `dist/`). | **Selected** |
| **2. Next.js Fullstack + SQLite** | Single TS codebase with Next.js API routes and React UI. | Dev hot-reload interferes with background cycle timers; IMAP/scraping libraries weaker in Node; harder to isolate if partner team uses another stack. | Rejected |
| **3. Redis + Multi-Worker Queue** | Separate channel workers pushing events through Redis to AI workers. | Heavy infrastructure overhead for hackathon traffic; delays delivery with zero judging benefit. | Rejected |

**Why Approach 1 fits best:** A continuously running FastAPI service runs the scheduled update cycle and `bot@...` email listener cleanly without serverless timeouts, Python has first-class support for Tavily and structured LLM outputs, and keeping `brand-updating/` decoupled via adapter functions avoids merge conflicts with the rest of the hackathon team.

---

## 5. Architecture, Decisions & Builder's Calls

To keep requirements transparent, items are separated into **User-Decided Requirements** and **Builder's Calls (Technische Festlegungen)**.

### 5.1 User-Decided Requirements
- Scope is strictly **Brand Updating** (internal brand state updates, not public impression tracking).
- Inputs: periodic **Tavily API** cycle (News, Instagram/TikTok brand-catching, Blog) + internal listening (`bot@...` mailing list, Blog).
- Processing: Reliability check -> Summarizer AI -> Dashboard update.
- Governance: **Risk-based Human-in-the-Loop** (trusted sources like CEO posts & blog auto-update when low risk, otherwise require human review), with **Audit Log** and **Undo**.
- External Brand DB / Skill / MCP / Main API: **Out of scope** — replaced solely by clean adapter functions that fetch/push/revert brand updates.
- Stack & Location: **Approach 1** inside `C:\Projekte\privat\bigberlin_hackathon\BigBerlinHack\brand-updating\`.

### 5.2 Builder's Calls (Technische Festlegungen)

#### A. Repository Folder Layout
```text
brand-updating/
├── docs/superpowers/specs/2026-11-28-brand-updating-design.md
├── backend/
│   ├── pyproject.toml
│   ├── .env.example
│   ├── app/
│   │   ├── main.py                  # FastAPI app, lifespan scheduler, optional static dist mount
│   │   ├── config.py                # Settings via pydantic-settings (.env)
│   │   ├── db.py                    # SQLite connection & schema initialization
│   │   ├── models.py                # Enums & domain dataclasses / SQLite row mappers
│   │   ├── schemas.py               # Pydantic request/response & BrandUpdate DTOs
│   │   ├── adapters/
│   │   │   └── brand_sync.py        # BrandSyncAdapter Protocol + LocalStubBrandSyncAdapter + HTTP hook stub
│   │   ├── ingestion/
│   │   │   ├── dedup.py             # URL normalization + SHA-256 content hash check
│   │   │   ├── tavily_source.py     # News, Instagram, TikTok queries via Tavily API (+ fallback)
│   │   │   ├── blog_source.py       # Official blog fetcher (RSS/HTML + Tavily fallback)
│   │   │   └── email_listener.py    # Inbound bot@... normalizer + optional IMAP poller
│   │   ├── pipeline/
│   │   │   ├── prompts.py           # Structured prompts for Reliability, Summarizer & Risk Scoring
│   │   │   ├── evaluator.py         # Two-stage AI evaluator (+ deterministic mock fallback)
│   │   │   └── routing_policy.py    # Deterministic risk/trust routing rules
│   │   ├── services/
│   │   │   ├── cycle_runner.py      # Orchestrates fetch -> dedup -> evaluate -> route
│   │   │   └── governance.py        # Approve, Edit+Approve, Reject, Undo, Audit Log writer
│   │   └── api/
│   │       └── routes.py            # REST endpoints for Frontend & Webhook intake
│   └── tests/
│       ├── test_db_and_adapter.py
│       ├── test_ingestion.py
│       ├── test_pipeline_and_routing.py
│       └── test_api_and_undo.py
└── frontend/
    ├── package.json
    ├── vite.config.ts
    ├── index.html
    └── src/
        ├── api/client.ts
        ├── types/brand.ts
        ├── components/
        │   ├── CycleBar.tsx
        │   ├── ReviewQueue.tsx
        │   ├── DiffCard.tsx
        │   ├── BrandStatePreview.tsx
        │   ├── SignalSimulatorModal.tsx
        │   └── AuditTimeline.tsx
        ├── App.tsx
        └── index.css
```

#### B. Brand Dimensions & Domain Enums (Builder's Call)
- `SourceType`: `"bot_internal_email"` | `"ceo_post"` | `"official_blog"` | `"news"` | `"instagram"` | `"tiktok"`
- `BrandDimension`: `"positioning"` | `"tone_of_voice"` | `"messaging_pillars"` | `"visual_social_style"` | `"claims_and_facts"` | `"dos_and_donts"`
- `RiskLevel`: `"low"` | `"medium"` | `"high"`
- `UpdateStatus`: `"pending_review"` | `"auto_applied"` | `"approved"` | `"rejected"` | `"reverted"` | `"filtered_unreliable"`
- `CycleTrigger`: `"scheduled"` | `"manual"` | `"webhook"`

#### C. SQLite Persistence Schema (Local Operational State Only)
Local SQLite (`brand_updating.db`) holds operational state for this subsystem only:
1. `raw_signals`:
   - `id` (TEXT PK), `source_type` (TEXT), `source_name` (TEXT), `author` (TEXT), `title` (TEXT), `content` (TEXT), `url` (TEXT NULL), `content_hash` (TEXT UNIQUE), `published_at` (TEXT), `ingested_at` (TEXT), `cycle_run_id` (TEXT NULL), `raw_meta_json` (TEXT)
2. `brand_updates`:
   - `id` (TEXT PK), `signal_id` (TEXT FK -> `raw_signals.id`), `dimension` (TEXT), `title` (TEXT), `summary` (TEXT), `before_value` (TEXT), `after_value` (TEXT), `rationale` (TEXT), `citations_json` (TEXT), `reliability_score` (REAL), `reliability_reason` (TEXT), `risk_level` (TEXT), `risk_reason` (TEXT), `status` (TEXT), `reviewed_by` (TEXT NULL), `created_at` (TEXT), `applied_at` (TEXT NULL), `reverted_at` (TEXT NULL), `external_sync_ref` (TEXT NULL)
3. `audit_logs`:
   - `id` (TEXT PK), `update_id` (TEXT FK -> `brand_updates.id`), `action` (TEXT: `"filtered"` | `"queued"` | `"auto_applied"` | `"approved"` | `"edited_and_approved"` | `"rejected"` | `"undone"`), `actor` (TEXT: `"system:policy"` | `"human:dashboard"`), `note` (TEXT), `before_snapshot_json` (TEXT NULL), `after_snapshot_json` (TEXT NULL), `created_at` (TEXT)
4. `cycle_runs`:
   - `id` (TEXT PK), `trigger` (TEXT), `status` (TEXT: `"running"` | `"completed"` | `"failed"`), `signals_fetched` (INTEGER), `signals_new` (INTEGER), `updates_created` (INTEGER), `auto_applied_count` (INTEGER), `pending_review_count` (INTEGER), `filtered_count` (INTEGER), `error_message` (TEXT NULL), `started_at` (TEXT), `finished_at` (TEXT NULL)
5. `stub_brand_state`:
   - `id` (INTEGER PK CHECK id = 1), `brand_name` (TEXT), `version` (INTEGER), `state_json` (TEXT — maps every `BrandDimension` to its current text/list value), `updated_at` (TEXT). Used exclusively by `LocalStubBrandSyncAdapter` and replaced when wired to the partner team's real API.

#### D. Brand Sync Adapter Contract (Pure Functions / Protocol)
Because the partner team's API does not exist yet, all outbound/inbound brand-state calls go strictly through `BrandSyncAdapter`:

```python
class BrandSyncAdapter(Protocol):
    async def fetch_brand_state(self) -> BrandStateSnapshot:
        """Fetch the current canonical brand state used as 'before' context."""
        ...

    async def push_brand_update(self, update: BrandUpdatePayload) -> BrandSyncResult:
        """Apply a confirmed (auto or human-approved) brand update to the Brand Home."""
        ...

    async def revert_brand_update(
        self,
        update_id: str,
        restore_snapshot: BrandStateSnapshot,
        reason: str,
    ) -> BrandSyncResult:
        """Undo a previously pushed update by restoring the pre-update dimension/snapshot."""
        ...
```

- **Default Implementation:** `LocalStubBrandSyncAdapter` reads/writes `stub_brand_state` inside SQLite, seeded on first boot with a starter brand profile matching `BRAND_NAME` (covering positioning, tone of voice, messaging pillars, visual social style, claims & facts, dos & don'ts) so the dashboard works immediately out of the box.
- **Partner Integration Seam (User-Decided: No Speculative HTTP API):** Because the partner team's API contract does not exist yet, we do **not** implement speculative HTTP client calls or invent external endpoint schemas. Instead, `adapters/brand_sync.py` includes a documented `PartnerBrandSyncAdapterTemplate` (methods raising `NotImplementedError`) showing the exact three functions the partner integration will fill in later.

#### E. Ingestion Verification Rules for `ceo_post` and `bot@...` Email (Builder's Call)
- **`ceo_post` Ingestion & Provenance:** During scheduled/manual cycles, `ceo_post` signals are only tagged as `ceo_post` when fetched from explicitly configured `TRUSTED_CEO_URLS` (or official blog posts authored by `CEO_NAME` on `BRAND_DOMAIN`). Any general web/social mention of the CEO outside those allowlisted URLs is classified as `news`, `instagram`, or `tiktok` (so it always routes to `pending_review` and never auto-applies). `POST /api/ingest/signal` also accepts `ceo_post` for direct webhook/simulator demos.
- **`bot@...` Email Intake (`POST /api/ingest/email` + Optional IMAP):** Primary real-world intake is optional IMAP polling (configured via `IMAP_HOST`, `IMAP_USER`, `IMAP_PASSWORD`, `IMAP_FOLDER` in `.env`), supplemented by a flat JSON webhook `POST /api/ingest/email` (`sender`, `recipient`, `subject`, `body`, `received_at`) for internal scripts and the Dashboard simulator (no provider-specific SendGrid/Mailgun multipart adapters needed). If `INGEST_WEBHOOK_SECRET` is set in `.env`, `POST /api/ingest/email` requires a matching `X-Webhook-Secret` header. Incoming emails only qualify for `bot_internal_email` auto-apply trust when `sender` matches `ALLOWED_INTERNAL_EMAIL_DOMAINS` (e.g. `@company.com`); emails from non-allowlisted senders are downgraded to external `news`/`pending_review` so external spoofing cannot auto-apply.

#### F. Reliability Check, Risk Scoring & Routing Policy
1. **Stage 1 — Reliability Check:**
   - Evaluates source provenance, freshness, concrete evidence vs speculation, and corroboration.
   - Outputs `reliability_score` (`0.0`–`1.0`) and `reliability_reason`.
   - Any signal with `reliability_score < 0.50` is marked `filtered_unreliable`, logged in `audit_logs` (`action="filtered"`), and never enters the active brand state or review queue (visible under a "Filtered" tab/filter for transparency).
2. **Stage 2 — Summarizer & Risk Scoring:**
   - Compares the incoming signal against `await adapter.fetch_brand_state()`.
   - If the signal introduces **no material change** to any `BrandDimension`, no `BrandUpdate` is created (logged as no-op in cycle summary).
   - Otherwise produces `BrandUpdate` draft(s) with `dimension`, `before_value`, `after_value`, `summary`, `rationale`, `citations`, `risk_level`, and `risk_reason`.
3. **Deterministic Routing Policy (`routing_policy.py`):**
   - `TRUSTED_AUTO_SOURCES = {"bot_internal_email", "ceo_post", "official_blog"}`
   - **Auto-Apply** if and only if: `source_type in TRUSTED_AUTO_SOURCES` AND `risk_level == "low"` AND `reliability_score >= 0.80`.
     - Captures `before_snapshot = await adapter.fetch_brand_state()`, calls `push_brand_update()`, captures `after_snapshot`, sets status `auto_applied`, and writes `audit_logs` (`action="auto_applied"`).
   - **Human-in-the-Loop (`pending_review`)** in all other non-filtered cases:
     - Any `risk_level in ("medium", "high")` (including strategic pivots like *"AI-first"* even from a CEO post or `bot@...` email, tone-of-voice shifts, or contradicting existing facts).
     - Any external/social signal (`news`, `instagram`, `tiktok`), regardless of risk level, because external interpretations require human sign-off before altering internal brand truth.

#### G. Undo Semantics (Builder's Call)
- **Undo** is allowed on updates with status `auto_applied` or `approved`.
- When triggered (`POST /api/updates/{id}/undo`):
  - If the reverted update is the **latest applied update** for its `dimension`, `revert_brand_update` restores `before_snapshot` for that `dimension` cleanly.
  - If a **newer update already overwrote** the same `dimension`, the service restores the `before_value` from the undone update *or* warns and restores only the target `dimension` from `before_snapshot` while marking the undone item `reverted` and recording an immutable `undone` entry in `audit_logs` with the resulting `after_snapshot` (preserving full chronological traceability; no silent deletion).
- Clicking Undo on an already `reverted`, `rejected`, or `pending_review` update returns HTTP `409 Conflict`.

#### H. Backend REST API Surface
- `GET /api/health` -> service status, active mode (`live` vs `mock`), scheduler state.
- `GET /api/brand-state` -> current canonical state from `BrandSyncAdapter.fetch_brand_state()`.
- `GET /api/cycle/status` -> scheduler interval, next run, last `CycleRun`, recent runs.
- `POST /api/cycle/run` -> triggers an immediate update cycle (optional body to scope sources: `["news", "blog", "ceo_post", "instagram", "tiktok"]`).
- `PATCH /api/cycle/config` -> updates cycle interval minutes, pause/resume scheduler, `brand_name`, `brand_domain`, `blog_url`, `trusted_ceo_urls`, `instagram_handle`, or `tiktok_handle`.
- `POST /api/ingest/email` -> flat JSON webhook endpoint for `bot@...` internal emails (`sender`, `recipient`, `subject`, `body`, `received_at`; validates optional `X-Webhook-Secret` and `ALLOWED_INTERNAL_EMAIL_DOMAINS`).
- `POST /api/ingest/signal` -> generic ingestion / demo simulator endpoint (allows testing a CEO post, blog post, Insta/TikTok catch, or unreliable rumor live on stage).
- `GET /api/updates` -> filterable list (`?status=pending_review|applied|all|filtered`) joined with signal provenance.
- `POST /api/updates/{id}/approve` -> optional `{ "edited_after_value": "...", "edited_summary": "...", "note": "..." }`; applies via adapter + writes audit log.
- `POST /api/updates/{id}/reject` -> optional `{ "note": "..." }`; marks rejected + writes audit log.
- `POST /api/updates/{id}/undo` -> optional `{ "note": "..." }`; reverts via adapter + writes audit log.
- `GET /api/audit` -> chronological audit log entries with snapshots and actor metadata.

#### I. Dashboard UX & Visual Direction (Builder's Call)
- **Aesthetic Direction:** High-taste editorial brand-studio aesthetic (warm off-white canvas, deep ink typography, crisp 1px borders, restrained accent color for risk/trust states — avoiding generic dark neon SaaS dashboards).
- **Primary Workspace Views:**
  1. **Top Cycle & Listening Bar:** Live status of the update cycle countdown, `"Run Cycle Now"` button, `bot@...` listener indicator, and `"Simulate Signal / Mail"` drawer button.
  2. **Human-in-the-Loop Review Queue (Main Focus):** Cards per pending update showing Source Badge (`bot@ Email`, `CEO Post`, `Blog`, `Instagram`, `TikTok`, `News`), Reliability meter, Risk badge (`Low`/`Medium`/`High` + reason), clean side-by-side or stacked **Before -> After** diff (inline editable before approval), citations, and `Approve` / `Reject` actions.
  3. **Live Brand State Panel:** Compact live view of what downstream agents currently read per `BrandDimension`, visibly flashing/updating when an auto-update or approval lands or when Undo reverts it.
  4. **Audit Log & Undo Timeline:** Filterable history showing `Auto-Applied`, `Approved`, `Rejected`, `Filtered (Unreliable)`, and `Reverted` events with expandable snapshot diff and **1-Click Undo** button on active applied updates.

---

## 6. Klare Aufgabenverteilung (5 Parallel-Ready Modules)

The system splits cleanly into five independent workstreams with explicit boundaries so multiple builders/subagents can develop and test in parallel:

| Module | Owner Scope & Files | Consumes | Produces | Verification Target |
| :--- | :--- | :--- | :--- | :--- |
| **Modul A: Core Domain, SQLite & Adapter** | `backend/pyproject.toml`, `config.py`, `db.py`, `models.py`, `schemas.py`, `adapters/brand_sync.py` | `.env` settings | SQLite schema/CRUD helpers, Pydantic DTOs, `BrandSyncAdapter` protocol + `LocalStubBrandSyncAdapter` | `pytest tests/test_db_and_adapter.py` (schema creation, seed state, stub push & revert) |
| **Modul B: Ingestion & Cycle Scheduler** | `ingestion/dedup.py`, `tavily_source.py`, `blog_source.py`, `email_listener.py`, `scheduler.py` | `config`, `db` (`raw_signals`, `dedup`), `Tavily API` | Normalized `RawSignal` records, dedup filter, periodic `APScheduler` job, `bot@...` email parser + IMAP poller | `pytest tests/test_ingestion.py` (dedup hash, Tavily mock/parse, Insta/TikTok query construction, `bot@` email normalization) |
| **Modul C: AI Reliability, Risk & Summarizer** | `pipeline/prompts.py`, `evaluator.py`, `routing_policy.py` | `RawSignal`, `BrandStateSnapshot` | `EvaluatedCandidate` (`reliability_score`, `risk_level`, `BrandDiff`), deterministic `route_decision()` (`auto_apply` / `pending_review` / `filtered_unreliable`) | `pytest tests/test_pipeline_and_routing.py` (unreliable filter, low-risk CEO auto-apply, high-risk "AI-first" pivot -> review, social source -> review) |
| **Modul D: Governance API, Cycle Runner & Undo** | `services/cycle_runner.py`, `services/governance.py`, `api/routes.py`, `main.py` | Modul A + B + C | FastAPI endpoints, atomic approval/reject/undo with `audit_logs` snapshots, cycle orchestration | `pytest tests/test_api_and_undo.py` (end-to-end cycle run, webhook ingest, approve/edit, 1-click undo restoring prior brand state, 409 on double-undo) |
| **Modul E: React/Vite Editorial Dashboard** | `frontend/` (`api/client.ts`, `types/brand.ts`, components, `App.tsx`, `index.css`) | Modul D REST API (`/api/*`) | Interactive dashboard: Cycle Bar, Diff Review Queue + inline edit, Live Brand State Preview, Signal/`bot@` Simulator, Audit Timeline + 1-Click Undo | `npm run build` + `npm run lint`/typecheck + live smoke test against FastAPI |

---

## 7. What's Left to the Builder

- Exact wording of LLM system prompts in `pipeline/prompts.py` and Tavily search query strings in `ingestion/tavily_source.py`.
- Exact typography pairing, spacing scale, and CSS tokens within the editorial brand-studio visual direction.
- Realistic preloaded hackathon demo scenarios in the Signal Simulator (e.g., an internal `bot@novapulse.ai` email announcing an *"AI-first"* strategic pivot, a low-risk CEO post confirming a new headquarters/launch date, an Instagram/TikTok aesthetic shift catch, and a low-reliability rumor that gets filtered automatically).
- Exact IMAP polling error-retry backoff details when optional IMAP credentials are provided.
