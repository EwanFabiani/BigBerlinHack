# BigBerlinHack — Unified Architecture & Two-Branch Build Strategy

* **Last updated:** 2026-11-29 04:43 CET
* **Track:** Living Brand & Design System (Home + Proactive Onboarding + Brand in Action)
* **Core Thesis:** Scale leadership's brand judgment into **80% of everyday company workflows** (deterministic guardrails & automatic verification) while preserving **20% builder creativity** (controlled deviation + bottom-up promotion).
* **Essential Onboarding Feature:** **5-Minute (`300s` default) Automated Gradium Voice Onboarding Agent** (`/api/v1/admin/brand/voice/*`) + text/README/`00_interview_raw.json` + `Brandit` URL crawler.

---

## 1. North-Star Architecture (Whiteboard Modules `1–6` + Tech Partners + Track Loops)

```text
[Module 1: 5-Min Gradium Voice Agent]           [Module 1.5: Auto Crawling]
POST/WS /admin/brand/voice/* (300s default)     Brandit URL/CSS/SVG Extractor
OR Transcript / 00_interview_raw.json / README  Tavily Web/Review Discovery
+ Vonage 2FA Sign-Up/Login & Approval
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
| **1. Onboarding Input** | `Gradium`, `Vonage` | **Essential Feature:** 5-minute (`300s` default) automated **Gradium** realtime voice interviewer (STT + TTS + anti-buzzword probe across 7 blocks in `voice_onboarding_protocol.md`) auto-publishing to `BrandDNA`, plus plain-text/README upload & `Vonage Verify v2` 2FA. |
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
| **Central Brand API** (`api/`) | **100% Backend Sprint Complete (`8/8` tests passing).** Auth + **Vonage 1A Verify v2 2FA**, Postgres/SQLModel (**3A** `brand_dna` + `anchors` + `exemplars`), vendored `brandpipe/`, `/admin/brand/onboard`, `<50ms` `/admin/brand/slider`, SSRF-safe `/admin/brand/crawl` + Shortcut Sorter, `/employee/context?task_type=&mode=`, `/employee/verify`, Aikido headers/CORS/non-root Dockerfile. | Live smoke check once `.env` keys (`GEMINI_API_KEY`, `VONAGE_API_KEY/SECRET`, `TAVILY_API_KEY`) are populated. |
| **BrandDNA Formula** (`api/app/brandpipe/`) | **100% Integrated.** Quote-verified `01_profile`, 5-anchor `02_brand_dna` with `<=2` contrastive `exemplars`, `zlib` NCD + `coloraide` $\Delta E_{2000}$ `1.0σ–2.0σ`, WCAG AA, `sorter.py`, `verifier.py`. | — |
| **URL Crawler** (`brandit-onboarding/`) | **Hardened & Port Fixed (`:8003`).** `B310` `urlopen` scheme checks fixed, CSS single-occurrence outlier filter in `brand_payload()`, SSRF-safe HTML/SVG extraction. | Frontend UI Publish button (`brandit-onboarding/index.html`, owned by `sync/frontend`). |
| **Live Updater** (`brand-updating/`) | **100% Backend Complete (`:8002`, `57/58` tests passing; 1 pre-existing dist miss).** Added `POST /api/webhooks/company-app` (GitHub/Slack/Generic + HMAC), Belief $\times$ User-Review Friction detector, CORS + security headers, `Dockerfile`, and `docker-compose.yml` service. | Build `brand-updating/frontend/dist` or wire into unified Frontend UI (`sync/frontend`). |
| **MCP & Verifier** (`mcp_server/`) | **100% Complete (`:8001`, `8/8` tests passing).** 5 tools: `get_brand_context(task_type, mode)`, `get_brand_guidelines`, `verify_brand_output`, `propose_brand_change` (14 labels incl. `dimensions` & `"exemplar"`), `list_my_change_requests`; non-root Dockerfile. | — |
| **Frontend UI** (`api/app/static/`, `brand-updating/frontend/`, `brandit-onboarding/index.html`) | **In progress on `sync/frontend`.** | Wire unified UI to live endpoints in Section 4 below (no voice/mic UI). |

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

## 5. `⚑ DECISIONS` Status (All Wave 1 Decisions Locked & Shipped)

* **#1 Locked (`1A`):** `Vonage Verify v2` via direct async `httpx` REST (`api/app/vonage_2fa.py`) with 0 new dependencies + `DEMO_2FA_BYPASS` sandbox fallback (`123456`).
* **#2 Updated (Gradium Re-enabled):** **5-Minute Automated Gradium Voice Agent** (`api/app/gradium_voice.py`, `gradium==0.6.5`) is the essential onboarding feature (`300s` default), paired with offline WAV/transcript fallback when `GRADIUM_API_KEY` is unset.
* **#3 Locked (`3A`):** `BrandDNA` + `<=2` contrastive `exemplars` embedded directly inside `CompanyBrand` with auto-synced flat fields.
* **#4 Locked & Complete:** Wave 1 parallel backend sprint (`B1`, `B2`, `B3`) + Gradium 5-min voice + Frontend compat bridges shipped on `origin/sync/backend`.
* **Additional Backend Endpoints Live for `sync/frontend`:**
  * **5-Min Gradium Voice Onboarding:**
    * `GET /api/v1/admin/brand/voice/protocol` $\to$ `{default_duration_budget_sec: 300, gradium_configured, blocks[]}`
    * `POST /api/v1/admin/brand/voice/sessions` (`{duration_budget_sec?: 300, voice_id?}`) $\to$ `{session_id, remaining_sec: 300, current_block_id, agent_text, agent_audio_wav_b64, gradium_live}`
    * `POST /api/v1/admin/brand/voice/sessions/{session_id}/turn` (`{audio_b64?, audio_format?, transcript?, skip?, auto_publish?}`) $\to$ `{done, remaining_sec, action: "advance"|"probe"|"complete", user_transcript, agent_text, agent_audio_wav_b64, interview_raw?, onboard_result?}`
    * `POST /api/v1/admin/brand/voice/sessions/{session_id}/finish` $\to$ finalizes early & auto-generates `BrandDNA` + `CompanyBrand`
    * `WS /api/v1/admin/brand/voice/ws/{session_id}?token=<admin_jwt>` $\to$ realtime bidirectional turn/audio streaming
  * `POST /api/v1/auth/2fa/enroll` (auth required, empty body defaults to account email) & `POST /api/v1/auth/login` (`otp` or `step_up_token` both accepted).
  * `POST /api/v1/admin/brand/onboard` accepts `raw_text`, `text`, `turns` (`00_interview_raw.json`), or `fixture_id`.
  * `POST /api/v1/employee/verify` accepts `content` or `output`; returns both `human_review_required` and `human_review_needed`.
