import json
import re
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, status
from sqlmodel import col, select

from app.auth import CurrentEmployee, DbSession
from app.brandpipe.verifier import verify_brand_output
from app.config import get_settings
from app.models import BrandChangeRequest, CompanyAccount, CompanyBrand, CompanyLogo
from app.schemas import (
    ChangeRequestCreateRequest,
    EmployeeBrandResponse,
    EmployeeChangeRequestResponse,
    EmployeeContextBrand,
    EmployeeContextResponse,
    EmployeeLogoResponse,
    EmployeeVerifyRequest,
    EmployeeVerifyResponse,
)

router = APIRouter(prefix="/api/v1/employee", tags=["Employee Data"])


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _compile_playbook(
    brand: CompanyBrand | None,
    task_type: str,
    mode: Literal["80_guardrail", "20_creative"],
) -> dict[str, Any]:
    if brand is None:
        return {
            "mode": mode,
            "task_type": task_type,
            "creative_latitude": "strict" if mode == "80_guardrail" else "exploratory",
            "locked_tokens": {},
            "do_rules": [],
            "dont_rules": [],
            "exemplars": [],
            "escalation_policy": {
                "human_review_required_by_default": mode == "20_creative",
                "delta_e_max": 12.0 if mode == "80_guardrail" else 28.0,
                "wcag_min_contrast": 4.5,
            },
        }

    dims = json.loads(brand.dimensions or "{}")
    brand_dna = json.loads(brand.brand_dna_json) if (brand.brand_dna_json or "").strip() else {}

    do_rules: list[str] = []
    dont_rules: list[str] = []

    for rule in brand_dna.get("messaging_rules") or []:
        if isinstance(rule, str) and rule.strip():
            do_rules.append(rule.strip())

    dos_and_donts = str(dims.get("dos_and_donts", "") or "")
    for seg in re.split(r"[|;\n]+", dos_and_donts):
        cleaned = seg.strip()
        if not cleaned:
            continue
        low = cleaned.lower()
        if any(tok in low for tok in ("don't", "dont", "never", "avoid", "no ")):
            dont_rules.append(re.sub(r"^(?:don't|dont)\s*:?\s*", "", cleaned, flags=re.IGNORECASE))
        else:
            val = re.sub(r"^do\s*:?\s*", "", cleaned, flags=re.IGNORECASE)
            if val and val not in do_rules:
                do_rules.append(val)

    raw_exemplars = list(brand_dna.get("exemplars") or [])
    task_matched = [ex for ex in raw_exemplars if isinstance(ex, dict) and ex.get("task_type") == task_type]
    fallback_ex = [ex for ex in raw_exemplars if isinstance(ex, dict) and ex.get("task_type") != task_type]
    exemplars = (task_matched + fallback_ex)[:2]

    palette = brand_dna.get("palette") or {
        "primary": brand.primary_color,
        "secondary": brand.secondary_color,
    }

    return {
        "mode": mode,
        "task_type": task_type,
        "creative_latitude": (
            "strict_guardrail" if mode == "80_guardrail" else "controlled_exploration"
        ),
        "guidance": (
            "Follow locked colors, typography, and verified proof points strictly (ΔE <= 12)."
            if mode == "80_guardrail"
            else "Controlled creative exploration permitted (ΔE <= 28); outputs require human review and strong wins can be proposed via propose_brand_change(label='exemplar')."
        ),
        "locked_tokens": {
            "name": brand.name,
            "font": brand.font,
            "primary_color": brand.primary_color,
            "secondary_color": brand.secondary_color,
            "palette": palette,
            "font_pairing_id": brand_dna.get("font_pairing_id"),
            "svg_motif": brand_dna.get("svg_motif"),
            "tone_tags": brand_dna.get("tone_tags") or [],
        },
        "do_rules": do_rules,
        "dont_rules": dont_rules,
        "exemplars": exemplars,
        "escalation_policy": {
            "human_review_required_by_default": mode == "20_creative",
            "delta_e_max": 12.0 if mode == "80_guardrail" else 28.0,
            "wcag_min_contrast": 4.5,
            "verify_tool": "verify_brand_output",
        },
    }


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
    task_type: str = Query(default="general"),
    mode: Literal["80_guardrail", "20_creative"] = Query(default="80_guardrail"),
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

    playbook = _compile_playbook(brand, task_type=task_type, mode=mode)

    return EmployeeContextResponse(
        company_username=company.username,
        brand=EmployeeContextBrand.model_validate(brand) if brand is not None else None,
        logos=[EmployeeLogoResponse.model_validate(logo) for logo in logos],
        playbook=playbook,
    )


@router.post(
    "/verify",
    response_model=EmployeeVerifyResponse,
    status_code=status.HTTP_200_OK,
)
def verify_employee_output(
    payload: EmployeeVerifyRequest,
    current_employee: CurrentEmployee,
    session: DbSession,
) -> EmployeeVerifyResponse:
    brand = session.get(CompanyBrand, current_employee.company_id)
    if brand is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Brand configuration not found",
        )

    settings = get_settings()
    result = verify_brand_output(
        content=payload.content,
        task_type=payload.task_type,
        mode=payload.mode,
        brand_record=brand,
        gemini_api_key=settings.gemini_api_key,
    )
    return EmployeeVerifyResponse(**result)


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
