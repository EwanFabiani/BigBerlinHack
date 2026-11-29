from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Text, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

JSON_COL = JSON().with_variant(JSONB(), "postgresql")


def utc_now() -> datetime:
    return datetime.now(UTC)


class CompanyAccount(SQLModel, table=True):
    __tablename__ = "company_accounts"

    id: UUID = Field(
        default_factory=uuid4,
        sa_column=Column(Uuid(as_uuid=True), primary_key=True, nullable=False),
    )
    username: str = Field(index=True, unique=True, max_length=100, nullable=False)
    email: str = Field(index=True, unique=True, max_length=255, nullable=False)
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class CompanyPassword(SQLModel, table=True):
    __tablename__ = "company_passwords"

    company_id: UUID = Field(
        sa_column=Column(
            Uuid(as_uuid=True),
            ForeignKey("company_accounts.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        )
    )
    password_hash: str = Field(nullable=False)
    updated_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class BrandProfile(SQLModel, table=True):
    __tablename__ = "brand_profiles"

    company_id: UUID = Field(
        sa_column=Column(
            Uuid(as_uuid=True),
            ForeignKey("company_accounts.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        )
    )
    display_name: str = Field(max_length=255, nullable=False)
    brand_stage: str = Field(default="new", max_length=32, nullable=False)
    website_url: str | None = Field(default=None, max_length=2048, nullable=True)
    primary_color: str = Field(default="#8B5CF6", max_length=32, nullable=False)
    secondary_color: str = Field(default="#E0479E", max_length=32, nullable=False)
    main_font: str = Field(default="Inter", max_length=120, nullable=False)
    tagline: str = Field(default="", sa_column=Column(Text, nullable=False))
    ai_summary_markdown: str = Field(default="", sa_column=Column(Text, nullable=False))
    updated_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class BrandBlock(SQLModel, table=True):
    __tablename__ = "brand_blocks"
    __table_args__ = (
        UniqueConstraint("company_id", "category", "key", name="uq_brand_block_company_cat_key"),
    )

    id: UUID = Field(
        default_factory=uuid4,
        sa_column=Column(Uuid(as_uuid=True), primary_key=True, nullable=False),
    )
    company_id: UUID = Field(
        sa_column=Column(
            Uuid(as_uuid=True),
            ForeignKey("company_accounts.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        )
    )
    category: str = Field(max_length=64, nullable=False)
    key: str = Field(max_length=80, nullable=False)
    label: str = Field(max_length=160, nullable=False)
    value_type: str = Field(default="text", max_length=32, nullable=False)
    value_json: Any = Field(default="", sa_column=Column(JSON_COL, nullable=False))
    source: str = Field(default="manual", max_length=32, nullable=False)
    sort_order: int = Field(default=0, nullable=False)
    updated_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class BrandAsset(SQLModel, table=True):
    __tablename__ = "brand_assets"

    id: UUID = Field(
        default_factory=uuid4,
        sa_column=Column(Uuid(as_uuid=True), primary_key=True, nullable=False),
    )
    company_id: UUID = Field(
        sa_column=Column(
            Uuid(as_uuid=True),
            ForeignKey("company_accounts.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        )
    )
    kind: str = Field(default="image", max_length=32, nullable=False)
    title: str = Field(max_length=255, nullable=False)
    description: str = Field(default="", max_length=500, nullable=False)
    mime_type: str = Field(default="application/octet-stream", max_length=120, nullable=False)
    size_bytes: int = Field(default=0, nullable=False)
    external_url: str | None = Field(default=None, max_length=2048, nullable=True)
    storage_path: str | None = Field(default=None, max_length=1024, nullable=True)
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class Employee(SQLModel, table=True):
    __tablename__ = "employees"

    id: UUID = Field(
        default_factory=uuid4,
        sa_column=Column(Uuid(as_uuid=True), primary_key=True, nullable=False),
    )
    company_id: UUID = Field(
        sa_column=Column(
            Uuid(as_uuid=True),
            ForeignKey("company_accounts.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        )
    )
    name: str = Field(max_length=255, nullable=False)
    phone_number: str | None = Field(default=None, index=True, max_length=32, nullable=True)
    phone_verified_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    token_prefix: str = Field(max_length=32, nullable=False)
    token_hash: str = Field(index=True, unique=True, max_length=64, nullable=False)
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    last_used_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    revoked_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )


class EmployeeInvite(SQLModel, table=True):
    __tablename__ = "employee_invites"

    id: UUID = Field(
        default_factory=uuid4,
        sa_column=Column(Uuid(as_uuid=True), primary_key=True, nullable=False),
    )
    company_id: UUID = Field(
        sa_column=Column(
            Uuid(as_uuid=True),
            ForeignKey("company_accounts.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        )
    )
    invite_code: str = Field(index=True, unique=True, max_length=64, nullable=False)
    label: str = Field(default="Team Onboarding Link", max_length=160, nullable=False)
    uses_count: int = Field(default=0, nullable=False)
    expires_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    revoked_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class EmployeeTwoFactorChallenge(SQLModel, table=True):
    __tablename__ = "employee_two_factor_challenges"

    id: UUID = Field(
        default_factory=uuid4,
        sa_column=Column(Uuid(as_uuid=True), primary_key=True, nullable=False),
    )
    request_id: str = Field(index=True, unique=True, max_length=128, nullable=False)
    company_id: UUID = Field(
        sa_column=Column(
            Uuid(as_uuid=True),
            ForeignKey("company_accounts.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        )
    )
    invite_id: UUID | None = Field(
        default=None,
        sa_column=Column(Uuid(as_uuid=True), nullable=True),
    )
    employee_name: str = Field(max_length=255, nullable=False)
    phone_number: str = Field(max_length=32, nullable=False)
    code_hash: str = Field(max_length=64, nullable=False)
    is_demo: bool = Field(default=False, nullable=False)
    attempts: int = Field(default=0, nullable=False)
    verified_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    expires_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class BrandChangeRequest(SQLModel, table=True):
    __tablename__ = "brand_change_requests"

    id: UUID = Field(
        default_factory=uuid4,
        sa_column=Column(Uuid(as_uuid=True), primary_key=True, nullable=False),
    )
    company_id: UUID = Field(
        sa_column=Column(
            Uuid(as_uuid=True),
            ForeignKey("company_accounts.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        )
    )
    employee_id: UUID = Field(
        sa_column=Column(
            Uuid(as_uuid=True),
            ForeignKey("employees.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        )
    )
    action: str = Field(default="upsert", max_length=16, nullable=False)
    target_scope: str = Field(default="block", max_length=16, nullable=False)
    category: str = Field(default="custom", max_length=64, nullable=False)
    key: str = Field(max_length=80, nullable=False)
    label: str = Field(max_length=160, nullable=False)
    value_type: str = Field(default="text", max_length=32, nullable=False)
    proposed_value: Any = Field(default=None, sa_column=Column(JSON_COL, nullable=True))
    reason: str = Field(default="", sa_column=Column(Text, nullable=False))
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class OnboardingDraft(SQLModel, table=True):
    __tablename__ = "onboarding_drafts"

    id: UUID = Field(
        default_factory=uuid4,
        sa_column=Column(Uuid(as_uuid=True), primary_key=True, nullable=False),
    )
    claimed_by_company_id: UUID | None = Field(
        default=None,
        sa_column=Column(Uuid(as_uuid=True), nullable=True),
    )
    brand_stage: str = Field(max_length=32, nullable=False)
    company_name: str = Field(max_length=255, nullable=False)
    website_url: str | None = Field(default=None, max_length=2048, nullable=True)
    free_text: str = Field(default="", sa_column=Column(Text, nullable=False))
    summary_markdown: str = Field(default="", sa_column=Column(Text, nullable=False))
    gemini_prompt: str = Field(default="", sa_column=Column(Text, nullable=False))
    extracted_profile_json: Any = Field(default_factory=dict, sa_column=Column(JSON_COL, nullable=False))
    extracted_blocks_json: Any = Field(default_factory=list, sa_column=Column(JSON_COL, nullable=False))
    detected_logos_json: Any = Field(default_factory=list, sa_column=Column(JSON_COL, nullable=False))
    draft_files_json: Any = Field(default_factory=list, sa_column=Column(JSON_COL, nullable=False))
    missing_topics_json: Any = Field(default_factory=list, sa_column=Column(JSON_COL, nullable=False))
    interview_questions_json: Any = Field(default_factory=list, sa_column=Column(JSON_COL, nullable=False))
    opening_greeting: str = Field(default="", sa_column=Column(Text, nullable=False))
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
