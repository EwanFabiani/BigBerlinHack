"""Stage 2: Apply user assumption overrides and synthesize 5 BrandDNA anchor points."""

import json
from pathlib import Path

from app.brandpipe.llm_client import GeminiClient
from app.brandpipe.schemas import (
    BrandAnchorSet,
    BrandDNA,
    ColorPalette,
    CompanyProfile,
    DesignCatalog,
    GroundedBelief,
    SectorBaseline,
    SectorBaselineCorpus,
)

_ANCHOR_LEVELS = (0, 25, 50, 75, 100)
_OVERRIDABLE_FIELDS = frozenset(
    {
        "inferred_sector",
        "target_group",
        "working_name",
        "product_core_value",
        "switching_trigger",
    }
)

_STAGE2_SYSTEM_INSTRUCTION = (
    "You are a strategic brand systems architect applying Optimal Distinctiveness Theory (MAYA: "
    "Most Advanced Yet Acceptable). Translate grounded operational truths into concrete visual and "
    "verbal BrandDNA tokens across a 5-point spectrum from sector familiarity (0) to bold "
    "operational differentiation (100). Strictly obey the provided catalog IDs and allowed tags."
)


def apply_assumption_overrides(
    profile: CompanyProfile,
    overrides: dict[str, str],
) -> CompanyProfile:
    """Return a deep copy of profile with non-empty overrides applied and matching flags removed."""
    updated = profile.model_copy(deep=True)
    overridden_fields: set[str] = set()

    for field_name, raw_value in overrides.items():
        if field_name not in _OVERRIDABLE_FIELDS:
            continue
        cleaned = raw_value.strip() if isinstance(raw_value, str) else ""
        if not cleaned:
            continue
        if field_name == "inferred_sector":
            cleaned = cleaned.lower().replace(" ", "_")
        setattr(updated, field_name, cleaned)
        overridden_fields.add(field_name)

    if overridden_fields:
        updated.low_confidence_assumptions = [
            flag
            for flag in updated.low_confidence_assumptions
            if flag.field_name not in overridden_fields
        ]

    return updated


def _resolve_sector_baseline(
    inferred_sector: str,
    corpus: SectorBaselineCorpus,
) -> SectorBaseline:
    target = inferred_sector.strip().lower()
    if target in corpus.sectors:
        return corpus.sectors[target]

    for baseline in corpus.sectors.values():
        if baseline.sector_id.lower() == target:
            return baseline
        if any(alias.strip().lower() == target for alias in baseline.aliases):
            return baseline

    return corpus.fallback_sector


def _summarize_sector_baseline(baseline: SectorBaseline) -> str:
    font_classes = sorted({peer.font_class for peer in baseline.peers})
    tone_tags = sorted({tag for peer in baseline.peers for tag in peer.tone_tags})
    belief_cats = sorted({cat for peer in baseline.peers for cat in peer.belief_categories})
    motifs = sorted({peer.motif_primitive for peer in baseline.peers})
    sample_palettes = [
        {
            "peer": peer.peer_name,
            "primary": peer.palette.primary,
            "secondary": peer.palette.secondary,
            "accent": peer.palette.accent,
            "background": peer.palette.background,
        }
        for peer in baseline.peers[:4]
    ]
    summary = {
        "sector_id": baseline.sector_id,
        "display_name": baseline.display_name,
        "description": baseline.description,
        "peer_count": len(baseline.peers),
        "peer_font_classes": font_classes,
        "peer_tone_tags": tone_tags,
        "peer_belief_categories": belief_cats,
        "peer_motif_primitives": motifs,
        "sample_peer_palettes": sample_palettes,
    }
    return json.dumps(summary, indent=2)


def _ensure_hex(color: str) -> str:
    cleaned = color.strip()
    if not cleaned:
        return "#111827"
    return cleaned if cleaned.startswith("#") else f"#{cleaned}"


def _normalize_palette(palette: ColorPalette) -> ColorPalette:
    return palette.model_copy(
        update={
            "primary": _ensure_hex(palette.primary),
            "secondary": _ensure_hex(palette.secondary),
            "accent": _ensure_hex(palette.accent),
            "background": _ensure_hex(palette.background),
            "surface": _ensure_hex(palette.surface),
            "text_primary": _ensure_hex(palette.text_primary),
        }
    )


def _normalize_belief_pillars(
    pillars: list[GroundedBelief],
    profile: CompanyProfile,
    allowed_categories: set[str],
    default_category: str,
) -> list[GroundedBelief]:
    verified_by_quote = {
        " ".join(b.verbatim_quote.split()).lower(): b.quote_verified
        for b in profile.operational_beliefs
        if b.verbatim_quote.strip()
    }
    source_beliefs = pillars if pillars else list(profile.operational_beliefs[:3])
    normalized: list[GroundedBelief] = []
    for belief in source_beliefs:
        norm_quote = " ".join(belief.verbatim_quote.split()).lower()
        quote_verified = verified_by_quote.get(norm_quote, False)
        category = (
            belief.belief_category
            if belief.belief_category in allowed_categories
            else default_category
        )
        normalized.append(
            belief.model_copy(
                update={
                    "quote_verified": quote_verified,
                    "belief_category": category,
                }
            )
        )
    return normalized


def _align_five_anchors(anchors: list[BrandDNA]) -> list[BrandDNA]:
    if not anchors:
        raise ValueError("LLM returned zero brand anchors; cannot synthesize BrandAnchorSet.")

    sorted_anchors = sorted(anchors, key=lambda item: item.anchor_level)
    if len(sorted_anchors) < 5:
        while len(sorted_anchors) < 5:
            sorted_anchors.append(sorted_anchors[-1].model_copy(deep=True))
    elif len(sorted_anchors) > 5:
        selected: list[BrandDNA] = []
        remaining = list(sorted_anchors)
        for target_level in _ANCHOR_LEVELS:
            best_idx = min(
                range(len(remaining)),
                key=lambda idx: abs(remaining[idx].anchor_level - target_level),
            )
            selected.append(remaining.pop(best_idx))
        sorted_anchors = selected

    return [
        anchor.model_copy(update={"anchor_level": level})
        for anchor, level in zip(sorted_anchors, _ANCHOR_LEVELS, strict=True)
    ]


def synthesize_anchors(
    profile: CompanyProfile,
    corpus: SectorBaselineCorpus,
    catalog: DesignCatalog,
    client: GeminiClient,
    run_dir: Path | None = None,
) -> BrandAnchorSet:
    """Synthesize a 5-anchor BrandAnchorSet spanning familiarity (0) to outlier USP (100)."""
    baseline = _resolve_sector_baseline(profile.inferred_sector, corpus)
    baseline_summary = _summarize_sector_baseline(baseline)

    valid_font_ids = [fp.id for fp in catalog.font_pairings]
    font_summary = [
        {"id": fp.id, "font_class": fp.font_class, "rationale": fp.rationale}
        for fp in catalog.font_pairings
    ]

    prompt = (
        "Generate a BrandAnchorSet containing EXACTLY 5 BrandDNA anchors at anchor_level values "
        "[0, 25, 50, 75, 100].\n"
        "- anchor_level = 0: Sector-norm familiarity baseline (high category fluency, conservative).\n"
        "- anchor_level = 25: Subtle differentiation while staying familiar.\n"
        "- anchor_level = 50: Balanced MAYA sweet spot (recognizable category cues + clear USP).\n"
        "- anchor_level = 75: Confident distinct identity leaning into operational refusals.\n"
        "- anchor_level = 100: Bold company-operational USP outlier.\n\n"
        "CONSTRAINTS:\n"
        f"- run_id: {profile.run_id}\n"
        f"- sector_id: {baseline.sector_id}\n"
        f"- Allowed font_pairing_id values: {json.dumps(valid_font_ids)}\n"
        f"- Font pairing details: {json.dumps(font_summary)}\n"
        f"- Allowed svg_motif.primitive values: {json.dumps(catalog.motif_primitives)}\n"
        f"- Allowed tone_tags values: {json.dumps(catalog.allowed_tone_tags)}\n"
        f"- Allowed belief_category values: {json.dumps(catalog.allowed_belief_categories)}\n"
        "- All hex colors in palette MUST be valid 6-digit hex codes starting with '#'.\n"
        "- Reuse the verified verbatim quotes from operational_beliefs in belief_pillars.\n\n"
        "SECTOR BASELINE SUMMARY:\n"
        f"{baseline_summary}\n\n"
        "COMPANY PROFILE:\n"
        f"{profile.model_dump_json(indent=2)}"
    )

    raw_set = client.generate_structured(
        prompt=prompt,
        schema=BrandAnchorSet,
        system_instruction=_STAGE2_SYSTEM_INSTRUCTION,
    )

    valid_font_set = set(valid_font_ids)
    default_font_id = catalog.font_pairings[0].id
    valid_motifs = set(catalog.motif_primitives)
    default_motif = catalog.motif_primitives[0]
    allowed_tones = set(catalog.allowed_tone_tags)
    allowed_categories = set(catalog.allowed_belief_categories)
    default_category = catalog.allowed_belief_categories[0]
    fallback_brand_name = (profile.working_name or "").strip() or "Untitled Venture"

    aligned = _align_five_anchors(raw_set.anchors)
    normalized_anchors: list[BrandDNA] = []
    for anchor in aligned:
        font_id = (
            anchor.font_pairing_id if anchor.font_pairing_id in valid_font_set else default_font_id
        )
        filtered_tones = [t for t in anchor.tone_tags if t in allowed_tones]
        if not filtered_tones:
            filtered_tones = list(catalog.allowed_tone_tags[:2])

        motif_primitive = (
            anchor.svg_motif.primitive if anchor.svg_motif.primitive in valid_motifs else default_motif
        )
        svg_motif = anchor.svg_motif.model_copy(update={"primitive": motif_primitive})

        brand_name = anchor.brand_name.strip() or fallback_brand_name
        pillars = _normalize_belief_pillars(
            anchor.belief_pillars,
            profile,
            allowed_categories,
            default_category,
        )

        normalized_anchors.append(
            anchor.model_copy(
                update={
                    "schema_version": "1.0",
                    "brand_name": brand_name,
                    "font_pairing_id": font_id,
                    "tone_tags": filtered_tones,
                    "palette": _normalize_palette(anchor.palette),
                    "svg_motif": svg_motif,
                    "belief_pillars": pillars,
                }
            )
        )

    anchor_set = BrandAnchorSet(
        schema_version="1.0",
        run_id=profile.run_id,
        sector_id=baseline.sector_id,
        anchors=normalized_anchors,
    )

    if run_dir is not None:
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "02_brand_anchors.json").write_text(
            anchor_set.model_dump_json(indent=2),
            encoding="utf-8",
        )

    return anchor_set
