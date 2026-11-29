"""Employee SMS 2FA Onboarding & Jury-Ready Vonage Messages integration."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import Session, col, select

from app.auth import CurrentCompany, DbSession, generate_employee_token, hash_password
from app.config import get_settings, update_local_env_vonage_keys
from app.models import (
    BrandBlock,
    BrandProfile,
    CompanyAccount,
    CompanyPassword,
    Employee,
    EmployeeInvite,
    EmployeeTwoFactorChallenge,
    utc_now,
)
from app.onboarding import build_employee_onboarding
from app.routers.workspace_files import ensure_company_workspace
from app.schemas import (
    AdminEmployeeOnboardStartRequest,
    EmployeeCreatedResponse,
    EmployeeInvitePublicInfoResponse,
    EmployeeInviteResponse,
    EmployeeOnboardStartResponse,
    EmployeeOnboardVerifyRequest,
    EmployeeOnboardVerifyResponse,
    OnboardingCompanyDirectoryItem,
    PublicEmployeeOnboardStartRequest,
    VonageConfigUpdateRequest,
    VonagePublicStatusResponse,
)
from app.vonage_2fa import (
    VonageSms2FAClient,
    VonageSmsError,
    get_vonage_sms_client,
    hash_otp_code,
    mask_phone_number,
    verify_otp_code,
)

CHALLENGE_TTL_SECONDS = 600
MAX_OTP_ATTEMPTS = 5
INVITE_TTL_DAYS = 30

VonageClientDep = Annotated[VonageSms2FAClient, Depends(get_vonage_sms_client)]

router = APIRouter(tags=["Employee SMS 2FA Onboarding"])


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _brand_meta(session: Session, company: CompanyAccount) -> tuple[str, str, str, str]:
    profile = session.get(BrandProfile, company.id)
    if profile is None:
        return company.username, "#8B5CF6", "#E0479E", "Your brand, everywhere your team works."
    return (
        profile.display_name or company.username,
        profile.primary_color or "#8B5CF6",
        profile.secondary_color or "#E0479E",
        profile.tagline or "",
    )


def _ensure_jury_demo_company_if_empty(session: Session) -> list[CompanyAccount]:
    companies = session.exec(
        select(CompanyAccount).order_by(col(CompanyAccount.created_at).asc())
    ).all()
    if companies:
        return list(companies)

    now = utc_now()
    demo_company = CompanyAccount(
        username="branded",
        email="team@branded.app",
        created_at=now,
    )
    session.add(demo_company)
    session.flush()
    session.add(
        CompanyPassword(
            company_id=demo_company.id,
            password_hash=hash_password(f"Demo-{secrets.token_urlsafe(12)}"),
            updated_at=now,
        )
    )
    session.add(
        BrandProfile(
            company_id=demo_company.id,
            display_name="Branded",
            brand_stage="established",
            website_url="https://branded.app",
            primary_color="#8B5CF6",
            secondary_color="#E0479E",
            main_font="Inter",
            tagline="Your brand, everywhere your team works.",
            ai_summary_markdown=(
                "## Branded\n\n"
                "- High-clarity B2B brand workspace built for instant AI agent & team alignment.\n"
                "- Primary Violet `#8B5CF6` paired with Rose Accent `#E0479E`."
            ),
            updated_at=now,
        )
    )
    session.add(
        BrandBlock(
            company_id=demo_company.id,
            category="voice",
            key="tone_of_voice",
            label="Tone of Voice & Personality",
            value_type="text",
            value_json="Crisp, authoritative, human — never vague hype",
            source="seed",
            sort_order=1,
            updated_at=now,
        )
    )
    session.commit()
    session.refresh(demo_company)
    ensure_company_workspace(demo_company.id)
    return [demo_company]


def _get_or_create_active_invite(session: Session, company: CompanyAccount) -> EmployeeInvite:
    now = utc_now()
    existing = session.exec(
        select(EmployeeInvite)
        .where(
            EmployeeInvite.company_id == company.id,
            EmployeeInvite.revoked_at.is_(None),
        )
        .order_by(col(EmployeeInvite.created_at).desc())
    ).all()
    for inv in existing:
        if _as_utc(inv.expires_at) > now:
            return inv

    invite = EmployeeInvite(
        company_id=company.id,
        invite_code=f"inv_{secrets.token_urlsafe(14)}",
        label="Team Onboarding Link",
        uses_count=0,
        expires_at=now + timedelta(days=INVITE_TTL_DAYS),
        created_at=now,
    )
    session.add(invite)
    session.commit()
    session.refresh(invite)
    return invite


def _invite_to_response(session: Session, company: CompanyAccount, invite: EmployeeInvite) -> EmployeeInviteResponse:
    settings = get_settings()
    brand_name, _, _, _ = _brand_meta(session, company)
    base = settings.public_api_url.rstrip("/")
    return EmployeeInviteResponse(
        invite_code=invite.invite_code,
        invite_url=f"{base}/employee-onboarding?invite={invite.invite_code}",
        company_username=company.username,
        brand_display_name=brand_name,
        uses_count=invite.uses_count,
        expires_at=invite.expires_at,
    )


def _vonage_status_payload(vonage: VonageSms2FAClient) -> VonagePublicStatusResponse:
    return VonagePublicStatusResponse(
        live_configured=vonage.has_live_credentials(),
        api_key_masked=vonage.masked_api_key(),
        sms_from=(vonage.settings.vonage_sms_from or "Vonage APIs").strip(),
        channel="sms",
        endpoint=vonage.settings.vonage_messages_url,
        sandbox_fallback=vonage.settings.vonage_sandbox_fallback,
    )


async def _start_sms_challenge(
    *,
    session: Session,
    vonage: VonageSms2FAClient,
    company: CompanyAccount,
    employee_name: str,
    phone_number: str,
    invite: EmployeeInvite | None = None,
) -> EmployeeOnboardStartResponse:
    brand_name, _, _, _ = _brand_meta(session, company)
    try:
        dispatch = await vonage.send_login_otp(phone_number, brand_name=brand_name)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except VonageSmsError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    settings = get_settings()
    now = utc_now()
    challenge = EmployeeTwoFactorChallenge(
        request_id=dispatch.request_id,
        company_id=company.id,
        invite_id=invite.id if invite else None,
        employee_name=employee_name.strip(),
        phone_number=dispatch.normalized_phone,
        code_hash=hash_otp_code(dispatch.request_id, dispatch.otp_code, settings.jwt_secret_key),
        is_demo=dispatch.demo_mode,
        attempts=0,
        verified_at=None,
        expires_at=now + timedelta(seconds=CHALLENGE_TTL_SECONDS),
        created_at=now,
    )
    session.add(challenge)
    session.commit()

    return EmployeeOnboardStartResponse(
        request_id=dispatch.request_id,
        employee_name=challenge.employee_name,
        phone_number_masked=mask_phone_number(dispatch.normalized_phone),
        company_username=company.username,
        brand_display_name=brand_name,
        channel="sms",
        provider="Vonage Messages API v1",
        provider_status=dispatch.provider_status,
        provider_http_status=dispatch.http_status,
        api_key_masked=vonage.masked_api_key(),
        sms_from=(vonage.settings.vonage_sms_from or "Vonage APIs").strip(),
        expires_in=CHALLENGE_TTL_SECONDS,
        demo_mode=dispatch.demo_mode,
        demo_otp_hint=dispatch.otp_code if dispatch.demo_mode else None,
        notice=dispatch.notice,
    )


def _verify_sms_challenge(
    *,
    session: Session,
    request_id: str,
    code: str,
    expected_company_id=None,
) -> EmployeeOnboardVerifyResponse:
    challenge = session.exec(
        select(EmployeeTwoFactorChallenge).where(
            EmployeeTwoFactorChallenge.request_id == request_id.strip()
        )
    ).first()
    if challenge is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="2FA challenge not found. Request a new SMS code.",
        )

    if expected_company_id is not None and challenge.company_id != expected_company_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="2FA challenge not found for this company.",
        )

    if challenge.verified_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This 2FA code has already been used. Request a new SMS code if needed.",
        )

    now = utc_now()
    if _as_utc(challenge.expires_at) < now:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="SMS verification code expired. Please request a new code.",
        )

    if challenge.attempts >= MAX_OTP_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many wrong codes. Please request a new SMS verification code.",
        )

    settings = get_settings()
    if not verify_otp_code(
        request_id=challenge.request_id,
        submitted_code=code,
        expected_hash=challenge.code_hash,
        secret_key=settings.jwt_secret_key,
    ):
        challenge.attempts += 1
        session.add(challenge)
        session.commit()
        remaining = max(0, MAX_OTP_ATTEMPTS - challenge.attempts)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid SMS verification code ({remaining} attempts remaining).",
        )

    company = session.get(CompanyAccount, challenge.company_id)
    if company is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company account not found")

    challenge.verified_at = now
    session.add(challenge)

    if challenge.invite_id is not None:
        invite = session.get(EmployeeInvite, challenge.invite_id)
        if invite is not None:
            invite.uses_count += 1
            session.add(invite)

    raw_token, token_prefix, token_hash = generate_employee_token()
    employee = Employee(
        company_id=company.id,
        name=challenge.employee_name,
        phone_number=challenge.phone_number,
        phone_verified_at=now,
        token_prefix=token_prefix,
        token_hash=token_hash,
        created_at=now,
    )
    session.add(employee)
    session.commit()
    session.refresh(employee)

    onboarding_prompt, onboarding_message = build_employee_onboarding(
        employee_name=employee.name,
        employee_token=raw_token,
        public_api_url=settings.public_api_url,
        public_mcp_url=settings.public_mcp_url,
    )
    brand_name, _, _, _ = _brand_meta(session, company)

    return EmployeeOnboardVerifyResponse(
        verified=True,
        company_username=company.username,
        brand_display_name=brand_name,
        employee=EmployeeCreatedResponse(
            id=employee.id,
            company_id=employee.company_id,
            name=employee.name,
            phone_number=employee.phone_number,
            phone_verified_at=employee.phone_verified_at,
            token_prefix=employee.token_prefix,
            employee_token=raw_token,
            onboarding_prompt=onboarding_prompt,
            onboarding_message=onboarding_message,
            created_at=employee.created_at,
        ),
    )


# --- Public & Jury-Accessible Employee Onboarding Routes ---


@router.get(
    "/api/v1/employee-onboarding/status",
    response_model=VonagePublicStatusResponse,
    status_code=status.HTTP_200_OK,
)
def public_vonage_status(vonage: VonageClientDep) -> VonagePublicStatusResponse:
    return _vonage_status_payload(vonage)


@router.get(
    "/api/v1/employee-onboarding/companies",
    response_model=list[OnboardingCompanyDirectoryItem],
    status_code=status.HTTP_200_OK,
)
def list_onboarding_companies(session: DbSession) -> list[OnboardingCompanyDirectoryItem]:
    companies = _ensure_jury_demo_company_if_empty(session)
    out: list[OnboardingCompanyDirectoryItem] = []
    for c in companies:
        display_name, primary_color, secondary_color, tagline = _brand_meta(session, c)
        out.append(
            OnboardingCompanyDirectoryItem(
                username=c.username,
                display_name=display_name,
                primary_color=primary_color,
                secondary_color=secondary_color,
                tagline=tagline,
            )
        )
    return out


@router.get(
    "/api/v1/employee-onboarding/invite/{invite_code}",
    response_model=EmployeeInvitePublicInfoResponse,
    status_code=status.HTTP_200_OK,
)
def get_public_invite_info(invite_code: str, session: DbSession) -> EmployeeInvitePublicInfoResponse:
    invite = session.exec(
        select(EmployeeInvite).where(EmployeeInvite.invite_code == invite_code.strip())
    ).first()
    if invite is None or invite.revoked_at is not None or _as_utc(invite.expires_at) <= utc_now():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Onboarding link is invalid or expired.",
        )

    company = session.get(CompanyAccount, invite.company_id)
    if company is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")

    display_name, primary_color, secondary_color, _ = _brand_meta(session, company)
    return EmployeeInvitePublicInfoResponse(
        valid=True,
        company_username=company.username,
        brand_display_name=display_name,
        primary_color=primary_color,
        secondary_color=secondary_color,
    )


@router.post(
    "/api/v1/employee-onboarding/start",
    response_model=EmployeeOnboardStartResponse,
    status_code=status.HTTP_200_OK,
)
async def public_start_employee_onboarding(
    payload: PublicEmployeeOnboardStartRequest,
    session: DbSession,
    vonage: VonageClientDep,
) -> EmployeeOnboardStartResponse:
    invite: EmployeeInvite | None = None
    company: CompanyAccount | None = None

    if payload.invite_code:
        invite = session.exec(
            select(EmployeeInvite).where(EmployeeInvite.invite_code == payload.invite_code)
        ).first()
        if invite is None or invite.revoked_at is not None or _as_utc(invite.expires_at) <= utc_now():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Onboarding link is invalid or expired.",
            )
        company = session.get(CompanyAccount, invite.company_id)
    elif payload.company_username:
        companies = _ensure_jury_demo_company_if_empty(session)
        target = payload.company_username.strip().lower()
        for c in companies:
            if c.username.lower() == target:
                company = c
                break
    else:
        companies = _ensure_jury_demo_company_if_empty(session)
        company = companies[0] if companies else None

    if company is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workspace not found. Select a company workspace or open an invite link.",
        )

    return await _start_sms_challenge(
        session=session,
        vonage=vonage,
        company=company,
        employee_name=payload.name,
        phone_number=payload.phone_number,
        invite=invite,
    )


@router.post(
    "/api/v1/employee-onboarding/verify",
    response_model=EmployeeOnboardVerifyResponse,
    status_code=status.HTTP_201_CREATED,
)
def public_verify_employee_onboarding(
    payload: EmployeeOnboardVerifyRequest,
    session: DbSession,
) -> EmployeeOnboardVerifyResponse:
    return _verify_sms_challenge(
        session=session,
        request_id=payload.request_id,
        code=payload.code,
    )


# --- Admin Management Routes for Employee SMS 2FA & Private Vonage Keys ---


@router.get(
    "/api/v1/admin/employees/vonage-status",
    response_model=VonagePublicStatusResponse,
    status_code=status.HTTP_200_OK,
)
def admin_vonage_status(
    _current_company: CurrentCompany,
    vonage: VonageClientDep,
) -> VonagePublicStatusResponse:
    return _vonage_status_payload(vonage)


@router.put(
    "/api/v1/admin/employees/vonage-config",
    response_model=VonagePublicStatusResponse,
    status_code=status.HTTP_200_OK,
)
def admin_update_vonage_config(
    payload: VonageConfigUpdateRequest,
    _current_company: CurrentCompany,
) -> VonagePublicStatusResponse:
    update_local_env_vonage_keys(
        api_key=payload.api_key,
        api_secret=payload.api_secret,
        sms_from=payload.sms_from,
    )
    return _vonage_status_payload(get_vonage_sms_client())


@router.get(
    "/api/v1/admin/employees/invite-link",
    response_model=EmployeeInviteResponse,
    status_code=status.HTTP_200_OK,
)
def admin_get_invite_link(
    current_company: CurrentCompany,
    session: DbSession,
) -> EmployeeInviteResponse:
    invite = _get_or_create_active_invite(session, current_company)
    return _invite_to_response(session, current_company, invite)


@router.post(
    "/api/v1/admin/employees/invite-link/rotate",
    response_model=EmployeeInviteResponse,
    status_code=status.HTTP_201_CREATED,
)
def admin_rotate_invite_link(
    current_company: CurrentCompany,
    session: DbSession,
) -> EmployeeInviteResponse:
    now = utc_now()
    active = session.exec(
        select(EmployeeInvite).where(
            EmployeeInvite.company_id == current_company.id,
            EmployeeInvite.revoked_at.is_(None),
        )
    ).all()
    for inv in active:
        inv.revoked_at = now
        session.add(inv)
    new_inv = EmployeeInvite(
        company_id=current_company.id,
        invite_code=f"inv_{secrets.token_urlsafe(14)}",
        label="Team Onboarding Link",
        uses_count=0,
        expires_at=now + timedelta(days=INVITE_TTL_DAYS),
        created_at=now,
    )
    session.add(new_inv)
    session.commit()
    session.refresh(new_inv)
    return _invite_to_response(session, current_company, new_inv)


@router.post(
    "/api/v1/admin/employees/onboard/start",
    response_model=EmployeeOnboardStartResponse,
    status_code=status.HTTP_200_OK,
)
async def admin_start_employee_onboarding(
    payload: AdminEmployeeOnboardStartRequest,
    current_company: CurrentCompany,
    session: DbSession,
    vonage: VonageClientDep,
) -> EmployeeOnboardStartResponse:
    return await _start_sms_challenge(
        session=session,
        vonage=vonage,
        company=current_company,
        employee_name=payload.name,
        phone_number=payload.phone_number,
        invite=None,
    )


@router.post(
    "/api/v1/admin/employees/onboard/verify",
    response_model=EmployeeOnboardVerifyResponse,
    status_code=status.HTTP_201_CREATED,
)
def admin_verify_employee_onboarding(
    payload: EmployeeOnboardVerifyRequest,
    current_company: CurrentCompany,
    session: DbSession,
) -> EmployeeOnboardVerifyResponse:
    return _verify_sms_challenge(
        session=session,
        request_id=payload.request_id,
        code=payload.code,
        expected_company_id=current_company.id,
    )
