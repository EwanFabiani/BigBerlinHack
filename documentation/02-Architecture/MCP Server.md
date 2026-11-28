---
title: MCP Server
tags:
  - architecture
  - api
aliases:
  - MCP
  - Brand MCP Server
---

# MCP Server (`mcp_server/`)

Back to [[Home]] | Related: [[System Architecture]], [[Employee Endpoints]], [[Brand Change Request Lifecycle]]

The **B2B Company Brand MCP Server** (`mcp_server/`) exposes **strictly 4 employee-scoped tools** built on `FastMCP` (`mcp` Python SDK), authenticating against `/api/v1/employee/*` with an employee bearer token (`brnd_emp_...`).

---

## Exposed Tools (Strictly 4)

| Tool Name | Backed By | Purpose |
| :--- | :--- | :--- |
| `get_brand_context` | `GET /api/v1/employee/context` | Returns `company_username`, full brand profile, and all company logos in one round-trip. |
| `get_brand_guidelines` | `GET /api/v1/employee/brand` | Returns brand identity (`name`, `font`, `primary_color`, `secondary_color`, `story`, `target_customers`, `values`). |
| `propose_brand_change` | `POST /api/v1/employee/requests` | Submits a brand change request (`label` restricted via enum to the 7 `company_brands` fields + `new_value`). |
| `list_my_change_requests` | `GET /api/v1/employee/requests` | Lists pending change requests previously submitted by this employee token. |

> [!info] Why `search_company_logos` Was Omitted
> Companies typically maintain a small logo catalog, and `get_brand_context` already returns the complete `logos` array in a single call—keeping the MCP tool surface minimal (4 tools total).

---

## Transports & Token Resolution

`mcp_server/server.py` resolves the employee token in this priority order:
1. Incoming HTTP `Authorization: Bearer brnd_emp_...` header (when running over `streamable-http` or `sse`).
2. `BRAND_EMPLOYEE_TOKEN` environment variable (standard for local `stdio` clients).

| Transport | Env (`MCP_TRANSPORT`) | Where Used |
| :--- | :--- | :--- |
| `stdio` | `stdio` (default in `server.py`) | Local MCP clients (Claude Desktop, Cursor, Antigravity, VS Code). |
| `streamable-http` | `streamable-http` (default in `Dockerfile` & `docker-compose.yml`) | Containerized server exposed on port `8001`. |

---

## Client Configuration Examples

### Local `stdio` Client (`mcpServers`)
```json
{
  "mcpServers": {
    "company-brand": {
      "command": "python",
      "args": ["C:/Users/ewfabia/Desktop/Projekte/BerlinHackathon/mcp_server/server.py"],
      "env": {
        "BRAND_API_URL": "http://localhost:8000",
        "BRAND_EMPLOYEE_TOKEN": "brnd_emp_your_token_here"
      }
    }
  }
}
```

### Containerized `streamable-http` (`docker compose up`)
Running `docker compose up -d --build` starts the `mcp` service on `http://localhost:8001/mcp` talking internally to `http://api:8000`. Clients can pass `Authorization: Bearer brnd_emp_...` or rely on `BRAND_EMPLOYEE_TOKEN` in `.env`.

---

## One-Shot Employee Agent Onboarding (`/skills/BRAND.md`)

Because `AGENTS.md` / `CLAUDE.md` in a repository is shared across developers, per-employee `brnd_emp_...` tokens must never be committed there. Instead, `POST /api/v1/admin/employees` returns `onboarding_prompt` and `onboarding_message` (also copyable in `api/app/static/dashboard.html`), directing the employee's agent to `GET /skills/BRAND.md` (templated via `PUBLIC_API_URL` and `PUBLIC_MCP_URL`):

1. **User-global remote MCP registration** (with `Authorization: Bearer <TOKEN>`):
   - **Claude (Claude Code):** `~/.claude.json` (`claude mcp add --transport http --scope user`)
   - **GPT (OpenAI Codex):** `~/.codex/config.toml` (`[mcp_servers.company-brand]`)
   - **Gemini (Gemini CLI & Antigravity):** `~/.gemini/settings.json` / `~/.gemini/config/mcp_config.json`
   - **Cursor:** `~/.cursor/mcp.json`
2. **Token-free global `company-brand` skill** saved to `~/.claude/skills/company-brand/SKILL.md`, `~/.codex/skills/company-brand/SKILL.md`, or `~/.gemini/antigravity/skills/company-brand/SKILL.md`.
3. **Global memory trigger rule** appended to `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`, or `~/.gemini/GEMINI.md` so the agent proactively calls `get_brand_context`.
