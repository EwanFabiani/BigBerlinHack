"""Async HTTP client wrapping the B2B Company Brand employee endpoints."""

import os
from typing import Any

import httpx

EMPLOYEE_TOKEN_PREFIX = "brnd_emp_"

_test_transport: httpx.AsyncBaseTransport | None = None


def set_test_transport(transport: httpx.AsyncBaseTransport | None) -> None:
    """Configure an optional ASGI/mock transport for in-process testing."""
    global _test_transport
    _test_transport = transport


class BrandApiError(RuntimeError):
    """Raised when the Brand API returns an error or cannot be reached."""


class BrandApiClient:
    """Tenant-scoped REST client authenticating with an employee bearer token."""

    def __init__(self, token: str, base_url: str | None = None) -> None:
        cleaned_token = token.strip()
        if not cleaned_token or not cleaned_token.startswith(EMPLOYEE_TOKEN_PREFIX):
            raise BrandApiError(
                "Missing or invalid employee token. Set BRAND_EMPLOYEE_TOKEN=brnd_emp_... "
                "or pass Authorization: Bearer brnd_emp_... header."
            )
        self.token = cleaned_token
        resolved_url = base_url if base_url is not None else os.environ.get("BRAND_API_URL", "http://localhost:8000")
        self.base_url = resolved_url.rstrip("/")

    async def _request(
        self,
        method: str,
        path: str,
        json_body: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
    ) -> Any:
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
        }
        client_kwargs: dict[str, Any] = {
            "base_url": self.base_url,
            "timeout": 15.0,
        }
        if _test_transport is not None:
            client_kwargs["transport"] = _test_transport

        try:
            async with httpx.AsyncClient(**client_kwargs) as client:
                response = await client.request(
                    method=method,
                    url=path,
                    headers=headers,
                    json=json_body,
                    params=params,
                )
                response.raise_for_status()
                return response.json()
        except httpx.HTTPStatusError as exc:
            detail: str
            try:
                payload = exc.response.json()
                raw_detail = payload.get("detail") if isinstance(payload, dict) else None
                detail = str(raw_detail) if raw_detail is not None else exc.response.text
            except Exception:
                detail = exc.response.text or str(exc)
            raise BrandApiError(f"Brand API error ({exc.response.status_code}): {detail}") from exc
        except httpx.RequestError as exc:
            raise BrandApiError(f"Could not connect to Brand API at {self.base_url}: {exc}") from exc

    async def get_context(self) -> dict[str, Any]:
        return await self._request("GET", "/api/v1/employee/context")

    async def get_brand(self, category: str | None = None) -> dict[str, Any]:
        params = {"category": category.strip()} if category and category.strip() else None
        return await self._request("GET", "/api/v1/employee/brand", params=params)

    async def get_assets(self, query: str | None = None, kind: str | None = None) -> list[dict[str, Any]]:
        params: dict[str, str] = {}
        if query and query.strip():
            params["q"] = query.strip()
        if kind and kind.strip():
            params["kind"] = kind.strip()
        return await self._request("GET", "/api/v1/employee/assets", params=params or None)

    async def create_change_request(
        self,
        *,
        key: str,
        proposed_value: Any,
        category: str = "custom",
        label: str = "",
        value_type: str = "text",
        target_scope: str = "block",
        action: str = "upsert",
        reason: str = "",
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/api/v1/employee/requests",
            json_body={
                "action": action,
                "target_scope": target_scope,
                "category": category,
                "key": key,
                "label": label,
                "value_type": value_type,
                "proposed_value": proposed_value,
                "reason": reason,
            },
        )

    async def list_change_requests(self) -> list[dict[str, Any]]:
        return await self._request("GET", "/api/v1/employee/requests")

    async def get_skills(
        self,
        path: str | None = None,
        include_content: bool = True,
    ) -> dict[str, Any]:
        params: dict[str, str] = {"include_content": "true" if include_content else "false"}
        if path and path.strip():
            params["path"] = path.strip()
        return await self._request("GET", "/api/v1/employee/files/skills", params=params)

    async def get_markdown_files(
        self,
        folder: str | None = None,
        query: str | None = None,
        include_content: bool = True,
    ) -> dict[str, Any]:
        params: dict[str, str] = {"include_content": "true" if include_content else "false"}
        if folder and folder.strip():
            params["folder"] = folder.strip()
        if query and query.strip():
            params["q"] = query.strip()
        return await self._request("GET", "/api/v1/employee/files/markdown", params=params)

    async def get_workspace_files(self, path: str | None = None) -> dict[str, Any]:
        params = {"path": path.strip()} if path and path.strip() else None
        return await self._request("GET", "/api/v1/employee/files", params=params)
