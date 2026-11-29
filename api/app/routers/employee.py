from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import or_
from sqlmodel import col, select

from app.auth import CurrentEmployee, DbSession
from app.draft_claim import asset_to_response, build_brand_bundle
from app.models import BrandAsset, BrandChangeRequest, CompanyAccount
from app.schemas import (
    BrandAssetResponse,
    BrandBundleResponse,
    ChangeRequestCreateRequest,
    EmployeeChangeRequestResponse,
    EmployeeContextResponse,
)

router = APIRouter(prefix="/api/v1/employee", tags=["Employee Data"])


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get(
    "/brand",
    response_model=BrandBundleResponse,
    status_code=status.HTTP_200_OK,
)
def get_employee_brand(
    current_employee: CurrentEmployee,
    session: DbSession,
    category: str | None = Query(
        default=None,
        description="Optional category filter (e.g. identity, voice, colors, typography)",
    ),
) -> BrandBundleResponse:
    bundle = build_brand_bundle(session, current_employee.company_id, category_filter=category)
    if bundle.profile is None and not bundle.blocks:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Brand profile not found",
        )
    return bundle


@router.get(
    "/assets",
    response_model=list[BrandAssetResponse],
    status_code=status.HTTP_200_OK,
)
def get_employee_assets(
    current_employee: CurrentEmployee,
    session: DbSession,
    q: str | None = Query(
        default=None,
        description="Optional case-insensitive search filter on asset title or description",
    ),
    kind: str | None = Query(
        default=None,
        description="Optional asset kind filter (logo, icon, image, pdf, document, url)",
    ),
) -> list[BrandAssetResponse]:
    statement = select(BrandAsset).where(
        BrandAsset.company_id == current_employee.company_id
    )
    if kind is not None and kind.strip():
        statement = statement.where(BrandAsset.kind == kind.strip().lower())
    if q is not None and q.strip():
        escaped = _escape_like(q.strip())
        pattern = f"%{escaped}%"
        statement = statement.where(
            or_(
                col(BrandAsset.title).ilike(pattern, escape="\\"),
                col(BrandAsset.description).ilike(pattern, escape="\\"),
            )
        )

    assets = session.exec(statement.order_by(col(BrandAsset.created_at).desc())).all()
    return [asset_to_response(asset) for asset in assets]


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

    bundle = build_brand_bundle(session, current_employee.company_id)
    assets = session.exec(
        select(BrandAsset)
        .where(BrandAsset.company_id == current_employee.company_id)
        .order_by(col(BrandAsset.created_at).desc())
    ).all()

    return EmployeeContextResponse(
        company_username=company.username,
        profile=bundle.profile,
        blocks=bundle.blocks,
        missing_recommended=bundle.missing_recommended,
        assets=[asset_to_response(asset) for asset in assets],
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
        action=payload.action,
        target_scope=payload.target_scope,
        category=payload.category,
        key=payload.key,
        label=payload.label,
        value_type=payload.value_type,
        proposed_value=payload.proposed_value,
        reason=payload.reason,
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
