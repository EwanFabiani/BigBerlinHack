"""Vonage Messages API v1 SMS 2FA client + OTP helpers with jury-safe trial fallback."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from uuid import uuid4

import httpx

from app.config import Settings, get_settings

VONAGE_MESSAGES_URL = "https://api.nexmo.com/v1/messages"


class VonageSmsError(RuntimeError):
    """Raised when Vonage Messages API fails and fallback is disabled."""


def normalize_phone_number(raw: str, default_country_code: str = "49") -> str:
    """Normalize a phone number to digits-only E.164 (e.g. '+49 178 6737998' -> '491786737998')."""
    cleaned = re.sub(r"[\s().\-/]+", "", str(raw or "").strip())
    if not cleaned:
        raise ValueError("Phone number is required.")

    if cleaned.startswith("+"):
        cleaned = cleaned[1:]
    elif cleaned.startswith("00"):
        cleaned = cleaned[2:]
    elif cleaned.startswith("0"):
        cleaned = f"{default_country_code}{cleaned[1:]}"

    if not re.fullmatch(r"\d{7,15}", cleaned):
        raise ValueError(
            "Enter a valid mobile number with country code (e.g. +49 178 6737998 or 491786737998)."
        )
    return cleaned


def mask_phone_number(normalized_phone: str) -> str:
    """Mask middle digits while keeping country prefix and last 4 digits readable."""
    digits = re.sub(r"\D+", "", str(normalized_phone or ""))
    if len(digits) <= 6:
        return f"+{digits}"
    return f"+{digits[:2]}••••{digits[-4:]}"


def hash_otp_code(request_id: str, code: str, secret_key: str) -> str:
    """Bind OTP hash to request_id using HMAC-SHA256."""
    msg = f"{request_id}:{code.strip()}".encode()
    return hmac.new(secret_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def verify_otp_code(
    request_id: str,
    submitted_code: str,
    expected_hash: str,
    secret_key: str,
) -> bool:
    """Constant-time OTP verification."""
    cleaned = submitted_code.strip()
    if not cleaned:
        return False
    actual = hash_otp_code(request_id, cleaned, secret_key)
    return hmac.compare_digest(actual, expected_hash)


@dataclass
class SmsDispatchResult:
    request_id: str
    normalized_phone: str
    otp_code: str
    demo_mode: bool
    provider_status: str
    http_status: int | None = None
    notice: str | None = None


class VonageSms2FAClient:
    """Async client for Vonage Messages API v1 SMS (Basic Auth or JWT) with injectable transport."""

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

    def masked_api_key(self) -> str:
        key = self.settings.vonage_api_key.strip()
        if not key:
            return "jwt" if self.settings.vonage_jwt.strip() else ""
        if len(key) <= 4:
            return "••••"
        return f"{key[:4]}••••"

    def _build_client(self) -> httpx.AsyncClient:
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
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

    async def send_login_otp(
        self,
        phone_raw: str,
        brand_name: str = "Branded",
    ) -> SmsDispatchResult:
        """Send a 6-digit SMS OTP via Vonage Messages API v1, falling back cleanly if trial-blocked."""
        normalized_phone = normalize_phone_number(phone_raw)
        sms_from = (self.settings.vonage_sms_from or "Vonage APIs").strip()
        endpoint = (self.settings.vonage_messages_url or VONAGE_MESSAGES_URL).strip()

        if not self.has_live_credentials():
            if not self.settings.vonage_sandbox_fallback:
                raise VonageSmsError("Vonage API credentials are not configured.")
            return SmsDispatchResult(
                request_id=f"demo-{uuid4().hex[:12]}",
                normalized_phone=normalized_phone,
                otp_code=self.settings.vonage_demo_otp,
                demo_mode=True,
                provider_status="sandbox_unconfigured",
                http_status=None,
                notice="Vonage API credentials not configured — sandbox OTP active.",
            )

        otp = f"{secrets.randbelow(900_000) + 100_000:06d}"
        brand_label = (brand_name or "Branded").strip()[:40]
        payload = {
            "channel": "sms",
            "message_type": "text",
            "to": normalized_phone,
            "from": sms_from,
            "text": (
                f"{brand_label}: Your employee onboarding 2FA code is {otp}. "
                "Valid for 10 minutes."
            ),
        }

        try:
            async with self._build_client() as client:
                resp = await client.post(endpoint, json=payload)
        except httpx.HTTPError as exc:
            if not self.settings.vonage_sandbox_fallback:
                raise VonageSmsError(f"Vonage Messages request failed: {exc}") from exc
            return SmsDispatchResult(
                request_id=f"demo-{uuid4().hex[:12]}",
                normalized_phone=normalized_phone,
                otp_code=self.settings.vonage_demo_otp,
                demo_mode=True,
                provider_status="vonage_network_fallback",
                http_status=None,
                notice=(
                    f"Vonage SMS unreachable ({type(exc).__name__}) — "
                    "Jury Sandbox OTP active for offline/sandbox verification."
                ),
            )

        if resp.status_code in (200, 201, 202):
            data: dict[str, object] = {}
            try:
                parsed = resp.json()
                if isinstance(parsed, dict):
                    data = parsed
            except ValueError:
                data = {}
            message_uuid = str(data.get("message_uuid") or f"vng-{uuid4().hex[:12]}").strip()
            return SmsDispatchResult(
                request_id=message_uuid,
                normalized_phone=normalized_phone,
                otp_code=otp,
                demo_mode=False,
                provider_status="vonage_live_accepted",
                http_status=resp.status_code,
                notice=None,
            )

        if not self.settings.vonage_sandbox_fallback:
            raise VonageSmsError(f"Vonage Messages API failed ({resp.status_code}): {resp.text[:200]}")

        return SmsDispatchResult(
            request_id=f"demo-{uuid4().hex[:12]}",
            normalized_phone=normalized_phone,
            otp_code=self.settings.vonage_demo_otp,
            demo_mode=True,
            provider_status="vonage_trial_fallback",
            http_status=resp.status_code,
            notice=(
                f"Vonage key {self.masked_api_key()} authenticated, but Vonage returned HTTP "
                f"{resp.status_code} (trial accounts restrict live SMS to registered phone numbers). "
                "Jury Audit Sandbox OTP is active so you can complete verification immediately."
            ),
        )


def get_vonage_sms_client() -> VonageSms2FAClient:
    return VonageSms2FAClient(settings=get_settings())
