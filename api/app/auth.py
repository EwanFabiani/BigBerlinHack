import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlmodel import Session, select

from app.config import get_settings
from app.db import get_session
from app.models import CompanyAccount, Employee, utc_now

EMPLOYEE_TOKEN_PREFIX = "brnd_emp_"

password_hasher = PasswordHash.recommended()

admin_bearer = HTTPBearer(
    scheme_name="CompanyAdminJWT",
    description="Company Admin JWT obtained from /api/v1/auth/register or /api/v1/auth/login",
    auto_error=False,
)
employee_bearer = HTTPBearer(
    scheme_name="EmployeeToken",
    description="Scoped Employee Bearer Token (brnd_emp_...) issued via /api/v1/admin/employees",
    auto_error=False,
)


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    return password_hasher.verify(plain_password, password_hash)


def create_admin_access_token(company_id: UUID) -> tuple[str, int]:
    settings = get_settings()
    now = datetime.now(UTC)
    expires_delta = timedelta(seconds=settings.jwt_expire_seconds)
    payload = {
        "sub": str(company_id),
        "type": "admin",
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    encoded = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return encoded, settings.jwt_expire_seconds


def create_step_up_token(
    subject: str,
    purpose: str = "login",
    expires_in: int = 600,
) -> tuple[str, int]:
    """Create a short-lived step-up JWT proving recent Vonage 2FA verification."""
    settings = get_settings()
    now = datetime.now(UTC)
    expires_delta = timedelta(seconds=expires_in)
    payload = {
        "sub": subject,
        "type": "step_up_2fa",
        "purpose": purpose,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    encoded = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return encoded, expires_in


def verify_step_up_token(token: str | None) -> dict:
    """Validate a step_up_2fa JWT and return its decoded payload, raising 403 otherwise."""
    if not token or not token.strip():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="2FA verification required",
        )
    settings = get_settings()
    try:
        payload = jwt.decode(
            token.strip(),
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or expired 2FA token",
        ) from exc

    if payload.get("type") != "step_up_2fa":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid 2FA token type",
        )
    return payload


def generate_employee_token() -> tuple[str, str, str]:
    """Return (raw_token, token_prefix, token_sha256_hex)."""
    random_part = secrets.token_urlsafe(32)  # 43 URL-safe chars
    raw_token = f"{EMPLOYEE_TOKEN_PREFIX}{random_part}"
    token_prefix = raw_token[: len(EMPLOYEE_TOKEN_PREFIX) + 4]  # e.g. brnd_emp_k9Qx
    token_hash = hash_employee_token(raw_token)
    return raw_token, token_prefix, token_hash


def hash_employee_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def decode_admin_token(token: str, session: Session) -> CompanyAccount:
    """Validate an admin bearer JWT and return the matching CompanyAccount."""
    cleaned = token.strip()
    if not cleaned:
        raise _unauthorized("Missing or invalid admin bearer token")
    if cleaned.startswith(EMPLOYEE_TOKEN_PREFIX):
        raise _unauthorized("Employee tokens cannot access admin endpoints")

    settings = get_settings()
    try:
        payload = jwt.decode(
            cleaned,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.ExpiredSignatureError as exc:
        raise _unauthorized("Admin token has expired") from exc
    except jwt.InvalidTokenError as exc:
        raise _unauthorized("Invalid admin token") from exc

    if payload.get("type") != "admin":
        raise _unauthorized("Invalid token type")

    sub = payload.get("sub")
    if not sub:
        raise _unauthorized("Invalid token subject")

    try:
        company_id = UUID(str(sub))
    except ValueError as exc:
        raise _unauthorized("Invalid token subject") from exc

    company = session.get(CompanyAccount, company_id)
    if company is None:
        raise _unauthorized("Company account not found")

    return company


def get_current_company(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(admin_bearer)],
    session: Annotated[Session, Depends(get_session)],
) -> CompanyAccount:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise _unauthorized("Missing or invalid admin bearer token")
    return decode_admin_token(credentials.credentials, session)


def get_current_employee(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(employee_bearer)],
    session: Annotated[Session, Depends(get_session)],
) -> Employee:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise _unauthorized("Missing or invalid employee bearer token")

    raw_token = credentials.credentials.strip()
    if not raw_token.startswith(EMPLOYEE_TOKEN_PREFIX):
        raise _unauthorized("Invalid or revoked employee token")

    token_hash = hash_employee_token(raw_token)
    statement = select(Employee).where(Employee.token_hash == token_hash)
    employee = session.exec(statement).first()

    if employee is None or employee.revoked_at is not None:
        raise _unauthorized("Invalid or revoked employee token")

    employee.last_used_at = utc_now()
    session.add(employee)
    session.commit()
    session.refresh(employee)

    return employee


CurrentCompany = Annotated[CompanyAccount, Depends(get_current_company)]
CurrentEmployee = Annotated[Employee, Depends(get_current_employee)]
DbSession = Annotated[Session, Depends(get_session)]
