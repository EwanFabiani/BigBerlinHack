import ipaddress
import json
import logging
import re
import socket
from collections import Counter
from typing import Annotated, Any
from urllib.parse import urlparse
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from sqlmodel import col, select

from app.auth import CurrentCompany, DbSession, generate_employee_token, verify_step_up_token
from app.brandpipe.config import Settings as BrandpipeSettings
from app.brandpipe.pipeline import (
    load_catalog,
    render_state_board,
    rerun_with_overrides,
    run_first_pass,
    update_slider,
)
from app.brandpipe.schemas import BrandAnchorSet, BrandExemplar, CompanyProfile, DeviationReport
from app.brandpipe.sorter import sort_brand_candidates
from app.brandpipe.stage3_deviation import update_slider_score
from app.brandpipe.stage4_render import render_brand_board_html, resolve_active_dna
from app.config import get_settings
from app.models import (
    BrandChangeRequest,
    CompanyBrand,
    CompanyLogo,
    CompanyPassword,
    Employee,
    utc_now,
)
from app.onboarding import build_employee_onboarding
from app.schemas import (
    ALLOWED_CHANGE_LABELS,
    BRAND_FIELD_MAX_LENGTHS,
    DIMENSION_KEYS,
    AdminBrandResponse,
    AdminChangeRequestResponse,
    AdminLogoResponse,
    BrandCrawlRequest,
    BrandCrawlResponse,
    BrandImportRequest,
    BrandOnboardRequest,
    BrandOnboardResponse,
    BrandPatchRequest,
    BrandSliderRequest,
    BrandSliderResponse,
    BrandUpsertRequest,
    DimensionUpdateRequest,
    DimensionUpdateResponse,
    EmployeeCreatedResponse,
    EmployeeCreateRequest,
    EmployeeListItemResponse,
    LogoCreateRequest,
)

router = APIRouter(prefix="/api/v1/admin", tags=["Admin Management"])

_HEX_RE = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_META_DESC_RE = re.compile(
    r'<meta[^>]+(?:name=["\']description["\']|property=["\']og:description["\'])[^>]+content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)
_FONT_FAMILY_RE = re.compile(r"font-family\s*:\s*([^;}\n]+)", re.IGNORECASE)
_IMG_LOGO_RE = re.compile(r'<img[^>]+src=["\']([^"\']+)["\'][^>]*>', re.IGNORECASE)
_STYLE_PAIR_RE = re.compile(
    r"(?:style\s*=\s*[\"']([^\"']+)[\"']|\{([^}]+)\})",
    re.IGNORECASE,
)
_FG_HEX_RE = re.compile(r"(?<![a-zA-Z-])color\s*:\s*(#[0-9a-fA-F]{3,6})\b", re.IGNORECASE)
_BG_HEX_RE = re.compile(r"background(?:-color)?\s*:\s*(#[0-9a-fA-F]{3,6})\b", re.IGNORECASE)
_HEADING_TEXT_RE = re.compile(r"<h[12][^>]*>(.*?)</h[12]>", re.IGNORECASE | re.DOTALL)


def get_crawl_transport() -> httpx.AsyncBaseTransport | None:
    """Dependency hook allowing tests to inject a mock httpx transport for /brand/crawl."""
    return None


def _is_forbidden_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_reserved
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
    )


def _validate_crawl_url(raw_url: str) -> str:
    cleaned = raw_url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or not parsed.hostname:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="URL must be a valid http or https URL",
        )

    host = parsed.hostname.strip().lower()
    if host in ("localhost", "localhost.localdomain") or host.endswith((".local", ".internal")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Crawling internal or localhost addresses is forbidden",
        )

    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        if _is_forbidden_ip(ip_obj):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Crawling private or loopback IP addresses is forbidden",
            )
        return cleaned

    try:
        addr_infos = socket.getaddrinfo(host, None)
        for info in addr_infos:
            resolved_ip_str = info[4][0]
            try:
                resolved_ip = ipaddress.ip_address(resolved_ip_str.split("%")[0])
                if _is_forbidden_ip(resolved_ip):
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Crawling private or loopback network targets is forbidden",
                    )
            except ValueError:
                continue
    except socket.gaierror:
        # Allow httpx / injected test transport to handle resolution errors cleanly.
        pass

    return cleaned


def _normalize_hex(hx: str) -> str:
    cleaned = hx.strip().upper()
    if len(cleaned) == 4:
        return f"#{cleaned[1]*2}{cleaned[2]*2}{cleaned[3]*2}"
    return cleaned


def _extract_refusals_from_brand(brand: CompanyBrand) -> list[str]:
    refusals: list[str] = []
    dims = json.loads(brand.dimensions or "{}")
    dos_donts = str(dims.get("dos_and_donts", "") or "")
    for part in re.split(r"[|\n;]+", dos_donts):
        low = part.lower()
        if any(tok in low for tok in ("don't", "dont", "never", "avoid", "no ")):
            cleaned = re.sub(r"^(?:don't|dont|do not)\s*:?\s*", "", part.strip(), flags=re.IGNORECASE)
            if cleaned:
                refusals.append(cleaned)
    return refusals


def _font_display_from_dna(font_pairing_id: str, bp_settings: BrandpipeSettings) -> str:
    catalog = load_catalog(bp_settings.data_dir)
    for fp in catalog.font_pairings:
        if fp.id == font_pairing_id:
            return f"{fp.heading_font}, {fp.body_font}"
    return f"{catalog.font_pairings[0].heading_font}, {catalog.font_pairings[0].body_font}"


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


@router.post(
    "/brand/onboard",
    response_model=BrandOnboardResponse,
    status_code=status.HTTP_200_OK,
)
def onboard_brand(
    payload: BrandOnboardRequest,
    current_company: CurrentCompany,
    session: DbSession,
) -> BrandOnboardResponse:
    if not payload.fixture_id and not payload.raw_text.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide either fixture_id or non-empty raw_text.",
        )

    app_settings = get_settings()
    bp_settings = BrandpipeSettings(gemini_api_key=app_settings.gemini_api_key)

    try:
        state = run_first_pass(
            raw_text=payload.raw_text,
            settings=bp_settings,
            fixture_id=payload.fixture_id,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    overrides: dict[str, str] = {}
    if payload.working_name and payload.working_name.strip():
        overrides["working_name"] = payload.working_name.strip()
    if payload.sector_override and payload.sector_override.strip():
        overrides["inferred_sector"] = payload.sector_override.strip()
    if overrides:
        state = rerun_with_overrides(state, overrides, settings=bp_settings)

    if payload.slider_value is not None:
        state = update_slider(state, payload.slider_value)

    candidates: list[dict[str, Any]] = [
        {"kind": "belief", "value": b.claim, "source": b.source_ref}
        for b in state.profile.operational_beliefs
    ]
    for role, hx in (
        ("primary", state.active_dna.palette.primary),
        ("secondary", state.active_dna.palette.secondary),
        ("accent", state.active_dna.palette.accent),
    ):
        candidates.append(
            {
                "kind": "color",
                "value": hx,
                "occurrences": 2,
                "contrast_ratio": state.active_dna.palette.wcag_contrast_ratio,
                "source": f"palette.{role}",
            }
        )

    sort_res = sort_brand_candidates(
        candidates,
        non_negotiable_refusals=state.profile.non_negotiable_refusals,
    )
    board_html = render_state_board(state, settings=bp_settings)

    brand_record: CompanyBrand | None = None
    if payload.publish:
        font_str = _font_display_from_dna(state.active_dna.font_pairing_id, bp_settings)
        values_str = "; ".join(b.claim for b in state.active_dna.belief_pillars)
        claims_str = "; ".join(
            f'{b.claim} ("{b.verbatim_quote}")' for b in state.active_dna.belief_pillars
        )
        dos_part = "; ".join(state.active_dna.messaging_rules)
        donts_part = "; ".join(state.profile.non_negotiable_refusals)
        dos_and_donts = f"Do: {dos_part}" + (f" | Don't: {donts_part}" if donts_part else "")

        anchors_payload = json.dumps(
            {
                "anchors": state.anchors.model_dump(mode="json"),
                "scores": state.scores.model_dump(mode="json"),
                "profile": state.profile.model_dump(mode="json"),
            },
            ensure_ascii=False,
        )
        dna_json = state.active_dna.model_dump_json()

        brand_record = session.get(CompanyBrand, current_company.id)
        if brand_record is None:
            brand_record = CompanyBrand(
                company_id=current_company.id,
                name=state.active_dna.brand_name,
                font=font_str,
                primary_color=state.active_dna.palette.primary,
                secondary_color=state.active_dna.palette.secondary,
                story=state.active_dna.positioning_statement,
                target_customers=state.profile.target_group,
                values=values_str,
            )
        else:
            brand_record.name = state.active_dna.brand_name
            brand_record.font = font_str
            brand_record.primary_color = state.active_dna.palette.primary
            brand_record.secondary_color = state.active_dna.palette.secondary
            brand_record.story = state.active_dna.positioning_statement
            brand_record.target_customers = state.profile.target_group
            brand_record.values = values_str
            brand_record.version = (brand_record.version or 1) + 1

        dims = json.loads(brand_record.dimensions or "{}")
        dims.update(
            {
                "positioning": state.active_dna.positioning_statement,
                "tone_of_voice": ", ".join(state.active_dna.tone_tags),
                "messaging_pillars": "; ".join(state.active_dna.messaging_rules),
                "claims_and_facts": claims_str,
                "dos_and_donts": dos_and_donts,
            }
        )
        brand_record.dimensions = json.dumps(dims, ensure_ascii=False)
        brand_record.brand_dna_json = dna_json
        brand_record.anchors_json = anchors_payload
        brand_record.updated_at = utc_now()
        session.add(brand_record)
        session.commit()
        session.refresh(brand_record)

    return BrandOnboardResponse(
        run_id=state.run_id,
        profile=state.profile.model_dump(mode="json"),
        brand_dna=state.active_dna.model_dump(mode="json"),
        scores=state.scores.model_dump(mode="json"),
        quarantined_items=sort_res["quarantined"],
        board_html=board_html,
        saved=payload.publish,
        brand=AdminBrandResponse.model_validate(brand_record) if brand_record is not None else None,
    )


@router.post(
    "/brand/slider",
    response_model=BrandSliderResponse,
    status_code=status.HTTP_200_OK,
)
def adjust_brand_slider(
    payload: BrandSliderRequest,
    current_company: CurrentCompany,
    session: DbSession,
) -> BrandSliderResponse:
    brand = session.get(CompanyBrand, current_company.id)
    if brand is None or not (brand.anchors_json or "").strip():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Brand anchors not found. Run POST /api/v1/admin/brand/onboard first.",
        )

    stored = json.loads(brand.anchors_json)
    anchors = BrandAnchorSet.model_validate(stored["anchors"])
    scores = DeviationReport.model_validate(stored["scores"])
    refusals: list[str] = []
    if isinstance(stored.get("profile"), dict):
        refusals = CompanyProfile.model_validate(stored["profile"]).non_negotiable_refusals

    updated_scores = update_slider_score(scores, payload.slider_value)
    active_dna = resolve_active_dna(
        anchors,
        payload.slider_value,
        non_negotiable_refusals=refusals,
    )

    # Preserve custom exemplars if any were previously approved
    if (brand.brand_dna_json or "").strip():
        try:
            prev_dna = json.loads(brand.brand_dna_json)
            prev_exemplars = prev_dna.get("exemplars")
            if isinstance(prev_exemplars, list) and prev_exemplars:
                validated = [BrandExemplar.model_validate(ex) for ex in prev_exemplars[:2]]
                active_dna = active_dna.model_copy(update={"exemplars": validated})
        except (ValueError, TypeError):
            pass

    bp_settings = BrandpipeSettings()
    catalog = load_catalog(bp_settings.data_dir)
    board_html = render_brand_board_html(dna=active_dna, scores=updated_scores, catalog=catalog)

    if payload.publish:
        brand.name = active_dna.brand_name
        brand.font = _font_display_from_dna(active_dna.font_pairing_id, bp_settings)
        brand.primary_color = active_dna.palette.primary
        brand.secondary_color = active_dna.palette.secondary
        brand.story = active_dna.positioning_statement
        brand.brand_dna_json = active_dna.model_dump_json()
        stored["scores"] = updated_scores.model_dump(mode="json")
        brand.anchors_json = json.dumps(stored, ensure_ascii=False)
        brand.version = (brand.version or 1) + 1
        brand.updated_at = utc_now()
        session.add(brand)
        session.commit()
        session.refresh(brand)

    return BrandSliderResponse(
        brand_dna=active_dna.model_dump(mode="json"),
        scores=updated_scores.model_dump(mode="json"),
        board_html=board_html,
        version=brand.version,
    )


@router.post(
    "/brand/crawl",
    response_model=BrandCrawlResponse,
    status_code=status.HTTP_200_OK,
)
async def crawl_brand_url(
    payload: BrandCrawlRequest,
    current_company: CurrentCompany,
    session: DbSession,
    transport: Annotated[httpx.AsyncBaseTransport | None, Depends(get_crawl_transport)],
) -> BrandCrawlResponse:
    safe_url = _validate_crawl_url(payload.url)

    try:
        async with httpx.AsyncClient(
            transport=transport,
            follow_redirects=False,
            timeout=10.0,
        ) as client:
            resp = await client.get(safe_url, headers={"User-Agent": "BrandHomeCrawler/1.0"})
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to fetch target URL: {exc}",
        ) from exc

    if resp.status_code >= 400:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Target URL returned HTTP {resp.status_code}",
        )

    html = resp.text or ""
    title_match = _TITLE_RE.search(html)
    title = re.sub(r"\s+", " ", title_match.group(1)).strip() if title_match else ""

    desc_match = _META_DESC_RE.search(html)
    description = re.sub(r"\s+", " ", desc_match.group(1)).strip() if desc_match else ""

    color_counts = Counter(_normalize_hex(hx) for hx in _HEX_RE.findall(html))

    # Detect explicit fg/bg CSS pairs to compute contrast_ratio when both appear in same rule
    low_contrast_by_hex: dict[str, float] = {}
    from coloraide import Color

    for m in _STYLE_PAIR_RE.finditer(html):
        block = m.group(1) or m.group(2) or ""
        fgs = [_normalize_hex(c) for c in _FG_HEX_RE.findall(block)]
        bgs = [_normalize_hex(c) for c in _BG_HEX_RE.findall(block)]
        for fg in fgs:
            for bg in bgs:
                try:
                    ratio = float(Color(fg).contrast(Color(bg), method="wcag21"))
                    if fg not in low_contrast_by_hex or ratio < low_contrast_by_hex[fg]:
                        low_contrast_by_hex[fg] = round(ratio, 2)
                except Exception as exc:  # noqa: BLE001
                    logging.getLogger(__name__).debug("Skipping invalid crawled color pair: %s", exc)

    candidates: list[dict[str, Any]] = []
    for hx, count in color_counts.most_common():
        item: dict[str, Any] = {
            "kind": "color",
            "value": hx,
            "occurrences": count,
            "source": safe_url,
        }
        if hx in low_contrast_by_hex:
            item["contrast_ratio"] = low_contrast_by_hex[hx]
        candidates.append(item)

    fonts: list[str] = []
    for raw_decl in _FONT_FAMILY_RE.findall(html):
        first_font = raw_decl.split(",")[0].strip().strip("\"'")
        if first_font and first_font not in fonts:
            fonts.append(first_font)

    logos: list[str] = []
    for src in _IMG_LOGO_RE.findall(html):
        if ("logo" in src.lower() or len(logos) < 3) and src not in logos:
            logos.append(src)

    if description:
        candidates.append({"kind": "copy", "value": description, "source": "meta_description"})
    for heading_html in _HEADING_TEXT_RE.findall(html):
        heading_text = re.sub(r"<[^>]+>", " ", heading_html)
        heading_text = re.sub(r"\s+", " ", heading_text).strip()
        if heading_text:
            candidates.append({"kind": "copy", "value": heading_text, "source": "heading"})

    tavily_results: list[dict[str, Any]] = []
    app_settings = get_settings()
    if app_settings.tavily_api_key.strip() and title:
        try:
            async with httpx.AsyncClient(transport=transport, timeout=8.0) as t_client:
                t_resp = await t_client.post(
                    "https://api.tavily.com/search",
                    json={
                        "api_key": app_settings.tavily_api_key.strip(),
                        "query": title,
                        "max_results": 3,
                    },
                )
                if t_resp.status_code == 200:
                    for res in t_resp.json().get("results", []):
                        snippet = str(res.get("content", "") or "").strip()
                        if snippet:
                            tavily_results.append(
                                {"title": res.get("title", ""), "url": res.get("url", "")}
                            )
                            candidates.append(
                                {"kind": "copy", "value": snippet[:240], "source": "tavily"}
                            )
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).warning("Tavily enrichment skipped: %s", exc)

    existing_brand = session.get(CompanyBrand, current_company.id)
    refusals = _extract_refusals_from_brand(existing_brand) if existing_brand else []
    sorted_res = sort_brand_candidates(candidates, non_negotiable_refusals=refusals)

    accepted_colors = [
        item["value"] for item in sorted_res["accepted"] if item.get("kind") == "color"
    ]
    brand_response: AdminBrandResponse | None = None
    if payload.publish:
        primary_col = accepted_colors[0] if accepted_colors else "#111827"
        secondary_col = (
            accepted_colors[1]
            if len(accepted_colors) > 1
            else (existing_brand.secondary_color if existing_brand else "#2563EB")
        )
        font_val = fonts[0] if fonts else (existing_brand.font if existing_brand else "Inter")
        name_val = title or (existing_brand.name if existing_brand else current_company.username)

        if existing_brand is None:
            existing_brand = CompanyBrand(
                company_id=current_company.id,
                name=name_val[:255],
                font=font_val[:120],
                primary_color=primary_col[:32],
                secondary_color=secondary_col[:32],
                story=description,
            )
        else:
            if title:
                existing_brand.name = title[:255]
            if fonts:
                existing_brand.font = font_val[:120]
            if accepted_colors:
                existing_brand.primary_color = primary_col[:32]
                if len(accepted_colors) > 1:
                    existing_brand.secondary_color = secondary_col[:32]
            if description and not existing_brand.story:
                existing_brand.story = description
            existing_brand.version = (existing_brand.version or 1) + 1
        existing_brand.updated_at = utc_now()
        session.add(existing_brand)
        session.commit()
        session.refresh(existing_brand)
        brand_response = AdminBrandResponse.model_validate(existing_brand)

    return BrandCrawlResponse(
        url=safe_url,
        accepted=sorted_res["accepted"],
        quarantined=sorted_res["quarantined"],
        extracted={
            "title": title,
            "description": description,
            "fonts": fonts,
            "logo_candidates": logos,
            "tavily_results": tavily_results,
        },
        brand=brand_response,
    )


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
    x_2fa_token: Annotated[str | None, Header(alias="X-2FA-Token")] = None,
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

    if change_req.label not in ALLOWED_CHANGE_LABELS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported brand field label: {change_req.label}",
        )

    if change_req.label == "positioning":
        company_password = session.get(CompanyPassword, current_company.id)
        if company_password is not None and (company_password.two_factor_destination or "").strip():
            verify_step_up_token(x_2fa_token)

    brand = session.get(CompanyBrand, current_company.id)
    if brand is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Brand configuration must be created via PUT /api/v1/admin/brand before approving change requests",
        )

    if change_req.label in BRAND_FIELD_MAX_LENGTHS:
        setattr(brand, change_req.label, change_req.new_value)
    elif change_req.label in DIMENSION_KEYS:
        dims = json.loads(brand.dimensions or "{}")
        dims[change_req.label] = change_req.new_value
        brand.dimensions = json.dumps(dims, ensure_ascii=False)
        if change_req.label == "positioning":
            brand.story = change_req.new_value
    elif change_req.label == "exemplar":
        try:
            raw_obj = json.loads(change_req.new_value)
        except ValueError:
            raw_obj = None
        if not isinstance(raw_obj, dict):
            raw_obj = {
                "kind": "good",
                "task_type": "general",
                "snippet": change_req.new_value,
                "why_it_works": "Bottom-up approved brand exemplar.",
            }
        exemplar = BrandExemplar.model_validate(
            {
                "kind": raw_obj.get("kind", "good"),
                "task_type": raw_obj.get("task_type", "general"),
                "snippet": raw_obj.get("snippet", change_req.new_value),
                "why_it_works": raw_obj.get("why_it_works", ""),
            }
        )
        refusals = _extract_refusals_from_brand(brand)
        sort_res = sort_brand_candidates(
            [
                {
                    "kind": "exemplar",
                    "value": f"{exemplar.snippet} {exemplar.why_it_works}".strip(),
                    "source": "employee_proposal",
                }
            ],
            non_negotiable_refusals=refusals,
        )
        if sort_res["quarantined"]:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=sort_res["quarantined"][0]["reason"],
            )

        dna_dict = json.loads(brand.brand_dna_json) if (brand.brand_dna_json or "").strip() else {}
        existing_exemplars = list(dna_dict.get("exemplars") or [])
        new_ex_dict = exemplar.model_dump()
        if len(existing_exemplars) >= 2:
            # Replace an exemplar of matching kind if present; otherwise keep the most recent + new.
            replaced = False
            for idx, item in enumerate(existing_exemplars):
                if isinstance(item, dict) and item.get("kind") == new_ex_dict["kind"]:
                    existing_exemplars[idx] = new_ex_dict
                    replaced = True
                    break
            if not replaced:
                existing_exemplars = [existing_exemplars[-1], new_ex_dict]
        else:
            existing_exemplars.append(new_ex_dict)
        dna_dict["exemplars"] = existing_exemplars[:2]
        brand.brand_dna_json = json.dumps(dna_dict, ensure_ascii=False)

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
