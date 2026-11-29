"""Tests for 5-minute automated Gradium voice onboarding and sync/frontend contract compatibility."""

from __future__ import annotations

import base64
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.gettempdir()}/brand_voice_init.db")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlmodel import Session, SQLModel

API_ROOT = Path(__file__).resolve().parents[1]
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

import app.db as db_module
from app.config import Settings, get_settings
from app.gradium_voice import (
    VOICE_BLOCKS,
    GradiumVoiceAdapter,
    _make_chime_wav,
    get_gradium_adapter,
)
from app.main import app


@dataclass
class _FakeAudioResult:
    raw_data: bytes
    sample_rate: int = 24000


@dataclass
class _FakeSTTResult:
    text: str


class _FakeGradiumClient:
    def __init__(self) -> None:
        self.tts_calls: list[tuple[dict, str]] = []
        self.stt_calls: list[tuple[dict, int]] = []

    async def tts(self, setup: dict, text: str) -> _FakeAudioResult:
        self.tts_calls.append((setup, text))
        return _FakeAudioResult(raw_data=_make_chime_wav(), sample_rate=24000)

    async def stt(self, setup: dict, audio: bytes) -> _FakeSTTResult:
        self.stt_calls.append((setup, len(audio)))
        return _FakeSTTResult(
            text="We verify every thermal sensor unit for 48 hours in our Berlin calibration chamber."
        )


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("VOICE_RUNS_DIR", str(tmp_path / "voice_runs"))
    get_settings.cache_clear()
    db_file = tmp_path / "test_voice.db"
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
    app.dependency_overrides.pop(get_gradium_adapter, None)

    with TestClient(app) as tc:
        yield tc

    app.dependency_overrides.clear()
    get_settings.cache_clear()
    db_module.engine = orig_engine
    test_engine.dispose()


def _admin_headers(tc: TestClient, email: str = "voice@acme.dev") -> dict[str, str]:
    reg = tc.post(
        "/api/v1/auth/register",
        json={"username": email.split("@")[0], "email": email, "password": "StrongPassword123!"},
    )
    assert reg.status_code == 201, reg.text
    return {"Authorization": f"Bearer {reg.json()['access_token']}"}


def test_five_minute_protocol_and_offline_voice_interview_to_brand_dna(client: TestClient):
    hdr = _admin_headers(client, "founder@thermosense.dev")

    proto = client.get("/api/v1/admin/brand/voice/protocol")
    assert proto.status_code == 200
    pdata = proto.json()
    assert pdata["default_duration_budget_sec"] == 300
    assert len(pdata["blocks"]) == 7
    assert sum(b["time_budget_sec"] for b in pdata["blocks"]) == 300

    start = client.post("/api/v1/admin/brand/voice/sessions", headers=hdr)
    assert start.status_code == 201, start.text
    sdata = start.json()
    assert sdata["total_time_budget_sec"] == 300
    assert sdata["remaining_sec"] == 300
    assert sdata["current_block_id"] == "B1_VALUE_AND_MECHANIC"
    assert base64.b64decode(sdata["agent_audio_wav_b64"])[:4] == b"RIFF"

    sid = sdata["session_id"]

    # Vague buzzword answer on B1 -> triggers anti-buzzword probe (max 1)
    probe_turn = client.post(
        f"/api/v1/admin/brand/voice/sessions/{sid}/turn",
        headers=hdr,
        json={"transcript": "We are fast and seamless.", "elapsed_sec": 20},
    )
    assert probe_turn.status_code == 200, probe_turn.text
    assert probe_turn.json()["action"] == "probe"
    assert probe_turn.json()["current_block_id"] == "B1_VALUE_AND_MECHANIC"

    # Concrete follow-up advances to B2
    b1_concrete = client.post(
        f"/api/v1/admin/brand/voice/sessions/{sid}/turn",
        headers=hdr,
        json={
            "transcript": "ThermoSense builds industrial APIs that detect cold-chain drift in 200ms.",
            "elapsed_sec": 42,
        },
    )
    assert b1_concrete.status_code == 200
    assert b1_concrete.json()["action"] == "advance"
    assert b1_concrete.json()["current_block_id"] == "B2_TARGET_AND_TRIGGER"

    answers = [
        "Pharma warehouse leads whose freezer alerts fail during night shifts.",
        "We calibrate every sensor for 48 hours in our Berlin thermal chamber before shipping.",
        "We refuse to lock diagnostic logs behind annual enterprise contracts.",
        "We sacrifice flashy mobile widgets to keep battery telemetry running for 36 months.",
        "Calm operational control instead of panic during audits.",
        "ThermoSense, aiming around 65 for clear differentiation.",
    ]
    last_resp = None
    for idx, ans in enumerate(answers):
        last_resp = client.post(
            f"/api/v1/admin/brand/voice/sessions/{sid}/turn",
            headers=hdr,
            json={"transcript": ans, "elapsed_sec": 80 + idx * 32},
        )
        assert last_resp.status_code == 200, last_resp.text

    assert last_resp is not None
    fin = last_resp.json()
    assert fin["done"] is True
    assert fin["action"] == "complete"
    assert fin["interview_raw"]["schema_version"] == "1.1"
    assert fin["onboard_result"] is not None
    assert fin["onboard_result"]["saved"] is True
    assert fin["onboard_result"]["brand"]["name"] == "ThermoSense"
    assert fin["onboard_result"]["brand"]["brand_dna"]["sigma"] is not None

    # Verify CompanyBrand persisted with 3A exemplars + good_example/anti_example aliases
    brand = client.get("/api/v1/admin/brand", headers=hdr).json()
    assert brand["name"] == "ThermoSense"
    assert len(brand["exemplars"]) == 2
    assert "good_example" in brand["exemplars"][0]
    assert "anti_example" in brand["exemplars"][0]


def test_gradium_live_stt_tts_and_websocket_and_timeout_cap(client: TestClient):
    fake_client = _FakeGradiumClient()
    adapter = GradiumVoiceAdapter(Settings(gradium_api_key="gsk-test-key"), client=fake_client)
    app.dependency_overrides[get_gradium_adapter] = lambda: adapter

    hdr = _admin_headers(client, "livevoice@kestrel.dev")
    start = client.post(
        "/api/v1/admin/brand/voice/sessions",
        headers=hdr,
        json={"duration_budget_sec": 300},
    )
    assert start.status_code == 201
    assert start.json()["gradium_live"] is True
    assert len(fake_client.tts_calls) == 1
    sid = start.json()["session_id"]

    wav_b64 = base64.b64encode(_make_chime_wav()).decode("ascii")
    turn_audio = client.post(
        f"/api/v1/admin/brand/voice/sessions/{sid}/turn",
        headers=hdr,
        json={"audio_b64": wav_b64, "audio_format": "wav", "elapsed_sec": 35},
    )
    assert turn_audio.status_code == 200, turn_audio.text
    tdata = turn_audio.json()
    assert tdata["gradium_live"] is True
    assert "48 hours" in tdata["user_transcript"]
    assert len(fake_client.stt_calls) == 1

    # Hard 5-minute (300s) cap auto-completes session and tags remaining blocks in timeouts_or_skips
    timeout_turn = client.post(
        f"/api/v1/admin/brand/voice/sessions/{sid}/turn",
        headers=hdr,
        json={
            "transcript": "Medical lab directors losing audit compliance.",
            "elapsed_sec": 305,
        },
    )
    assert timeout_turn.status_code == 200, timeout_turn.text
    done_data = timeout_turn.json()
    assert done_data["done"] is True
    assert len(done_data["interview_raw"]["timeouts_or_skips"]) == len(VOICE_BLOCKS) - 2
    assert done_data["onboard_result"]["saved"] is True


def test_voice_websocket_early_finish(client: TestClient):
    reg = client.post(
        "/api/v1/auth/register",
        json={"username": "wsbrand", "email": "ws@brand.dev", "password": "StrongPassword123!"},
    )
    token = reg.json()["access_token"]
    hdr = {"Authorization": f"Bearer {token}"}

    sid = client.post("/api/v1/admin/brand/voice/sessions", headers=hdr).json()["session_id"]
    with client.websocket_connect(f"/api/v1/admin/brand/voice/ws/{sid}?token={token}") as ws:
        ws.send_json(
            {
                "type": "text",
                "transcript": "We build deterministic CI pipelines that catch API drift in 15ms.",
                "elapsed_sec": 25,
            }
        )
        ev1 = ws.receive_json()
        assert ev1["type"] == "agent_turn"
        assert ev1["current_block_id"] == "B2_TARGET_AND_TRIGGER"

        ws.send_json({"type": "finish"})
        ev_done = ws.receive_json()
        assert ev_done["type"] == "completed"
        assert ev_done["done"] is True
        assert ev_done["onboard_result"]["saved"] is True


def test_frontend_contract_compatibility_bridges(client: TestClient):
    hdr = _admin_headers(client, "olavui@acme.dev")

    # 1. Empty-body /2fa/enroll + /login with inline otp
    enroll = client.post("/api/v1/auth/2fa/enroll", headers=hdr)
    assert enroll.status_code == 200, enroll.text
    assert enroll.json()["two_factor_destination"] == "olavui@acme.dev"

    login_no_otp = client.post(
        "/api/v1/auth/login",
        json={"email": "olavui@acme.dev", "password": "StrongPassword123!"},
    )
    assert login_no_otp.status_code == 403
    assert "2fa" in login_no_otp.json()["detail"].lower()

    login_with_otp = client.post(
        "/api/v1/auth/login",
        json={"email": "olavui@acme.dev", "password": "StrongPassword123!", "otp": "123456"},
    )
    assert login_with_otp.status_code == 200, login_with_otp.text
    assert "access_token" in login_with_otp.json()

    # 2. /admin/brand/onboard accepting Frontend's {text: "..."} alias
    ob = client.post(
        "/api/v1/admin/brand/onboard",
        headers=hdr,
        json={"text": "Kestrel builds sub-5ms verification gates for developer teams."},
    )
    assert ob.status_code == 200, ob.text
    assert ob.json()["saved"] is True

    # 3. PATCH /admin/brand accepting {brand_dna: {..., sigma: 1.8}}
    cur_dna = ob.json()["brand_dna"]
    patched = client.patch(
        "/api/v1/admin/brand",
        headers=hdr,
        json={"brand_dna": {**cur_dna, "sigma": 1.8}},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["brand_dna"]["sigma"] == 1.8

    # 4. /employee/verify accepting {output: "..."} alias & returning human_review_needed
    emp_tok = client.post(
        "/api/v1/admin/employees", headers=hdr, json={"name": "ui-tester"}
    ).json()["employee_token"]
    ver = client.post(
        "/api/v1/employee/verify",
        headers={"Authorization": f"Bearer {emp_tok}"},
        json={"output": "<div style='color:#FF00FF;background-color:#FFFFFF'>Synergy!</div>", "mode": "20_creative"},
    )
    assert ver.status_code == 200, ver.text
    assert ver.json()["human_review_needed"] is True
    assert ver.json()["human_review_required"] is True


def test_dynamic_script_parallel_raw_doc_and_preend_shortcuts(client: TestClient, tmp_path: Path):
    # 1. Dynamic YAML script load from voice_onboarding_protocol.md
    proto = client.get("/api/v1/admin/brand/voice/protocol")
    assert proto.status_code == 200
    pdata = proto.json()
    assert "voice_onboarding_protocol.md" in pdata["script_source"]
    assert len(pdata["blocks"]) == 7
    assert pdata["blocks"][0]["exit_condition"]

    # 2. Preview HTML page serves cleanly with immediately enabled input, sample buttons & root redirect
    preview = client.get("/preview/voice")
    assert preview.status_code == 200
    assert "Gradium Onboarding Interview Preview" in preview.text
    assert "Pre-End" in preview.text
    assert "@brandhome.local" not in preview.text
    assert "formatApiError" in preview.text
    assert 'textarea id="answer-input" placeholder=' in preview.text
    assert "Write Concrete Sample" in preview.text
    assert "Write &amp; Send Sample Turn" in preview.text

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setenv("VOICE_PREVIEW_DEFAULT_ROOT", "1")
    try:
        redir = client.get("/", follow_redirects=False)
        assert redir.status_code == 307
        assert redir.headers.get("location") == "/preview/voice"
    finally:
        monkeypatch.undo()

    preview_email = "preview_founder@brandhome.dev"
    reg_prev = client.post(
        "/api/v1/auth/register",
        json={"username": "preview_founder", "email": preview_email, "password": "PreviewPass123!"},
    )
    assert reg_prev.status_code == 201, reg_prev.text
    login_prev = client.post(
        "/api/v1/auth/login",
        json={"email": preview_email, "password": "PreviewPass123!"},
    )
    assert login_prev.status_code == 200, login_prev.text

    hdr = _admin_headers(client, "preview@kestrel.dev")
    start = client.post("/api/v1/admin/brand/voice/sessions", headers=hdr)
    assert start.status_code == 201
    sdata = start.json()
    sid = sdata["session_id"]
    assert Path(sdata["raw_doc_paths"]["json"]).is_file()
    assert Path(sdata["raw_doc_paths"]["markdown"]).is_file()
    assert "First Raw Input Document" in sdata["raw_input_markdown"]

    # 3. Single turn writes raw docs in parallel even before interview ends
    t1 = client.post(
        f"/api/v1/admin/brand/voice/sessions/{sid}/turn",
        headers=hdr,
        json={
            "transcript": "Kestrel builds deterministic release gates that catch API drift in 15ms.",
            "elapsed_sec": 25,
        },
    )
    assert t1.status_code == 200
    t1_data = t1.json()
    assert t1_data["done"] is False
    assert len(t1_data["interview_raw"]["turns"]) == 1
    assert "catch API drift in 15ms" in t1_data["raw_input_markdown"]
    assert "catch API drift in 15ms" in Path(t1_data["raw_doc_paths"]["markdown"]).read_text(
        encoding="utf-8"
    )

    # 4. Non-mutating live inspection endpoint returns written doc so far
    insp = client.get(f"/api/v1/admin/brand/voice/sessions/{sid}/raw", headers=hdr)
    assert insp.status_code == 200
    assert insp.json()["status"] == "active"
    assert len(insp.json()["interview_raw"]["turns"]) == 1

    # 5. Pre-end via /end text shortcut finalizes early & synthesizes BrandDNA
    preend = client.post(
        f"/api/v1/admin/brand/voice/sessions/{sid}/turn",
        headers=hdr,
        json={"transcript": "/end", "elapsed_sec": 40},
    )
    assert preend.status_code == 200, preend.text
    pdata_end = preend.json()
    assert pdata_end["done"] is True
    assert pdata_end["pre_ended"] is True
    assert "PRE-ENDED EARLY" in pdata_end["raw_input_markdown"]
    assert len(pdata_end["interview_raw"]["timeouts_or_skips"]) == len(VOICE_BLOCKS) - 1
    assert pdata_end["onboard_result"] is not None
    assert pdata_end["onboard_result"]["saved"] is True

    # 6. Pre-end via explicit /finish endpoint also sets pre_ended=True
    sid2 = client.post("/api/v1/admin/brand/voice/sessions", headers=hdr).json()["session_id"]
    client.post(
        f"/api/v1/admin/brand/voice/sessions/{sid2}/turn",
        headers=hdr,
        json={"transcript": "We bake sourdough loaves with 36-hour cold fermentation.", "elapsed_sec": 18},
    )
    fin = client.post(f"/api/v1/admin/brand/voice/sessions/{sid2}/finish", headers=hdr)
    assert fin.status_code == 200, fin.text
    assert fin.json()["pre_ended"] is True
    assert fin.json()["onboard_result"]["saved"] is True
