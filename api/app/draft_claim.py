"""Shared persistence helpers for brand profiles, blocks, assets, and onboarding draft claims."""

import re
import shutil
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlmodel import Session, col, select

from app.brand_catalog import (
    ALLOWED_ASSET_KINDS,
    ALLOWED_VALUE_TYPES,
    RECOMMENDED_BY_PAIR,
    compute_missing_recommended,
    slugify_identifier,
)
from app.config import get_settings
from app.models import (
    BrandAsset,
    BrandBlock,
    BrandProfile,
    OnboardingDraft,
    utc_now,
)
from app.schemas import (
    BrandAssetResponse,
    BrandBlockResponse,
    BrandBundleResponse,
    BrandProfileResponse,
    RecommendedBlockSchema,
)


def sanitize_filename(name: str) -> str:
    base = Path(name or "file").name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return cleaned[:120] or "asset"


def block_to_response(block: BrandBlock) -> BrandBlockResponse:
    return BrandBlockResponse(
        id=block.id,
        company_id=block.company_id,
        category=block.category,
        key=block.key,
        label=block.label,
        value_type=block.value_type,
        value=block.value_json,
        source=block.source,
        sort_order=block.sort_order,
        updated_at=block.updated_at,
    )


def asset_to_response(asset: BrandAsset) -> BrandAssetResponse:
    url = f"/api/v1/assets/{asset.id}/file" if asset.storage_path else (asset.external_url or "")
    return BrandAssetResponse(
        id=asset.id,
        company_id=asset.company_id,
        kind=asset.kind,
        title=asset.title,
        description=asset.description,
        mime_type=asset.mime_type,
        size_bytes=asset.size_bytes,
        url=url,
        is_uploaded=bool(asset.storage_path),
        created_at=asset.created_at,
    )


def build_brand_bundle(
    session: Session,
    company_id: UUID,
    category_filter: str | None = None,
) -> BrandBundleResponse:
    profile = session.get(BrandProfile, company_id)
    all_blocks = session.exec(
        select(BrandBlock)
        .where(BrandBlock.company_id == company_id)
        .order_by(col(BrandBlock.category).asc(), col(BrandBlock.sort_order).asc(), col(BrandBlock.key).asc())
    ).all()
    missing = [RecommendedBlockSchema(**item) for item in compute_missing_recommended(all_blocks)]

    visible_blocks = all_blocks
    if category_filter and category_filter.strip():
        cat_norm = slugify_identifier(category_filter)
        visible_blocks = [b for b in all_blocks if b.category == cat_norm]

    return BrandBundleResponse(
        profile=BrandProfileResponse.model_validate(profile) if profile is not None else None,
        blocks=[block_to_response(b) for b in visible_blocks],
        missing_recommended=missing,
    )


def _sync_profile_mirrors_from_block(
    session: Session,
    company_id: UUID,
    category: str,
    key: str,
    value: Any,
) -> None:
    """Keep high-level profile theme properties synced when matching canonical blocks are updated."""
    profile = session.get(BrandProfile, company_id)
    if profile is None or not isinstance(value, str) or not value.strip():
        return
    cleaned = value.strip()
    changed = False
    if category == "typography" and key == "main_font":
        profile.main_font = cleaned[:120]
        changed = True
    elif category == "colors" and key == "primary_color":
        profile.primary_color = cleaned[:32]
        changed = True
    elif category == "colors" and key == "secondary_color":
        profile.secondary_color = cleaned[:32]
        changed = True
    if changed:
        profile.updated_at = utc_now()
        session.add(profile)


def upsert_brand_block(
    session: Session,
    company_id: UUID,
    *,
    category: str,
    key: str,
    label: str | None = None,
    value_type: str | None = None,
    value: Any = "",
    source: str = "manual",
    sort_order: int = 0,
) -> BrandBlock:
    """Upsert a BrandBlock identified by (company_id, category, key)."""
    norm_cat = slugify_identifier(category, fallback="custom")[:64]
    norm_key = slugify_identifier(key, fallback="attribute")[:80]

    rec = RECOMMENDED_BY_PAIR.get((norm_cat, norm_key))
    resolved_label = (label or "").strip() or (rec[2] if rec else norm_key.replace("_", " ").title())
    resolved_type = (value_type or "").strip().lower() or (rec[3] if rec else "text")
    if resolved_type not in ALLOWED_VALUE_TYPES:
        resolved_type = "text"

    existing = session.exec(
        select(BrandBlock).where(
            BrandBlock.company_id == company_id,
            BrandBlock.category == norm_cat,
            BrandBlock.key == norm_key,
        )
    ).first()

    now = utc_now()
    if existing is None:
        existing = BrandBlock(
            company_id=company_id,
            category=norm_cat,
            key=norm_key,
            label=resolved_label[:160],
            value_type=resolved_type,
            value_json=value,
            source=source[:32],
            sort_order=sort_order,
            updated_at=now,
        )
    else:
        existing.label = resolved_label[:160]
        existing.value_type = resolved_type
        existing.value_json = value
        existing.source = source[:32]
        existing.sort_order = sort_order
        existing.updated_at = now

    session.add(existing)
    _sync_profile_mirrors_from_block(session, company_id, norm_cat, norm_key, value)
    return existing


def _infer_asset_kind(content_type: str, name: str) -> str:
    ct = (content_type or "").lower()
    ext = Path(name).suffix.lstrip(".").lower()
    marker = f"{name} {ct}".lower()
    if "logo" in marker or "wordmark" in marker or ext == "svg":
        return "logo"
    if "icon" in marker or ext == "ico":
        return "icon"
    if ct.startswith("image/") or ext in ("png", "jpg", "jpeg", "webp", "gif", "bmp"):
        return "image"
    if ct == "application/pdf" or ext == "pdf":
        return "pdf"
    return "document"


def claim_onboarding_draft(
    session: Session,
    company_id: UUID,
    draft_id: UUID,
) -> tuple[BrandProfile, list[BrandBlock], list[BrandAsset]]:
    """Persist an OnboardingDraft's profile, blocks, and files into a company's live workspace."""
    draft = session.get(OnboardingDraft, draft_id)
    if draft is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Onboarding draft not found",
        )
    if draft.claimed_by_company_id is not None and draft.claimed_by_company_id != company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This onboarding draft belongs to another account",
        )

    # Idempotent if already claimed by this same company.
    if draft.claimed_by_company_id == company_id:
        profile = session.get(BrandProfile, company_id)
        if profile is None:
            profile = BrandProfile(company_id=company_id, display_name=draft.company_name)
        blocks = session.exec(select(BrandBlock).where(BrandBlock.company_id == company_id)).all()
        assets = session.exec(select(BrandAsset).where(BrandAsset.company_id == company_id)).all()
        return profile, list(blocks), list(assets)

    extracted_profile = draft.extracted_profile_json if isinstance(draft.extracted_profile_json, dict) else {}
    primary_color = str(extracted_profile.get("primary_color") or "").strip()[:32] or "#8B5CF6"
    secondary_color = str(extracted_profile.get("secondary_color") or "").strip()[:32] or "#E0479E"
    main_font = str(extracted_profile.get("main_font") or "").strip()[:120] or "Inter"
    tagline = str(extracted_profile.get("tagline") or "").strip()

    now = utc_now()
    profile = session.get(BrandProfile, company_id)
    if profile is None:
        profile = BrandProfile(
            company_id=company_id,
            display_name=draft.company_name,
            brand_stage=draft.brand_stage,
            website_url=draft.website_url,
            primary_color=primary_color,
            secondary_color=secondary_color,
            main_font=main_font,
            tagline=tagline,
            ai_summary_markdown=draft.summary_markdown,
            updated_at=now,
        )
    else:
        profile.display_name = draft.company_name
        profile.brand_stage = draft.brand_stage
        if draft.website_url:
            profile.website_url = draft.website_url
        profile.primary_color = primary_color
        profile.secondary_color = secondary_color
        profile.main_font = main_font
        if tagline:
            profile.tagline = tagline
        if draft.summary_markdown:
            profile.ai_summary_markdown = draft.summary_markdown
        profile.updated_at = now
    session.add(profile)

    raw_blocks = draft.extracted_blocks_json if isinstance(draft.extracted_blocks_json, list) else []
    for idx, item in enumerate(raw_blocks):
        if not isinstance(item, dict):
            continue
        cat = str(item.get("category") or "custom")
        key = str(item.get("key") or "")
        if not key:
            continue
        upsert_brand_block(
            session,
            company_id,
            category=cat,
            key=key,
            label=str(item.get("label") or ""),
            value_type=str(item.get("value_type") or "text"),
            value=item.get("value", ""),
            source=str(item.get("source") or "onboarding_ai"),
            sort_order=idx,
        )

    settings = get_settings()
    upload_root = Path(settings.upload_dir)
    company_dir = upload_root / str(company_id)
    company_dir.mkdir(parents=True, exist_ok=True)

    draft_files = draft.draft_files_json if isinstance(draft.draft_files_json, list) else []
    for file_meta in draft_files:
        if not isinstance(file_meta, dict):
            continue
        rel_src = str(file_meta.get("rel_path") or "").strip()
        orig_name = str(file_meta.get("name") or "asset").strip()
        mime_type = str(file_meta.get("content_type") or "application/octet-stream")[:120]
        size_bytes = int(file_meta.get("size_bytes") or 0)
        if not rel_src:
            continue
        src_path = upload_root / rel_src
        if not src_path.is_file():
            continue

        asset_id = uuid4()
        dest_filename = f"{asset_id}_{sanitize_filename(orig_name)}"
        dest_rel = f"{company_id}/{dest_filename}"
        dest_path = upload_root / dest_rel
        try:
            shutil.move(str(src_path), str(dest_path))
        except Exception:
            shutil.copy2(str(src_path), str(dest_path))
            src_path.unlink(missing_ok=True)

        kind = _infer_asset_kind(mime_type, orig_name)
        if kind not in ALLOWED_ASSET_KINDS:
            kind = "document"
        asset = BrandAsset(
            id=asset_id,
            company_id=company_id,
            kind=kind,
            title=orig_name[:255],
            description="Uploaded during onboarding",
            mime_type=mime_type,
            size_bytes=size_bytes,
            storage_path=dest_rel,
            created_at=now,
        )
        session.add(asset)

    draft_dir = upload_root / "drafts" / str(draft.id)
    shutil.rmtree(draft_dir, ignore_errors=True)

    detected_logos = draft.detected_logos_json if isinstance(draft.detected_logos_json, list) else []
    for logo_item in detected_logos[:4]:
        if not isinstance(logo_item, dict):
            continue
        logo_url = str(logo_item.get("url") or "").strip()
        if not logo_url:
            continue
        desc = str(logo_item.get("description") or "Detected from website").strip()
        asset = BrandAsset(
            company_id=company_id,
            kind="logo",
            title=desc[:255],
            description=desc[:500],
            mime_type="image/url",
            size_bytes=0,
            external_url=logo_url[:2048],
            created_at=now,
        )
        session.add(asset)

    draft.claimed_by_company_id = company_id
    session.add(draft)
    session.commit()

    session.refresh(profile)
    blocks = session.exec(
        select(BrandBlock)
        .where(BrandBlock.company_id == company_id)
        .order_by(col(BrandBlock.category).asc(), col(BrandBlock.sort_order).asc(), col(BrandBlock.key).asc())
    ).all()
    assets = session.exec(
        select(BrandAsset)
        .where(BrandAsset.company_id == company_id)
        .order_by(col(BrandAsset.created_at).desc())
    ).all()
    return profile, list(blocks), list(assets)
