from fastapi import APIRouter, HTTPException, Query, status
from sqlmodel import col, select

from app.auth import CurrentEmployee, DbSession
from app.models import BrandChangeRequest, CompanyAccount, CompanyBrand, CompanyLogo
from app.schemas import (
    ChangeRequestCreateRequest,
    EmployeeBrandResponse,
    EmployeeChangeRequestResponse,
    EmployeeContextBrand,
    EmployeeContextResponse,
    EmployeeLogoResponse,
)

router = APIRouter(prefix="/api/v1/employee", tags=["Employee Data"])


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get(
    "/brand",
    response_model=EmployeeBrandResponse,
    status_code=status.HTTP_200_OK,
)
def get_employee_brand(
    current_employee: CurrentEmployee,
    session: DbSession,
) -> EmployeeBrandResponse:
    brand = session.get(CompanyBrand, current_employee.company_id)
    if brand is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Brand configuration not found",
        )
    return EmployeeBrandResponse.model_validate(brand)


@router.get(
    "/logos",
    response_model=list[EmployeeLogoResponse],
    status_code=status.HTTP_200_OK,
)
def get_employee_logos(
    current_employee: CurrentEmployee,
    session: DbSession,
    q: str | None = Query(
        default=None,
        description="Optional case-insensitive search filter on logo description",
    ),
) -> list[EmployeeLogoResponse]:
    statement = select(CompanyLogo).where(
        CompanyLogo.company_id == current_employee.company_id
    )
    if q is not None and q.strip():
        escaped = _escape_like(q.strip())
        statement = statement.where(
            col(CompanyLogo.description).ilike(f"%{escaped}%", escape="\\")
        )

    logos = session.exec(statement.order_by(col(CompanyLogo.created_at).asc())).all()
    return [EmployeeLogoResponse.model_validate(logo) for logo in logos]


@router.get(
    "/context",
    response_model=EmployeeContextResponse,
    status_code=status.HTTP_200_OK,
)
def get_employee_context(
    current_employee: CurrentEmployee,
    session: DbSession,
) -> EmployeeContextResponse:
    company = session.get(CompanyAccount, current_employee.company_id)
    if company is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company not found",
        )

    brand = session.get(CompanyBrand, current_employee.company_id)
    logos = session.exec(
        select(CompanyLogo)
        .where(CompanyLogo.company_id == current_employee.company_id)
        .order_by(col(CompanyLogo.created_at).asc())
    ).all()

    return EmployeeContextResponse(
        company_username=company.username,
        brand=EmployeeContextBrand.model_validate(brand) if brand is not None else None,
        logos=[EmployeeLogoResponse.model_validate(logo) for logo in logos],
    )


@router.post(
    "/requests",
    response_model=EmployeeChangeRequestResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_brand_change_request(
    payload: ChangeRequestCreateRequest,
    current_employee: CurrentEmployee,
    session: DbSession,
) -> EmployeeChangeRequestResponse:
    change_req = BrandChangeRequest(
        company_id=current_employee.company_id,
        employee_id=current_employee.id,
        label=payload.label,
        new_value=payload.new_value,
    )
    session.add(change_req)
    session.commit()
    session.refresh(change_req)
    return EmployeeChangeRequestResponse.model_validate(change_req)


@router.get(
    "/requests",
    response_model=list[EmployeeChangeRequestResponse],
    status_code=status.HTTP_200_OK,
)
def list_own_brand_change_requests(
    current_employee: CurrentEmployee,
    session: DbSession,
) -> list[EmployeeChangeRequestResponse]:
    requests = session.exec(
        select(BrandChangeRequest)
        .where(
            BrandChangeRequest.company_id == current_employee.company_id,
            BrandChangeRequest.employee_id == current_employee.id,
        )
        .order_by(col(BrandChangeRequest.created_at).asc())
    ).all()
    return [EmployeeChangeRequestResponse.model_validate(req) for req in requests]
