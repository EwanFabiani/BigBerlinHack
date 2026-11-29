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

from app.brand_catalog import (
    ALLOWED_ASSET_KINDS,
    ALLOWED_VALUE_TYPES,
    PROFILE_MUTABLE_FIELDS,
    slugify_identifier,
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


class HealthResponse(BaseModel):
    status: str
    database: str


# --- Auth Schemas ---


class RegisterRequest(BaseModel):
    username: str = Field(min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    draft_id: UUID | None = None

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

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()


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


# --- Flexible Brand Profile & Block Schemas ---


def _clean_optional_url(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("website_url must be a valid http or https URL")
    return cleaned


class BrandProfileUpsertRequest(BaseModel):
    display_name: str = Field(min_length=1, max_length=255)
    brand_stage: Literal["established", "new"] = "new"
    website_url: str | None = Field(default=None, max_length=2048)
    primary_color: str = Field(default="#8B5CF6", min_length=1, max_length=32)
    secondary_color: str = Field(default="#E0479E", min_length=1, max_length=32)
    main_font: str = Field(default="Inter", min_length=1, max_length=120)
    tagline: str = Field(default="")
    ai_summary_markdown: str = Field(default="")

    @field_validator("display_name", "primary_color", "secondary_color", "main_font")
    @classmethod
    def strip_non_empty(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty")
        return cleaned

    @field_validator("website_url")
    @classmethod
    def validate_website(cls, v: str | None) -> str | None:
        return _clean_optional_url(v)

    @field_validator("tagline", "ai_summary_markdown")
    @classmethod
    def strip_text(cls, v: str) -> str:
        return v.strip()


class BrandProfilePatchRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=255)
    brand_stage: Literal["established", "new"] | None = None
    website_url: str | None = Field(default=None, max_length=2048)
    primary_color: str | None = Field(default=None, min_length=1, max_length=32)
    secondary_color: str | None = Field(default=None, min_length=1, max_length=32)
    main_font: str | None = Field(default=None, min_length=1, max_length=120)
    tagline: str | None = None
    ai_summary_markdown: str | None = None

    @field_validator("display_name", "primary_color", "secondary_color", "main_font")
    @classmethod
    def strip_non_empty(cls, v: str | None) -> str | None:
        if v is None:
            raise ValueError("Field cannot be null")
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty")
        return cleaned

    @field_validator("website_url")
    @classmethod
    def validate_website(cls, v: str | None) -> str | None:
        return _clean_optional_url(v)

    @field_validator("tagline", "ai_summary_markdown")
    @classmethod
    def strip_text(cls, v: str | None) -> str | None:
        if v is None:
            raise ValueError("Field cannot be null")
        return v.strip()

    @model_validator(mode="after")
    def require_at_least_one_field(self) -> "BrandProfilePatchRequest":
        if not self.model_fields_set:
            raise ValueError("Provide at least one profile field to update")
        return self


class BrandProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    company_id: UUID
    display_name: str
    brand_stage: str
    website_url: str | None
    primary_color: str
    secondary_color: str
    main_font: str
    tagline: str
    ai_summary_markdown: str
    updated_at: UTCDatetime


class BrandBlockUpsertRequest(BaseModel):
    category: str = Field(min_length=1, max_length=64)
    key: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=160)
    value_type: str = Field(default="text", max_length=32)
    value: Any
    sort_order: int = Field(default=0, ge=0, le=10_000)

    @field_validator("category")
    @classmethod
    def clean_category(cls, v: str) -> str:
        return slugify_identifier(v, fallback="custom")[:64]

    @field_validator("key")
    @classmethod
    def clean_key(cls, v: str) -> str:
        return slugify_identifier(v, fallback="attribute")[:80]

    @field_validator("label")
    @classmethod
    def clean_label(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("label cannot be empty")
        return cleaned

    @field_validator("value_type")
    @classmethod
    def validate_value_type(cls, v: str) -> str:
        normalized = v.strip().lower()
        if normalized not in ALLOWED_VALUE_TYPES:
            raise ValueError(f"value_type must be one of {', '.join(ALLOWED_VALUE_TYPES)}")
        return normalized


class BrandBlockPatchRequest(BaseModel):
    category: str | None = Field(default=None, min_length=1, max_length=64)
    label: str | None = Field(default=None, min_length=1, max_length=160)
    value_type: str | None = Field(default=None, max_length=32)
    value: Any = None
    sort_order: int | None = Field(default=None, ge=0, le=10_000)

    @field_validator("category")
    @classmethod
    def clean_category(cls, v: str | None) -> str | None:
        if v is None:
            raise ValueError("category cannot be null")
        return slugify_identifier(v, fallback="custom")[:64]

    @field_validator("label")
    @classmethod
    def clean_label(cls, v: str | None) -> str | None:
        if v is None:
            raise ValueError("label cannot be null")
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("label cannot be empty")
        return cleaned

    @field_validator("value_type")
    @classmethod
    def validate_value_type(cls, v: str | None) -> str | None:
        if v is None:
            raise ValueError("value_type cannot be null")
        normalized = v.strip().lower()
        if normalized not in ALLOWED_VALUE_TYPES:
            raise ValueError(f"value_type must be one of {', '.join(ALLOWED_VALUE_TYPES)}")
        return normalized

    @model_validator(mode="after")
    def require_at_least_one_field(self) -> "BrandBlockPatchRequest":
        if not self.model_fields_set:
            raise ValueError("Provide at least one block field to update")
        return self


class BrandBlockResponse(BaseModel):
    id: UUID
    company_id: UUID
    category: str
    key: str
    label: str
    value_type: str
    value: Any
    source: str
    sort_order: int
    updated_at: UTCDatetime


class RecommendedBlockSchema(BaseModel):
    category: str
    key: str
    qualified_key: str
    label: str
    value_type: str
    hint: str


class BrandBundleResponse(BaseModel):
    profile: BrandProfileResponse | None
    blocks: list[BrandBlockResponse]
    missing_recommended: list[RecommendedBlockSchema]


# --- Brand Assets Schemas ---


class AssetUrlCreateRequest(BaseModel):
    kind: str = Field(default="logo", max_length=32)
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=500)
    url: str = Field(min_length=1, max_length=2048)

    @field_validator("kind")
    @classmethod
    def validate_kind(cls, v: str) -> str:
        normalized = v.strip().lower()
        if normalized not in ALLOWED_ASSET_KINDS:
            raise ValueError(f"kind must be one of {', '.join(ALLOWED_ASSET_KINDS)}")
        return normalized

    @field_validator("title")
    @classmethod
    def clean_title(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("title cannot be empty")
        return cleaned

    @field_validator("description")
    @classmethod
    def clean_description(cls, v: str) -> str:
        return v.strip()

    @field_validator("url")
    @classmethod
    def validate_http_url(cls, v: str) -> str:
        cleaned = v.strip()
        parsed = urlparse(cleaned)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("URL must be a valid http or https URL")
        return cleaned


class BrandAssetResponse(BaseModel):
    id: UUID
    company_id: UUID
    kind: str
    title: str
    description: str
    mime_type: str
    size_bytes: int
    url: str
    is_uploaded: bool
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
    phone_number: str | None = None
    phone_verified_at: OptionalUTCDatetime = None
    token_prefix: str
    employee_token: str
    onboarding_prompt: str
    onboarding_message: str
    created_at: UTCDatetime


class EmployeeListItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    phone_number: str | None = None
    phone_verified_at: OptionalUTCDatetime = None
    token_prefix: str
    created_at: UTCDatetime
    last_used_at: OptionalUTCDatetime
    revoked_at: OptionalUTCDatetime


# --- Employee SMS 2FA Onboarding & Vonage Config Schemas ---


class VonagePublicStatusResponse(BaseModel):
    live_configured: bool
    api_key_masked: str
    sms_from: str
    channel: str = "sms"
    endpoint: str = "https://api.nexmo.com/v1/messages"
    sandbox_fallback: bool = True


class VonageConfigUpdateRequest(BaseModel):
    api_key: str = Field(min_length=4, max_length=64)
    api_secret: str = Field(min_length=6, max_length=256)
    sms_from: str = Field(default="Vonage APIs", min_length=1, max_length=32)

    @field_validator("api_key", "api_secret", "sms_from")
    @classmethod
    def strip_required(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty")
        return cleaned


class OnboardingCompanyDirectoryItem(BaseModel):
    username: str
    display_name: str
    primary_color: str
    secondary_color: str
    tagline: str


class EmployeeInviteResponse(BaseModel):
    invite_code: str
    invite_url: str
    company_username: str
    brand_display_name: str
    uses_count: int
    expires_at: UTCDatetime


class EmployeeInvitePublicInfoResponse(BaseModel):
    valid: bool
    company_username: str
    brand_display_name: str
    primary_color: str
    secondary_color: str


class AdminEmployeeOnboardStartRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    phone_number: str = Field(min_length=6, max_length=32)

    @field_validator("name", "phone_number")
    @classmethod
    def clean_non_empty(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty")
        return cleaned


class PublicEmployeeOnboardStartRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    phone_number: str = Field(min_length=6, max_length=32)
    invite_code: str | None = Field(default=None, max_length=64)
    company_username: str | None = Field(default=None, max_length=100)

    @field_validator("name", "phone_number")
    @classmethod
    def clean_non_empty(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty")
        return cleaned

    @field_validator("invite_code", "company_username")
    @classmethod
    def clean_optional(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None


class EmployeeOnboardStartResponse(BaseModel):
    request_id: str
    employee_name: str
    phone_number_masked: str
    company_username: str
    brand_display_name: str
    channel: str = "sms"
    provider: str = "Vonage Messages API v1"
    provider_status: str
    provider_http_status: int | None = None
    api_key_masked: str = ""
    sms_from: str = "Vonage APIs"
    expires_in: int = 600
    demo_mode: bool = False
    demo_otp_hint: str | None = None
    notice: str | None = None


class EmployeeOnboardVerifyRequest(BaseModel):
    request_id: str = Field(min_length=4, max_length=128)
    code: str = Field(min_length=4, max_length=16)

    @field_validator("request_id", "code")
    @classmethod
    def clean_required(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty")
        return cleaned


class EmployeeOnboardVerifyResponse(BaseModel):
    verified: bool = True
    employee: EmployeeCreatedResponse
    company_username: str
    brand_display_name: str


# --- Employee Read-Only Context ---


class EmployeeContextResponse(BaseModel):
    company_username: str
    profile: BrandProfileResponse | None
    blocks: list[BrandBlockResponse]
    missing_recommended: list[RecommendedBlockSchema]
    assets: list[BrandAssetResponse]


# --- Dynamic Brand Change Request Schemas ---


class ChangeRequestCreateRequest(BaseModel):
    action: Literal["upsert", "delete"] = "upsert"
    target_scope: Literal["profile", "block"] = "block"
    category: str = Field(default="custom", max_length=64)
    key: str = Field(min_length=1, max_length=80)
    label: str = Field(default="", max_length=160)
    value_type: str = Field(default="text", max_length=32)
    proposed_value: Any = None
    reason: str = Field(default="")

    @field_validator("category")
    @classmethod
    def clean_category(cls, v: str) -> str:
        return slugify_identifier(v, fallback="custom")[:64]

    @field_validator("key")
    @classmethod
    def clean_key(cls, v: str) -> str:
        return slugify_identifier(v, fallback="attribute")[:80]

    @field_validator("value_type")
    @classmethod
    def validate_value_type(cls, v: str) -> str:
        normalized = v.strip().lower()
        if normalized not in ALLOWED_VALUE_TYPES:
            raise ValueError(f"value_type must be one of {', '.join(ALLOWED_VALUE_TYPES)}")
        return normalized

    @model_validator(mode="after")
    def validate_semantics(self) -> "ChangeRequestCreateRequest":
        if self.target_scope == "profile":
            if self.action == "delete":
                raise ValueError("Cannot propose deleting a high-level profile field")
            if self.key not in PROFILE_MUTABLE_FIELDS:
                allowed = ", ".join(PROFILE_MUTABLE_FIELDS)
                raise ValueError(f"Unknown profile field '{self.key}'. Allowed: {allowed}")
            self.category = "profile"
        if not self.label.strip():
            self.label = self.key.replace("_", " ").title()
        else:
            self.label = self.label.strip()
        self.reason = self.reason.strip()
        if self.action == "upsert" and self.proposed_value is None:
            raise ValueError("proposed_value is required when action is 'upsert'")
        return self


class EmployeeChangeRequestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    employee_id: UUID
    action: str
    target_scope: str
    category: str
    key: str
    label: str
    value_type: str
    proposed_value: Any
    reason: str
    created_at: UTCDatetime


class AdminChangeRequestResponse(BaseModel):
    id: UUID
    company_id: UUID
    employee_id: UUID
    employee_name: str
    action: str
    target_scope: str
    category: str
    key: str
    label: str
    value_type: str
    proposed_value: Any
    reason: str
    created_at: UTCDatetime


# --- Onboarding & Voice Schemas ---


class OnboardingFileMeta(BaseModel):
    name: str
    content_type: str
    size_bytes: int
    kind: str


class OnboardingSummarizeResponse(BaseModel):
    draft_id: UUID
    company_name: str
    brand_stage: str
    website_url: str | None = None
    summary_markdown: str
    gemini_prompt: str
    model: str
    files_processed: list[OnboardingFileMeta]
    extracted_profile: dict[str, Any]
    extracted_blocks: list[dict[str, Any]]
    missing_topics: list[str]
    interview_questions: list[str]
    opening_greeting: str


class OnboardingClaimResponse(BaseModel):
    draft_id: UUID
    bundle: BrandBundleResponse
    assets: list[BrandAssetResponse]
    missing_topics: list[str]
    interview_questions: list[str]
    opening_greeting: str


class VoicePlanRequest(BaseModel):
    draft_id: UUID | None = None


class VoicePlanResponse(BaseModel):
    company_name: str
    questions: list[str]
    opening_greeting: str
    missing_recommended: list[RecommendedBlockSchema]
    gradium_configured: bool
    max_seconds: int = 240


class WebsiteCheckRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)


class WebsiteCheckResponse(BaseModel):
    ok: bool
    normalized_url: str
    status_code: int | None = None
    content_type: str | None = None
    title: str | None = None
    stylesheet_count: int = 0
    error: str | None = None


class OnboardingTranscribeResponse(BaseModel):
    text: str
    provider: str


# --- Workspace Files & Default Skills Schemas ---


class WorkspaceFolderCreateRequest(BaseModel):
    path: str = Field(min_length=1, max_length=500)


class WorkspaceTextFileUpsertRequest(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    content: str = ""


class WorkspaceFolderItem(BaseModel):
    path: str
    name: str
    parent: str
    depth: int
    is_default: bool
    file_count: int
    subfolder_count: int


class WorkspaceFileItem(BaseModel):
    path: str
    name: str
    folder: str
    extension: str
    size_bytes: int
    is_markdown: bool
    is_text: bool
    updated_at: str


class WorkspaceFileDetailResponse(WorkspaceFileItem):
    content: str | None = None


class WorkspaceTreeResponse(BaseModel):
    folders: list[WorkspaceFolderItem]
    files: list[WorkspaceFileItem]


class EmployeeSkillsResponse(BaseModel):
    folder: str = "skills"
    count: int
    skills: list[WorkspaceFileDetailResponse]


class EmployeeMarkdownFilesResponse(BaseModel):
    folder: str
    count: int
    folders: list[str]
    files: list[WorkspaceFileDetailResponse]


class EmployeeWorkspaceBrowseResponse(BaseModel):
    kind: Literal["directory", "file"]
    path: str
    folders: list[WorkspaceFolderItem] = []
    files: list[WorkspaceFileItem] = []
    file: WorkspaceFileDetailResponse | None = None
