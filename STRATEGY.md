# BigBerlinHack — Unified Architecture & Two-Branch Build Strategy

* **Last updated:** 2026-11-29 02:55 CET
* **Track:** Living Brand & Design System (Home + Proactive Onboarding + Brand in Action)
* **Core Thesis:** Scale leadership's brand judgment into **80% of everyday company workflows** (deterministic guardrails & automatic verification) while preserving **20% builder creativity** (controlled deviation + bottom-up promotion).

---

## 1. North-Star Architecture (Whiteboard Modules `1–6` + Tech Partners + Track Loops)

```text
[Module 1: Onboarding Input]                    [Module 1.5: Auto Crawling]
Gradium Voice (00_interview_raw.json)           Brandit URL/CSS/SVG Extractor
Raw docs / READMEs + 2FA Sign-Up/Login          Tavily Web/Review Discovery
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
         • Postgres/SQLModel: CompanyBrand + brand_dna + dimensions
           + exemplars + OCC version + 2FA Auth + Aikido Security Guard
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
| **1. Onboarding Input** | `Gradium`, `2FA` | Voice interview (`00_interview_raw.json` per `voice_onboarding_protocol.md`) + plain text/README upload + `2FA`-protected Admin sign-up/login. |
| **1.5 Auto Crawling** | `Tavily` | `brandit-onboarding/` extracts existing site CSS/SVG/logos; `Tavily` discovers press/product/review footprint without inventing unverified claims. |
| **2. Brand DNA & Sorter** | `DeepMind` | `brandpipe` converts non-branding facts into quote-backed `01_profile.json` + `brand_dna.json` (`1.0σ–2.0σ` green-zone slider + WCAG AA). **Inbound Shortcut Sorter** quarantines one-off CSS/copy mistakes; adds `1–2` contrastive `exemplars` (`good_example`, `anti_example`, `why_it_works`, `<300 tokens`). |
| **3. Storage & Playbook** | `2FA`, `DeepMind` | Central `api/` stores canonical `brand_dna`, `dimensions`, `exemplars`, logos, and OCC `version`; compiles **how/why/when** Playbook rules tailored by `task_type` and company maturity. |
| **4. Live Updating** | `DeepMind`, `Tavily` | `brand-updating/` watches internal webhooks (`Slack`/release notes), email, feeds, and `Tavily`; routes low-risk verified facts to auto-apply and strategic pivots to human review; supports **Bottom-Up Promotion** of `20%` builder wins. |
| **5. Internal Comms & Action** | `DeepMind` | `/skills/BRAND.md` + `mcp_server/` delivers `80_guardrail` vs. `20_creative` context and runs **`verify_brand_output`** (deterministic $\Delta E_{2000}$/WCAG/refusal check + Gemini taste/human-escalation gate). |
| **6. Add-Ons** | `DeepMind` | Isolated 4-criterion Econ-Psych Tradeoff Evaluator (`MAYA`, `Processing Fluency`, `Costly Signaling`, `Asset Coherence`), Gemini Imagen concepts (SVG fallback), and Belief $\times$ Review friction alerts. |
| **Security (Cross-Cut)** | `Aikido` | `Aikido` repo/runtime scanning + SSRF IP block + `defusedxml` XXE protection + HMAC webhooks + Argon2id/SHA-256 tokens + pre-LLM PII/secret redaction. |

---

## 2. Built vs. Remaining Gaps (Ground-Truth Audit)

| Component | Current State | Remaining Work |
|---|---|---|
| **Central Brand API** (`api/`) | **~85% built.** Auth, Postgres/SQLModel, logos, employee tokens, `/skills/BRAND.md`, `dimensions`, OCC `version`, `/brand/import`. | Add `2FA` (TOTP), `brand_dna` + `exemplars` storage, `/admin/brand/onboard`, `/admin/brand/crawl`, `/employee/context?task_type=&mode=`, `/employee/verify`. |
| **BrandDNA Formula** (`../src/brandpipe/` $\to$ `brandpipe/`) | **100% built & passing 6/6 smoke tests** in workspace root (`ingest`, `stage1–5`, `zlib` NCD + `coloraide` $\Delta E_{2000}$, WCAG AA, SVG Board). | Port into `BigBerlinHack/brandpipe/`, add Inbound Shortcut Sorter + `<=2` `exemplars`, and expose via `api/` + Frontend. |
| **URL Crawler** (`brandit-onboarding/`) | **~80% built.** HTML/CSS/SVG scraper, `vtracer` vectorization, `/api/compare`, `publish()` to central API. | Add UI Publish trigger + wire `Tavily` enrichment & Shortcut Sorter via `/admin/brand/crawl`. |
| **Live Updater** (`brand-updating/`) | **~85% built.** SQLite WAL, HMAC webhooks, `Tavily`/feed/IMAP, 2-stage Gemini evaluator, review queue, undo, `CentralApiBrandSyncAdapter`. | Move off port `8000` to **`:8002`**, add company-app release webhook bridge, support `exemplars` / bottom-up promotion, add to `docker-compose.yml`. |
| **MCP & Verifier** (`mcp_server/`) | **~50% built.** 4 employee tools (`stdio` + `streamable-http` `:8001`). | Add `task_type` + `mode` (`80_guardrail`/`20_creative`), add `verify_brand_output` tool, extend `propose_brand_change` to `dimensions`/`exemplars`. |
| **Frontend UI** (`api/app/static/`, `brand-updating/frontend/`, `brandit-onboarding/index.html`) | **Split across 3 static UIs.** Core dashboard lacks `dimensions`, `brand_dna`, `1–2σ` slider, voice/URL triggers, and verifier demo. | Unify or wire all new endpoints cleanly on `sync/frontend`. |

---

## 3. Two-Computer Branch & Disjoint File Ownership

Sync branches: **`sync/backend`** (this machine) $\leftrightarrow$ **`sync/frontend`** (other machine).
**Rule:** Never edit files owned by the other branch without explicit human coordination.

| Branch | Owned Paths (Exclusive Write Access) |
|---|---|
| **`sync/backend`** | `api/app/**` *(except `api/app/static/**`)*, `api/requirements.txt`, `api/Dockerfile`, `brandpipe/**`, `data/**`, `mcp_server/**`, `brand-updating/backend/**`, `brandit-onboarding/server.py`, `brandit-onboarding/engine.py`, `scripts/**`, `docker-compose.yml`, `STRATEGY.md`, `PROGRESS.md`, `DECISIONS.md` |
| **`sync/frontend`** | `frontend/**`, `api/app/static/**`, `brand-updating/frontend/**`, `brandit-onboarding/index.html` |

---

## 4. Fixed Port & API Contract

| Service | Port | Key Endpoints / Transport |
|---|---|---|
| **Central Brand API** (`api/`) | **`:8000`** | `/health`, `/skills/BRAND.md`, `/api/v1/auth/{register,login,me,2fa/*}`, `/api/v1/admin/brand` (`GET`/`PUT`/`PATCH`, includes `dimensions`, `version`, `brand_dna`, `exemplars`), `/api/v1/admin/brand/import`, `/api/v1/admin/brand/onboard`, `/api/v1/admin/brand/crawl`, `/api/v1/admin/requests/*`, `/api/v1/employee/{brand,logos,context,verify,requests}` |
| **Employee MCP Server** (`mcp_server/`) | **`:8001`** | Streamable HTTP `/mcp` (`get_brand_context`, `get_brand_guidelines`, `verify_brand_output`, `propose_brand_change`, `list_my_change_requests`) |
| **Brand Updating Service** (`brand-updating/backend/`) | **`:8002`** | `/api/cycles/run`, `/api/updates/*`, `/api/ingest/{events,email}`, `/api/sources/*`, `/api/trust-rules/*`, `/api/audit` |
| **Brandit Extractor** (`brandit-onboarding/`) | **`:8003`** | `/api/jobs`, `/api/extract`, `/api/vectorize`, `/api/companies/{id}/publish` |
| **Frontend Dev Server** (`sync/frontend`) | **`:5173`** | Proxies `/api/*` $\to$ `:8000` (and `/updating-api/*` $\to$ `:8002` if unified) |

---

## 5. Open `⚑ DECISIONS` Before Heavy Wave 1 Coding

1. **2FA (`2FA` on whiteboard):** TOTP (`pyotp` + QR) in `api/app/auth.py` with demo bypass toggle, or external sponsor SDK?
2. **Aikido & Gradium integration depth:** `Aikido` GitHub/CI scan + ASGI security headers/rate-guard & `Gradium` JSON/text ingest on `/admin/brand/onboard`, vs. live proxy inside `api/`?
3. **Canonical `BrandDNA` + `exemplars`:** Port `brandpipe/` into `BigBerlinHack/brandpipe/`, add `<=2` contrastive `exemplars` (`<300 tokens`), persist `brand_dna_json` on `CompanyBrand`.
4. **Wave 1 Parallel Backend Split:** B1 (`api/` + `brandpipe/`), B2 (`mcp_server/` + Verifier), B3 (`brand-updating/` `:8002` + `docker-compose.yml`).
