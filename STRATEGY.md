# BigBerlinHack — Unified Architecture & Two-Branch Build Strategy

* **Last updated:** 2026-11-29 03:38 CET
* **Track:** Living Brand & Design System (Home + Proactive Onboarding + Brand in Action)
* **Core Thesis:** Scale leadership's brand judgment into **80% of everyday company workflows** (deterministic guardrails & automatic verification) while preserving **20% builder creativity** (controlled deviation + bottom-up promotion).
* **Scope Guard:** Two laptops only (`sync/backend` + `sync/frontend`), integrating existing repo modules. **No live Gradium voice/mic integration**—Module 1 ingests `00_interview_raw.json`, plain transcripts, or READMEs.

---

## 1. North-Star Architecture (Whiteboard Modules `1–6` + Tech Partners + Track Loops)

```text
[Module 1: Onboarding Input]                    [Module 1.5: Auto Crawling]
Transcript / 00_interview_raw.json / README     Brandit URL/CSS/SVG Extractor
+ Vonage 2FA Sign-Up/Login (No Live Mic)        Tavily Web/Review Discovery
                 │                                            │
                 └──────────────────┬─────────────────────────┘
                                    ▼
         [Module 2: Input -> Brand DNA + Inbound Mistake Sorter]
         • DeepMind (Gemini) extraction + Verbatim Quote Verification
         • Intentional-vs.-Shortcut Sorter (quarantines local CSS/copy noise)
         • zlib NCD + coloraide CIEDE2000 1.0σ–2.0σ MAYA Green-Zone Slider
         • WCAG AA (>= 4.5:1) Guard + <=2 Contrastive Exemplars (<300 tok)
                                    │
                                    ▼
         [Module 3: Central Brand Storage & Playbook Engine (:8000)]
         • Postgres/SQLModel: CompanyBrand (3A: embeds brand_dna + exemplars)
           + dimensions + OCC version + Vonage 2FA + Aikido Security Guard
         • Compiles raw brand tokens into task-aware Playbooks (80% / 20%)
                 │                                    ▲
                 ▼                                    │ (OCC + Audit + Undo)
[Module 5: Internal Brand Communication (:8001)]      │
• /skills/BRAND.md one-shot agent bootstrap           │
• MCP get_brand_context(task_type, mode=80|20)        │
• MCP verify_brand_output (ΔE/WCAG/refusals +         │
  Gemini taste check & "Human Review Needed" flag)    │
• MCP propose_brand_change ──► [Bottom-Up Sorter] ────┼──► [Module 4: Live Auto-Update (:8002)]
                                                      │    DeepMind 2-stage Reliability & Risk
                                                      │    Tavily + Company App HMAC Webhook
                                                      │    Auto-Apply (low risk) / Queue (med/high)
                                                      ▼
                                            [Module 6: Add-Ons]
                                            • 4-Criterion Econ-Psych Tradeoff Evaluator
                                            • Gemini Imagen Concept Visual (SVG fallback)
                                            • Belief × User-Review Friction Detector
```

### Module & Tech-Partner Mapping

| Whiteboard Module | Partners | Function & Track-Winning Upgrade |
|---|---|---|
| **1. Onboarding Input** | `Vonage` | Plain text, README, or `00_interview_raw.json` upload (per `voice_onboarding_protocol.md`) + `Vonage Verify v2` 2FA-protected Admin login/step-up approval. **No live voice/mic UI.** |
| **1.5 Auto Crawling** | `Tavily` | `brandit-onboarding/` extracts existing site CSS/SVG/logos; `Tavily` discovers press/product/review footprint without inventing unverified claims. |
| **2. Brand DNA & Sorter** | `DeepMind` | `brandpipe` converts non-branding facts into quote-backed `01_profile.json` + `brand_dna.json` (`1.0σ–2.0σ` green-zone slider + WCAG AA). **Inbound Shortcut Sorter** quarantines one-off CSS/copy mistakes; adds `1–2` contrastive `exemplars` (`good_example`, `anti_example`, `why_it_works`, `<300 tokens`). |
| **3. Storage & Playbook** | `Vonage`, `DeepMind` | Central `api/` stores `CompanyBrand` (**Decision 3A:** embeds `brand_dna` + `exemplars` alongside auto-synced flat fields, `dimensions`, logos, and OCC `version`); compiles **how/why/when** Playbook rules by `task_type` and company maturity. |
| **4. Live Updating** | `DeepMind`, `Tavily` | `brand-updating/` watches internal webhooks (`Slack`/release notes), email, feeds, and `Tavily`; routes low-risk verified facts to auto-apply and strategic pivots to human review; supports **Bottom-Up Promotion** of `20%` builder wins. |
| **5. Internal Comms & Action** | `DeepMind` | `/skills/BRAND.md` + `mcp_server/` delivers `80_guardrail` vs. `20_creative` context and runs **`verify_brand_output`** (deterministic $\Delta E_{2000}$/WCAG/refusal check + Gemini taste/human-escalation gate). |
| **6. Add-Ons** | `DeepMind` | Isolated 4-criterion Econ-Psych Tradeoff Evaluator (`MAYA`, `Processing Fluency`, `Costly Signaling`, `Asset Coherence`), Gemini Imagen concepts (SVG fallback), and Belief $\times$ Review friction alerts. |
| **Security (Cross-Cut)** | `Aikido` | **Most Secure Build (€1,000):** `Aikido` repo/container/SAST cleanup (strict CORS, no hardcoded compose secrets, `httpx` over unguarded `urlopen`, non-root containers) + SSRF IP block + `defusedxml` + HMAC + Argon2id/SHA-256 + pre-LLM PII redaction. |

---

## 2. Built vs. Remaining Gaps (Ground-Truth Audit)

| Component | Current State | Remaining Work |
|---|---|---|
| **Central Brand API** (`api/`) | **~85% built.** Auth, Postgres/SQLModel, logos, employee tokens, `/skills/BRAND.md`, `dimensions`, OCC `version`, `/brand/import`. | Add `Vonage` Verify v2 2FA endpoints, `brand_dna` + `exemplars` column (**3A**), `/admin/brand/onboard`, `/admin/brand/crawl`, `/employee/context?task_type=&mode=`, `/employee/verify`, Aikido hardening. |
| **BrandDNA Formula** (`../src/brandpipe/` $\to$ `brandpipe/`) | **100% built & passing 6/6 smoke tests** in workspace root (`ingest`, `stage1–5`, `zlib` NCD + `coloraide` $\Delta E_{2000}$, WCAG AA, SVG Board). | Port into `BigBerlinHack/brandpipe/`, add Inbound Shortcut Sorter + `<=2` `exemplars`, and expose via `api/` + Frontend. |
| **URL Crawler** (`brandit-onboarding/`) | **~80% built.** HTML/CSS/SVG scraper, `vtracer` vectorization, `/api/compare`, `publish()` to central API. | Wire `Tavily` enrichment & Shortcut Sorter via `/admin/brand/crawl` + replace `urlopen` for Aikido scan. |
| **Live Updater** (`brand-updating/`) | **~85% built.** SQLite WAL, HMAC webhooks, `Tavily`/feed/IMAP, 2-stage Gemini evaluator, review queue, undo, `CentralApiBrandSyncAdapter`. | Move off port `8000` to **`:8002`**, add company-app release webhook bridge, support `exemplars` / bottom-up promotion, add to `docker-compose.yml`. |
| **MCP & Verifier** (`mcp_server/`) | **~50% built.** 4 employee tools (`stdio` + `streamable-http` `:8001`). | Add `task_type` + `mode` (`80_guardrail`/`20_creative`), add `verify_brand_output` tool, extend `propose_brand_change` to `dimensions`/`exemplars`. |
| **Frontend UI** (`api/app/static/`, `brand-updating/frontend/`, `brandit-onboarding/index.html`) | **Split across 3 static UIs.** Core dashboard lacks `dimensions`, `brand_dna`, `1–2σ` slider, 2FA modal, and verifier demo. | Unify or wire all new endpoints cleanly on `sync/frontend` (no voice/mic UI). |

---

## 3. Two-Computer Branch & Disjoint File Ownership

Sync branches: **`sync/backend`** $\leftrightarrow$ **`sync/frontend`** (both live on GitHub).
**Rule:** Never edit files owned by the other branch without explicit human coordination.

| Branch | Owned Paths (Exclusive Write Access) |
|---|---|
| **`sync/backend`** | `api/app/**` *(except `api/app/static/**`)*, `api/requirements.txt`, `api/Dockerfile`, `brandpipe/**`, `data/**`, `mcp_server/**`, `brand-updating/backend/**`, `brandit-onboarding/server.py`, `brandit-onboarding/engine.py`, `scripts/**`, `docker-compose.yml`, `STRATEGY.md`, `PROGRESS.md`, `DECISIONS.md` |
| **`sync/frontend`** | `frontend/**`, `api/app/static/**`, `brand-updating/frontend/**`, `brandit-onboarding/index.html` |

---

## 4. Fixed Port & API Contract (Frontend Build Target)

| Service | Port | Key Endpoints / Transport |
|---|---|---|
| **Central Brand API** (`api/`) | **`:8000`** | `/health`, `/skills/BRAND.md`, `/api/v1/auth/{register,login,me,2fa/start,2fa/verify}`, `/api/v1/admin/brand` (`GET`/`PUT`/`PATCH`), `/api/v1/admin/brand/import`, `/api/v1/admin/brand/onboard`, `/api/v1/admin/brand/crawl`, `/api/v1/admin/requests/*`, `/api/v1/employee/{brand,logos,context,verify,requests}` |
| **Employee MCP Server** (`mcp_server/`) | **`:8001`** | Streamable HTTP `/mcp` (`get_brand_context`, `get_brand_guidelines`, `verify_brand_output`, `propose_brand_change`, `list_my_change_requests`) |
| **Brand Updating Service** (`brand-updating/backend/`) | **`:8002`** | `/api/cycles/run`, `/api/updates/*`, `/api/ingest/{events,email}`, `/api/sources/*`, `/api/trust-rules/*`, `/api/audit` |
| **Brandit Extractor** (`brandit-onboarding/`) | **`:8003`** | `/api/jobs`, `/api/extract`, `/api/vectorize`, `/api/companies/{id}/publish` |
| **Frontend Dev Server** (`sync/frontend`) | **`:5173`** | Proxies `/api/*` $\to$ `:8000`, `/updating-api/*` $\to$ `:8002`, `/crawl-api/*` $\to$ `:8003` |

### Locked Data Contracts (`3A` + `Vonage 2FA`)

1. **`CompanyBrand` response (`GET /api/v1/admin/brand` & `GET /api/v1/employee/context`):**
   - Preserves existing flat fields (`company_id`, `name`, `font`, `primary_color`, `secondary_color`, `story`, `target_customers`, `values`, `dimensions`, `version`, `updated_at`).
   - Adds **`brand_dna: BrandDNA | null`**:
     - `palette`: `{primary, secondary, accent, background, surface, text_primary, wcag_contrast_ratio}`
     - `font_pairing_id`, `svg_motif`: `{primitive, angularity, stroke_weight, density}`
     - `anchor_level` (`0..100`), `tagline`, `positioning_statement`, `messaging_rules[]`, `tone_tags[]`, `belief_pillars[]` (with `verbatim_quote`)
     - `exemplars`: `[{kind: "good"|"anti", task_type, snippet, why_it_works}]` (max 2 items, `<300` tokens)
   - `GET /api/v1/employee/context?task_type=ui&mode=80_guardrail|20_creative` returns the tailored Playbook + `brand_dna`.

2. **Vonage 2FA Auth Contract (`/api/v1/auth/2fa/*`):**
   - `POST /api/v1/auth/2fa/start` `{destination, channel?: "sms"|"email", purpose: "login"|"approve_change"}` $\to$ `{request_id, channel, demo_mode}`
   - `POST /api/v1/auth/2fa/verify` `{request_id, code}` $\to$ `{verified: true, step_up_token}` (used for Admin login or high-risk `approve` header `X-2FA-Token`).

---

## 5. `⚑ DECISIONS` Gate

* **#2 Locked:** No live Gradium voice integration; integrate existing repo modules + DeepMind + Tavily + Aikido hardening.
* **#3 Locked (`3A`):** Embed `BrandDNA` + `<=2` contrastive `exemplars` directly inside `CompanyBrand` and auto-sync flat fields.
* **#1 Pending:** `Vonage Verify v2` implementation (`1A`: direct `httpx` REST vs. `1B`: official `vonage` Python SDK) $\to$ unlocks Wave 1 parallel backend build (`B1`, `B2`, `B3`).
