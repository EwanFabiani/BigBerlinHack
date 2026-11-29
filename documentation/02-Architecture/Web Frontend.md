---
title: Web Frontend
tags:
  - architecture
  - overview
aliases:
  - Frontend
  - Dashboard
  - Static UI
---

# Web Frontend (`api/app/static/`)

Back to [[Home]] | Related: [[System Architecture]], [[Admin Brand & Logos Endpoints]], [[Admin Employees Endpoints]], [[Admin Change Requests Endpoints]], [[Employee Endpoints]]

FastAPI mounts `api/app/static/` at `/` (after all API routers) using `StaticFiles(..., html=True)` with zero build step—pure HTML, CSS, and vanilla ES6 `fetch`.

---

## Pages & Shared Modules

| File | Route | Purpose |
| :--- | :--- | :--- |
| `index.html` | `/` | **Branded** marketing landing page (hero with cycling brand-kit demo, feature bento, how-it-works, MCP/AI section, CTA). Shows **Open dashboard** instead of auth buttons when a JWT is stored. |
| `login.html` | `/login.html` | Split-screen admin login (`POST /api/v1/auth/login`). Dashboard redirects here when no JWT is stored. |
| `signup.html` | `/signup.html` | Split-screen company registration (`POST /api/v1/auth/register`) with live brand-kit name preview and password strength meter. |
| `auth.js` | `/auth.js` | Shared form logic for login/signup: client-side validation, show/hide password, stores JWT in `localStorage["admin_jwt"]`, redirects to `dashboard.html`. |
| `landing.css` | `/landing.css` | Dark, self-contained styling for the landing and auth pages (the dashboard keeps `style.css`). |
| `dashboard.html` | `/dashboard.html` | 6-section Company Admin console + live Employee API playground. |
| `api.js` | `/api.js` | Shared `fetch` wrapper (`api()`), JWT storage (`getToken()` / `setToken()`), toast notifications, promise-based `confirmDialog()`, and clipboard helper (`copyText()`). |
| `style.css` | `/style.css` | Responsive light/dark UI styling (`prefers-color-scheme: dark`), color swatches, diff pills, and preview cards. |

---

## Dashboard Sections (`dashboard.html`)

1. **Overview (`#overview`):**
   - Live `/health` connectivity pill, 4 summary stat cards (**Brand**, **Logos**, **Active tokens**, **Pending requests**), live Google Fonts brand preview card, and latest pending requests.
2. **Brand (`#brand`):**
   - First-time full setup form (`PUT /api/v1/admin/brand`) when no brand exists yet.
   - Per-field inline editor (`PATCH /api/v1/admin/brand`) once configured—edit any single field independently with synchronized `<input type="color">` pickers, `Enter`/`Escape` keyboard shortcuts, and a sticky live preview.
3. **Logos (`#logos`):**
   - Add logo (`POST /api/v1/admin/logos`), thumbnail grid with fallback handling, one-click URL copy, and confirmation-guarded deletion (`DELETE /api/v1/admin/logos/{logo_id}`).
4. **Employees (`#employees`):**
   - Issue scoped employee tokens (`POST /api/v1/admin/employees`) displaying the one-time raw token, a **Try it** shortcut into the playground, and the **One-shot AI agent setup** invite card (**Copy invite message**, **Copy prompt only**, and `/skills/BRAND.md` preview link).
   - Token table with **Show revoked** toggle, `last_used_at` timestamps, and confirmation-guarded revocation.
5. **Requests (`#requests`):**
   - Visual side-by-side red/green diff (`old → new` with color swatches) for every pending change request, plus **Approve** (`POST /api/v1/admin/requests/{id}/approve`) and **Reject** (`POST /api/v1/admin/requests/{id}/reject`) buttons.
6. **Employee API (`#playground`):**
   - Interactive tester allowing managers to paste an employee token (never persisted) and invoke `GET /api/v1/employee/brand`, `/logos?q=`, `/context`, `/requests`, or submit a test change request via `POST /api/v1/employee/requests`.
