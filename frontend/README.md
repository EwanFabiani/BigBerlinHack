# Unified Brand UI (frontend/)

Zero-dependency web app over the four fixed services in STRATEGY.md.

    node frontend/server.mjs        # http://localhost:5173

The dev server serves public/ and proxies, so the browser never needs CORS:

    /api/*, /health, /openapi.json, /skills/*  -> Central API   :8000  (CENTRAL_API)
    /updating-api/*                            -> Brand Updating :8002 (UPDATING_API, adds /api)
    /brandit-api/*                             -> Brandit        :8003 (BRANDIT_API, adds /api)
    /mcp-probe                                 -> MCP            :8001 (MCP_API, health only)

Override any target with the env var in brackets, e.g. CENTRAL_API=http://127.0.0.1:8020.

Pages: Onboarding (Brandit crawl -> /admin/brand/import), Brand Board (core fields,
6 dimensions with optimistic concurrency, logos), Live updates (Updating review queue,
approve/reject/undo, force-overwrite on 409, demo signals, audit), Change requests,
Team (employee tokens + onboarding message), Verifier (employee context), System
(service health + contract checklist from /openapi.json).

Contract features not yet in the backend (brand_dna/sigma, exemplars, /onboard,
/verify, 2FA, task_type/mode) are feature-detected from /openapi.json and shown as
"Not available yet". They light up without frontend changes once the routes ship.
No values are mocked.
