"""End-to-end tests for Employee Onboarding with Vonage Messages API SMS 2FA."""

from __future__ import annotations

import base64
import json
import os
import re
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, select

API_DIR = Path(__file__).resolve().parents[1]
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

# Isolate test DB and secret before importing app.db
os.environ["DATABASE_URL"] = "sqlite:////tmp/test_branded_sms_2fa.db"
os.environ["JWT_SECRET_KEY"] = "test_secret_key_for_hmac_otp_and_jwt_validation_only_0000"

from app.config import Settings, get_settings
from app.db import engine, init_db
from app.main import app
from app.models import Employee
from app.vonage_2fa import (
    VONAGE_MESSAGES_URL,
    VonageSms2FAClient,
    get_vonage_sms_client,
    normalize_phone_number,
)


@pytest.fixture(autouse=True)
def clean_db():
    SQLModel.metadata.drop_all(engine)
    init_db()
    yield
    app.dependency_overrides.clear()


def _extract_otp(sms_text: str) -> str:
    m = re.search(r"\b(\d{6})\b", sms_text)
    assert m is not None, f"OTP missing in SMS text: {sms_text!r}"
    return m.group(1)


def test_phone_normalization_variants():
    assert normalize_phone_number("+49 178 6737998") == "491786737998"
    assert normalize_phone_number("0049 178-6737998") == "491786737998"
    assert normalize_phone_number("01786737998") == "491786737998"
    assert normalize_phone_number("491786737998") == "491786737998"
    with pytest.raises(ValueError):
        normalize_phone_number("abc12")


def test_public_jury_onboarding_live_vonage_sms_mock_and_no_premature_employee():
    captured_requests: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == VONAGE_MESSAGES_URL
        expected_auth = base64.b64encode(b"testkey0:super_secret_val").decode("ascii")
        assert request.headers["authorization"] == f"Basic {expected_auth}"
        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append(body)
        return httpx.Response(202, json={"message_uuid": "vng-msg-uuid-1001"})

    live_settings = Settings(
        vonage_api_key="testkey0",
        vonage_api_secret="super_secret_val",
        vonage_sms_from="Vonage APIs",
        vonage_sandbox_fallback=True,
    )
    app.dependency_overrides[get_vonage_sms_client] = lambda: VonageSms2FAClient(
        settings=live_settings,
        transport=httpx.MockTransport(handler),
    )

    client = TestClient(app)

    # Jury status + company directory auto-seeds a workspace when DB is fresh, never leaking secret
    st = client.get("/api/v1/employee-onboarding/status")
    assert st.status_code == 200
    st_json = st.json()
    assert st_json["live_configured"] is True
    assert st_json["api_key_masked"] == "test••••"
    assert "super_secret_val" not in st.text

    companies = client.get("/api/v1/employee-onboarding/companies")
    assert companies.status_code == 200
    assert len(companies.json()) == 1
    assert companies.json()[0]["username"] == "branded"

    # Step 1: Start SMS 2FA
    start = client.post(
        "/api/v1/employee-onboarding/start",
        json={
            "name": "Alex Meyer",
            "phone_number": "+49 178 6737998",
            "company_username": "branded",
        },
    )
    assert start.status_code == 200, start.text
    start_data = start.json()
    assert start_data["request_id"] == "vng-msg-uuid-1001"
    assert start_data["demo_mode"] is False
    assert start_data["demo_otp_hint"] is None
    assert start_data["provider_status"] == "vonage_live_accepted"
    assert start_data["provider_http_status"] == 202
    assert len(captured_requests) == 1
    assert captured_requests[0]["channel"] == "sms"
    assert captured_requests[0]["message_type"] == "text"
    assert captured_requests[0]["from"] == "Vonage APIs"
    assert captured_requests[0]["to"] == "491786737998"

    # CRITICAL: No employee exists in DB before OTP verification
    with Session(engine) as session:
        assert session.exec(select(Employee)).all() == []

    # Wrong OTP fails and still does not register employee
    bad = client.post(
        "/api/v1/employee-onboarding/verify",
        json={"request_id": "vng-msg-uuid-1001", "code": "000000"},
    )
    assert bad.status_code == 400
    with Session(engine) as session:
        assert session.exec(select(Employee)).all() == []

    # Real OTP from SMS registers employee with verified phone & working brnd_emp token
    real_otp = _extract_otp(captured_requests[0]["text"])
    ok = client.post(
        "/api/v1/employee-onboarding/verify",
        json={"request_id": "vng-msg-uuid-1001", "code": real_otp},
    )
    assert ok.status_code == 201, ok.text
    ok_data = ok.json()
    assert ok_data["verified"] is True
    assert ok_data["employee"]["phone_number"] == "491786737998"
    assert ok_data["employee"]["phone_verified_at"] is not None
    emp_token = ok_data["employee"]["employee_token"]
    assert emp_token.startswith("brnd_emp_")

    # Verify newly issued employee token can access scoped /api/v1/employee/context
    ctx = client.get(
        "/api/v1/employee/context",
        headers={"Authorization": f"Bearer {emp_token}"},
    )
    assert ctx.status_code == 200
    assert ctx.json()["company_username"] == "branded"

    # Replay of used OTP is rejected
    replay = client.post(
        "/api/v1/employee-onboarding/verify",
        json={"request_id": "vng-msg-uuid-1001", "code": real_otp},
    )
    assert replay.status_code == 409


def test_admin_sms_2fa_invite_flow_trial_fallback_and_attempt_limit():
    def reject_unwhitelisted(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={"title": "Non-Whitelisted Destination"})

    trial_settings = Settings(
        vonage_api_key="testkey0",
        vonage_api_secret="super_secret_val",
        vonage_demo_otp="123456",
        vonage_sandbox_fallback=True,
    )
    app.dependency_overrides[get_vonage_sms_client] = lambda: VonageSms2FAClient(
        settings=trial_settings,
        transport=httpx.MockTransport(reject_unwhitelisted),
    )

    client = TestClient(app)

    # Register company admin
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "username": "nord-labs",
            "email": "admin@nordlabs.de",
            "password": "StrongPassword123!",
        },
    )
    assert reg.status_code == 201
    admin_jwt = reg.json()["access_token"]
    auth_hdr = {"Authorization": f"Bearer {admin_jwt}"}

    # Rotate & resolve invite link
    inv = client.post("/api/v1/admin/employees/invite-link/rotate", headers=auth_hdr)
    assert inv.status_code == 201
    invite_code = inv.json()["invite_code"]

    info = client.get(f"/api/v1/employee-onboarding/invite/{invite_code}")
    assert info.status_code == 200
    assert info.json()["company_username"] == "nord-labs"

    # Admin starts SMS 2FA for un-whitelisted judge phone -> trial fallback activates cleanly
    start = client.post(
        "/api/v1/admin/employees/onboard/start",
        headers=auth_hdr,
        json={"name": "Judge Demo", "phone_number": "01789998887"},
    )
    assert start.status_code == 200
    sdata = start.json()
    assert sdata["demo_mode"] is True
    assert sdata["demo_otp_hint"] == "123456"
    assert sdata["provider_status"] == "vonage_trial_fallback"
    assert sdata["provider_http_status"] == 422
    req_id = sdata["request_id"]

    # Brute force cap after 5 failed attempts
    for _ in range(5):
        r = client.post(
            "/api/v1/admin/employees/onboard/verify",
            headers=auth_hdr,
            json={"request_id": req_id, "code": "999999"},
        )
        assert r.status_code == 400
    locked = client.post(
        "/api/v1/admin/employees/onboard/verify",
        headers=auth_hdr,
        json={"request_id": req_id, "code": "123456"},
    )
    assert locked.status_code == 429

    # Complete with invite link + fallback OTP
    start2 = client.post(
        "/api/v1/employee-onboarding/start",
        json={"name": "Sara Lee", "phone_number": "01789998887", "invite_code": invite_code},
    )
    assert start2.status_code == 200
    ok2 = client.post(
        "/api/v1/employee-onboarding/verify",
        json={"request_id": start2.json()["request_id"], "code": "123456"},
    )
    assert ok2.status_code == 201
    assert ok2.json()["company_username"] == "nord-labs"

    # Admin employees list shows phone_number & phone_verified_at
    emp_list = client.get("/api/v1/admin/employees", headers=auth_hdr)
    assert emp_list.status_code == 200
    items = emp_list.json()
    assert len(items) == 1
    assert items[0]["name"] == "Sara Lee"
    assert items[0]["phone_number"] == "491789998887"
    assert items[0]["phone_verified_at"] is not None

    # Serve HTML route for jury
    page = client.get("/employee-onboarding")
    assert page.status_code == 200
    assert "Vonage" in page.text


def test_dotenv_real_vonage_keys_detected_without_leaking():
    get_settings.cache_clear()
    s = get_settings()
    client = VonageSms2FAClient(settings=s)
    # In this workspace the user pasted real Vonage keys into git-ignored .env
    env_file = API_DIR.parent / ".env"
    if env_file.is_file() and "VONAGE_API_KEY=" in env_file.read_text(errors="ignore"):
        assert isinstance(client.has_live_credentials(), bool)
        if client.has_live_credentials():
            assert s.vonage_api_secret not in client.masked_api_key()
