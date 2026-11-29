"""Vonage Verify v2 async REST client with deterministic sandbox demo fallback."""

from __future__ import annotations

import secrets
from uuid import uuid4

import httpx

from app.config import Settings, get_settings

VONAGE_VERIFY_BASE_URL = "https://api.nexmo.com/v2/verify"


class VonageVerifyError(RuntimeError):
    """Raised when Vonage Verify v2 REST fails without fallback."""


class VonageVerifyClient:
    """Async client for Vonage Verify v2 (Option 1A) with injectable httpx transport."""

    def __init__(
        self,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.transport = transport

    def has_live_credentials(self) -> bool:
        if self.settings.vonage_jwt.strip():
            return True
        return bool(
            self.settings.vonage_api_key.strip() and self.settings.vonage_api_secret.strip()
        )

    def _build_client(self) -> httpx.AsyncClient:
        headers: dict[str, str] = {"Content-Type": "application/json"}
        auth: tuple[str, str] | None = None
        if self.settings.vonage_jwt.strip():
            headers["Authorization"] = f"Bearer {self.settings.vonage_jwt.strip()}"
        elif self.settings.vonage_api_key.strip() and self.settings.vonage_api_secret.strip():
            auth = (
                self.settings.vonage_api_key.strip(),
                self.settings.vonage_api_secret.strip(),
            )
        return httpx.AsyncClient(
            headers=headers,
            auth=auth,
            transport=self.transport,
            timeout=10.0,
        )

    async def start_verification(self, destination: str, channel: str = "sms") -> tuple[str, bool]:
        """Start a 2FA verification challenge, returning (request_id, demo_mode)."""
        cleaned_dest = destination.strip()
        if not cleaned_dest:
            raise ValueError("Destination must not be empty")

        if not self.has_live_credentials():
            if not self.settings.vonage_sandbox_fallback:
                raise VonageVerifyError("Vonage Verify credentials are not configured.")
            return f"demo-{uuid4().hex[:12]}", True

        payload = {
            "brand": self.settings.vonage_brand_name or "BrandHome",
            "workflow": [{"channel": channel, "to": cleaned_dest}],
        }
        async with self._build_client() as client:
            resp = await client.post(VONAGE_VERIFY_BASE_URL, json=payload)

        if resp.status_code >= 400:
            raise VonageVerifyError(f"Vonage start failed ({resp.status_code}): {resp.text}")

        data = resp.json()
        request_id = str(data.get("request_id", "")).strip()
        if not request_id:
            raise VonageVerifyError("Vonage response missing request_id")
        return request_id, False

    async def check_verification(
        self,
        request_id: str,
        code: str,
        is_demo: bool = False,
    ) -> bool:
        """Verify an OTP code against Vonage Verify v2 or demo sandbox fallback."""
        cleaned_code = code.strip()
        if not cleaned_code:
            return False

        if is_demo or request_id.startswith("demo-"):
            if not self.settings.vonage_sandbox_fallback:
                return False
            return secrets.compare_digest(cleaned_code, self.settings.vonage_demo_otp)

        async with self._build_client() as client:
            resp = await client.post(
                f"{VONAGE_VERIFY_BASE_URL}/{request_id}",
                json={"code": cleaned_code},
            )

        if resp.status_code == 200:
            return True
        if resp.status_code in (400, 404, 410, 422):
            return False
        raise VonageVerifyError(f"Vonage verify failed ({resp.status_code}): {resp.text}")


def get_vonage_client() -> VonageVerifyClient:
    return VonageVerifyClient(settings=get_settings())
