from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, Text, Uuid
from sqlmodel import Field, SQLModel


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
    two_factor_destination: str = Field(default="", max_length=255)
    updated_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class CompanyBrand(SQLModel, table=True):
    __tablename__ = "company_brands"

    company_id: UUID = Field(
        sa_column=Column(
            Uuid(as_uuid=True),
            ForeignKey("company_accounts.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        )
    )
    name: str = Field(max_length=255, nullable=False)
    font: str = Field(max_length=120, nullable=False)
    primary_color: str = Field(max_length=32, nullable=False)
    secondary_color: str = Field(max_length=32, nullable=False)
    story: str = Field(default="", sa_column=Column(Text, nullable=False))
    target_customers: str = Field(default="", sa_column=Column(Text, nullable=False))
    values: str = Field(default="", sa_column=Column(Text, nullable=False))
    # JSON object: brand dimensions (positioning, tone_of_voice, ...) maintained by brand-updating / Brandit
    dimensions: str = Field(default="{}", sa_column=Column(Text, nullable=False, server_default="{}"))
    # Embedded BrandDNA (with <=2 contrastive exemplars) and full BrandAnchorSet/DeviationReport JSON (Decision 3A)
    brand_dna_json: str = Field(default="", sa_column=Column(Text, nullable=False, server_default=""))
    anchors_json: str = Field(default="", sa_column=Column(Text, nullable=False, server_default=""))
    # Monotonic counter, bumped on every PATCH/PUT; used for optimistic concurrency
    version: int = Field(default=1, sa_column=Column(Integer, nullable=False, server_default="1"))
    updated_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class CompanyLogo(SQLModel, table=True):
    __tablename__ = "company_logos"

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
    description: str = Field(max_length=500, nullable=False)
    url: str = Field(max_length=2048, nullable=False)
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


class BrandChangeRequest(SQLModel, table=True):
    __tablename__ = "requests"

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
    label: str = Field(max_length=64, nullable=False)
    new_value: str = Field(sa_column=Column(Text, nullable=False))
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class TwoFactorChallenge(SQLModel, table=True):
    __tablename__ = "two_factor_challenges"

    id: UUID = Field(
        default_factory=uuid4,
        sa_column=Column(Uuid(as_uuid=True), primary_key=True, nullable=False),
    )
    request_id: str = Field(index=True, unique=True, max_length=128, nullable=False)
    company_id: UUID | None = Field(
        default=None,
        sa_column=Column(
            Uuid(as_uuid=True),
            ForeignKey("company_accounts.id", ondelete="CASCADE"),
            index=True,
            nullable=True,
        ),
    )
    destination: str = Field(max_length=255, nullable=False)
    channel: str = Field(default="sms", max_length=32, nullable=False)
    purpose: str = Field(default="login", max_length=64, nullable=False)
    is_demo: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )
    verified_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    expires_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class VoiceOnboardingSession(SQLModel, table=True):
    __tablename__ = "voice_onboarding_sessions"

    id: UUID = Field(
        default_factory=uuid4,
        sa_column=Column(Uuid(as_uuid=True), primary_key=True, nullable=False),
    )
    session_id: str = Field(index=True, unique=True, max_length=64, nullable=False)
    company_id: UUID = Field(
        sa_column=Column(
            Uuid(as_uuid=True),
            ForeignKey("company_accounts.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        )
    )
    status: str = Field(default="active", max_length=32, nullable=False)
    total_time_budget_sec: int = Field(default=300, nullable=False)
    current_block_idx: int = Field(default=0, nullable=False)
    probed_current_block: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )
    turns_json: str = Field(default="[]", sa_column=Column(Text, nullable=False))
    timeouts_or_skips_json: str = Field(default="[]", sa_column=Column(Text, nullable=False))
    voice_id: str = Field(default="", max_length=128, nullable=False)
    started_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
