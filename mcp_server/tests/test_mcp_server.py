"""Tests for the Brand MCP server tools and HTTP client."""

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, get_args

import httpx
import pytest

_MCP_DIR = Path(__file__).resolve().parents[1]
if str(_MCP_DIR) not in sys.path:
    sys.path.insert(0, str(_MCP_DIR))

import client
import server
from client import BrandApiClient, BrandApiError


@pytest.fixture(autouse=True)
def _reset_transport_and_env(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Ensure mock transport and token env var are cleanly reset after every test."""
    monkeypatch.setenv("BRAND_EMPLOYEE_TOKEN", "brnd_emp_test_token")
    monkeypatch.setenv("BRAND_API_URL", "http://brand-api.test")
    yield
    client.set_test_transport(None)


def _make_ctx(auth_header: str | None = None) -> Any:
    """Build a minimal FastMCP Context stub for direct tool invocation."""
    headers: dict[str, str] = {}
    if auth_header is not None:
        headers["authorization"] = auth_header
    request = SimpleNamespace(headers=headers)
    return SimpleNamespace(request_context=SimpleNamespace(request=request))


def test_mcp_registers_five_employee_tools() -> None:
    tools = asyncio.run(server.mcp.list_tools())
    tool_names = {tool.name for tool in tools}
    assert tool_names == {
        "get_brand_context",
        "get_brand_guidelines",
        "verify_brand_output",
        "propose_brand_change",
        "list_my_change_requests",
    }


def test_brand_label_supports_all_fields_dimensions_and_exemplar() -> None:
    expected = {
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
    }
    assert set(get_args(server.BrandLabel)) == expected


def test_get_brand_context_passes_task_type_and_mode() -> None:
    seen_requests: list[tuple[str, str, dict[str, str], str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(
            (
                request.method,
                request.url.path,
                dict(request.url.params),
                request.headers.get("authorization", ""),
            )
        )
        mode = request.url.params.get("mode", "80_guardrail")
        return httpx.Response(
            200,
            json={
                "company_username": "acme",
                "brand": {"name": "Acme Corp", "primary_color": "#0F172A"},
                "logos": [],
                "brand_dna": {
                    "name": "Acme Corp",
                    "dimensions": {"positioning": "Developer-first automation"},
                },
                "playbook": {
                    "task_type": request.url.params.get("task_type"),
                    "mode": mode,
                    "rules": ["Use #0F172A as primary surface."],
                },
            },
        )

    client.set_test_transport(httpx.MockTransport(handler))
    ctx = _make_ctx("Bearer brnd_emp_header_token")

    guardrail_res = asyncio.run(
        server.get_brand_context(ctx=ctx, task_type="ui", mode="80_guardrail")
    )
    creative_res = asyncio.run(
        server.get_brand_context(ctx=ctx, task_type="ui", mode="20_creative")
    )

    assert guardrail_res["brand_dna"]["name"] == "Acme Corp"
    assert guardrail_res["playbook"]["task_type"] == "ui"
    assert guardrail_res["playbook"]["mode"] == "80_guardrail"
    assert creative_res["playbook"]["mode"] == "20_creative"

    assert seen_requests == [
        (
            "GET",
            "/api/v1/employee/context",
            {"task_type": "ui", "mode": "80_guardrail"},
            "Bearer brnd_emp_header_token",
        ),
        (
            "GET",
            "/api/v1/employee/context",
            {"task_type": "ui", "mode": "20_creative"},
            "Bearer brnd_emp_header_token",
        ),
    ]


def test_verify_brand_output_guardrail_violations_vs_creative_human_review() -> None:
    captured_bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v1/employee/verify"
        payload = json.loads(request.content.decode("utf-8"))
        captured_bodies.append(payload)

        if payload["mode"] == "80_guardrail":
            return httpx.Response(
                200,
                json={
                    "passed": False,
                    "mode": "80_guardrail",
                    "violations": [
                        {
                            "rule": "off_brand_color",
                            "detail": "Hex #FF00FF is outside approved brand palette.",
                        }
                    ],
                    "human_review_required": False,
                },
            )
        return httpx.Response(
            200,
            json={
                "passed": True,
                "mode": "20_creative",
                "violations": [],
                "human_review_required": True,
                "review_reason": "Novel layout exploration requires brand lead taste sign-off.",
            },
        )

    client.set_test_transport(httpx.MockTransport(handler))
    ctx = _make_ctx()

    guardrail_result = asyncio.run(
        server.verify_brand_output(
            content="background: #FF00FF;",
            ctx=ctx,
            task_type="ui",
            mode="80_guardrail",
        )
    )
    creative_result = asyncio.run(
        server.verify_brand_output(
            content="Experimental hero concept with subtle kinetic typography",
            ctx=ctx,
            task_type="ui",
            mode="20_creative",
        )
    )

    assert guardrail_result["passed"] is False
    assert len(guardrail_result["violations"]) == 1
    assert guardrail_result["violations"][0]["rule"] == "off_brand_color"
    assert guardrail_result["human_review_required"] is False

    assert creative_result["passed"] is True
    assert creative_result["human_review_required"] is True

    assert captured_bodies == [
        {
            "content": "background: #FF00FF;",
            "task_type": "ui",
            "mode": "80_guardrail",
        },
        {
            "content": "Experimental hero concept with subtle kinetic typography",
            "task_type": "ui",
            "mode": "20_creative",
        },
    ]


def test_propose_brand_change_accepts_exemplar_and_positioning() -> None:
    captured_bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v1/employee/requests"
        payload = json.loads(request.content.decode("utf-8"))
        captured_bodies.append(payload)
        return httpx.Response(
            201,
            json={
                "id": f"req_{len(captured_bodies)}",
                "label": payload["label"],
                "new_value": payload["new_value"],
                "status": "pending",
            },
        )

    client.set_test_transport(httpx.MockTransport(handler))
    ctx = _make_ctx()

    res_exemplar = asyncio.run(
        server.propose_brand_change(
            label="exemplar",
            new_value="Approved launch post: concise, metric-backed, zero hype.",
            ctx=ctx,
        )
    )
    res_positioning = asyncio.run(
        server.propose_brand_change(
            label="positioning",
            new_value="The brand source of truth for agentic product teams.",
            ctx=ctx,
        )
    )

    assert res_exemplar["label"] == "exemplar"
    assert res_exemplar["status"] == "pending"
    assert res_positioning["label"] == "positioning"
    assert res_positioning["status"] == "pending"
    assert captured_bodies == [
        {
            "label": "exemplar",
            "new_value": "Approved launch post: concise, metric-backed, zero hype.",
        },
        {
            "label": "positioning",
            "new_value": "The brand source of truth for agentic product teams.",
        },
    ]


def test_existing_tools_get_guidelines_and_list_requests() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/employee/brand":
            return httpx.Response(200, json={"name": "Acme Corp", "font": "Inter"})
        if request.url.path == "/api/v1/employee/requests":
            return httpx.Response(200, json=[{"id": "req_1", "label": "font", "status": "pending"}])
        return httpx.Response(404, json={"detail": "Not found"})

    client.set_test_transport(httpx.MockTransport(handler))
    ctx = _make_ctx()

    brand = asyncio.run(server.get_brand_guidelines(ctx=ctx))
    requests = asyncio.run(server.list_my_change_requests(ctx=ctx))

    assert brand == {"name": "Acme Corp", "font": "Inter"}
    assert requests == [{"id": "req_1", "label": "font", "status": "pending"}]


def test_missing_or_invalid_token_raises_brand_api_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("BRAND_EMPLOYEE_TOKEN", raising=False)

    with pytest.raises(BrandApiError, match="Missing or invalid employee token"):
        BrandApiClient(token="")

    with pytest.raises(BrandApiError, match="Missing or invalid employee token"):
        BrandApiClient(token="invalid_prefix_123")

    ctx_no_token = _make_ctx()
    with pytest.raises(BrandApiError, match="Missing or invalid employee token"):
        asyncio.run(server.get_brand_context(ctx=ctx_no_token))

    ctx_bad_header = _make_ctx("Bearer wrong_prefix_abc")
    with pytest.raises(BrandApiError, match="Missing or invalid employee token"):
        asyncio.run(server.verify_brand_output(content="hello", ctx=ctx_bad_header))


def test_http_error_raises_brand_api_error() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"detail": "Invalid employee token"})

    client.set_test_transport(httpx.MockTransport(handler))
    ctx = _make_ctx()

    with pytest.raises(BrandApiError, match="Brand API error \\(401\\): Invalid employee token"):
        asyncio.run(server.get_brand_context(ctx=ctx))
