from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models import (
    AuditAction,
    BrandDimension,
    ConnectorKind,
    CycleTrigger,
    RiskLevel,
    TrustRuleKind,
    UpdateStatus,
)


class BrandContextSnapshot(BaseModel):
    brand_id: str
    brand_name: str
    canonical_domains: list[str] = Field(default_factory=list)
    social_handles: dict[str, str] = Field(default_factory=dict)
    version: int
    dimensions: dict[str, str] = Field(default_factory=dict)
    updated_at: str


class BrandSyncResult(BaseModel):
    applied: bool
    conflict: bool = False
    new_version: int | None = None
    current_version: int = 1
    current_dimension_value: str | None = None
    sync_ref: str | None = None
    message: str = ""


class InformationSourceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: ConnectorKind
    config: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True
    default_trusted: bool = False


class InformationSourcePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    config: dict[str, Any] | None = None
    enabled: bool | None = None
    default_trusted: bool | None = None


class InformationSourceOut(BaseModel):
    id: str
    name: str
    kind: ConnectorKind
    config: dict[str, Any]
    enabled: bool
    default_trusted: bool
    created_at: str


class TrustRuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: TrustRuleKind
    pattern: str = Field(min_length=1, max_length=500)
    enabled: bool = True


class TrustRuleOut(BaseModel):
    id: str
    name: str
    kind: TrustRuleKind
    pattern: str
    enabled: bool
    created_at: str


class CandidateSignal(BaseModel):
    source_id: str | None = None
    source_label: str
    channel_hint: str = "web"
    author: str = "Unknown"
    sender_email: str | None = None
    url: str | None = None
    title: str
    content: str
    published_at: str
    provenance_verified: bool = False
    raw_meta: dict[str, Any] = Field(default_factory=dict)


class RawSignalRecord(BaseModel):
    id: str
    source_id: str | None
    source_label: str
    channel_hint: str
    author: str
    sender_email: str | None
    url: str | None
    title: str
    content: str
    content_hash: str
    published_at: str
    ingested_at: str
    cycle_run_id: str | None
    provenance_verified: bool
    is_trusted_source: bool
    matched_trust_rule: str | None
    raw_meta: dict[str, Any] = Field(default_factory=dict)


class EvaluatedDraft(BaseModel):
    dimension: BrandDimension
    title: str
    summary: str
    before_value: str
    after_value: str
    rationale: str
    citations: list[str] = Field(default_factory=list)
    risk_level: RiskLevel
    risk_reason: str


class SignalEvaluation(BaseModel):
    reliability_score: float = Field(ge=0.0, le=1.0)
    reliability_reason: str
    has_material_change: bool
    drafts: list[EvaluatedDraft] = Field(default_factory=list)


class BrandUpdateOut(BaseModel):
    id: str
    signal_id: str
    source_id: str | None = None
    source_label: str
    channel_hint: str
    author: str
    source_url: str | None = None
    is_trusted_source: bool
    provenance_verified: bool
    matched_trust_rule: str | None = None
    dimension: BrandDimension
    title: str
    summary: str
    before_value: str
    after_value: str
    rationale: str
    citations: list[str]
    reliability_score: float
    reliability_reason: str
    risk_level: RiskLevel
    risk_reason: str
    status: UpdateStatus
    base_version: int
    conflict_detected: bool
    reviewed_by: str | None = None
    created_at: str
    applied_at: str | None = None
    reverted_at: str | None = None
    external_sync_ref: str | None = None


class AuditEntryOut(BaseModel):
    id: str
    update_id: str
    action: AuditAction
    actor: str
    note: str
    dimension: BrandDimension
    update_title: str
    update_status: UpdateStatus
    can_undo: bool
    before_snapshot: dict[str, Any] | None = None
    after_snapshot: dict[str, Any] | None = None
    created_at: str


class CycleRunOut(BaseModel):
    id: str
    trigger: CycleTrigger
    status: Literal["running", "completed", "failed"]
    signals_fetched: int
    signals_new: int
    updates_created: int
    auto_applied_count: int
    pending_review_count: int
    filtered_count: int
    error_message: str | None = None
    started_at: str
    finished_at: str | None = None


class CycleStatusOut(BaseModel):
    running: bool
    interval_minutes: int
    scheduler_enabled: bool
    last_run: CycleRunOut | None = None
    recent_runs: list[CycleRunOut] = Field(default_factory=list)


class HealthOut(BaseModel):
    status: Literal["ok"]
    mode: Literal["mock", "live"]
    scheduler_enabled: bool
    cycle_interval_minutes: int


class CycleRunRequest(BaseModel):
    source_ids: list[str] | None = None


class EmailIngestRequest(BaseModel):
    sender: str = Field(min_length=3, max_length=254)
    recipient: str = Field(default="bot@klangwerk.example", max_length=254)
    subject: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1)
    received_at: str | None = None


class EventIngestRequest(BaseModel):
    source_id: str | None = None
    source_label: str = Field(min_length=1, max_length=120)
    channel_hint: str = "webhook"
    author: str = "External Webhook"
    sender_email: str | None = None
    url: str | None = None
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=1)
    published_at: str | None = None


class SimulatorCustomSignal(BaseModel):
    source_label: str = Field(min_length=1, max_length=120)
    channel_hint: str = "custom"
    author: str = "Demo Author"
    sender_email: str | None = None
    url: str | None = None
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=1)
    simulate_verified_provenance: bool = True


class SimulatorInjectRequest(BaseModel):
    preset: (
        Literal[
            "ai_first_email",
            "trusted_intranet_fact",
            "social_visual_catch",
            "third_party_noise",
            "unreliable_rumor",
        ]
        | None
    ) = None
    custom_signal: SimulatorCustomSignal | None = None


class IngestResponse(BaseModel):
    signal_id: str | None
    deduplicated: bool
    updates: list[BrandUpdateOut] = Field(default_factory=list)


class CompanyAppWebhookResponse(BaseModel):
    accepted: bool
    deduplicated: bool
    signal_id: str | None = None
    cycle_id: str | None = None


class ApproveRequest(BaseModel):
    edited_after_value: str | None = None
    edited_summary: str | None = None
    note: str = ""
    force_overwrite: bool = False


class RejectRequest(BaseModel):
    note: str = ""


class UndoRequest(BaseModel):
    note: str = ""
    force: bool = False
