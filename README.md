# B2B Company Brand API

Multi-tenant B2B REST API built with **FastAPI**, **SQLModel**, and **PostgreSQL 16**, orchestrated via **Docker Compose**.

- **Company Admins** register/login with email & password (Argon2id) and receive a signed JWT to manage company brand guidelines, logo catalog, employee tokens, and approve/reject employee brand change requests.
- **Employees** authenticate using scoped, revocable bearer tokens (`brnd_emp_...`, stored only as SHA-256 hashes) to read company brand assets and submit brand change requests via tenant-isolated endpoints.

## Quick Start

```bash
cp .env.example .env
python scripts/secrets_vault.py run -- docker compose up -d --build
```

### Cross-Platform Secret Setup (macOS / Windows / Linux)

Live API keys never sit in `.env` or Git — backend services automatically load them at runtime from your native OS vault (**macOS Keychain**, **Windows Credential Manager**, or **Linux SecretService / WSL2 DPAPI**) and fall back cleanly to sandbox mode when empty.

- **Instant zero-key sandbox mode (judges / fresh clones):**
  `python scripts/secrets_vault.py run -- docker compose up -d --build`
- **Unlock shared team keys (macOS / Windows / Linux):**
  `python scripts/secrets_vault.py unlock`
- **Encrypt & share updated keys from your OS vault:**
  `python scripts/secrets_vault.py seal`
- **Check key status without printing values:**
  `python scripts/secrets_vault.py status`

- **API Base URL:** `http://localhost:8000`
- **Swagger UI:** `http://localhost:8000/docs`
- **Health Check:** `http://localhost:8000/health`
- **MCP Server (Streamable HTTP):** `http://localhost:8001/mcp` (or run `mcp_server/server.py` locally over `stdio`)
- **API Reference:** See [API_DOCS.md](./API_DOCS.md)
- **Obsidian Knowledge Vault:** Open `documentation/` in Obsidian or start at [documentation/Home.md](./documentation/Home.md)

## Employee MCP Server (`mcp_server/`)

The 4-tool MCP server (`get_brand_context`, `get_brand_guidelines`, `propose_brand_change`, `list_my_change_requests`) authenticates with an employee token (`brnd_emp_...`). Example local `stdio` client config:

```json
{
  "mcpServers": {
    "company-brand": {
      "command": "python",
      "args": ["mcp_server/server.py"],
      "env": {
        "BRAND_API_URL": "http://localhost:8000",
        "BRAND_EMPLOYEE_TOKEN": "brnd_emp_your_token_here"
      }
    }
  }
}
```
