from datetime import datetime, timezone
from uuid import UUID, uuid4
from sqlalchemy import Column, DateTime, ForeignKey, Integer, Text, Uuid
from sqlmodel import Field, SQLModel


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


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
