"""MCP server exposing strictly 4 employee-scoped Brand API tools."""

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

BrandLabel = Literal[
    "name",
    "font",
    "primary_color",
    "secondary_color",
    "story",
    "target_customers",
    "values",
]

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
    """Fetch the company's username, full brand profile, and all logos in one round-trip."""
    return await _resolve_client(ctx).get_context()


@mcp.tool()
async def get_brand_guidelines(ctx: Context) -> dict[str, Any]:
    """Fetch the company's brand identity, typography, colors, story, target customers, and values."""
    return await _resolve_client(ctx).get_brand()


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
