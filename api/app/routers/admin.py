from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile, status
from sqlmodel import col, select

from app.auth import CurrentCompany, DbSession, generate_employee_token
from app.brand_catalog import ALLOWED_ASSET_KINDS, PROFILE_MUTABLE_FIELDS
from app.config import get_settings
from app.draft_claim import (
    asset_to_response,
    build_brand_bundle,
    sanitize_filename,
    upsert_brand_block,
)
from app.models import (
    BrandAsset,
    BrandBlock,
    BrandChangeRequest,
    BrandProfile,
    Employee,
    utc_now,
)
from app.onboarding import build_employee_onboarding
from app.schemas import (
    AdminChangeRequestResponse,
    AssetUrlCreateRequest,
    BrandAssetResponse,
    BrandBlockPatchRequest,
    BrandBlockUpsertRequest,
    BrandBundleResponse,
    BrandProfilePatchRequest,
    BrandProfileUpsertRequest,
    EmployeeCreatedResponse,
    EmployeeCreateRequest,
    EmployeeListItemResponse,
)

router = APIRouter(prefix="/api/v1/admin", tags=["Admin Management"])

MAX_ASSET_UPLOAD_BYTES = 20 * 1024 * 1024


# --- Flexible Brand Profile & Blocks ---


@router.get(
    "/brand",
    response_model=BrandBundleResponse,
    status_code=status.HTTP_200_OK,
)
def get_brand_bundle(
    current_company: CurrentCompany,
    session: DbSession,
) -> BrandBundleResponse:
    return build_brand_bundle(session, current_company.id)


@router.put(
    "/brand/profile",
    response_model=BrandBundleResponse,
    status_code=status.HTTP_200_OK,
)
def upsert_brand_profile(
    payload: BrandProfileUpsertRequest,
    current_company: CurrentCompany,
    session: DbSession,
) -> BrandBundleResponse:
    now = utc_now()
    profile = session.get(BrandProfile, current_company.id)
    if profile is None:
        profile = BrandProfile(
            company_id=current_company.id,
            display_name=payload.display_name,
            brand_stage=payload.brand_stage,
            website_url=payload.website_url,
            primary_color=payload.primary_color,
            secondary_color=payload.secondary_color,
            main_font=payload.main_font,
            tagline=payload.tagline,
            ai_summary_markdown=payload.ai_summary_markdown,
            updated_at=now,
        )
    else:
        profile.display_name = payload.display_name
        profile.brand_stage = payload.brand_stage
        profile.website_url = payload.website_url
        profile.primary_color = payload.primary_color
        profile.secondary_color = payload.secondary_color
        profile.main_font = payload.main_font
        profile.tagline = payload.tagline
        profile.ai_summary_markdown = payload.ai_summary_markdown
        profile.updated_at = now

    session.add(profile)
    session.commit()
    return build_brand_bundle(session, current_company.id)


@router.patch(
    "/brand/profile",
    response_model=BrandBundleResponse,
    status_code=status.HTTP_200_OK,
)
def patch_brand_profile(
    payload: BrandProfilePatchRequest,
    current_company: CurrentCompany,
    session: DbSession,
) -> BrandBundleResponse:
    profile = session.get(BrandProfile, current_company.id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Brand profile not found. Create it first with PUT /api/v1/admin/brand/profile",
        )

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(profile, field, value)
    profile.updated_at = utc_now()

    session.add(profile)
    session.commit()
    return build_brand_bundle(session, current_company.id)


@router.post(
    "/brand/blocks",
    response_model=BrandBundleResponse,
    status_code=status.HTTP_200_OK,
)
def upsert_admin_brand_block(
    payload: BrandBlockUpsertRequest,
    current_company: CurrentCompany,
    session: DbSession,
) -> BrandBundleResponse:
    if session.get(BrandProfile, current_company.id) is None:
        session.add(
            BrandProfile(
                company_id=current_company.id,
                display_name=current_company.username,
                updated_at=utc_now(),
            )
        )
    upsert_brand_block(
        session,
        current_company.id,
        category=payload.category,
        key=payload.key,
        label=payload.label,
        value_type=payload.value_type,
        value=payload.value,
        source="manual",
        sort_order=payload.sort_order,
    )
    session.commit()
    return build_brand_bundle(session, current_company.id)


@router.patch(
    "/brand/blocks/{block_id}",
    response_model=BrandBundleResponse,
    status_code=status.HTTP_200_OK,
)
def patch_admin_brand_block(
    block_id: UUID,
    payload: BrandBlockPatchRequest,
    current_company: CurrentCompany,
    session: DbSession,
) -> BrandBundleResponse:
    block = session.exec(
        select(BrandBlock).where(
            BrandBlock.id == block_id,
            BrandBlock.company_id == current_company.id,
        )
    ).first()
    if block is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Brand block not found",
        )

    updates = payload.model_dump(exclude_unset=True)
    if "category" in updates:
        block.category = updates["category"]
    if "label" in updates:
        block.label = updates["label"]
    if "value_type" in updates:
        block.value_type = updates["value_type"]
    if "value" in updates:
        block.value_json = updates["value"]
    if "sort_order" in updates:
        block.sort_order = updates["sort_order"]
    block.source = "manual"
    block.updated_at = utc_now()

    upsert_brand_block(
        session,
        current_company.id,
        category=block.category,
        key=block.key,
        label=block.label,
        value_type=block.value_type,
        value=block.value_json,
        source=block.source,
        sort_order=block.sort_order,
    )
    session.commit()
    return build_brand_bundle(session, current_company.id)


@router.delete(
    "/brand/blocks/{block_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_admin_brand_block(
    block_id: UUID,
    current_company: CurrentCompany,
    session: DbSession,
) -> Response:
    block = session.exec(
        select(BrandBlock).where(
            BrandBlock.id == block_id,
            BrandBlock.company_id == current_company.id,
        )
    ).first()
    if block is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Brand block not found",
        )

    session.delete(block)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Brand Assets (Uploaded Files & External URLs) ---


@router.get(
    "/assets",
    response_model=list[BrandAssetResponse],
    status_code=status.HTTP_200_OK,
)
def list_admin_assets(
    current_company: CurrentCompany,
    session: DbSession,
) -> list[BrandAssetResponse]:
    assets = session.exec(
        select(BrandAsset)
        .where(BrandAsset.company_id == current_company.id)
        .order_by(col(BrandAsset.created_at).desc())
    ).all()
    return [asset_to_response(asset) for asset in assets]


@router.post(
    "/assets/upload",
    response_model=BrandAssetResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_brand_asset(
    current_company: CurrentCompany,
    session: DbSession,
    file: Annotated[UploadFile, File()],
    kind: Annotated[str, Form()] = "image",
    title: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
) -> BrandAssetResponse:
    norm_kind = kind.strip().lower()
    if norm_kind not in ALLOWED_ASSET_KINDS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"kind must be one of {', '.join(ALLOWED_ASSET_KINDS)}",
        )

    try:
        data = await file.read()
    finally:
        await file.close()

    if not data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file cannot be empty",
        )
    if len(data) > MAX_ASSET_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Uploaded file exceeds the 20 MB limit",
        )

    orig_name = (file.filename or "asset").strip()
    resolved_title = title.strip() or orig_name
    mime_type = (file.content_type or "application/octet-stream").split(";")[0].strip().lower()[:120]

    asset_id = uuid4()
    upload_root = Path(get_settings().upload_dir)
    company_dir = upload_root / str(current_company.id)
    company_dir.mkdir(parents=True, exist_ok=True)
    rel_path = f"{current_company.id}/{asset_id}_{sanitize_filename(orig_name)}"
    (upload_root / rel_path).write_bytes(data)

    asset = BrandAsset(
        id=asset_id,
        company_id=current_company.id,
        kind=norm_kind,
        title=resolved_title[:255],
        description=description.strip()[:500],
        mime_type=mime_type,
        size_bytes=len(data),
        storage_path=rel_path,
    )
    session.add(asset)
    session.commit()
    session.refresh(asset)
    return asset_to_response(asset)


@router.post(
    "/assets/url",
    response_model=BrandAssetResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_brand_asset_url(
    payload: AssetUrlCreateRequest,
    current_company: CurrentCompany,
    session: DbSession,
) -> BrandAssetResponse:
    asset = BrandAsset(
        company_id=current_company.id,
        kind=payload.kind,
        title=payload.title,
        description=payload.description,
        mime_type="text/url",
        size_bytes=0,
        external_url=payload.url,
    )
    session.add(asset)
    session.commit()
    session.refresh(asset)
    return asset_to_response(asset)


@router.delete(
    "/assets/{asset_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_brand_asset(
    asset_id: UUID,
    current_company: CurrentCompany,
    session: DbSession,
) -> Response:
    asset = session.exec(
        select(BrandAsset).where(
            BrandAsset.id == asset_id,
            BrandAsset.company_id == current_company.id,
        )
    ).first()
    if asset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Asset not found",
        )

    storage_rel = asset.storage_path
    session.delete(asset)
    session.commit()

    if storage_rel:
        upload_root = Path(get_settings().upload_dir).resolve()
        target = (upload_root / storage_rel).resolve()
        if target.is_relative_to(upload_root):
            target.unlink(missing_ok=True)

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


# --- Dynamic Brand Change Request Review ---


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
            action=change_req.action,
            target_scope=change_req.target_scope,
            category=change_req.category,
            key=change_req.key,
            label=change_req.label,
            value_type=change_req.value_type,
            proposed_value=change_req.proposed_value,
            reason=change_req.reason,
            created_at=change_req.created_at,
        )
        for change_req, employee_name in rows
    ]


@router.post(
    "/requests/{request_id}/approve",
    response_model=BrandBundleResponse,
    status_code=status.HTTP_200_OK,
)
def approve_change_request(
    request_id: UUID,
    current_company: CurrentCompany,
    session: DbSession,
) -> BrandBundleResponse:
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

    if change_req.target_scope == "profile":
        if change_req.key not in PROFILE_MUTABLE_FIELDS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported profile field key: {change_req.key}",
            )
        profile = session.get(BrandProfile, current_company.id)
        if profile is None:
            profile = BrandProfile(
                company_id=current_company.id,
                display_name=current_company.username,
            )
        val = change_req.proposed_value
        setattr(profile, change_req.key, None if (change_req.key == "website_url" and not val) else str(val or "").strip())
        profile.updated_at = utc_now()
        session.add(profile)
    else:
        if change_req.action == "delete":
            target_block = session.exec(
                select(BrandBlock).where(
                    BrandBlock.company_id == current_company.id,
                    BrandBlock.category == change_req.category,
                    BrandBlock.key == change_req.key,
                )
            ).first()
            if target_block is not None:
                session.delete(target_block)
        else:
            if session.get(BrandProfile, current_company.id) is None:
                session.add(
                    BrandProfile(
                        company_id=current_company.id,
                        display_name=current_company.username,
                        updated_at=utc_now(),
                    )
                )
            upsert_brand_block(
                session,
                current_company.id,
                category=change_req.category,
                key=change_req.key,
                label=change_req.label,
                value_type=change_req.value_type,
                value=change_req.proposed_value,
                source="employee_request",
            )

    session.delete(change_req)
    session.commit()
    return build_brand_bundle(session, current_company.id)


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
