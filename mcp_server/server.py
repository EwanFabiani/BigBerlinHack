"""MCP server exposing strictly 5 employee-scoped Brand API tools."""

import os
import sys
from pathlib import Path
from typing import Any, Literal

# Allow running directly as `python mcp_server/server.py` or `python server.py`
_CURRENT_DIR = Path(__file__).resolve().parent
if str(_CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(_CURRENT_DIR))

from client import BrandApiClient
from mcp.server.fastmcp import Context, FastMCP

BrandLabel = Literal[
    "name",
    "font",
    "primary_color",
    "secondary_color",
    "story",
    "target_customers",
    "values",
    "positioning",
    "tone_of_voice",
    "messaging_pillars",
    "visual_social_style",
    "claims_and_facts",
    "dos_and_donts",
    "exemplar",
]

TaskType = Literal["general", "ui", "copy", "social", "deck"]
BrandMode = Literal["80_guardrail", "20_creative"]

mcp = FastMCP(
    "b2b-company-brand",
    host=os.environ.get("MCP_HOST", "127.0.0.1"),
    port=int(os.environ.get("MCP_PORT", "8001")),
)


def _resolve_client(ctx: Context | None) -> BrandApiClient:
    """Resolve employee token from HTTP Authorization header or BRAND_EMPLOYEE_TOKEN."""
    token = ""
    if ctx is not None:
        try:
            request_context = ctx.request_context
        except (AttributeError, LookupError, ValueError):
            request_context = None
        request = getattr(request_context, "request", None) if request_context is not None else None
        headers = getattr(request, "headers", None) if request is not None else None
        if headers is not None:
            auth_header = str(headers.get("authorization", ""))
            if auth_header.lower().startswith("bearer "):
                token = auth_header[7:].strip()

    if not token:
        token = os.environ.get("BRAND_EMPLOYEE_TOKEN", "").strip()
    if not token:
        try:
            api_dir = _CURRENT_DIR.parent / "api"
            if api_dir.is_dir() and str(api_dir) not in sys.path:
                sys.path.insert(0, str(api_dir))
            from app.secret_loader import inject_os_vault_secrets

            inject_os_vault_secrets()
            token = os.environ.get("BRAND_EMPLOYEE_TOKEN", "").strip()
        except Exception:
            pass

    return BrandApiClient(token=token)


@mcp.tool()
async def get_brand_context(
    ctx: Context,
    task_type: TaskType = "general",
    mode: BrandMode = "80_guardrail",
) -> dict[str, Any]:
    """Fetch the company's username, full brand profile, logos, and task-scoped brand playbook."""
    return await _resolve_client(ctx).get_context(task_type=task_type, mode=mode)


@mcp.tool()
async def get_brand_guidelines(ctx: Context) -> dict[str, Any]:
    """Fetch the company's brand identity, typography, colors, story, target customers, and values."""
    return await _resolve_client(ctx).get_brand()


@mcp.tool()
async def verify_brand_output(
    content: str,
    ctx: Context,
    task_type: TaskType = "general",
    mode: BrandMode = "80_guardrail",
) -> dict[str, Any]:
    """Run deterministic token, contrast, and refusal validation plus taste/human-escalation gating."""
    return await _resolve_client(ctx).verify_output(
        content=content,
        task_type=task_type,
        mode=mode,
    )


@mcp.tool()
async def propose_brand_change(
    label: BrandLabel,
    new_value: str,
    ctx: Context,
) -> dict[str, Any]:
    """Submit a brand change request for manager approval targeting one brand field."""
    return await _resolve_client(ctx).create_change_request(
        label=label,
        new_value=new_value,
    )


@mcp.tool()
async def list_my_change_requests(ctx: Context) -> list[dict[str, Any]]:
    """List pending brand change requests previously submitted by this employee token."""
    return await _resolve_client(ctx).list_change_requests()


if __name__ == "__main__":
    transport = os.environ.get("MCP_TRANSPORT", "stdio").strip().lower()
    if transport not in ("stdio", "sse", "streamable-http"):
        raise ValueError(
            f"Unsupported MCP_TRANSPORT '{transport}'. Expected stdio, sse, or streamable-http."
        )
    mcp.run(transport=transport)
