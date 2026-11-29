import json
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from urllib.parse import urlparse
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    PlainSerializer,
    field_validator,
    model_validator,
)


def _serialize_utc(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    else:
        dt = dt.astimezone(UTC)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


UTCDatetime = Annotated[datetime, PlainSerializer(_serialize_utc, return_type=str, when_used="json")]
OptionalUTCDatetime = Annotated[
    datetime | None,
    PlainSerializer(_serialize_utc, return_type=str | None, when_used="json"),
]


def _parse_dimensions(v: Any) -> dict[str, str]:
    if isinstance(v, str):
        try:
            v = json.loads(v or "{}")
        except ValueError:
            return {}
    return v if isinstance(v, dict) else {}


def _parse_brand_dna_json(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else None
        except ValueError:
            return None
    return None


def _hydrate_brand_payload(data: Any) -> Any:
    """Hydrate brand_dna and exemplars from CompanyBrand ORM fields or dict payloads."""
    if isinstance(data, dict):
        payload = dict(data)
    elif hasattr(data, "name") and hasattr(data, "dimensions"):
        payload = {
            "name": data.name,
            "font": data.font,
            "primary_color": data.primary_color,
            "secondary_color": data.secondary_color,
            "story": data.story,
            "target_customers": data.target_customers,
            "values": data.values,
            "dimensions": data.dimensions,
            "version": data.version,
        }
        if hasattr(data, "company_id"):
            payload["company_id"] = data.company_id
        if hasattr(data, "updated_at"):
            payload["updated_at"] = data.updated_at
        if hasattr(data, "brand_dna_json"):
            payload["brand_dna"] = _parse_brand_dna_json(data.brand_dna_json)
    else:
        return data

    if payload.get("brand_dna") is None and "brand_dna_json" in payload:
        payload["brand_dna"] = _parse_brand_dna_json(payload.get("brand_dna_json"))

    brand_dna = payload.get("brand_dna")
    if isinstance(brand_dna, dict):
        if "sigma" not in brand_dna:
            anchor_lvl = brand_dna.get("anchor_level", 50)
            try:
                brand_dna["sigma"] = round(1.0 + float(anchor_lvl) / 100.0, 2)
            except (TypeError, ValueError):
                brand_dna["sigma"] = 1.5
        raw_ex = brand_dna.get("exemplars")
        if isinstance(raw_ex, list):
            normalized_ex: list[dict[str, Any]] = []
            good_snippets = [
                ex.get("snippet", "")
                for ex in raw_ex
                if isinstance(ex, dict) and ex.get("kind") == "good"
            ]
            anti_snippets = [
                ex.get("snippet", "")
                for ex in raw_ex
                if isinstance(ex, dict) and ex.get("kind") == "anti"
            ]
            for ex in raw_ex:
                if not isinstance(ex, dict):
                    continue
                item = dict(ex)
                if "good_example" not in item:
                    item["good_example"] = (
                        item.get("snippet", "")
                        if item.get("kind") == "good"
                        else (good_snippets[0] if good_snippets else "")
                    )
                if "anti_example" not in item:
                    item["anti_example"] = (
                        item.get("snippet", "")
                        if item.get("kind") == "anti"
                        else (anti_snippets[0] if anti_snippets else "")
                    )
                normalized_ex.append(item)
            brand_dna["exemplars"] = normalized_ex
            if not payload.get("exemplars"):
                payload["exemplars"] = normalized_ex
    elif payload.get("exemplars") is None:
        payload["exemplars"] = []

    return payload


DIMENSION_KEYS = (
    "positioning",
    "tone_of_voice",
    "messaging_pillars",
    "visual_social_style",
    "claims_and_facts",
    "dos_and_donts",
)


class HealthResponse(BaseModel):
    status: str
    database: str


# --- Auth & Vonage 2FA Schemas ---


class RegisterRequest(BaseModel):
    username: str = Field(min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)

    @field_validator("username")
    @classmethod
    def clean_username(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Username must be at least 2 characters long")
        return cleaned

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    step_up_token: str | None = None
    otp: str | None = None

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()


class TwoFactorStartRequest(BaseModel):
    destination: str = Field(min_length=3, max_length=255)
    channel: Literal["sms", "email"] = "sms"
    purpose: Literal["login", "approve_change", "enroll"] = "login"

    @field_validator("destination")
    @classmethod
    def clean_destination(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 3:
            raise ValueError("Destination must be at least 3 characters")
        return cleaned


class TwoFactorStartResponse(BaseModel):
    request_id: str
    channel: str
    purpose: str
    demo_mode: bool


class TwoFactorVerifyRequest(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=1, max_length=32)


class TwoFactorVerifyResponse(BaseModel):
    verified: bool
    step_up_token: str
    expires_in: int


class TwoFactorEnrollRequest(BaseModel):
    destination: str | None = Field(default=None, min_length=3, max_length=255)

    @field_validator("destination")
    @classmethod
    def clean_destination(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if len(cleaned) < 3:
            raise ValueError("Destination must be at least 3 characters")
        return cleaned


class TwoFactorEnrollResponse(BaseModel):
    enrolled: bool
    two_factor_destination: str


class CompanyProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    username: str
    email: str
    created_at: UTCDatetime


class RegisterResponse(BaseModel):
    company: CompanyProfileResponse
    access_token: str
    token_type: str = "bearer"


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


# --- Admin Brand Schemas ---


class BrandUpsertRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    font: str = Field(min_length=1, max_length=120)
    primary_color: str = Field(min_length=1, max_length=32)
    secondary_color: str = Field(min_length=1, max_length=32)
    story: str = Field(default="")
    target_customers: str = Field(default="")
    values: str = Field(default="")

    @field_validator("name", "font", "primary_color", "secondary_color")
    @classmethod
    def strip_non_empty(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty")
        return cleaned

    @field_validator("story", "target_customers", "values")
    @classmethod
    def strip_text(cls, v: str) -> str:
        return v.strip()


class BrandPatchRequest(BaseModel):
    """Partial brand update: only the fields present in the request body are changed."""

    name: str | None = Field(default=None, min_length=1, max_length=255)
    font: str | None = Field(default=None, min_length=1, max_length=120)
    primary_color: str | None = Field(default=None, min_length=1, max_length=32)
    secondary_color: str | None = Field(default=None, min_length=1, max_length=32)
    story: str | None = None
    target_customers: str | None = None
    values: str | None = None
    brand_dna: dict[str, Any] | None = None

    @field_validator("name", "font", "primary_color", "secondary_color")
    @classmethod
    def strip_non_empty(cls, v: str | None) -> str | None:
        if v is None:
            raise ValueError("Field cannot be null")
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty")
        return cleaned

    @field_validator("story", "target_customers", "values")
    @classmethod
    def strip_text(cls, v: str | None) -> str | None:
        if v is None:
            raise ValueError("Field cannot be null")
        return v.strip()

    @model_validator(mode="after")
    def require_at_least_one_field(self) -> "BrandPatchRequest":
        if not self.model_fields_set:
            raise ValueError("Provide at least one brand field to update")
        return self


class AdminBrandResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    company_id: UUID
    name: str
    font: str
    primary_color: str
    secondary_color: str
    story: str
    target_customers: str
    values: str
    dimensions: dict[str, str] = Field(default_factory=dict)
    brand_dna: dict[str, Any] | None = None
    exemplars: list[dict[str, Any]] = Field(default_factory=list)
    version: int = 1
    updated_at: UTCDatetime

    @model_validator(mode="before")
    @classmethod
    def hydrate_brand_dna(cls, data: Any) -> Any:
        return _hydrate_brand_payload(data)

    @field_validator("dimensions", mode="before")
    @classmethod
    def parse_dimensions(cls, v: Any) -> dict[str, str]:
        return _parse_dimensions(v)


class BrandOnboardRequest(BaseModel):
    raw_text: str = ""
    text: str = ""
    fixture_id: str | None = None
    working_name: str | None = None
    sector_override: str | None = None
    slider_value: int | None = Field(default=None, ge=0, le=100)
    publish: bool = True
    # Optional direct 00_interview_raw.json fields
    session_id: str | None = None
    duration_sec: int | None = None
    turns: list[dict[str, Any]] | None = None
    timeouts_or_skips: list[str] = Field(default_factory=list)


class BrandOnboardResponse(BaseModel):
    run_id: str
    profile: dict[str, Any]
    brand_dna: dict[str, Any]
    scores: dict[str, Any]
    quarantined_items: list[dict[str, Any]] = Field(default_factory=list)
    board_html: str
    saved: bool
    brand: AdminBrandResponse | None = None


class BrandSliderRequest(BaseModel):
    slider_value: int = Field(ge=0, le=100)
    publish: bool = True


class BrandSliderResponse(BaseModel):
    brand_dna: dict[str, Any]
    scores: dict[str, Any]
    board_html: str
    version: int


class BrandCrawlRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    publish: bool = False


class BrandCrawlResponse(BaseModel):
    url: str
    accepted: list[dict[str, Any]] = Field(default_factory=list)
    quarantined: list[dict[str, Any]] = Field(default_factory=list)
    extracted: dict[str, Any] = Field(default_factory=dict)
    brand: AdminBrandResponse | None = None


# --- Admin Logo Schemas ---


class LogoCreateRequest(BaseModel):
    description: str = Field(min_length=1, max_length=500)
    url: str = Field(min_length=1, max_length=2048)

    @field_validator("description")
    @classmethod
    def clean_description(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Description cannot be empty")
        return cleaned

    @field_validator("url")
    @classmethod
    def validate_http_url(cls, v: str) -> str:
        cleaned = v.strip()
        parsed = urlparse(cleaned)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("URL must be a valid http or https URL")
        return cleaned


class AdminLogoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    description: str
    url: str
    created_at: UTCDatetime


# --- Admin Employee Schemas ---


class EmployeeCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Employee name cannot be empty")
        return cleaned


class EmployeeCreatedResponse(BaseModel):
    id: UUID
    company_id: UUID
    name: str
    token_prefix: str
    employee_token: str
    onboarding_prompt: str
    onboarding_message: str
    created_at: UTCDatetime


class EmployeeListItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    token_prefix: str
    created_at: UTCDatetime
    last_used_at: OptionalUTCDatetime
    revoked_at: OptionalUTCDatetime


# --- Employee Read-Only & Verification Schemas ---


class EmployeeBrandResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    font: str
    primary_color: str
    secondary_color: str
    story: str
    target_customers: str
    values: str
    dimensions: dict[str, str] = Field(default_factory=dict)
    brand_dna: dict[str, Any] | None = None
    exemplars: list[dict[str, Any]] = Field(default_factory=list)
    version: int = 1
    updated_at: UTCDatetime

    @model_validator(mode="before")
    @classmethod
    def hydrate_brand_dna(cls, data: Any) -> Any:
        return _hydrate_brand_payload(data)

    @field_validator("dimensions", mode="before")
    @classmethod
    def parse_dimensions(cls, v: Any) -> dict[str, str]:
        return _parse_dimensions(v)


class EmployeeLogoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    description: str
    url: str


class EmployeeContextBrand(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    font: str
    primary_color: str
    secondary_color: str
    story: str
    target_customers: str
    values: str
    dimensions: dict[str, str] = Field(default_factory=dict)
    brand_dna: dict[str, Any] | None = None
    exemplars: list[dict[str, Any]] = Field(default_factory=list)
    version: int = 1

    @model_validator(mode="before")
    @classmethod
    def hydrate_brand_dna(cls, data: Any) -> Any:
        return _hydrate_brand_payload(data)

    @field_validator("dimensions", mode="before")
    @classmethod
    def parse_dimensions(cls, v: Any) -> dict[str, str]:
        return _parse_dimensions(v)


class EmployeeContextResponse(BaseModel):
    company_username: str
    brand: EmployeeContextBrand | None
    logos: list[EmployeeLogoResponse]
    playbook: dict[str, Any] = Field(default_factory=dict)


class EmployeeVerifyRequest(BaseModel):
    content: str = ""
    output: str = ""
    task_type: str = "general"
    mode: Literal["80_guardrail", "20_creative"] = "80_guardrail"

    @model_validator(mode="after")
    def resolve_content(self) -> "EmployeeVerifyRequest":
        chosen = (self.content or self.output or "").strip()
        if not chosen:
            raise ValueError("Provide non-empty content or output to verify")
        self.content = chosen
        return self


class EmployeeVerifyResponse(BaseModel):
    passed: bool
    score: float
    mode: str
    task_type: str
    hard_violations: list[dict[str, Any]] = Field(default_factory=list)
    soft_notes: list[str] = Field(default_factory=list)
    human_review_required: bool
    human_review_needed: bool = False
    escalation_reason: str | None = None
    auto_fixes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def sync_review_alias(self) -> "EmployeeVerifyResponse":
        self.human_review_needed = self.human_review_required
        return self


# --- Gradium 5-Minute Voice Onboarding Schemas ---


class VoiceSessionStartRequest(BaseModel):
    duration_budget_sec: int = Field(default=300, ge=60, le=600)
    voice_id: str | None = None


class VoiceSessionStartResponse(BaseModel):
    session_id: str
    status: str
    total_time_budget_sec: int
    remaining_sec: int
    current_block_id: str
    block_index: int
    total_blocks: int
    agent_text: str
    agent_audio_wav_b64: str
    gradium_live: bool
    script_source: str = ""
    interview_raw: dict[str, Any] | None = None
    raw_input_markdown: str = ""
    raw_doc_paths: dict[str, str] = Field(default_factory=dict)


class VoiceTurnRequest(BaseModel):
    audio_b64: str | None = None
    audio_format: str = "wav"
    transcript: str = ""
    skip: bool = False
    elapsed_sec: int | None = Field(default=None, ge=0)
    auto_publish: bool = True


class VoiceTurnResponse(BaseModel):
    session_id: str
    done: bool
    status: str
    remaining_sec: int
    current_block_id: str | None
    block_index: int
    total_blocks: int
    user_transcript: str
    action: str
    agent_text: str
    agent_audio_wav_b64: str
    gradium_live: bool
    pre_ended: bool = False
    interview_raw: dict[str, Any] | None = None
    raw_input_markdown: str = ""
    raw_doc_paths: dict[str, str] = Field(default_factory=dict)
    onboard_result: BrandOnboardResponse | None = None


class VoiceSessionInspectResponse(BaseModel):
    session_id: str
    status: str
    pre_ended: bool = False
    elapsed_sec: int
    remaining_sec: int
    current_block_id: str | None
    block_index: int
    total_blocks: int
    script_source: str
    interview_raw: dict[str, Any]
    raw_input_markdown: str
    raw_doc_paths: dict[str, str] = Field(default_factory=dict)


# --- Brand Change Request Schemas ---


BRAND_FIELD_MAX_LENGTHS: dict[str, int | None] = {
    "name": 255,
    "font": 120,
    "primary_color": 32,
    "secondary_color": 32,
    "story": None,
    "target_customers": None,
    "values": None,
}

ALLOWED_CHANGE_LABELS: dict[str, int | None] = {
    **BRAND_FIELD_MAX_LENGTHS,
    **{k: None for k in DIMENSION_KEYS},
    "exemplar": None,
}

BRAND_LABEL_ALIASES: dict[str, str] = {
    "company_name": "name",
    "companyname": "name",
    "primarycolor": "primary_color",
    "secondarycolor": "secondary_color",
    "targetcustomers": "target_customers",
    "exemplars": "exemplar",
}


class ChangeRequestCreateRequest(BaseModel):
    label: str = Field(min_length=1, max_length=64)
    new_value: str = Field(min_length=1)

    @field_validator("label")
    @classmethod
    def normalize_and_validate_label(cls, v: str) -> str:
        normalized = v.strip().lower().replace("-", "_").replace(" ", "_")
        normalized = BRAND_LABEL_ALIASES.get(normalized, normalized)
        if normalized not in ALLOWED_CHANGE_LABELS:
            allowed = ", ".join(ALLOWED_CHANGE_LABELS.keys())
            raise ValueError(f"Invalid label. Allowed labels: {allowed}")
        return normalized

    @model_validator(mode="after")
    def validate_new_value(self) -> "ChangeRequestCreateRequest":
        cleaned = self.new_value.strip()
        if not cleaned:
            raise ValueError("new_value cannot be empty")
        max_len = ALLOWED_CHANGE_LABELS[self.label]
        if max_len is not None and len(cleaned) > max_len:
            raise ValueError(
                f"new_value for '{self.label}' cannot exceed {max_len} characters"
            )
        self.new_value = cleaned
        return self


class EmployeeChangeRequestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    employee_id: UUID
    label: str
    new_value: str
    created_at: UTCDatetime


class AdminChangeRequestResponse(BaseModel):
    id: UUID
    company_id: UUID
    employee_id: UUID
    employee_name: str
    label: str
    new_value: str
    created_at: UTCDatetime


# --- Brand import (Brandit extraction) and dimension updates (brand-updating) ---


class BrandImportRequest(BaseModel):
    """Extraction result pushed by Brandit. Replaces core fields, merges dimensions."""

    source_url: str = Field(default="", max_length=2048)
    name: str = Field(min_length=1, max_length=255)
    font: str = Field(default="", max_length=120)
    primary_color: str = Field(default="", max_length=32)
    secondary_color: str = Field(default="", max_length=32)
    story: str = ""
    target_customers: str = ""
    values: str = ""
    dimensions: dict[str, str] = Field(default_factory=dict)
    logos: list[LogoCreateRequest] = Field(default_factory=list)

    @field_validator("dimensions")
    @classmethod
    def known_dimensions(cls, v: dict[str, str]) -> dict[str, str]:
        bad = [k for k in v if k not in DIMENSION_KEYS]
        if bad:
            raise ValueError(f"Unknown dimensions: {', '.join(bad)}")
        return {k: x.strip() for k, x in v.items() if x and x.strip()}


class DimensionUpdateRequest(BaseModel):
    new_value: str = Field(min_length=1)
    expected_version: int
    expected_before_value: str = ""


class DimensionUpdateResponse(BaseModel):
    applied: bool
    conflict: bool = False
    version: int
    value: str | None = None
    message: str = ""
