from datetime import datetime, timezone
from typing import Annotated
from urllib.parse import urlparse
from uuid import UUID
from pydantic import BaseModel, ConfigDict, EmailStr, Field, PlainSerializer, field_validator, model_validator


def _serialize_utc(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


UTCDatetime = Annotated[datetime, PlainSerializer(_serialize_utc, return_type=str, when_used="json")]
OptionalUTCDatetime = Annotated[
    datetime | None,
    PlainSerializer(_serialize_utc, return_type=str | None, when_used="json"),
]


def _parse_dimensions(v):
    import json
    if isinstance(v, str):
        try:
            v = json.loads(v or "{}")
        except ValueError:
            return {}
    return v if isinstance(v, dict) else {}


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


# --- Auth Schemas ---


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
    version: int = 1

    @field_validator("dimensions", mode="before")
    @classmethod
    def parse_dimensions(cls, v):
        return _parse_dimensions(v)
    updated_at: UTCDatetime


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


# --- Employee Read-Only Schemas ---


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
    version: int = 1

    @field_validator("dimensions", mode="before")
    @classmethod
    def parse_dimensions(cls, v):
        return _parse_dimensions(v)
    updated_at: UTCDatetime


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
    version: int = 1

    @field_validator("dimensions", mode="before")
    @classmethod
    def parse_dimensions(cls, v):
        return _parse_dimensions(v)


class EmployeeContextResponse(BaseModel):
    company_username: str
    brand: EmployeeContextBrand | None
    logos: list[EmployeeLogoResponse]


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

BRAND_LABEL_ALIASES: dict[str, str] = {
    "company_name": "name",
    "companyname": "name",
    "primarycolor": "primary_color",
    "secondarycolor": "secondary_color",
    "targetcustomers": "target_customers",
}


class ChangeRequestCreateRequest(BaseModel):
    label: str = Field(min_length=1, max_length=64)
    new_value: str = Field(min_length=1)

    @field_validator("label")
    @classmethod
    def normalize_and_validate_label(cls, v: str) -> str:
        normalized = v.strip().lower().replace("-", "_").replace(" ", "_")
        normalized = BRAND_LABEL_ALIASES.get(normalized, normalized)
        if normalized not in BRAND_FIELD_MAX_LENGTHS:
            allowed = ", ".join(BRAND_FIELD_MAX_LENGTHS.keys())
            raise ValueError(f"Invalid label. Allowed labels: {allowed}")
        return normalized

    @model_validator(mode="after")
    def validate_new_value(self) -> "ChangeRequestCreateRequest":
        cleaned = self.new_value.strip()
        if not cleaned:
            raise ValueError("new_value cannot be empty")
        max_len = BRAND_FIELD_MAX_LENGTHS[self.label]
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
