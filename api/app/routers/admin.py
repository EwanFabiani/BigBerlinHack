import json
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response, status
from sqlmodel import col, select

from app.auth import CurrentCompany, DbSession, generate_employee_token
from app.config import get_settings
from app.models import BrandChangeRequest, CompanyBrand, CompanyLogo, Employee, utc_now
from app.onboarding import build_employee_onboarding
from app.schemas import (
    BRAND_FIELD_MAX_LENGTHS,
    AdminBrandResponse,
    AdminChangeRequestResponse,
    AdminLogoResponse,
    BrandPatchRequest,
    BrandImportRequest,
    BrandUpsertRequest,
    DIMENSION_KEYS,
    DimensionUpdateRequest,
    DimensionUpdateResponse,
    EmployeeCreatedResponse,
    EmployeeCreateRequest,
    EmployeeListItemResponse,
    LogoCreateRequest,
)

router = APIRouter(prefix="/api/v1/admin", tags=["Admin Management"])


# --- Brand Management ---


@router.put(
    "/brand",
    response_model=AdminBrandResponse,
    status_code=status.HTTP_200_OK,
)
def upsert_brand(
    payload: BrandUpsertRequest,
    current_company: CurrentCompany,
    session: DbSession,
) -> AdminBrandResponse:
    brand = session.get(CompanyBrand, current_company.id)
    if brand is None:
        brand = CompanyBrand(
            company_id=current_company.id,
            name=payload.name,
            font=payload.font,
            primary_color=payload.primary_color,
            secondary_color=payload.secondary_color,
            story=payload.story,
            target_customers=payload.target_customers,
            values=payload.values,
            updated_at=utc_now(),
        )
    else:
        brand.name = payload.name
        brand.font = payload.font
        brand.primary_color = payload.primary_color
        brand.secondary_color = payload.secondary_color
        brand.story = payload.story
        brand.target_customers = payload.target_customers
        brand.values = payload.values
        brand.version = (brand.version or 1) + 1
        brand.updated_at = utc_now()

    session.add(brand)
    session.commit()
    session.refresh(brand)
    return AdminBrandResponse.model_validate(brand)


@router.patch(
    "/brand",
    response_model=AdminBrandResponse,
    status_code=status.HTTP_200_OK,
)
def patch_brand(
    payload: BrandPatchRequest,
    current_company: CurrentCompany,
    session: DbSession,
) -> AdminBrandResponse:
    brand = session.get(CompanyBrand, current_company.id)
    if brand is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Brand configuration not found. Create it first with PUT /api/v1/admin/brand",
        )

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(brand, field, value)
    brand.version = (brand.version or 1) + 1
    brand.updated_at = utc_now()

    session.add(brand)
    session.commit()
    session.refresh(brand)
    return AdminBrandResponse.model_validate(brand)


@router.get(
    "/brand",
    response_model=AdminBrandResponse,
    status_code=status.HTTP_200_OK,
)
def get_brand(
    current_company: CurrentCompany,
    session: DbSession,
) -> AdminBrandResponse:
    brand = session.get(CompanyBrand, current_company.id)
    if brand is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Brand configuration not found",
        )
    return AdminBrandResponse.model_validate(brand)


# --- Logo Management ---


@router.post(
    "/logos",
    response_model=AdminLogoResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_logo(
    payload: LogoCreateRequest,
    current_company: CurrentCompany,
    session: DbSession,
) -> AdminLogoResponse:
    logo = CompanyLogo(
        company_id=current_company.id,
        description=payload.description,
        url=payload.url,
    )
    session.add(logo)
    session.commit()
    session.refresh(logo)
    return AdminLogoResponse.model_validate(logo)


@router.get(
    "/logos",
    response_model=list[AdminLogoResponse],
    status_code=status.HTTP_200_OK,
)
def list_logos(
    current_company: CurrentCompany,
    session: DbSession,
) -> list[AdminLogoResponse]:
    logos = session.exec(
        select(CompanyLogo)
        .where(CompanyLogo.company_id == current_company.id)
        .order_by(col(CompanyLogo.created_at).asc())
    ).all()
    return [AdminLogoResponse.model_validate(logo) for logo in logos]


@router.delete(
    "/logos/{logo_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_logo(
    logo_id: UUID,
    current_company: CurrentCompany,
    session: DbSession,
) -> Response:
    logo = session.exec(
        select(CompanyLogo).where(
            CompanyLogo.id == logo_id,
            CompanyLogo.company_id == current_company.id,
        )
    ).first()
    if logo is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Logo not found",
        )

    session.delete(logo)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Employee Token Management ---


@router.post(
    "/employees",
    response_model=EmployeeCreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_employee_token(
    payload: EmployeeCreateRequest,
    current_company: CurrentCompany,
    session: DbSession,
) -> EmployeeCreatedResponse:
    raw_token, token_prefix, token_hash = generate_employee_token()
    employee = Employee(
        company_id=current_company.id,
        name=payload.name,
        token_prefix=token_prefix,
        token_hash=token_hash,
    )
    session.add(employee)
    session.commit()
    session.refresh(employee)

    settings = get_settings()
    onboarding_prompt, onboarding_message = build_employee_onboarding(
        employee_name=employee.name,
        employee_token=raw_token,
        public_api_url=settings.public_api_url,
        public_mcp_url=settings.public_mcp_url,
    )

    return EmployeeCreatedResponse(
        id=employee.id,
        company_id=employee.company_id,
        name=employee.name,
        token_prefix=employee.token_prefix,
        employee_token=raw_token,
        onboarding_prompt=onboarding_prompt,
        onboarding_message=onboarding_message,
        created_at=employee.created_at,
    )


@router.get(
    "/employees",
    response_model=list[EmployeeListItemResponse],
    status_code=status.HTTP_200_OK,
)
def list_employees(
    current_company: CurrentCompany,
    session: DbSession,
) -> list[EmployeeListItemResponse]:
    employees = session.exec(
        select(Employee)
        .where(Employee.company_id == current_company.id)
        .order_by(col(Employee.created_at).desc())
    ).all()
    return [EmployeeListItemResponse.model_validate(emp) for emp in employees]


@router.delete(
    "/employees/{employee_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def revoke_employee_token(
    employee_id: UUID,
    current_company: CurrentCompany,
    session: DbSession,
) -> Response:
    employee = session.exec(
        select(Employee).where(
            Employee.id == employee_id,
            Employee.company_id == current_company.id,
        )
    ).first()
    if employee is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee token not found",
        )

    if employee.revoked_at is None:
        employee.revoked_at = utc_now()
        session.add(employee)
        session.commit()

    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Brand Change Request Review ---


def _delete_change_request(
    request_id: UUID,
    current_company: CurrentCompany,
    session: DbSession,
) -> Response:
    change_req = session.exec(
        select(BrandChangeRequest).where(
            BrandChangeRequest.id == request_id,
            BrandChangeRequest.company_id == current_company.id,
        )
    ).first()
    if change_req is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Change request not found",
        )

    session.delete(change_req)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/requests",
    response_model=list[AdminChangeRequestResponse],
    status_code=status.HTTP_200_OK,
)
def list_change_requests(
    current_company: CurrentCompany,
    session: DbSession,
) -> list[AdminChangeRequestResponse]:
    rows = session.exec(
        select(BrandChangeRequest, Employee.name)
        .join(Employee, BrandChangeRequest.employee_id == Employee.id)
        .where(BrandChangeRequest.company_id == current_company.id)
        .order_by(col(BrandChangeRequest.created_at).asc())
    ).all()
    return [
        AdminChangeRequestResponse(
            id=change_req.id,
            company_id=change_req.company_id,
            employee_id=change_req.employee_id,
            employee_name=employee_name,
            label=change_req.label,
            new_value=change_req.new_value,
            created_at=change_req.created_at,
        )
        for change_req, employee_name in rows
    ]


@router.post(
    "/requests/{request_id}/approve",
    response_model=AdminBrandResponse,
    status_code=status.HTTP_200_OK,
)
def approve_change_request(
    request_id: UUID,
    current_company: CurrentCompany,
    session: DbSession,
) -> AdminBrandResponse:
    change_req = session.exec(
        select(BrandChangeRequest).where(
            BrandChangeRequest.id == request_id,
            BrandChangeRequest.company_id == current_company.id,
        )
    ).first()
    if change_req is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Change request not found",
        )

    if change_req.label not in BRAND_FIELD_MAX_LENGTHS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported brand field label: {change_req.label}",
        )

    brand = session.get(CompanyBrand, current_company.id)
    if brand is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Brand configuration must be created via PUT /api/v1/admin/brand before approving change requests",
        )

    setattr(brand, change_req.label, change_req.new_value)
    brand.version = (brand.version or 1) + 1
    brand.updated_at = utc_now()
    session.add(brand)
    session.delete(change_req)
    session.commit()
    session.refresh(brand)
    return AdminBrandResponse.model_validate(brand)


@router.post(
    "/requests/{request_id}/reject",
    status_code=status.HTTP_204_NO_CONTENT,
)
def reject_change_request(
    request_id: UUID,
    current_company: CurrentCompany,
    session: DbSession,
) -> Response:
    return _delete_change_request(request_id, current_company, session)


@router.delete(
    "/requests/{request_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_change_request(
    request_id: UUID,
    current_company: CurrentCompany,
    session: DbSession,
) -> Response:
    return _delete_change_request(request_id, current_company, session)


@router.post("/brand/import", response_model=AdminBrandResponse)
def import_brand(
    payload: BrandImportRequest,
    current_company: CurrentCompany,
    session: DbSession,
) -> AdminBrandResponse:
    """Create or update the brand from an automated extraction (Brandit)."""
    brand = session.get(CompanyBrand, current_company.id)
    if brand is None:
        brand = CompanyBrand(
            company_id=current_company.id,
            name=payload.name,
            font=payload.font or "Inter",
            primary_color=payload.primary_color or "#000000",
            secondary_color=payload.secondary_color or "#FFFFFF",
        )
    else:
        brand.name = payload.name
        if payload.font:
            brand.font = payload.font
        if payload.primary_color:
            brand.primary_color = payload.primary_color
        if payload.secondary_color:
            brand.secondary_color = payload.secondary_color
        brand.version = (brand.version or 1) + 1
    for field in ("story", "target_customers", "values"):
        value = getattr(payload, field)
        if value:
            setattr(brand, field, value)
    dims = json.loads(brand.dimensions or "{}")
    dims.update(payload.dimensions)
    brand.dimensions = json.dumps(dims, ensure_ascii=False)
    brand.updated_at = utc_now()
    session.add(brand)
    existing = {
        row.url for row in session.exec(select(CompanyLogo).where(CompanyLogo.company_id == current_company.id))
    }
    for logo in payload.logos:
        if logo.url not in existing:
            session.add(CompanyLogo(company_id=current_company.id, description=logo.description, url=logo.url))
            existing.add(logo.url)
    session.commit()
    session.refresh(brand)
    return AdminBrandResponse.model_validate(brand)


@router.put("/brand/dimensions/{dimension}", response_model=DimensionUpdateResponse)
def update_dimension(
    dimension: str,
    payload: DimensionUpdateRequest,
    current_company: CurrentCompany,
    session: DbSession,
) -> DimensionUpdateResponse:
    """Optimistic-concurrency update of one brand dimension (used by brand-updating)."""
    if dimension not in DIMENSION_KEYS:
        raise HTTPException(status_code=404, detail=f"Unknown dimension. Allowed: {', '.join(DIMENSION_KEYS)}")
    brand = session.get(CompanyBrand, current_company.id)
    if brand is None:
        raise HTTPException(status_code=404, detail="Brand configuration not found")
    dims = json.loads(brand.dimensions or "{}")
    if brand.version != payload.expected_version or dims.get(dimension, "") != payload.expected_before_value:
        return DimensionUpdateResponse(
            applied=False,
            conflict=True,
            version=brand.version,
            value=dims.get(dimension),
            message="Version or current value changed since it was read.",
        )
    dims[dimension] = payload.new_value
    brand.dimensions = json.dumps(dims, ensure_ascii=False)
    brand.version += 1
    brand.updated_at = utc_now()
    session.add(brand)
    session.commit()
    return DimensionUpdateResponse(applied=True, version=brand.version, value=payload.new_value)
