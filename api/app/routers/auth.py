from fastapi import APIRouter, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlmodel import or_, select

from app.auth import (
    CurrentCompany,
    DbSession,
    create_admin_access_token,
    hash_password,
    verify_password,
)
from app.draft_claim import claim_onboarding_draft
from app.models import CompanyAccount, CompanyPassword
from app.routers.workspace_files import ensure_company_workspace
from app.schemas import (
    CompanyProfileResponse,
    LoginRequest,
    LoginResponse,
    RegisterRequest,
    RegisterResponse,
)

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
    ensure_company_workspace(company.id)
    if payload.draft_id is not None:
        try:
            claim_onboarding_draft(session, company.id, payload.draft_id)
        except HTTPException:
            # Do not block registration if draft_id was stale or invalid; signup still succeeds.
            pass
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
def login_company(payload: LoginRequest, session: DbSession) -> LoginResponse:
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
