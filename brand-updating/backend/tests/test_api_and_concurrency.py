from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.adapters.brand_sync import LocalStubBrandSyncAdapter
from app.config import Settings
from app.main import create_app
from app.models import (
    AuditAction,
    BrandDimension,
    ConnectorKind,
    TrustRuleKind,
    UpdateStatus,
)
from app.schemas import BrandContextSnapshot, CandidateSignal, InformationSourceOut


def _build_app(
    tmp_path: Path,
    *,
    ingest_webhook_secret: str = "super-secret-token",
    cycle_scheduler_enabled: bool = False,
):
    settings = Settings(
        database_path=str(tmp_path / "test_api.db"),
        mock_external_apis="true",
        cycle_scheduler_enabled=cycle_scheduler_enabled,
        cycle_interval_minutes=15,
        ingest_webhook_secret=ingest_webhook_secret,
    )
    return create_app(settings)


def _client(app: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver.example",
    )


@pytest.mark.anyio
async def test_health_and_brand_context_endpoints(tmp_path: Path) -> None:
    app = _build_app(tmp_path)
    async with _client(app) as client:
        health_resp = await client.get("/api/health")
        assert health_resp.status_code == 200
        health = health_resp.json()
        assert health["status"] == "ok"
        assert health["mode"] == "mock"
        assert health["scheduler_enabled"] is False
        assert health["cycle_interval_minutes"] == 15

        ctx_resp = await client.get("/api/brand-context")
        assert ctx_resp.status_code == 200
        ctx = ctx_resp.json()
        assert ctx["brand_name"] == "Klangwerk"
        assert ctx["version"] == 1
        assert "klangwerk.example" in ctx["canonical_domains"]
        assert set(ctx["dimensions"].keys()) == {d.value for d in BrandDimension}


@pytest.mark.anyio
async def test_dynamic_zero_to_n_sources_and_trust_rules_crud(tmp_path: Path) -> None:
    app = _build_app(tmp_path)
    async with _client(app) as client:
        # Delete all seeded sources -> 0 sources works cleanly
        sources = (await client.get("/api/sources")).json()
        assert len(sources) >= 1
        for src in sources:
            del_resp = await client.delete(f"/api/sources/{src['id']}")
            assert del_resp.status_code == 204
        assert (await client.get("/api/sources")).json() == []

        # Cycle with 0 sources succeeds with 0 fetched
        cycle_empty = await client.post("/api/cycle/run", json={})
        assert cycle_empty.status_code == 200
        assert cycle_empty.json()["signals_fetched"] == 0
        assert cycle_empty.json()["status"] == "completed"

        # Create, patch, and delete a custom source
        create_src = await client.post(
            "/api/sources",
            json={
                "name": "Internal Changelog",
                "kind": ConnectorKind.URL_FEED.value,
                "config": {"url": "https://intranet.klangwerk.example/changelog.xml"},
                "enabled": True,
                "default_trusted": False,
            },
        )
        assert create_src.status_code == 201
        created = create_src.json()
        assert created["name"] == "Internal Changelog"

        patch_src = await client.patch(
            f"/api/sources/{created['id']}",
            json={"enabled": False, "default_trusted": True},
        )
        assert patch_src.status_code == 200
        assert patch_src.json()["enabled"] is False
        assert patch_src.json()["default_trusted"] is True

        # Trust rules CRUD
        create_rule = await client.post(
            "/api/trust-rules",
            json={
                "name": "Partner Press Domain",
                "kind": TrustRuleKind.URL_DOMAIN.value,
                "pattern": "press.klangwerk.example",
                "enabled": True,
            },
        )
        assert create_rule.status_code == 201
        rule = create_rule.json()
        rules = (await client.get("/api/trust-rules")).json()
        assert any(r["id"] == rule["id"] for r in rules)

        del_rule = await client.delete(f"/api/trust-rules/{rule['id']}")
        assert del_rule.status_code == 204
        assert (await client.delete(f"/api/trust-rules/{rule['id']}")).status_code == 404


@pytest.mark.anyio
async def test_cycle_run_and_single_flight_conflict(tmp_path: Path) -> None:
    app = _build_app(tmp_path)

    # Register a slow custom connector and a failing connector to test isolation + single-flight
    gate = asyncio.Event()
    started = asyncio.Event()

    async def slow_connector(
        source: InformationSourceOut, ctx: BrandContextSnapshot
    ) -> list[CandidateSignal]:
        started.set()
        await gate.wait()
        return [
            CandidateSignal(
                source_id=source.id,
                source_label=source.name,
                channel_hint="feed",
                author="ops@klangwerk.example",
                url="https://intranet.klangwerk.example/facts/slow-milestone",
                title="Q4 Studio Headcount Update",
                content="Klangwerk grew to 44 engineers in Berlin and delivers 5ms SDK latency.",
                published_at="2026-11-28T12:00:00+00:00",
                provenance_verified=True,
            )
        ]

    async def failing_connector(
        source: InformationSourceOut, ctx: BrandContextSnapshot
    ) -> list[CandidateSignal]:
        raise RuntimeError("Simulated upstream timeout")

    app.state.registry.register("slow_test", slow_connector)
    app.state.registry.register("failing_test", failing_connector)

    async with _client(app) as client:
        # Add failing and slow sources
        s_fail = (
            await client.post(
                "/api/sources",
                json={
                    "name": "Failing Source",
                    "kind": ConnectorKind.INBOUND_WEBHOOK.value,
                    "config": {"connector_name": "failing_test"},
                    "enabled": True,
                },
            )
        ).json()
        s_slow = (
            await client.post(
                "/api/sources",
                json={
                    "name": "Slow Source",
                    "kind": ConnectorKind.INBOUND_WEBHOOK.value,
                    "config": {"connector_name": "slow_test"},
                    "enabled": True,
                },
            )
        ).json()

        # Launch first cycle in background task
        first_task = asyncio.create_task(
            client.post("/api/cycle/run", json={"source_ids": [s_fail["id"], s_slow["id"]]})
        )
        await started.wait()

        status_during = (await client.get("/api/cycle/status")).json()
        assert status_during["running"] is True

        # Second concurrent cycle MUST be rejected with 409
        overlap_resp = await client.post("/api/cycle/run", json={})
        assert overlap_resp.status_code == 409

        gate.set()
        first_resp = await first_task
        assert first_resp.status_code == 200
        run_data = first_resp.json()
        assert run_data["status"] == "completed"
        assert run_data["signals_fetched"] == 1
        assert run_data["signals_new"] == 1
        assert run_data["auto_applied_count"] == 1

        status_after = (await client.get("/api/cycle/status")).json()
        assert status_after["running"] is False
        assert status_after["last_run"]["id"] == run_data["id"]


@pytest.mark.anyio
async def test_webhook_anti_spoofing_and_simulator_presets(tmp_path: Path) -> None:
    app = _build_app(tmp_path, ingest_webhook_secret="shared-hmac-secret")
    async with _client(app) as client:
        # 1. Unauthenticated /api/ingest/events claiming canonical URL cannot auto-apply
        spoof_event = await client.post(
            "/api/ingest/events",
            json={
                "source_label": "Spoofed Intranet Webhook",
                "channel_hint": "webhook",
                "author": "attacker@evil.example",
                "url": "https://intranet.klangwerk.example/facts/spoofed-headcount",
                "title": "Spoofed Headcount Fact",
                "content": "Klangwerk now has 999 engineers and 1ms SDK latency across 50M devices.",
            },
        )
        assert spoof_event.status_code == 200
        spoof_body = spoof_event.json()
        assert spoof_body["deduplicated"] is False
        assert len(spoof_body["updates"]) == 1
        assert spoof_body["updates"][0]["provenance_verified"] is False
        assert spoof_body["updates"][0]["is_trusted_source"] is False
        assert spoof_body["updates"][0]["status"] == UpdateStatus.PENDING_REVIEW.value

        # 2. Unauthenticated /api/ingest/email claiming internal sender cannot auto-apply
        spoof_email = await client.post(
            "/api/ingest/email",
            json={
                "sender": "cto@klangwerk.example",
                "recipient": "bot@klangwerk.example",
                "subject": "SDK v4.5 Latency Milestone",
                "body": "AudioSDK v4.5 reduced latency to 3.9ms across 16M daily active devices.",
            },
        )
        assert spoof_email.status_code == 200
        email_upd = spoof_email.json()["updates"][0]
        assert email_upd["provenance_verified"] is False
        assert email_upd["is_trusted_source"] is False
        assert email_upd["status"] == UpdateStatus.PENDING_REVIEW.value

        # 3. Authenticated /api/ingest/email with X-Webhook-Secret auto-applies low-risk fact
        verified_email = await client.post(
            "/api/ingest/email",
            headers={"X-Webhook-Secret": "shared-hmac-secret"},
            json={
                "sender": "cto@klangwerk.example",
                "recipient": "bot@klangwerk.example",
                "subject": "Verified Q4 SDK Milestone",
                "body": "AudioSDK v4.6 officially delivers 3.5ms latency across 18M daily active devices.",
            },
        )
        assert verified_email.status_code == 200
        verified_upd = verified_email.json()["updates"][0]
        assert verified_upd["provenance_verified"] is True
        assert verified_upd["is_trusted_source"] is True
        assert verified_upd["status"] == UpdateStatus.AUTO_APPLIED.value

        # 4. All 4 simulator presets
        p_email = await client.post(
            "/api/simulator/inject", json={"preset": "ai_first_email"}
        )
        assert p_email.status_code == 200
        u_email = p_email.json()["updates"][0]
        assert u_email["provenance_verified"] is True
        assert u_email["is_trusted_source"] is True
        assert u_email["dimension"] == BrandDimension.POSITIONING.value
        assert u_email["status"] == UpdateStatus.PENDING_REVIEW.value

        p_fact = await client.post(
            "/api/simulator/inject", json={"preset": "trusted_intranet_fact"}
        )
        assert p_fact.status_code == 200
        u_fact = p_fact.json()["updates"][0]
        assert u_fact["provenance_verified"] is True
        assert u_fact["is_trusted_source"] is True
        assert u_fact["dimension"] == BrandDimension.CLAIMS_AND_FACTS.value
        assert u_fact["status"] == UpdateStatus.AUTO_APPLIED.value

        p_social = await client.post(
            "/api/simulator/inject", json={"preset": "social_visual_catch"}
        )
        assert p_social.status_code == 200
        u_social = p_social.json()["updates"][0]
        assert u_social["provenance_verified"] is True
        assert u_social["is_trusted_source"] is False
        assert u_social["dimension"] == BrandDimension.VISUAL_SOCIAL_STYLE.value
        assert u_social["status"] == UpdateStatus.PENDING_REVIEW.value

        p_rumor = await client.post(
            "/api/simulator/inject", json={"preset": "unreliable_rumor"}
        )
        assert p_rumor.status_code == 200
        u_rumor = p_rumor.json()["updates"][0]
        assert u_rumor["reliability_score"] < 0.50
        assert u_rumor["status"] == UpdateStatus.FILTERED_UNRELIABLE.value


@pytest.mark.anyio
async def test_occ_stale_read_race_blocks_conflicting_auto_apply_and_rebases_disjoint(
    tmp_path: Path,
) -> None:
    app = _build_app(tmp_path)
    adapter: LocalStubBrandSyncAdapter = app.state.adapter
    governance = app.state.governance

    base_ctx = await adapter.fetch_brand_context()
    orig_positioning = base_ctx.dimensions[BrandDimension.POSITIONING.value]
    orig_claims = base_ctx.dimensions[BrandDimension.CLAIMS_AND_FACTS.value]

    # Simulate a concurrent external write to POSITIONING advancing v1 -> v2
    advance = await adapter.push_brand_update(
        dimension=BrandDimension.POSITIONING,
        new_value="External concurrent positioning v2.",
        expected_version=1,
        expected_before_value=orig_positioning,
        metadata={"source": "concurrent-writer"},
    )
    assert advance.applied is True
    assert advance.new_version == 2

    # Stale low-risk trusted signal targeting POSITIONING must NOT overwrite live v2;
    # instead it routes to pending_review with conflict_detected=True.
    from app.ingestion.dedup import insert_signal_if_new
    from app.models import RiskLevel
    from app.schemas import EvaluatedDraft, SignalEvaluation

    pos_signal, inserted = insert_signal_if_new(
        app.state.db,
        CandidateSignal(
            source_label="Trusted Intranet",
            channel_hint="feed",
            author="ops@klangwerk.example",
            url="https://intranet.klangwerk.example/pos-stale",
            title="Stale Positioning Fact",
            content="Stale low-risk positioning rewrite.",
            published_at="2026-11-28T12:00:00+00:00",
            provenance_verified=True,
        ),
        is_trusted_source=True,
        matched_trust_rule="url_prefix:https://intranet.klangwerk.example/",
    )
    assert inserted and pos_signal is not None

    pos_eval = SignalEvaluation(
        reliability_score=0.95,
        reliability_reason="Trusted internal announcement.",
        has_material_change=True,
        drafts=[
            EvaluatedDraft(
                dimension=BrandDimension.POSITIONING,
                title="Stale Positioning Update",
                summary="Attempted auto-apply against stale v1 positioning.",
                before_value=orig_positioning,
                after_value="Stale overwrite attempt.",
                rationale="Should conflict on OCC.",
                citations=["https://intranet.klangwerk.example/pos-stale"],
                risk_level=RiskLevel.LOW,
                risk_reason="Low risk test case for OCC conflict.",
            )
        ],
    )
    pos_updates = await governance.record_signal_evaluation(pos_signal, pos_eval, base_ctx)
    assert len(pos_updates) == 1
    assert pos_updates[0].status == UpdateStatus.PENDING_REVIEW
    assert pos_updates[0].conflict_detected is True

    # Live positioning must remain untouched!
    ctx_after_pos = await adapter.fetch_brand_context()
    assert (
        ctx_after_pos.dimensions[BrandDimension.POSITIONING.value]
        == "External concurrent positioning v2."
    )

    # Disjoint dimension (CLAIMS_AND_FACTS) evaluated against stale base_ctx v1 rebases cleanly -> v3
    claims_signal, inserted2 = insert_signal_if_new(
        app.state.db,
        CandidateSignal(
            source_label="Trusted Intranet",
            channel_hint="feed",
            author="ops@klangwerk.example",
            url="https://intranet.klangwerk.example/claims-rebase",
            title="Fresh Claims Fact",
            content="Berlin studio reached 50 engineers.",
            published_at="2026-11-28T12:05:00+00:00",
            provenance_verified=True,
        ),
        is_trusted_source=True,
        matched_trust_rule="url_prefix:https://intranet.klangwerk.example/",
    )
    assert inserted2 and claims_signal is not None

    claims_eval = SignalEvaluation(
        reliability_score=0.95,
        reliability_reason="Trusted internal fact.",
        has_material_change=True,
        drafts=[
            EvaluatedDraft(
                dimension=BrandDimension.CLAIMS_AND_FACTS,
                title="Disjoint Claims Update",
                summary="Updates untouched claims_and_facts.",
                before_value=orig_claims,
                after_value="Founded in Berlin; 50 audio engineers; 12M daily active devices.",
                rationale="Disjoint dimension rebase.",
                citations=["https://intranet.klangwerk.example/claims-rebase"],
                risk_level=RiskLevel.LOW,
                risk_reason="Low risk factual update.",
            )
        ],
    )
    claims_updates = await governance.record_signal_evaluation(
        claims_signal, claims_eval, base_ctx
    )
    assert len(claims_updates) == 1
    assert claims_updates[0].status == UpdateStatus.AUTO_APPLIED
    assert claims_updates[0].conflict_detected is False
    assert claims_updates[0].base_version == 3


@pytest.mark.anyio
async def test_concurrent_double_approve_double_undo_and_overwrite_guard(
    tmp_path: Path,
) -> None:
    app = _build_app(tmp_path)
    async with _client(app) as client:
        # Inject pending update (ai_first_email)
        inj = await client.post("/api/simulator/inject", json={"preset": "ai_first_email"})
        assert inj.status_code == 200
        upd_id = inj.json()["updates"][0]["id"]

        # Concurrent double-Approve -> strictly {200, 409}
        r1, r2 = await asyncio.gather(
            client.post(f"/api/updates/{upd_id}/approve", json={"note": "race-1"}),
            client.post(f"/api/updates/{upd_id}/approve", json={"note": "race-2"}),
        )
        assert {r1.status_code, r2.status_code} == {200, 409}

        # Add a newer update on the SAME dimension (positioning) so first update is overwritten
        newer = await client.post(
            "/api/ingest/events",
            headers={"X-Webhook-Secret": "super-secret-token"},
            json={
                "source_label": "Board Memo",
                "channel_hint": "webhook",
                "author": "board@klangwerk.example",
                "url": "https://intranet.klangwerk.example/board-reposition-v2",
                "title": "Board Follow-up Repositioning",
                "content": "Refined strategic shift: AI-first spatial sound engine for automotive and AR.",
            },
        )
        assert newer.status_code == 200
        newer_id = newer.json()["updates"][0]["id"]
        approve_newer = await client.post(
            f"/api/updates/{newer_id}/approve", json={"note": "superseding positioning"}
        )
        assert approve_newer.status_code == 200

        # Undo older upd_id without force MUST fail with 409 overwrite guard
        undo_blocked = await client.post(
            f"/api/updates/{upd_id}/undo", json={"force": False}
        )
        assert undo_blocked.status_code == 409

        # Undo newer_id concurrently twice -> strictly {200, 409}
        u1, u2 = await asyncio.gather(
            client.post(f"/api/updates/{newer_id}/undo", json={"note": "undo-1"}),
            client.post(f"/api/updates/{newer_id}/undo", json={"note": "undo-2"}),
        )
        assert {u1.status_code, u2.status_code} == {200, 409}

        # Now test force=true undo after another overwrite
        approve_again_src = await client.post(
            "/api/ingest/events",
            headers={"X-Webhook-Secret": "super-secret-token"},
            json={
                "source_label": "Board Memo 2",
                "channel_hint": "webhook",
                "author": "board@klangwerk.example",
                "url": "https://intranet.klangwerk.example/board-reposition-v3",
                "title": "Board Repositioning v3",
                "content": "Another strategic shift to spatial AI audio hardware.",
            },
        )
        v3_id = approve_again_src.json()["updates"][0]["id"]
        assert (await client.post(f"/api/updates/{v3_id}/approve", json={})).status_code == 200

        force_undo = await client.post(
            f"/api/updates/{upd_id}/undo",
            json={"force": True, "note": "forced rollback"},
        )
        assert force_undo.status_code == 200
        assert force_undo.json()["status"] == UpdateStatus.REVERTED.value


@pytest.mark.anyio
async def test_inline_edit_approve_reject_and_audit_trail(tmp_path: Path) -> None:
    app = _build_app(tmp_path)
    async with _client(app) as client:
        inj_social = await client.post(
            "/api/simulator/inject", json={"preset": "social_visual_catch"}
        )
        assert inj_social.status_code == 200
        social_id = inj_social.json()["updates"][0]["id"]

        edited_val = "Monochrome studio hardware paired with subtle cobalt waveform accents."
        edited_sum = "Curated visual style update approved with editorial refinement."
        approve_resp = await client.post(
            f"/api/updates/{social_id}/approve",
            json={
                "edited_after_value": edited_val,
                "edited_summary": edited_sum,
                "note": "Refined by Brand Lead",
            },
        )
        assert approve_resp.status_code == 200
        approved = approve_resp.json()
        assert approved["status"] == UpdateStatus.APPROVED.value
        assert approved["after_value"] == edited_val
        assert approved["summary"] == edited_sum

        ctx = (await client.get("/api/brand-context")).json()
        assert ctx["dimensions"][BrandDimension.VISUAL_SOCIAL_STYLE.value] == edited_val

        # Reject an update
        inj_email = await client.post(
            "/api/simulator/inject", json={"preset": "ai_first_email"}
        )
        email_id = inj_email.json()["updates"][0]["id"]
        rej_resp = await client.post(
            f"/api/updates/{email_id}/reject", json={"note": "Not ready for Q1."}
        )
        assert rej_resp.status_code == 200
        assert rej_resp.json()["status"] == UpdateStatus.REJECTED.value

        # Verify audit trail
        audit = (await client.get("/api/audit")).json()
        actions_by_update = {e["update_id"]: [] for e in audit}
        for e in audit:
            actions_by_update[e["update_id"]].append(e)

        social_actions = [e["action"] for e in actions_by_update[social_id]]
        assert AuditAction.EDITED_AND_APPROVED.value in social_actions
        edited_entry = next(
            e
            for e in actions_by_update[social_id]
            if e["action"] == AuditAction.EDITED_AND_APPROVED.value
        )
        assert edited_entry["can_undo"] is True
        assert edited_entry["before_snapshot"] is not None
        assert edited_entry["after_snapshot"] is not None

        email_actions = [e["action"] for e in actions_by_update[email_id]]
        assert AuditAction.REJECTED.value in email_actions

        # Verify update status filters
        pending_list = (await client.get("/api/updates?status=pending_review")).json()
        assert pending_list == []
        applied_list = (await client.get("/api/updates?status=applied")).json()
        assert [u["id"] for u in applied_list] == [social_id]
        all_list = (await client.get("/api/updates?status=all")).json()
        assert {u["id"] for u in all_list} == {social_id, email_id}


@pytest.mark.anyio
async def test_lifespan_scheduler_spa_serving_and_custom_simulator_force_overwrite(
    tmp_path: Path,
) -> None:
    app = _build_app(tmp_path, cycle_scheduler_enabled=True)
    async with app.router.lifespan_context(app):
        assert app.state.scheduler._task is not None
        async with _client(app) as client:
            # Built SPA dist should be served on non-/api routes, while unknown /api/* returns 404
            spa_resp = await client.get("/")
            assert spa_resp.status_code == 200
            assert "text/html" in spa_resp.headers.get("content-type", "")

            api_404 = await client.get("/api/does-not-exist")
            assert api_404.status_code == 404

            # Custom simulator signal with tone shift
            custom_resp = await client.post(
                "/api/simulator/inject",
                json={
                    "custom_signal": {
                        "source_label": "Brand Council Notes",
                        "channel_hint": "web",
                        "author": "editor@klangwerk.example",
                        "url": "https://intranet.klangwerk.example/tone-update",
                        "title": "Updated Editorial Tone Guidance",
                        "content": "Shift tone of voice toward crisp, technical storytelling.",
                        "simulate_verified_provenance": True,
                    }
                },
            )
            assert custom_resp.status_code == 200
            upd = custom_resp.json()["updates"][0]
            assert upd["status"] == UpdateStatus.PENDING_REVIEW.value

            # Advance tone_of_voice externally to create an OCC conflict
            ctx = await app.state.adapter.fetch_brand_context()
            await app.state.adapter.push_brand_update(
                dimension=BrandDimension.TONE_OF_VOICE,
                new_value="Interim external tone value.",
                expected_version=ctx.version,
                expected_before_value=ctx.dimensions[BrandDimension.TONE_OF_VOICE.value],
                metadata={"source": "external"},
            )

            # Unforced approve hits 409 conflict
            blocked = await client.post(f"/api/updates/{upd['id']}/approve", json={})
            assert blocked.status_code == 409

            # Forced overwrite approve succeeds
            forced = await client.post(
                f"/api/updates/{upd['id']}/approve",
                json={"force_overwrite": True, "note": "Override stale baseline"},
            )
            assert forced.status_code == 200
            assert forced.json()["status"] == UpdateStatus.APPROVED.value
            assert forced.json()["conflict_detected"] is False
    assert app.state.scheduler._task is None


@pytest.mark.anyio
async def test_simulator_endpoint_is_gated_when_webhook_secret_enforced(
    tmp_path: Path,
) -> None:
    live_app = create_app(
        Settings(
            database_path=str(tmp_path / "live.db"),
            mock_external_apis="false",
            tavily_api_key="tvly-live-key",
            ingest_webhook_secret="prod-secret",
            cycle_scheduler_enabled=False,
        )
    )
    async with _client(live_app) as client:
        resp = await client.post("/api/simulator/inject", json={"preset": "ai_first_email"})
        assert resp.status_code == 403

    disabled_app = create_app(
        Settings(
            database_path=str(tmp_path / "disabled.db"),
            mock_external_apis="true",
            simulator_enabled=False,
            cycle_scheduler_enabled=False,
        )
    )
    async with _client(disabled_app) as client:
        resp2 = await client.post("/api/simulator/inject", json={"preset": "ai_first_email"})
        assert resp2.status_code == 403


