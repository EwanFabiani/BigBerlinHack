"""MCP server exposing 5 employee-scoped Brand API tools over the flexible brand data model."""

import os
import sys
from pathlib import Path
from typing import Any, Literal

# Allow running directly as `python mcp_server/server.py` or `python server.py`
_CURRENT_DIR = Path(__file__).resolve().parent
if str(_CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(_CURRENT_DIR))

from mcp.server.fastmcp import Context, FastMCP  # noqa: E402

from client import BrandApiClient  # noqa: E402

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
            request = ctx.request_context.request
            if request is not None and hasattr(request, "headers"):
                auth_header = request.headers.get("authorization", "")
                if auth_header.lower().startswith("bearer "):
                    token = auth_header[7:].strip()
        except Exception:
            pass

    if not token:
        token = os.environ.get("BRAND_EMPLOYEE_TOKEN", "").strip()

    return BrandApiClient(token=token)


@mcp.tool()
async def get_brand_context(ctx: Context) -> dict[str, Any]:
    """Fetch company username, high-level brand profile, all dynamic guideline blocks, missing pillars, and assets."""
    return await _resolve_client(ctx).get_context()


@mcp.tool()
async def get_brand_guidelines(ctx: Context, category: str = "") -> dict[str, Any]:
    """Fetch brand profile and flexible guideline blocks, optionally filtered by category (e.g. identity, voice, typography, colors)."""
    return await _resolve_client(ctx).get_brand(category=category or None)


@mcp.tool()
async def search_brand_assets(ctx: Context, query: str = "", kind: str = "") -> list[dict[str, Any]]:
    """Search uploaded files and URL-linked brand assets by text query and/or kind (logo, icon, image, pdf, document, url)."""
    return await _resolve_client(ctx).get_assets(query=query or None, kind=kind or None)


@mcp.tool()
async def get_brand_skills(
    ctx: Context,
    skill_path: str = "",
    include_content: bool = True,
) -> dict[str, Any]:
    """Fetch company AI skill files from the default `skills/` folder (pass `skill_path` for a single skill or omit for all)."""
    return await _resolve_client(ctx).get_skills(
        path=skill_path or None,
        include_content=include_content,
    )


@mcp.tool()
async def get_markdown_files(
    ctx: Context,
    folder: str = "",
    query: str = "",
    include_content: bool = True,
) -> dict[str, Any]:
    """Fetch Markdown (`.md`) files across the company Files folder structure, optionally filtered by subfolder or search query."""
    return await _resolve_client(ctx).get_markdown_files(
        folder=folder or None,
        query=query or None,
        include_content=include_content,
    )


@mcp.tool()
async def get_workspace_file(ctx: Context, path: str = "") -> dict[str, Any]:
    """Browse a workspace folder (omit `path` for root) or read any specific file from the company Files tree."""
    return await _resolve_client(ctx).get_workspace_files(path=path or None)


@mcp.tool()
async def propose_brand_change(
    key: str,
    proposed_value: Any,
    ctx: Context,
    category: str = "custom",
    label: str = "",
    value_type: Literal["text", "markdown", "tags", "color", "font", "url", "json"] = "text",
    target_scope: Literal["profile", "block"] = "block",
    action: Literal["upsert", "delete"] = "upsert",
    reason: str = "",
) -> dict[str, Any]:
    """Submit an update to a profile field, existing brand block, or brand-new attribute for manager approval."""
    return await _resolve_client(ctx).create_change_request(
        key=key,
        proposed_value=proposed_value,
        category=category,
        label=label,
        value_type=value_type,
        target_scope=target_scope,
        action=action,
        reason=reason,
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
