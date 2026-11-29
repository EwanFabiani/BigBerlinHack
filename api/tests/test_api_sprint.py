import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.gettempdir()}/brand_pytest_init.db")

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlmodel import Session, SQLModel, create_engine

API_ROOT = Path(__file__).resolve().parents[1]
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

import app.db as db_module
from app.brandpipe.sorter import sort_brand_candidates
from app.config import Settings
from app.main import app
from app.routers.admin import get_crawl_transport
from app.vonage_2fa import VonageVerifyClient, get_vonage_client


@pytest.fixture()
def client(tmp_path: Path):
    db_file = tmp_path / "test_brand.db"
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

    app.dependency_overrides[db_module.get_session] = _override_session
    app.dependency_overrides.pop(get_vonage_client, None)
    app.dependency_overrides.pop(get_crawl_transport, None)

    with TestClient(app) as tc:
        yield tc

    app.dependency_overrides.clear()
    db_module.engine = orig_engine
    test_engine.dispose()


def _register_and_login(tc: TestClient, username: str = "acme", email: str = "admin@acme.dev"):
    reg = tc.post(
        "/api/v1/auth/register",
        json={"username": username, "email": email, "password": "SuperSecretPassword123"},
    )
    assert reg.status_code == 201, reg.text
    token = reg.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_health_headers_and_skill_markdown(client: TestClient):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "database": "connected"}
    assert resp.headers.get("x-content-type-options") == "nosniff"
    assert resp.headers.get("x-frame-options") == "SAMEORIGIN"
    assert resp.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert resp.headers.get("access-control-allow-origin") != "*"

    skill = client.get("/skills/BRAND.md")
    assert skill.status_code == 200
    for tool_name in (
        "get_brand_context",
        "get_brand_guidelines",
        "verify_brand_output",
        "propose_brand_change",
        "list_my_change_requests",
    ):
        assert tool_name in skill.text


def test_sqlite_idempotent_column_migration(tmp_path: Path):
    legacy_db = tmp_path / "legacy.db"
    legacy_engine = create_engine(
        f"sqlite:///{legacy_db}",
        connect_args={"check_same_thread": False},
    )
    with legacy_engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE company_brands ("
                "company_id TEXT PRIMARY KEY, font TEXT NOT NULL, "
                "primary_color TEXT NOT NULL, secondary_color TEXT NOT NULL, "
                "updated_at TEXT NOT NULL)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE company_passwords ("
                "company_id TEXT PRIMARY KEY, password_hash TEXT NOT NULL, updated_at TEXT NOT NULL)"
            )
        )

    orig_engine = db_module.engine
    db_module.engine = legacy_engine
    try:
        db_module._migrate_existing_tables()
        with legacy_engine.begin() as conn:
            brand_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(company_brands)")).fetchall()}
            pw_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(company_passwords)")).fetchall()}
        assert {"brand_dna_json", "anchors_json", "dimensions", "version"} <= brand_cols
        assert "two_factor_destination" in pw_cols
    finally:
        db_module.engine = orig_engine
        legacy_engine.dispose()


def test_backward_compat_core_flows(client: TestClient):
    headers = _register_and_login(client)

    # Login without 2FA enrolled remains backward compatible
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@acme.dev", "password": "SuperSecretPassword123"},
    )
    assert login.status_code == 200
    assert login.json()["access_token"]

    put_resp = client.put(
        "/api/v1/admin/brand",
        headers=headers,
        json={
            "name": "Acme Ops",
            "font": "Inter",
            "primary_color": "#1E3A8A",
            "secondary_color": "#0F172A",
            "story": "Deterministic CI systems.",
            "target_customers": "Backend teams",
            "values": "Precision, Speed",
        },
    )
    assert put_resp.status_code == 200
    assert put_resp.json()["version"] == 1

    patch_resp = client.patch(
        "/api/v1/admin/brand",
        headers=headers,
        json={"values": "Precision, Speed, Honesty"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["version"] == 2

    logo_resp = client.post(
        "/api/v1/admin/logos",
        headers=headers,
        json={"description": "Primary mark", "url": "https://cdn.acme.dev/logo.svg"},
    )
    assert logo_resp.status_code == 201

    emp_resp = client.post(
        "/api/v1/admin/employees",
        headers=headers,
        json={"name": "Alice Dev"},
    )
    assert emp_resp.status_code == 201
    emp_headers = {"Authorization": f"Bearer {emp_resp.json()['employee_token']}"}

    emp_brand = client.get("/api/v1/employee/brand", headers=emp_headers)
    assert emp_brand.status_code == 200
    assert emp_brand.json()["name"] == "Acme Ops"

    emp_logos = client.get("/api/v1/employee/logos?q=Primary", headers=emp_headers)
    assert emp_logos.status_code == 200
    assert len(emp_logos.json()) == 1

    # Brand import & OCC dimension update
    imp = client.post(
        "/api/v1/admin/brand/import",
        headers=headers,
        json={
            "name": "Acme Ops",
            "dimensions": {"tone_of_voice": "direct, technical"},
        },
    )
    assert imp.status_code == 200
    ver = imp.json()["version"]

    occ_ok = client.put(
        "/api/v1/admin/brand/dimensions/tone_of_voice",
        headers=headers,
        json={
            "new_value": "direct, technical, calm",
            "expected_version": ver,
            "expected_before_value": "direct, technical",
        },
    )
    assert occ_ok.status_code == 200
    assert occ_ok.json()["applied"] is True

    occ_conflict = client.put(
        "/api/v1/admin/brand/dimensions/tone_of_voice",
        headers=headers,
        json={
            "new_value": "stale update",
            "expected_version": ver,
            "expected_before_value": "direct, technical",
        },
    )
    assert occ_conflict.status_code == 200
    assert occ_conflict.json()["conflict"] is True


def test_vonage_2fa_demo_and_mocked_live_transport(client: TestClient):
    headers = _register_and_login(client, username="vonageco", email="sec@vonage.dev")

    # 1. Demo fallback mode
    start_demo = client.post(
        "/api/v1/auth/2fa/start",
        json={"destination": "+491701234567", "channel": "sms", "purpose": "login"},
    )
    assert start_demo.status_code == 200
    demo_data = start_demo.json()
    assert demo_data["demo_mode"] is True
    assert demo_data["request_id"].startswith("demo-")

    bad_verify = client.post(
        "/api/v1/auth/2fa/verify",
        json={"request_id": demo_data["request_id"], "code": "000000"},
    )
    assert bad_verify.status_code == 400

    ok_verify = client.post(
        "/api/v1/auth/2fa/verify",
        json={"request_id": demo_data["request_id"], "code": "123456"},
    )
    assert ok_verify.status_code == 200
    step_up_token = ok_verify.json()["step_up_token"]
    assert ok_verify.json()["verified"] is True

    # 2. Mocked live Vonage Verify v2 REST transport
    recorded_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        recorded_urls.append(str(request.url))
        if request.url.path == "/v2/verify":
            return httpx.Response(202, json={"request_id": "vonage-req-999"})
        if request.url.path == "/v2/verify/vonage-req-999":
            body = json.loads(request.content.decode("utf-8"))
            if body.get("code") == "654321":
                return httpx.Response(200, json={"request_id": "vonage-req-999", "status": "completed"})
            return httpx.Response(400, json={"title": "Invalid Code"})
        return httpx.Response(404)

    live_settings = Settings(
        vonage_api_key="key123",
        vonage_api_secret="sec456",
        vonage_brand_name="BrandHomeTest",
    )
    live_client = VonageVerifyClient(
        settings=live_settings,
        transport=httpx.MockTransport(handler),
    )
    app.dependency_overrides[get_vonage_client] = lambda: live_client

    live_start = client.post(
        "/api/v1/auth/2fa/start",
        json={"destination": "+49170999888", "channel": "sms", "purpose": "approve_change"},
    )
    assert live_start.status_code == 200
    assert live_start.json()["demo_mode"] is False
    assert live_start.json()["request_id"] == "vonage-req-999"

    live_verify = client.post(
        "/api/v1/auth/2fa/verify",
        json={"request_id": "vonage-req-999", "code": "654321"},
    )
    assert live_verify.status_code == 200
    live_step_up = live_verify.json()["step_up_token"]
    assert "https://api.nexmo.com/v2/verify" in recorded_urls
    assert "https://api.nexmo.com/v2/verify/vonage-req-999" in recorded_urls
    app.dependency_overrides.pop(get_vonage_client, None)

    # 3. Enroll 2FA -> login requires step_up_token -> positioning approval requires X-2FA-Token
    enroll = client.post(
        "/api/v1/auth/2fa/enroll",
        headers=headers,
        json={"destination": "+491701234567"},
    )
    assert enroll.status_code == 200

    blocked_login = client.post(
        "/api/v1/auth/login",
        json={"email": "sec@vonage.dev", "password": "SuperSecretPassword123"},
    )
    assert blocked_login.status_code == 403

    allowed_login = client.post(
        "/api/v1/auth/login",
        json={
            "email": "sec@vonage.dev",
            "password": "SuperSecretPassword123",
            "step_up_token": step_up_token,
        },
    )
    assert allowed_login.status_code == 200

    # Create brand & employee, propose positioning change
    client.put(
        "/api/v1/admin/brand",
        headers=headers,
        json={
            "name": "VonageCo",
            "font": "Inter",
            "primary_color": "#111827",
            "secondary_color": "#2563EB",
        },
    )
    emp = client.post("/api/v1/admin/employees", headers=headers, json={"name": "Bob"}).json()
    emp_h = {"Authorization": f"Bearer {emp['employee_token']}"}
    req = client.post(
        "/api/v1/employee/requests",
        headers=emp_h,
        json={"label": "positioning", "new_value": "Verified developer security without cloud lock-in."},
    )
    assert req.status_code == 201
    req_id = req.json()["id"]

    no_2fa_approve = client.post(f"/api/v1/admin/requests/{req_id}/approve", headers=headers)
    assert no_2fa_approve.status_code == 403

    with_2fa_approve = client.post(
        f"/api/v1/admin/requests/{req_id}/approve",
        headers={**headers, "X-2FA-Token": live_step_up},
    )
    assert with_2fa_approve.status_code == 200
    assert with_2fa_approve.json()["dimensions"]["positioning"] == "Verified developer security without cloud lock-in."


def test_onboard_slider_context_verify_and_bottom_up_exemplar(client: TestClient):
    headers = _register_and_login(client, username="tracezero", email="founder@tracezero.dev")

    # 1. Onboard using offline devtools fixture
    onboard = client.post(
        "/api/v1/admin/brand/onboard",
        headers=headers,
        json={"fixture_id": "devtools", "publish": True},
    )
    assert onboard.status_code == 200, onboard.text
    ob_data = onboard.json()
    assert ob_data["saved"] is True
    assert len(ob_data["brand_dna"]["exemplars"]) == 2
    assert {e["kind"] for e in ob_data["brand_dna"]["exemplars"]} == {"good", "anti"}
    exemplar_chars = sum(len(e["snippet"]) + len(e["why_it_works"]) for e in ob_data["brand_dna"]["exemplars"])
    assert exemplar_chars < 1200  # well under 300 tokens
    assert "TraceZero" in ob_data["board_html"]
    assert ob_data["brand"]["brand_dna"]["brand_name"] == "TraceZero"
    assert len(ob_data["brand"]["exemplars"]) == 2

    # 2. Fast <50ms slider recompute
    # Warm up once (first call loads JSON catalog cache), then assert <50ms
    warm = client.post("/api/v1/admin/brand/slider", headers=headers, json={"slider_value": 50, "publish": True})
    assert warm.status_code == 200

    t0 = time.perf_counter()
    slider_resp = client.post(
        "/api/v1/admin/brand/slider",
        headers=headers,
        json={"slider_value": 75, "publish": True},
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert slider_resp.status_code == 200
    assert slider_resp.json()["brand_dna"]["anchor_level"] == 75
    assert elapsed_ms < 50.0, f"Slider took {elapsed_ms:.2f}ms"

    # 3. Employee context 80_guardrail vs 20_creative
    emp = client.post("/api/v1/admin/employees", headers=headers, json={"name": "Eng1"}).json()
    emp_h = {"Authorization": f"Bearer {emp['employee_token']}"}

    ctx_80 = client.get("/api/v1/employee/context?task_type=ui&mode=80_guardrail", headers=emp_h)
    assert ctx_80.status_code == 200
    assert ctx_80.json()["playbook"]["mode"] == "80_guardrail"
    assert ctx_80.json()["playbook"]["escalation_policy"]["delta_e_max"] == 12.0
    assert ctx_80.json()["playbook"]["escalation_policy"]["human_review_required_by_default"] is False
    assert len(ctx_80.json()["brand"]["exemplars"]) == 2

    ctx_20 = client.get("/api/v1/employee/context?task_type=copy&mode=20_creative", headers=emp_h)
    assert ctx_20.status_code == 200
    assert ctx_20.json()["playbook"]["mode"] == "20_creative"
    assert ctx_20.json()["playbook"]["escalation_policy"]["delta_e_max"] == 28.0
    assert ctx_20.json()["playbook"]["escalation_policy"]["human_review_required_by_default"] is True

    # 4. Verify output: catch bad hex, low WCAG contrast, wrong font, AI slop, and brand refusal
    brand_json = ctx_80.json()["brand"]
    pal = brand_json["brand_dna"]["palette"]
    approved_font = brand_json["font"].split(",")[0].strip()

    bad_html = (
        '<div style="font-family: Comic Sans MS; color: #CCCCCC; background-color: #FFFFFF; border-color: #FF00FF;">'
        "TraceZero offers a seamless workflow where we upload source code and secrets to third-party cloud runners."
        "</div>"
    )
    bad_verify = client.post(
        "/api/v1/employee/verify",
        headers=emp_h,
        json={"content": bad_html, "task_type": "ui", "mode": "80_guardrail"},
    )
    assert bad_verify.status_code == 200
    bv = bad_verify.json()
    assert bv["passed"] is False
    viol_rules = {v["rule"] for v in bv["hard_violations"]}
    assert {"color_delta_e", "wcag_contrast", "typography", "ai_slop", "brand_refusal"} <= viol_rules
    assert len(bv["auto_fixes"]) >= 3

    # Valid on-brand HTML passes in 80_guardrail without human escalation
    good_html = (
        f'<section style="font-family: {approved_font}; color: {pal["text_primary"]}; background-color: {pal["background"]};">'
        f'<h1 style="color: {pal["primary"]};">TraceZero — Deterministic CI Replay</h1>'
        "<p>Capture exact syscall and filesystem inputs locally for senior platform engineers chasing flaky CI tests.</p>"
        "</section>"
    )
    good_verify_80 = client.post(
        "/api/v1/employee/verify",
        headers=emp_h,
        json={"content": good_html, "task_type": "ui", "mode": "80_guardrail"},
    )
    assert good_verify_80.status_code == 200
    gv80 = good_verify_80.json()
    assert gv80["passed"] is True, gv80
    assert gv80["hard_violations"] == []
    assert gv80["human_review_required"] is False

    # Same valid HTML in 20_creative triggers human_review_required
    good_verify_20 = client.post(
        "/api/v1/employee/verify",
        headers=emp_h,
        json={"content": good_html, "task_type": "ui", "mode": "20_creative"},
    )
    assert good_verify_20.status_code == 200
    gv20 = good_verify_20.json()
    assert gv20["passed"] is True
    assert gv20["human_review_required"] is True
    assert gv20["escalation_reason"] is not None

    # 5. Bottom-up exemplar proposal: slop gets quarantined on approve; clean exemplar gets promoted
    slop_req = client.post(
        "/api/v1/employee/requests",
        headers=emp_h,
        json={
            "label": "exemplar",
            "new_value": json.dumps(
                {
                    "kind": "good",
                    "task_type": "copy",
                    "snippet": "Unlock 100% guaranteed seamless workflow synergy.",
                    "why_it_works": "Catchy",
                }
            ),
        },
    ).json()
    slop_approve = client.post(
        f"/api/v1/admin/requests/{slop_req['id']}/approve",
        headers=headers,
    )
    assert slop_approve.status_code == 422

    clean_req = client.post(
        "/api/v1/employee/requests",
        headers=emp_h,
        json={
            "label": "exemplar",
            "new_value": json.dumps(
                {
                    "kind": "good",
                    "task_type": "ui",
                    "snippet": "Replayed 1,402 syscalls in 38ms — zero cloud uploads.",
                    "why_it_works": "Concrete latency and privacy proof without fluff.",
                }
            ),
        },
    )
    assert clean_req.status_code == 201
    clean_approve = client.post(
        f"/api/v1/admin/requests/{clean_req.json()['id']}/approve",
        headers=headers,
    )
    assert clean_approve.status_code == 200
    promoted = clean_approve.json()["exemplars"]
    assert len(promoted) == 2
    assert any("Replayed 1,402 syscalls" in ex["snippet"] for ex in promoted)


def test_crawl_ssrf_and_shortcut_sorter(client: TestClient):
    headers = _register_and_login(client, username="crawlco", email="crawl@acme.dev")

    # SSRF targets must be rejected immediately
    for bad_url in (
        "http://127.0.0.1:8000/secret",
        "http://localhost/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
    ):
        ssrf_resp = client.post(
            "/api/v1/admin/brand/crawl",
            headers=headers,
            json={"url": bad_url},
        )
        assert ssrf_resp.status_code == 400, f"Expected 400 for {bad_url}, got {ssrf_resp.status_code}"

    sample_html = """
    <html>
      <head>
        <title>Kestrel Robotics</title>
        <meta name="description" content="Deterministic warehouse telemetry for logistics engineers." />
        <style>
          body { font-family: "IBM Plex Sans", sans-serif; color: #1E40AF; }
          .btn { background-color: #1E40AF; border-color: #1E40AF; }
          .hack-one-off { color: #FF00FF; }
        </style>
      </head>
      <body>
        <h1>Deterministic telemetry for warehouse fleets</h1>
        <h2>Unlock 100% guaranteed paradigm shift synergy</h2>
      </body>
    </html>
    """

    def mock_crawl_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=sample_html, headers={"content-type": "text/html"})

    app.dependency_overrides[get_crawl_transport] = lambda: httpx.MockTransport(mock_crawl_handler)
    try:
        crawl_resp = client.post(
            "/api/v1/admin/brand/crawl",
            headers=headers,
            json={"url": "https://kestrel.example.com", "publish": True},
        )
    finally:
        app.dependency_overrides.pop(get_crawl_transport, None)

    assert crawl_resp.status_code == 200, crawl_resp.text
    data = crawl_resp.json()
    accepted_vals = {item["value"] for item in data["accepted"]}
    quarantined_vals = {item["value"]: item["reason"] for item in data["quarantined"]}

    assert "#1E40AF" in accepted_vals
    assert "#FF00FF" in quarantined_vals
    assert "occurrences == 1" in quarantined_vals["#FF00FF"]
    assert "Unlock 100% guaranteed paradigm shift synergy" in quarantined_vals
    assert data["brand"]["name"] == "Kestrel Robotics"
    assert data["brand"]["primary_color"] == "#1E40AF"


def test_sorter_unit_refusal_and_contrast():
    res = sort_brand_candidates(
        [
            {"kind": "color", "value": "not-a-color"},
            {"kind": "color", "value": "#AAAAAA", "occurrences": 3, "contrast_ratio": 2.1},
            {"kind": "copy", "value": "Includes bloated management dashboards and velocity charts"},
            {"kind": "copy", "value": "Sub-40ms local replay CLI"},
        ],
        non_negotiable_refusals=["No bloated management dashboards or velocity charts"],
    )
    assert len(res["accepted"]) == 1
    assert res["accepted"][0]["value"] == "Sub-40ms local replay CLI"
    assert len(res["quarantined"]) == 3
