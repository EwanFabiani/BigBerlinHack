# Brand Updating Subsystem

> Automated, concurrency-safe, risk-governed brand evolution subsystem for the BigBerlinHack platform.

The **Brand Updating** subsystem continuously monitors company communications and external brand signals, analyzes strategic shifts with a two-stage AI pipeline, and evolves canonical brand dimensions without manual copy-pasting, race conditions, or unverified rumors corrupting brand truth.

It is completely decoupled from the central Brand DB, Agent Skills, and MCP server, consuming brand identity dynamically via a pluggable adapter.

---

## 1. Overview & Architecture

```
                       [ 0..N Dynamic Information Sources ]
               (Tavily queries, URL feeds, bot@... IMAP, Inbound Webhooks)
                                      │
                                      ▼
                      [ Atomic Ingestion & Dedup ]
                  UNIQUE(content_hash) ON CONFLICT DO NOTHING
                                      │
                                      ▼
                         [ Dynamic Trust Engine ]
             Exact domain/prefix matching + provenance_verified check
                                      │
                                      ▼
                        [ Two-Stage AI Pipeline ]
           Stage 1: Reliability Assessment (Gemini / OpenAI / Mock)
           Stage 2: Risk Scoring & Dimension Diff Summarizer
                                      │
             ┌────────────────────────┴────────────────────────┐
             ▼                                                 ▼
       [ Auto-Apply ]                                   [ Review Queue ]
 Trusted + Low Risk + Rel >= 0.80             Medium / High Risk / External Sources
             │                                                 │
             │                                        [ Human Approval ]
             │                                        (CAS rowcount == 1)
             │                                                 │
             └────────────────────────┬────────────────────────┘
                                      ▼
                          [ BrandSyncAdapter ]
                         Atomic OCC (base_version)
                                      │
                                      ▼
                      [ Central Brand DB / Stub ]
                + Immutable Audit Log & 1-Click Undo
```

### Key Guarantees

- **Zero Local Brand Identity Hardcoding**: `brand_name`, canonical domains, social handles, and current dimensions are never defined in local `.env` files. They are fetched live via `BrandSyncAdapter.fetch_brand_context()`.
- **Dynamic `0..N` Information Sources**: No rigid enum restrictions. Register any number of `InformationSource` connectors (`brand_crawler`, `tavily_query`, `url_feed`, `email_inbox`, `inbound_webhook`) or push real-time events via `POST /api/ingest/events` and `POST /api/ingest/email`. See [brand_crawler/README.md](../brand_crawler/README.md) and [documentation/INTEGRATION.md](../documentation/INTEGRATION.md) for the exact crawl outputs and trust behavior.
- **Generic Trust Rules & Anti-Spoofing**: Trust is evaluated dynamically through `TrustRule` records (`url_prefix`, `url_domain`, `email_domain`, `source_id`). Unverified sources cannot claim elevated trust: evaluation strictly requires `provenance_verified = True` (cryptographic HMAC signatures, SPF/DKIM verification, or trusted connector fetch).
- **Comprehensive Concurrency & Race Protections**:
  - **SQLite WAL Mode & Write Locks**: `PRAGMA journal_mode=WAL;`, `busy_timeout=5000;`, and `BEGIN IMMEDIATE` write transactions prevent locking contention.
  - **Atomic Signal Deduplication**: Concurrent feed polls or duplicate webhook deliveries are safely discarded via `INSERT INTO raw_signals ... ON CONFLICT(content_hash) DO NOTHING`.
  - **Single-Flight Cycle Lock**: Background cycles acquire an in-memory `asyncio.Lock`. Concurrent cycle trigger requests immediately return `409 Conflict`.
  - **Optimistic Concurrency Control (OCC)**: Every candidate update tracks `base_version`. If the central brand state version advanced concurrently, updates to *different* dimensions rebase cleanly; concurrent updates to the *same* modified dimension route to `pending_review` with `conflict_detected=True`.
  - **Compare-and-Swap (CAS) Transitions**: Approving, rejecting, editing, or reverting updates runs atomic SQL (`UPDATE brand_updates SET status = ... WHERE id = ? AND status = ?`), requiring `rowcount == 1` and preventing double-approval race conditions.
- **Risk-Based Human-in-the-Loop Governance**: Low-risk changes from verified, trusted sources auto-apply; strategic pivots (e.g., positioning shifts, claims updates) or external signals pause in the Editorial Review Queue.
- **Immutable Audit Log & 1-Click Undo**: Every state transition persists before/after snapshots. Reverting an update invokes `BrandSyncAdapter.revert_brand_update(...)`, guarded against silent overwrites if a newer update modified that dimension (unless `force=True`).

---

## 2. Directory Structure

```text
brand-updating/
├── README.md
├── docs/superpowers/
│   ├── specs/2026-11-28-brand-updating-design.md
│   └── plans/2026-11-28-brand-updating-plan.md
├── backend/
│   ├── pyproject.toml
│   ├── .env.example
│   ├── app/
│   │   ├── main.py                  # FastAPI app & static SPA mount
│   │   ├── config.py                # Pydantic Settings
│   │   ├── db.py                    # SQLite WAL connection & schema
│   │   ├── models.py                # Domain enums & datatypes
│   │   ├── schemas.py               # Pydantic request/response schemas
│   │   ├── scheduler.py             # Background cycle scheduler
│   │   ├── adapters/
│   │   │   └── brand_sync.py        # BrandSyncAdapter protocol & templates
│   │   ├── ingestion/
│   │   │   ├── dedup.py             # SHA-256 content hashing & deduplication
│   │   │   ├── trust.py             # Dynamic TrustEvaluator & anti-spoofing
│   │   │   ├── connectors.py        # Pluggable source connectors
│   │   │   └── email_listener.py    # bot@... email intake & IMAP helper
│   │   ├── pipeline/
│   │   │   ├── prompts.py           # Two-stage LLM prompts
│   │   │   ├── evaluator.py         # AI Reliability & Risk Evaluator
│   │   │   └── routing_policy.py    # Auto-apply vs. review queue logic
│   │   ├── services/
│   │   │   ├── cycle_runner.py      # Single-flight orchestration & fault isolation
│   │   │   └── governance.py        # CAS Approve/Reject/Undo & audit logging
│   │   └── api/
│   │       └── routes.py            # REST endpoints
│   └── tests/
└── frontend/
    ├── package.json
    ├── vite.config.ts
    └── src/                         # React/Vite Editorial Dashboard
```

---

## 3. Quick Start (Windows PowerShell)

### Prerequisites
- Python `>= 3.12`
- Node.js `>= 22.12.0`

### 1. Environment Setup

Create the local `.env` file from `.env.example`:

```powershell
cd C:\Projekte\privat\bigberlin_hackathon\BigBerlinHack\brand-updating\backend
Copy-Item .env.example .env
```

Key configuration variables in `backend/.env.example`:
- `MOCK_EXTERNAL_APIS=auto` (default: runs deterministic mock AI & search when API keys are omitted)
- `TAVILY_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY` (optional for live external APIs)
- `CYCLE_INTERVAL_MINUTES=15` & `CYCLE_SCHEDULER_ENABLED=true`
- `DATABASE_PATH=brand_updating.db`
- `INGEST_WEBHOOK_SECRET=` (HMAC secret for inbound webhook verification)
- `IMAP_HOST`, `IMAP_PORT`, `IMAP_USER`, `IMAP_PASSWORD` (optional internal email intake)

---

### 2. Development Mode (Dual Server)

Run the backend and frontend in separate terminals with hot reload:

**Terminal 1 — Backend (`http://localhost:8000`):**
```powershell
cd C:\Projekte\privat\bigberlin_hackathon\BigBerlinHack\brand-updating\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

**Terminal 2 — Frontend (`http://localhost:5173`):**
```powershell
cd C:\Projekte\privat\bigberlin_hackathon\BigBerlinHack\brand-updating\frontend
npm install
npm run dev
```

---

### 3. Single-Port Demo Mode

Build the frontend static assets once and serve both the SPA and REST API from FastAPI on port `8000`:

```powershell
# 1. Build the production UI
cd C:\Projekte\privat\bigberlin_hackathon\BigBerlinHack\brand-updating\frontend
npm run build

# 2. Start unified server
cd C:\Projekte\privat\bigberlin_hackathon\BigBerlinHack\brand-updating\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

Open `http://localhost:8000` in your browser. All API routes are accessible under `/api/*` and the interactive dashboard is served at root `/`.

---

### 4. Running Verification Tests

**Backend Tests:**
```powershell
cd C:\Projekte\privat\bigberlin_hackathon\BigBerlinHack\brand-updating\backend
.\.venv\Scripts\python.exe -m pytest
```

**Frontend Tests & Type Check:**
```powershell
cd C:\Projekte\privat\bigberlin_hackathon\BigBerlinHack\brand-updating\frontend
npm test
npm run build
```

---

## 4. Partner Team Integration Guide

The subsystem interfaces with the central Brand DB through the `BrandSyncAdapter` protocol defined in `backend/app/adapters/brand_sync.py`.

During development and standalone demo runs, `LocalStubBrandSyncAdapter` seeds and persists an in-memory or SQLite-backed central brand snapshot (using sample identity `Klangwerk`, `klangwerk.example`, `@klangwerk_hq`).

To integrate your central Brand DB, replace or extend `PartnerBrandSyncAdapterTemplate`:

```python
# backend/app/adapters/brand_sync.py
from typing import Any
from app.models import BrandDimension
from app.schemas import BrandContextSnapshot, BrandSyncResult
# Import your central brand client or SDK here:
# from central_brand_client import CentralBrandClient

class PartnerBrandSyncAdapter:
    """Production adapter connecting Brand Updating to the central Brand service."""

    def __init__(self, central_client: Any) -> None:
        self.client = central_client

    async def fetch_brand_context(self) -> BrandContextSnapshot:
        """Fetch canonical company identity and current versioned dimensions."""
        payload = await self.client.get_brand_state()
        return BrandContextSnapshot(
            brand_id=payload["id"],
            brand_name=payload["name"],                 # e.g., "Klangwerk"
            canonical_domains=payload["domains"],       # e.g., ["klangwerk.example"]
            social_handles=payload["handles"],          # e.g., ["@klangwerk_hq"]
            version=payload["version"],
            dimensions=payload["dimensions"],           # dict of dimension -> value
            updated_at=payload["updated_at"],
        )

    async def push_brand_update(
        self,
        dimension: BrandDimension,
        new_value: str,
        expected_version: int,
        expected_before_value: str,
        metadata: dict[str, Any],
    ) -> BrandSyncResult:
        """Push an approved or auto-applied dimension update with Optimistic Concurrency Control."""
        response = await self.client.update_dimension(
            dimension=dimension.value,
            value=new_value,
            expected_version=expected_version,
            expected_before=expected_before_value,
            metadata=metadata,
        )
        if response.status == "conflict":
            return BrandSyncResult(
                applied=False,
                conflict=True,
                current_version=response.current_version,
                current_dimension_value=response.current_value,
                message=f"Version collision: {response.error_detail}",
            )

        return BrandSyncResult(
            applied=True,
            conflict=False,
            new_version=response.new_version,
            current_version=response.new_version,
            current_dimension_value=new_value,
            sync_ref=response.transaction_id,
            message="Successfully synchronized to central Brand DB.",
        )

    async def revert_brand_update(
        self,
        update_id: str,
        dimension: BrandDimension,
        restore_value: str,
        expected_current_value: str,
        force: bool = False,
        reason: str = "",
    ) -> BrandSyncResult:
        """Roll back a previous update in the central Brand DB."""
        response = await self.client.rollback_dimension(
            update_id=update_id,
            dimension=dimension.value,
            restore_value=restore_value,
            expected_current=expected_current_value,
            force=force,
            reason=reason,
        )
        return BrandSyncResult(
            applied=response.success,
            conflict=response.conflict,
            new_version=response.new_version,
            current_version=response.current_version,
            current_dimension_value=restore_value,
            sync_ref=response.rollback_id,
            message=reason or "Reverted in central Brand DB.",
        )
```

### Wiring the Adapter in FastAPI

In `backend/app/main.py`:

```python
# Switch from LocalStubBrandSyncAdapter to your production adapter:
# adapter = PartnerBrandSyncAdapter(central_client)
# app.state.brand_sync = adapter
```

Ingestion, trust evaluation, two-stage AI processing, human review queues, and audit trails remain identical regardless of the backing storage.
