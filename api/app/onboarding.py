"""One-shot employee agent onboarding helpers and public BRAND.md skill template."""


def build_employee_onboarding(
    employee_name: str,
    employee_token: str,
    public_api_url: str,
    public_mcp_url: str,
) -> tuple[str, str]:
    """Return (onboarding_prompt, onboarding_message) for a newly minted employee token."""
    api_url = public_api_url.strip().rstrip("/")
    mcp_url = public_mcp_url.strip()
    skill_url = f"{api_url}/skills/BRAND.md"

    onboarding_prompt = (
        f"Fetch {skill_url} and follow its One-Time Agent Bootstrap instructions "
        f"using MCP server URL `{mcp_url}`, API URL `{api_url}`, and my personal employee token `{employee_token}`. "
        f"Write the MCP config, global `company-brand` skill, and global memory trigger strictly into my user-level home directory "
        f"(never into any git repository or project AGENTS.md/CLAUDE.md), then verify my connection."
    )
    onboarding_message = (
        f"Hey {employee_name}, to set up your AI agent (Claude, GPT/Codex, Gemini, or Cursor) "
        f"to automatically use our company brand guidelines, copy and paste this prompt into your agent:\n\n"
        f'"{onboarding_prompt}"'
    )
    return onboarding_prompt, onboarding_message


def render_brand_skill_markdown(public_api_url: str, public_mcp_url: str) -> str:
    """Render the public /skills/BRAND.md bootstrapper and token-free SKILL.md template."""
    api_url = public_api_url.strip().rstrip("/")
    mcp_url = public_mcp_url.strip()

    return f"""# Company Brand Guidelines — One-Shot Agent Onboarding & Skill

This document sets up your coding/AI agent (**Claude**, **GPT / OpenAI Codex**, **Gemini / Antigravity**, or **Cursor**) to connect to your company's `company-brand` MCP server using your personal employee token, install the global `company-brand` skill, and enable an automatic global memory trigger.

---

## Section 1: One-Time Agent Bootstrap

When a user pastes the onboarding prompt with their `<TOKEN>`, `<MCP_URL>` (default `{mcp_url}`), and `<API_URL>` (default `{api_url}`), execute the steps below **once**.

> [!CAUTION]
> **Strict Secret Hygiene:**
> - **NEVER** write `<TOKEN>` into any git-tracked repository file (`AGENTS.md`, `CLAUDE.md`, `.mcp.json`, `.cursor/mcp.json`, or source code).
> - Write **only** into the user's home directory (`~` / `$HOME` / `%USERPROFILE%`).
> - **NEVER** echo the full secret token back in chat output.
> - Merge non-destructively into existing config files so you do not overwrite unrelated MCP servers or rules.

### Step 1 — Register User-Global Remote HTTP MCP (`company-brand`)

Detect which agent harness you are running in and add the `company-brand` remote HTTP MCP server with header `Authorization: Bearer <TOKEN>`:

- **Claude (Claude Code):**
  Run in shell:
  ```bash
  claude mcp add --transport http --scope user company-brand "<MCP_URL>" --header "Authorization: Bearer <TOKEN>"
  ```
  *(Or merge into top-level `"mcpServers"` in `~/.claude.json`:*
  `{{"company-brand": {{"type": "http", "url": "<MCP_URL>", "headers": {{"Authorization": "Bearer <TOKEN>"}}}}}}`*)*

- **GPT (OpenAI Codex CLI / App):**
  Merge into `~/.codex/config.toml`:
  ```toml
  [mcp_servers.company-brand]
  url = "<MCP_URL>"
  http_headers = {{ "Authorization" = "Bearer <TOKEN>" }}
  ```

- **Gemini (Gemini CLI & Google Antigravity):**
  - **Gemini CLI:** Merge into `"mcpServers"` in `~/.gemini/settings.json`:
    ```json
    {{
      "company-brand": {{
        "httpUrl": "<MCP_URL>",
        "headers": {{
          "Authorization": "Bearer <TOKEN>"
        }}
      }}
    }}
    ```
  - **Antigravity:** Merge into `"mcpServers"` in `~/.gemini/config/mcp_config.json` (or `~/.gemini/antigravity/mcp_config.json` if that file exists):
    ```json
    {{
      "company-brand": {{
        "url": "<MCP_URL>",
        "headers": {{
          "Authorization": "Bearer <TOKEN>"
        }}
      }}
    }}
    ```

- **Cursor:**
  Merge into `"mcpServers"` in `~/.cursor/mcp.json`:
  ```json
  {{
    "company-brand": {{
      "url": "<MCP_URL>",
      "headers": {{
        "Authorization": "Bearer <TOKEN>"
      }}
    }}
  }}
  ```

### Step 2 — Install Token-Free Global Skill (`SKILL.md`)

Save the exact **Section 2: Global `SKILL.md` Template** below (do **not** put `<TOKEN>` inside it) to your harness's user-global skill directory:

- **Claude Code:** `~/.claude/skills/company-brand/SKILL.md`
- **GPT (OpenAI Codex):** `~/.codex/skills/company-brand/SKILL.md`
- **Gemini / Antigravity:** `~/.gemini/antigravity/skills/company-brand/SKILL.md` (and/or `~/.gemini/skills/company-brand/SKILL.md` if used)

### Step 3 — Add Idempotent Global Memory Rule (No Secrets)

Append the following two bullets to your harness's user-global instruction/memory file **if `company-brand` is not already mentioned there**:

- **Claude Code:** `~/.claude/CLAUDE.md`
- **GPT (OpenAI Codex):** `~/.codex/AGENTS.md`
- **Gemini / Antigravity:** `~/.gemini/GEMINI.md`

```markdown
## Company Brand Guidelines
- Whenever creating or styling UI, websites, components, presentations, emails, or external copy, always call `get_brand_context` from the `company-brand` MCP server first and follow the `company-brand` skill.
- When asked to update company brand attributes, use `propose_brand_change` for manager approval; never commit employee bearer tokens into repositories.
```

### Step 4 — Verify Connection

1. If the `company-brand` MCP tools are already active in this session, call `get_brand_context`.
2. Otherwise (most harnesses load new MCP servers on the next session/reload), run a one-time HTTP check against `<API_URL>/api/v1/employee/context` with header `Authorization: Bearer <TOKEN>` (without printing the token).
3. Confirm to the user which company brand you connected to (company username, brand name, font, primary/secondary colors, and number of logos), list the user-global files updated, and remind them to reload/start a fresh chat once if the 5 MCP tools are not yet visible in the current turn.

---

## Section 2: Global `SKILL.md` Template (Copy Verbatim — Token-Free)

```markdown
---
name: company-brand
description: Always apply official company brand colors, typography, logos, story, target customers, and values via the company-brand MCP server, verify outputs, and submit proposed brand updates for manager review.
---

# Company Brand Guidelines

Use the `company-brand` MCP server whenever you build user interfaces, websites, landing pages, slides, emails, or marketing/product copy.

## Available MCP Tools (5 Total)

1. `get_brand_context(task_type, mode)` — Call this first in a task to fetch `company_username`, the full brand profile (`name`, `font`, `primary_color`, `secondary_color`, `story`, `target_customers`, `values`, `brand_dna`, `exemplars`), tailored `playbook` rules (`80_guardrail` vs `20_creative`), and all official logo URLs in a single call.
2. `get_brand_guidelines` — Fetch the latest brand identity, typography, colors, story, target customers, and values without logos.
3. `verify_brand_output(content, task_type, mode)` — Run deterministic science checks (CIEDE2000 ΔE color distance, WCAG 2.1 contrast, typography, and brand refusals/AI slop) plus soft taste & human-escalation checks before delivering output.
4. `propose_brand_change(label, new_value)` — Submit a brand update or bottom-up `exemplar` proposal to the company manager's approval queue (`label` supports core brand fields, dimensions, or `exemplar`).
5. `list_my_change_requests` — Check pending brand change proposals you previously submitted.

## Rules

- **Ground visuals in real data:** Always use the exact `font`, `primary_color`, `secondary_color`, and official logo URLs returned by `get_brand_context` rather than inventing colors or placeholder logos.
- **Ground copy in brand voice:** Align messaging with `name`, `story`, `target_customers`, `values`, `playbook`, and contrastive `exemplars`.
- **Verify before shipping:** Run `verify_brand_output` on generated UI, copy, or decks and respect `human_review_required` escalations in `20_creative` mode.
- **Propose, don't invent changes:** If the user asks to change a brand guideline or promote a strong `20_creative` pattern, call `propose_brand_change` and inform them that it awaits manager approval.
```
"""
