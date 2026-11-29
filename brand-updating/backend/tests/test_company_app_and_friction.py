from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.config import Settings
from app.main import create_app
from app.models import BrandDimension, RiskLevel, UpdateStatus
from app.pipeline.evaluator import BrandSignalEvaluator
from app.schemas import BrandContextSnapshot, CandidateSignal, InformationSourceOut


def _build_app(
    tmp_path: Path,
    *,
    ingest_webhook_secret: str = "company-app-secret",
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://localhost:8002",
):
    settings = Settings(
        database_path=str(tmp_path / "test_company_app.db"),
        mock_external_apis="true",
        cycle_scheduler_enabled=False,
        ingest_webhook_secret=ingest_webhook_secret,
        cors_origins=cors_origins,
    )
    return create_app(settings)


def _client(app: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver.example",
    )


def _sign_body(secret: str, raw_body: bytes) -> str:
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


@pytest.mark.anyio
async def test_cors_and_security_headers(tmp_path: Path) -> None:
    app = _build_app(tmp_path)
    async with _client(app) as client:
        resp = await client.get(
            "/api/health",
            headers={"Origin": "http://localhost:5173"},
        )
        assert resp.status_code == 200
        assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"
        assert resp.headers.get("x-content-type-options") == "nosniff"
        assert resp.headers.get("x-frame-options") == "SAMEORIGIN"
        assert resp.headers.get("referrer-policy") == "strict-origin-when-cross-origin"

        disallowed = await client.get(
            "/api/health",
            headers={"Origin": "https://evil.example"},
        )
        assert disallowed.headers.get("access-control-allow-origin") is None


@pytest.mark.anyio
async def test_company_app_webhook_github_release_hmac_and_dedup(
    tmp_path: Path,
) -> None:
    secret = "company-app-secret"
    app = _build_app(tmp_path, ingest_webhook_secret=secret)

    payload = {
        "action": "published",
        "repository": {"full_name": "klangwerk/audio-sdk"},
        "release": {
            "tag_name": "v5.1.0",
            "name": "AudioSDK v5.1.0",
            "body": "AudioSDK v5.1.0 launched with 3.1ms real-time latency across 18M devices.",
            "html_url": "https://github.com/klangwerk/audio-sdk/releases/tag/v5.1.0",
            "author": {"login": "release-bot"},
        },
    }
    raw_body = json.dumps(payload).encode("utf-8")

    async with _client(app) as client:
        # Missing auth -> 401
        unauth = await client.post(
            "/api/webhooks/company-app",
            content=raw_body,
            headers={"Content-Type": "application/json"},
        )
        assert unauth.status_code == 401

        # Invalid HMAC signature -> 401
        bad_hmac = await client.post(
            "/api/webhooks/company-app",
            content=raw_body,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": "sha256=deadbeef",
            },
        )
        assert bad_hmac.status_code == 401

        # Valid HMAC signature -> accepted and ingested
        ok = await client.post(
            "/api/webhooks/company-app",
            content=raw_body,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": _sign_body(secret, raw_body),
            },
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["accepted"] is True
        assert body["deduplicated"] is False
        assert body["signal_id"] is not None
        assert body["cycle_id"] is None

        # Verify provenance_verified=True and CLAIMS_AND_FACTS draft created
        updates = (await client.get("/api/updates")).json()
        assert len(updates) == 1
        assert updates[0]["provenance_verified"] is True
        assert updates[0]["channel_hint"] == "github"
        assert updates[0]["dimension"] == BrandDimension.CLAIMS_AND_FACTS.value

        # Replay same release -> deduplicated=True
        dup = await client.post(
            "/api/webhooks/company-app",
            content=raw_body,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": _sign_body(secret, raw_body),
            },
        )
        assert dup.status_code == 200
        dup_body = dup.json()
        assert dup_body["accepted"] is True
        assert dup_body["deduplicated"] is True
        assert dup_body["signal_id"] is None


@pytest.mark.anyio
async def test_company_app_webhook_slack_secret_and_run_cycle(tmp_path: Path) -> None:
    secret = "company-app-secret"
    app = _build_app(tmp_path, ingest_webhook_secret=secret)

    slack_payload = {
        "event": {
            "text": "Team update: shifting our messaging pillars toward spatial developer craft.",
            "channel": "brand-announcements",
            "user": "U12345",
        }
    }

    async with _client(app) as client:
        resp = await client.post(
            "/api/webhooks/company-app?run_cycle=true",
            json=slack_payload,
            headers={"X-Webhook-Secret": secret},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["accepted"] is True
        assert data["deduplicated"] is False
        assert data["signal_id"] is not None
        assert data["cycle_id"] is not None

        updates = (await client.get("/api/updates")).json()
        assert len(updates) >= 1
        slack_upd = next(u for u in updates if u["channel_hint"] == "slack")
        assert slack_upd["provenance_verified"] is True
        assert slack_upd["dimension"] == BrandDimension.MESSAGING_PILLARS.value
        assert slack_upd["status"] == UpdateStatus.PENDING_REVIEW.value


@pytest.mark.anyio
async def test_company_app_webhook_dev_mode_generic_and_cycle_conflict_handling(
    tmp_path: Path,
) -> None:
    app = _build_app(tmp_path, ingest_webhook_secret="")

    gate = asyncio.Event()
    started = asyncio.Event()

    async def slow_connector(
        source: InformationSourceOut, ctx: BrandContextSnapshot
    ) -> list[CandidateSignal]:
        started.set()
        await gate.wait()
        return []

    app.state.registry.register("slow_hook_test", slow_connector)

    async with _client(app) as client:
        # Delete default sources and add slow source to test CycleAlreadyRunningError handling
        for src in (await client.get("/api/sources")).json():
            await client.delete(f"/api/sources/{src['id']}")
        await client.post(
            "/api/sources",
            json={
                "name": "Slow Source",
                "kind": "inbound_webhook",
                "config": {"connector_name": "slow_hook_test"},
                "enabled": True,
            },
        )

        running_cycle = asyncio.create_task(client.post("/api/cycle/run", json={}))
        await started.wait()

        # No secret header needed when ingest_webhook_secret is empty;
        # run_cycle=true must handle CycleAlreadyRunningError cleanly and return cycle_id=None
        resp = await client.post(
            "/api/webhooks/company-app",
            json={
                "title": "Linear Product Launch Note",
                "summary": "AudioSDK v6.0 launched with 2.5ms latency.",
                "source_app": "Linear",
                "channel_hint": "linear",
                "run_cycle": True,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["accepted"] is True
        assert body["deduplicated"] is False
        assert body["signal_id"] is not None
        assert body["cycle_id"] is None

        gate.set()
        await running_cycle


@pytest.mark.anyio
async def test_belief_customer_review_friction_evaluation() -> None:
    evaluator = BrandSignalEvaluator(Settings(mock_external_apis="true"))
    ctx = BrandContextSnapshot(
        brand_id="klangwerk-001",
        brand_name="Klangwerk Audio",
        canonical_domains=["klangwerk.example"],
        social_handles={},
        version=1,
        dimensions={
            BrandDimension.CLAIMS_AND_FACTS.value: "Sub-10ms latency; effortless 5-minute onboarding.",
        },
        updated_at="2026-11-28T10:00:00+00:00",
    )

    # 1. Explicit reviews channel
    review_signal = CandidateSignal(
        source_label="G2 Reviews",
        channel_hint="reviews",
        author="verified_user",
        url="https://reviews.example/klangwerk/1",
        title="Setup took 3 hours instead of 5 minutes",
        content="Customers report confusing onboarding and mismatch with claim on mobile setup.",
        published_at="2026-11-29T00:00:00+00:00",
        provenance_verified=True,
    )
    res1 = await evaluator.evaluate(review_signal, ctx)
    assert res1.has_material_change is True
    assert len(res1.drafts) == 1
    assert res1.drafts[0].dimension == BrandDimension.CLAIMS_AND_FACTS
    assert res1.drafts[0].risk_level == RiskLevel.MEDIUM
    assert res1.drafts[0].title == "Belief × Customer Review Friction"

    # 2. Non-review channel with friction pattern and no rumor markers
    support_signal = CandidateSignal(
        source_label="Zendesk Digest",
        channel_hint="customer_support",
        author="support-bot",
        title="Weekly Escalations",
        content="Multiple customers complain about confusing onboarding steps vs website claim.",
        published_at="2026-11-29T00:00:00+00:00",
        provenance_verified=True,
    )
    res2 = await evaluator.evaluate(support_signal, ctx)
    assert res2.has_material_change is True
    assert res2.drafts[0].dimension == BrandDimension.CLAIMS_AND_FACTS
    assert res2.drafts[0].risk_level == RiskLevel.MEDIUM
    assert res2.drafts[0].title == "Belief × Customer Review Friction"

    # 3. Third-party rumor noise is still filtered out (not misclassified as review friction)
    rumor_signal = CandidateSignal(
        source_label="Aggregator",
        channel_hint="web",
        title="Third-party aggregator opinion & unverified external review",
        content="Unaffiliated external review where customers say rumors are leaked.",
        published_at="2026-11-29T00:00:00+00:00",
        provenance_verified=False,
    )
    res3 = await evaluator.evaluate(rumor_signal, ctx)
    assert res3.reliability_score < 0.50
    assert res3.has_material_change is False
    assert res3.drafts == []
