"""Cross-service E2E integration test wiring api + brandpipe + mcp_server + brand-updating."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.gettempdir()}/brand_e2e_init.db")

import anyio
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlmodel import Session, SQLModel

API_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = API_ROOT.parent
MCP_ROOT = REPO_ROOT / "mcp_server"
UPDATING_ROOT = REPO_ROOT / "brand-updating" / "backend"

if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))
if str(MCP_ROOT) not in sys.path:
    sys.path.insert(0, str(MCP_ROOT))

import app.db as db_module
import client as mcp_client_module
import server as mcp_server_module
from app.main import app as api_app


def _make_mcp_ctx(token: str) -> SimpleNamespace:
    return SimpleNamespace(
        request_context=SimpleNamespace(
            request=SimpleNamespace(headers={"authorization": f"Bearer {token}"})
        )
    )


@pytest.fixture()
def e2e_env(tmp_path: Path):
    db_file = tmp_path / "e2e_brand.db"
    test_engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    orig_engine = db_module.engine
    db_module.engine = test_engine
    SQLModel.metadata.create_all(test_engine)
    db_module._migrate_existing_tables()

    def _override_session():
        with Session(test_engine) as session:
            yield session

    api_app.dependency_overrides[db_module.get_session] = _override_session
    mcp_client_module.set_test_transport(httpx.ASGITransport(app=api_app))

    try:
        with TestClient(api_app) as tc:
            yield tc
    finally:
        mcp_client_module.set_test_transport(None)
        api_app.dependency_overrides.clear()
        db_module.engine = orig_engine
        test_engine.dispose()


def test_e2e_living_brand_loop(e2e_env: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    tc = e2e_env
    monkeypatch.setenv("BRAND_API_URL", "http://api.local")

    # 1. Register Admin + Vonage 2FA enroll & step-up verification
    reg = tc.post(
        "/api/v1/auth/register",
        json={"username": "kestrel", "email": "founder@kestrel.dev", "password": "StrongPassword123!"},
    )
    assert reg.status_code == 201, reg.text
    admin_jwt = reg.json()["access_token"]
    admin_hdr = {"Authorization": f"Bearer {admin_jwt}"}

    enroll = tc.post(
        "/api/v1/auth/2fa/enroll",
        headers=admin_hdr,
        json={"destination": "+4915100000001"},
    )
    assert enroll.status_code == 200, enroll.text

    start_2fa = tc.post(
        "/api/v1/auth/2fa/start",
        json={"destination": "+4915100000001", "channel": "sms", "purpose": "login"},
    )
    assert start_2fa.status_code == 200, start_2fa.text
    req_id = start_2fa.json()["request_id"]

    verify_2fa = tc.post(
        "/api/v1/auth/2fa/verify",
        json={"request_id": req_id, "code": "123456"},
    )
    assert verify_2fa.status_code == 200, verify_2fa.text
    step_up = verify_2fa.json()["step_up_token"]

    login_2fa = tc.post(
        "/api/v1/auth/login",
        json={"email": "founder@kestrel.dev", "password": "StrongPassword123!", "step_up_token": step_up},
    )
    assert login_2fa.status_code == 200, login_2fa.text

    # 2. Zero-brand Onboarding -> BrandDNA (3A) + 2 exemplars + 1-2 sigma slider
    onboard = tc.post(
        "/api/v1/admin/brand/onboard",
        headers=admin_hdr,
        json={"fixture_id": "devtools", "publish": True},
    )
    assert onboard.status_code == 200, onboard.text
    onboard_data = onboard.json()
    assert onboard_data["saved"] is True
    assert len(onboard_data["brand_dna"]["exemplars"]) == 2
    assert onboard_data["scores"]["green_zone_ranges"]

    green_mid = onboard_data["scores"]["recommended_slider_default"]
    slider = tc.post(
        "/api/v1/admin/brand/slider",
        headers=admin_hdr,
        json={"slider_value": green_mid, "publish": True},
    )
    assert slider.status_code == 200, slider.text
    v_after_slider = slider.json()["version"]

    # 3. Employee MCP Agent: fetch 80_guardrail Playbook, catch bad UI, fix & pass
    emp_res = tc.post(
        "/api/v1/admin/employees",
        headers=admin_hdr,
        json={"name": "builder@kestrel.dev"},
    )
    assert emp_res.status_code == 201, emp_res.text
    emp_token = emp_res.json()["employee_token"]
    ctx = _make_mcp_ctx(emp_token)

    async def _run_mcp_checks() -> str:
        playbook_ctx = await mcp_server_module.get_brand_context(
            ctx=ctx, task_type="ui", mode="80_guardrail"
        )
        assert playbook_ctx["playbook"]["mode"] == "80_guardrail"
        assert playbook_ctx["brand"]["brand_dna"] is not None

        bad_html = (
            '<div style="color:#FF00FF;background-color:#FFFFFF;font-family:Comic Sans MS">'
            "Seamless workflow synergy!</div>"
        )
        bad_check = await mcp_server_module.verify_brand_output(
            content=bad_html, ctx=ctx, task_type="ui", mode="80_guardrail"
        )
        assert bad_check["passed"] is False
        assert len(bad_check["hard_violations"]) >= 2

        pal = playbook_ctx["brand"]["brand_dna"]["palette"]
        font = playbook_ctx["brand"]["font"]
        good_html = (
            f'<section style="color:{pal["text_primary"]};background-color:{pal["background"]};'
            f'font-family:\'{font}\', sans-serif"><h1>{playbook_ctx["brand"]["name"]}</h1>'
            f'<button style="background-color:{pal["primary"]};color:{pal["background"]}">'
            "Inspect deterministic CI gates</button></section>"
        )
        good_check = await mcp_server_module.verify_brand_output(
            content=good_html, ctx=ctx, task_type="ui", mode="80_guardrail"
        )
        assert good_check["passed"] is True, good_check

        # 4. Employee proposes bottom-up exemplar in 20_creative mode
        prop = await mcp_server_module.propose_brand_change(
            label="exemplar",
            new_value=json.dumps(
                {
                    "kind": "good",
                    "task_type": "ui",
                    "snippet": "Show exact millisecond latency diff instead of marketing adjectives.",
                    "why_it_works": "Proves technical rigor at first glance.",
                }
            ),
            ctx=ctx,
        )
        return str(prop["id"])

    prop_id = anyio.run(_run_mcp_checks)
    approved = tc.post(f"/api/v1/admin/requests/{prop_id}/approve", headers=admin_hdr)
    assert approved.status_code == 200, approved.text
    assert approved.json()["version"] == v_after_slider + 1
    assert any(
        "millisecond latency diff" in ex.get("snippet", "")
        for ex in approved.json()["exemplars"]
    )

    # 5. Company App Webhook -> brand-updating -> CentralApiBrandSyncAdapter -> Central API -> MCP
    current_brand = tc.get("/api/v1/admin/brand", headers=admin_hdr).json()
    updating_db = tmp_path / "e2e_updating.db"
    webhook_secret = "e2e-webhook-secret"
    updating_script = f"""
import asyncio, hashlib, hmac, json
import httpx
from app.adapters.brand_sync import CentralApiBrandSyncAdapter
from app.config import Settings
from app.main import create_app

brand_snapshot = {json.dumps(current_brand)!r}
recorded_puts = []

def _mock_central(request: httpx.Request) -> httpx.Response:
    if request.method == "GET" and request.url.path == "/api/v1/admin/brand":
        return httpx.Response(200, text=brand_snapshot)
    if request.method == "PUT" and request.url.path.startswith("/api/v1/admin/brand/dimensions/"):
        body = json.loads(request.content.decode("utf-8"))
        recorded_puts.append({{"path": request.url.path, "body": body}})
        return httpx.Response(200, json={{
            "applied": True,
            "conflict": False,
            "version": body["expected_version"] + 1,
            "value": body["new_value"],
        }})
    return httpx.Response(404)

adapter = CentralApiBrandSyncAdapter("http://api.local", {admin_jwt!r})
adapter._client = httpx.AsyncClient(
    base_url="http://api.local",
    transport=httpx.MockTransport(_mock_central),
)

settings = Settings(
    database_path={str(updating_db)!r},
    mock_external_apis="true",
    cycle_scheduler_enabled=False,
    ingest_webhook_secret={webhook_secret!r},
)
updating_app = create_app(settings, brand_sync_adapter=adapter)

async def main():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=updating_app),
        base_url="http://updating.local",
    ) as c:
        tr = await c.post(
            "/api/trust-rules",
            json={{"name": "GitHub Releases", "kind": "url_prefix", "pattern": "https://github.com/kestrel/"}}
        )
        assert tr.status_code == 201, tr.text
        payload = {{
            "action": "published",
            "repository": {{"full_name": "kestrel/gate"}},
            "release": {{
                "tag_name": "v2.4.0",
                "name": "Kestrel Gate v2.4.0",
                "body": "Kestrel Gate v2.4.0 launched deterministic checks at 2.1ms across 420 teams.",
                "html_url": "https://github.com/kestrel/gate/releases/tag/v2.4.0",
                "author": {{"login": "release-bot"}},
            }},
        }}
        raw = json.dumps(payload).encode("utf-8")
        sig = "sha256=" + hmac.new({webhook_secret!r}.encode("utf-8"), raw, hashlib.sha256).hexdigest()
        res = await c.post(
            "/api/webhooks/company-app?run_cycle=false",
            content=raw,
            headers={{"Content-Type": "application/json", "X-Hub-Signature-256": sig}},
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["accepted"] is True, data
        updates = (await c.get("/api/updates")).json()
        assert any(u["status"] == "auto_applied" for u in updates), updates
        assert len(recorded_puts) == 1, recorded_puts
        print(json.dumps(recorded_puts[0]))

asyncio.run(main())
"""
    env = os.environ.copy()
    env["PYTHONPATH"] = str(UPDATING_ROOT)
    proc = subprocess.run(
        [sys.executable, "-c", updating_script],
        cwd=str(UPDATING_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=25,
        check=False,
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    put_call = json.loads(proc.stdout.strip().splitlines()[-1])

    # Replay the exact CentralApiBrandSyncAdapter PUT onto live Central API
    dim_resp = tc.put(put_call["path"], headers=admin_hdr, json=put_call["body"])
    assert dim_resp.status_code == 200, dim_resp.text
    assert dim_resp.json()["applied"] is True

    async def _verify_mcp_sees_webhook_update() -> None:
        latest = await mcp_server_module.get_brand_context(
            ctx=_make_mcp_ctx(emp_token), task_type="copy", mode="80_guardrail"
        )
        claims = latest["brand"]["dimensions"].get("claims_and_facts", "")
        assert "2.1ms" in claims or "v2.4.0" in claims, latest["brand"]["dimensions"]
        assert latest["brand"]["version"] >= v_after_slider + 2

    anyio.run(_verify_mcp_sees_webhook_update)
