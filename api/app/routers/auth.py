from datetime import UTC, timedelta
from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, or_, select

from app.auth import (
    CurrentCompany,
    DbSession,
    create_admin_access_token,
    create_step_up_token,
    hash_password,
    verify_password,
    verify_step_up_token,
)
from app.models import CompanyAccount, CompanyPassword, TwoFactorChallenge, utc_now
from app.schemas import (
    CompanyProfileResponse,
    LoginRequest,
    LoginResponse,
    RegisterRequest,
    RegisterResponse,
    TwoFactorEnrollRequest,
    TwoFactorEnrollResponse,
    TwoFactorStartRequest,
    TwoFactorStartResponse,
    TwoFactorVerifyRequest,
    TwoFactorVerifyResponse,
)
from app.vonage_2fa import VonageVerifyClient, VonageVerifyError, get_vonage_client

router = APIRouter(prefix="/api/v1/auth", tags=["Company Authentication"])


@router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_company(payload: RegisterRequest, session: DbSession) -> RegisterResponse:
    existing = session.exec(
        select(CompanyAccount).where(
            or_(
                CompanyAccount.email == payload.email,
                CompanyAccount.username == payload.username,
            )
        )
    ).first()
    if existing is not None:
        if existing.email == payload.email:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A company with this email already exists",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A company with this username already exists",
        )

    company = CompanyAccount(
        username=payload.username,
        email=payload.email,
    )
    session.add(company)

    try:
        session.flush()
        company_password = CompanyPassword(
            company_id=company.id,
            password_hash=hash_password(payload.password),
        )
        session.add(company_password)
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Duplicate email or username",
        ) from exc

    session.refresh(company)
    access_token, _ = create_admin_access_token(company.id)

    return RegisterResponse(
        company=CompanyProfileResponse.model_validate(company),
        access_token=access_token,
        token_type="bearer",
    )


@router.post(
    "/login",
    response_model=LoginResponse,
    status_code=status.HTTP_200_OK,
)
async def login_company(
    payload: LoginRequest,
    session: DbSession,
    vonage: Annotated[VonageVerifyClient, Depends(get_vonage_client)],
) -> LoginResponse:
    company = session.exec(
        select(CompanyAccount).where(CompanyAccount.email == payload.email)
    ).first()
    if company is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    company_password = session.get(CompanyPassword, company.id)
    if company_password is None or not verify_password(
        payload.password, company_password.password_hash
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    dest = (company_password.two_factor_destination or "").strip()
    if dest:
        if payload.step_up_token:
            verify_step_up_token(payload.step_up_token)
        elif payload.otp:
            challenge = session.exec(
                select(TwoFactorChallenge)
                .where(
                    TwoFactorChallenge.destination == dest,
                    TwoFactorChallenge.verified_at.is_(None),
                )
                .order_by(col(TwoFactorChallenge.created_at).desc())
            ).first()
            is_demo = challenge.is_demo if challenge is not None else True
            req_id = challenge.request_id if challenge is not None else f"demo-login-{company.id.hex[:8]}"
            try:
                ok = await vonage.check_verification(
                    request_id=req_id,
                    code=payload.otp,
                    is_demo=is_demo,
                )
            except VonageVerifyError as exc:
                raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
            if not ok:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid 2FA OTP code")
            if challenge is not None:
                challenge.verified_at = utc_now()
                session.add(challenge)
                session.commit()
        else:
            channel = "email" if "@" in dest else "sms"
            try:
                req_id, demo_mode = await vonage.start_verification(destination=dest, channel=channel)
                session.add(
                    TwoFactorChallenge(
                        request_id=req_id,
                        company_id=company.id,
                        destination=dest,
                        channel=channel,
                        purpose="login",
                        is_demo=demo_mode,
                        expires_at=utc_now() + timedelta(minutes=10),
                    )
                )
                session.commit()
            except VonageVerifyError:
                pass
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="2FA OTP required",
            )

    access_token, expires_in = create_admin_access_token(company.id)
    return LoginResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=expires_in,
    )


@router.get(
    "/me",
    response_model=CompanyProfileResponse,
    status_code=status.HTTP_200_OK,
)
def get_me(current_company: CurrentCompany) -> CompanyProfileResponse:
    return CompanyProfileResponse.model_validate(current_company)


@router.post(
    "/2fa/start",
    response_model=TwoFactorStartResponse,
    status_code=status.HTTP_200_OK,
)
async def start_two_factor(
    payload: TwoFactorStartRequest,
    session: DbSession,
    vonage: Annotated[VonageVerifyClient, Depends(get_vonage_client)],
) -> TwoFactorStartResponse:
    try:
        request_id, demo_mode = await vonage.start_verification(
            destination=payload.destination,
            channel=payload.channel,
        )
    except VonageVerifyError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    challenge = TwoFactorChallenge(
        request_id=request_id,
        destination=payload.destination,
        channel=payload.channel,
        purpose=payload.purpose,
        is_demo=demo_mode,
        expires_at=utc_now() + timedelta(minutes=10),
    )
    session.add(challenge)
    session.commit()

    return TwoFactorStartResponse(
        request_id=request_id,
        channel=payload.channel,
        purpose=payload.purpose,
        demo_mode=demo_mode,
    )


@router.post(
    "/2fa/verify",
    response_model=TwoFactorVerifyResponse,
    status_code=status.HTTP_200_OK,
)
async def verify_two_factor(
    payload: TwoFactorVerifyRequest,
    session: DbSession,
    vonage: Annotated[VonageVerifyClient, Depends(get_vonage_client)],
) -> TwoFactorVerifyResponse:
    challenge = session.exec(
        select(TwoFactorChallenge).where(
            TwoFactorChallenge.request_id == payload.request_id.strip()
        )
    ).first()
    if challenge is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="2FA challenge not found",
        )

    expires_at = challenge.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at < utc_now():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="2FA challenge has expired",
        )

    try:
        verified = await vonage.check_verification(
            request_id=challenge.request_id,
            code=payload.code,
            is_demo=challenge.is_demo,
        )
    except VonageVerifyError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    if not verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid verification code",
        )

    challenge.verified_at = utc_now()
    session.add(challenge)
    session.commit()

    step_up_token, expires_in = create_step_up_token(
        subject=challenge.destination,
        purpose=challenge.purpose,
        expires_in=600,
    )
    return TwoFactorVerifyResponse(
        verified=True,
        step_up_token=step_up_token,
        expires_in=expires_in,
    )


@router.post(
    "/2fa/enroll",
    response_model=TwoFactorEnrollResponse,
    status_code=status.HTTP_200_OK,
)
def enroll_two_factor(
    current_company: CurrentCompany,
    session: DbSession,
    payload: Annotated[TwoFactorEnrollRequest | None, Body()] = None,
) -> TwoFactorEnrollResponse:
    company_password = session.get(CompanyPassword, current_company.id)
    if company_password is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company credentials not found",
        )
    dest = (payload.destination if payload and payload.destination else current_company.email).strip()
    company_password.two_factor_destination = dest
    company_password.updated_at = utc_now()
    session.add(company_password)
    session.commit()

    return TwoFactorEnrollResponse(
        enrolled=True,
        two_factor_destination=company_password.two_factor_destination,
    )
