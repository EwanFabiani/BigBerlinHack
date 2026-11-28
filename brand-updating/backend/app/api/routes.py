from __future__ import annotations

import hmac
from typing import Literal

from fastapi import APIRouter, Body, Header, HTTPException, Query, Request, Response

from app.adapters.brand_sync import BrandSyncAdapter
from app.config import Settings
from app.db import Database, utc_now_iso
from app.ingestion.email_listener import normalize_inbound_email
from app.models import CycleTrigger
from app.schemas import (
    ApproveRequest,
    AuditEntryOut,
    BrandContextSnapshot,
    BrandUpdateOut,
    CandidateSignal,
    CycleRunOut,
    CycleRunRequest,
    CycleStatusOut,
    EmailIngestRequest,
    EventIngestRequest,
    HealthOut,
    InformationSourceCreate,
    InformationSourceOut,
    InformationSourcePatch,
    IngestResponse,
    RejectRequest,
    SimulatorInjectRequest,
    TrustRuleCreate,
    TrustRuleOut,
    UndoRequest,
)
from app.services.cycle_runner import CycleAlreadyRunningError, CycleRunner
from app.services.governance import (
    ConflictError,
    GovernanceService,
    UpdateNotFoundError,
)

router = APIRouter(prefix="/api")


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _db(request: Request) -> Database:
    return request.app.state.db


def _adapter(request: Request) -> BrandSyncAdapter:
    return request.app.state.adapter


def _governance(request: Request) -> GovernanceService:
    return request.app.state.governance


def _cycle_runner(request: Request) -> CycleRunner:
    return request.app.state.cycle_runner


def _verify_webhook_secret(settings: Settings, provided_secret: str | None) -> bool:
    configured = settings.ingest_webhook_secret.strip()
    if not configured or provided_secret is None:
        return False
    return hmac.compare_digest(provided_secret, configured)


def _build_simulator_signal(payload: SimulatorInjectRequest) -> CandidateSignal:
    now = utc_now_iso()
    if payload.preset == "ai_first_email":
        return CandidateSignal(
            source_label="bot@ Internal Mailing List",
            channel_hint="email",
            author="leadership@klangwerk.example",
            sender_email="leadership@klangwerk.example",
            url=None,
            title="Strategic Pivot: AI-First Adaptive Audio Platform",
            content=(
                "Leadership announcement: Klangwerk is executing a strategic shift to "
                "reposition as an AI-first adaptive soundscape studio for spatial computing."
            ),
            published_at=now,
            provenance_verified=True,
            raw_meta={"simulator_preset": "ai_first_email"},
        )

    if payload.preset == "trusted_intranet_fact":
        return CandidateSignal(
            source_id="src-intranet-feed",
            source_label="Company Intranet Announcements",
            channel_hint="feed",
            author="Engineering Operations",
            sender_email=None,
            url="https://intranet.klangwerk.example/announcements/q4-sdk-milestone",
            title="Q4 Engineering Headcount and AudioSDK v4.2 Milestone",
            content=(
                "Klangwerk Berlin studio grew to 46 audio engineers & designers; "
                "AudioSDK v4.2 reduced latency to 4.8ms across 15M daily active devices."
            ),
            published_at=now,
            provenance_verified=True,
            raw_meta={"simulator_preset": "trusted_intranet_fact"},
        )

    if payload.preset == "social_visual_catch":
        return CandidateSignal(
            source_label="Official Instagram @klangwerk_hq",
            channel_hint="instagram",
            author="@klangwerk_hq",
            sender_email=None,
            url="https://instagram.example/klangwerk_hq/reel/neon-kinetic-series",
            title="Own Social Team Published Neon Kinetic Reel Aesthetic",
            content=(
                "Official post from our @klangwerk_hq team on Instagram: electric cobalt lighting, "
                "kinetic waveform typography, and high-contrast studio hardware reels."
            ),
            published_at=now,
            provenance_verified=True,
            raw_meta={"simulator_preset": "social_visual_catch"},
        )

    if payload.preset in ("third_party_noise", "unreliable_rumor"):
        return CandidateSignal(
            source_label="Non-Official Third-Party Search Hit",
            channel_hint="web",
            author="external-aggregator.example",
            sender_email=None,
            url="https://aggregator-blog.example/opinions/klangwerk-third-party-take",
            title="Third-party aggregator opinion & unverified external review",
            content=(
                "Unaffiliated external review and third-party fan repost speculating on "
                "upcoming studio direction (not an official internal signal)."
            ),
            published_at=now,
            provenance_verified=False,
            raw_meta={"simulator_preset": payload.preset},
        )

    if payload.custom_signal is not None:
        cs = payload.custom_signal
        return CandidateSignal(
            source_label=cs.source_label,
            channel_hint=cs.channel_hint,
            author=cs.author,
            sender_email=cs.sender_email,
            url=cs.url,
            title=cs.title,
            content=cs.content,
            published_at=now,
            provenance_verified=cs.simulate_verified_provenance,
            raw_meta={"simulator_preset": "custom"},
        )

    raise HTTPException(
        status_code=422,
        detail="Either 'preset' or 'custom_signal' must be provided.",
    )


@router.get("/health", response_model=HealthOut)
async def get_health(request: Request) -> HealthOut:
    settings = _settings(request)
    mode: Literal["mock", "live"] = (
        "mock" if (settings.use_mock_llm and settings.use_mock_tavily) else "live"
    )
    return HealthOut(
        status="ok",
        mode=mode,
        scheduler_enabled=settings.cycle_scheduler_enabled,
        cycle_interval_minutes=settings.cycle_interval_minutes,
    )


@router.get("/brand-context", response_model=BrandContextSnapshot)
async def get_brand_context(request: Request) -> BrandContextSnapshot:
    return await _adapter(request).fetch_brand_context()


@router.get("/sources", response_model=list[InformationSourceOut])
async def list_sources(request: Request) -> list[InformationSourceOut]:
    return _db(request).list_sources()


@router.post("/sources", response_model=InformationSourceOut, status_code=201)
async def create_source(
    request: Request, payload: InformationSourceCreate
) -> InformationSourceOut:
    return _db(request).create_source(payload)


@router.patch("/sources/{source_id}", response_model=InformationSourceOut)
async def patch_source(
    request: Request, source_id: str, payload: InformationSourcePatch
) -> InformationSourceOut:
    updated = _db(request).patch_source(source_id, payload)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Source '{source_id}' not found.")
    return updated


@router.delete("/sources/{source_id}", status_code=204)
async def delete_source(request: Request, source_id: str) -> Response:
    if not _db(request).delete_source(source_id):
        raise HTTPException(status_code=404, detail=f"Source '{source_id}' not found.")
    return Response(status_code=204)


@router.get("/trust-rules", response_model=list[TrustRuleOut])
async def list_trust_rules(request: Request) -> list[TrustRuleOut]:
    return _db(request).list_trust_rules()


@router.post("/trust-rules", response_model=TrustRuleOut, status_code=201)
async def create_trust_rule(
    request: Request, payload: TrustRuleCreate
) -> TrustRuleOut:
    return _db(request).create_trust_rule(payload)


@router.delete("/trust-rules/{rule_id}", status_code=204)
async def delete_trust_rule(request: Request, rule_id: str) -> Response:
    if not _db(request).delete_trust_rule(rule_id):
        raise HTTPException(status_code=404, detail=f"Trust rule '{rule_id}' not found.")
    return Response(status_code=204)


@router.get("/cycle/status", response_model=CycleStatusOut)
async def get_cycle_status(request: Request) -> CycleStatusOut:
    settings = _settings(request)
    runner = _cycle_runner(request)
    recent = _db(request).list_recent_cycles(limit=10)
    return CycleStatusOut(
        running=runner.is_running,
        interval_minutes=settings.cycle_interval_minutes,
        scheduler_enabled=settings.cycle_scheduler_enabled,
        last_run=recent[0] if recent else None,
        recent_runs=recent,
    )


@router.post("/cycle/run", response_model=CycleRunOut)
async def trigger_cycle_run(
    request: Request, payload: CycleRunRequest | None = Body(default=None)
) -> CycleRunOut:
    try:
        return await _cycle_runner(request).run_cycle(
            trigger=CycleTrigger.MANUAL,
            source_ids=payload.source_ids if payload else None,
        )
    except CycleAlreadyRunningError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/ingest/email", response_model=IngestResponse)
async def ingest_email(
    request: Request,
    payload: EmailIngestRequest,
    x_webhook_secret: str | None = Header(default=None, alias="X-Webhook-Secret"),
) -> IngestResponse:
    provenance_verified = _verify_webhook_secret(_settings(request), x_webhook_secret)
    candidate = normalize_inbound_email(
        payload, provenance_verified=provenance_verified
    )
    return await _cycle_runner(request).ingest_signal(candidate)


@router.post("/ingest/events", response_model=IngestResponse)
async def ingest_event(
    request: Request,
    payload: EventIngestRequest,
    x_webhook_secret: str | None = Header(default=None, alias="X-Webhook-Secret"),
) -> IngestResponse:
    provenance_verified = _verify_webhook_secret(_settings(request), x_webhook_secret)
    candidate = CandidateSignal(
        source_id=payload.source_id,
        source_label=payload.source_label,
        channel_hint=payload.channel_hint,
        author=payload.author,
        sender_email=payload.sender_email,
        url=payload.url,
        title=payload.title,
        content=payload.content,
        published_at=payload.published_at or utc_now_iso(),
        provenance_verified=provenance_verified,
        raw_meta={"ingest_type": "webhook"},
    )
    return await _cycle_runner(request).ingest_signal(candidate)


@router.post("/simulator/inject", response_model=IngestResponse)
async def simulator_inject(
    request: Request, payload: SimulatorInjectRequest
) -> IngestResponse:
    if not _settings(request).is_simulator_enabled:
        raise HTTPException(
            status_code=403,
            detail="Simulator endpoint is disabled when webhook auth is enforced in live mode.",
        )
    candidate = _build_simulator_signal(payload)
    return await _cycle_runner(request).ingest_signal(candidate)


@router.get("/updates", response_model=list[BrandUpdateOut])
async def list_updates(
    request: Request,
    status: Literal["pending_review", "applied", "all", "filtered"] = Query(
        default="all"
    ),
) -> list[BrandUpdateOut]:
    return _db(request).list_updates(status_filter=status)


@router.post("/updates/{update_id}/approve", response_model=BrandUpdateOut)
async def approve_update(
    request: Request,
    update_id: str,
    payload: ApproveRequest | None = Body(default=None),
) -> BrandUpdateOut:
    req = payload or ApproveRequest()
    try:
        return await _governance(request).approve_update(
            update_id,
            edited_after_value=req.edited_after_value,
            edited_summary=req.edited_summary,
            note=req.note,
            force_overwrite=req.force_overwrite,
        )
    except UpdateNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/updates/{update_id}/reject", response_model=BrandUpdateOut)
async def reject_update(
    request: Request,
    update_id: str,
    payload: RejectRequest | None = Body(default=None),
) -> BrandUpdateOut:
    req = payload or RejectRequest()
    try:
        return await _governance(request).reject_update(update_id, note=req.note)
    except UpdateNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/updates/{update_id}/undo", response_model=BrandUpdateOut)
async def undo_update(
    request: Request,
    update_id: str,
    payload: UndoRequest | None = Body(default=None),
) -> BrandUpdateOut:
    req = payload or UndoRequest()
    try:
        return await _governance(request).undo_update(
            update_id, note=req.note, force=req.force
        )
    except UpdateNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/audit", response_model=list[AuditEntryOut])
async def list_audit(request: Request) -> list[AuditEntryOut]:
    return _db(request).list_audit_entries()
