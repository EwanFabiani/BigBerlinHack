"""Stage 3: Deterministic token canonicalization, zlib NCD, OKLCH Delta-E, and Z-score calibration."""

from __future__ import annotations

import math
import re
import statistics
import zlib
from functools import lru_cache
from pathlib import Path

from coloraide import Color

from app.brandpipe.schemas import (
    AnchorScore,
    BrandAnchorSet,
    ColorPalette,
    DesignCatalog,
    DeviationReport,
    SectorBaseline,
    SectorBaselineCorpus,
    ZoneLabel,
)

_PALETTE_WEIGHTS: tuple[tuple[str, float], ...] = (
    ("primary", 0.35),
    ("accent", 0.25),
    ("background", 0.25),
    ("secondary", 0.15),
)
_FALLBACK_HEX_BY_ROLE: dict[str, str] = {
    "primary": "#111827",
    "accent": "#2563EB",
    "background": "#FFFFFF",
    "secondary": "#4B5563",
    "surface": "#F9FAFB",
    "text_primary": "#111827",
}


def _normalize_label(text: str) -> str:
    """Normalize sector names and aliases to lowercase space-separated tokens."""
    cleaned = re.sub(r"[\s_\-/]+", " ", text.strip().lower())
    return re.sub(r"[^a-z0-9 ]+", "", cleaned).strip()


def _tokenize(text: str) -> set[str]:
    """Split a normalized label into meaningful keyword tokens."""
    return {tok for tok in _normalize_label(text).split() if tok}


@lru_cache(maxsize=512)
def _safe_color(hex_str: str, fallback: str = "#111827") -> Color:
    """Safely parse a hex/CSS color into sRGB Color with fallback."""
    candidate = (hex_str or "").strip()
    if candidate and not candidate.startswith("#") and re.fullmatch(r"[0-9a-fA-F]{3}|[0-9a-fA-F]{6}", candidate):
        candidate = f"#{candidate}"
    try:
        col = Color(candidate).convert("srgb")
        coords = col.coords()
        if any(math.isnan(v) for v in coords):
            return Color(fallback).convert("srgb")
        return col
    except (ValueError, TypeError, ArithmeticError):
        return Color(fallback).convert("srgb")


@lru_cache(maxsize=512)
def _compressed_len(text: str) -> int:
    """Return byte length of level-9 zlib-compressed UTF-8 text."""
    return len(zlib.compress(text.encode("utf-8"), 9))


def _quantize_oklch(hex_str: str, fallback: str) -> str:
    """Quantize a hex color into deterministic OKLCH lightness/chroma/hue buckets."""
    oklch = _safe_color(hex_str, fallback).convert("oklch")
    l_val, c_val, h_val = oklch.coords()
    if math.isnan(l_val):
        l_val = 0.5
    if math.isnan(c_val):
        c_val = 0.0

    l_bin = min(10, max(0, int(l_val * 10.0)))
    c_bin = max(0, int(c_val / 0.04))
    if c_val < 0.02 or math.isnan(h_val):
        h_bucket = "neutral"
    else:
        h_bucket = str(min(17, max(0, int((h_val % 360.0) // 20.0))))
    return f"L{l_bin}-C{c_bin}-H{h_bucket}"


def _zone_for_z(z_score: float) -> ZoneLabel:
    """Map a deviation Z-score to its qualitative zone label."""
    if z_score < 1.0:
        return "blends_in"
    if z_score <= 2.0:
        return "sweet_spot"
    return "high_friction"


def match_sector(inferred_sector: str, corpus: SectorBaselineCorpus) -> tuple[SectorBaseline, bool]:
    """Match an inferred sector string against the corpus, returning (sector, is_estimated)."""
    norm_query = _normalize_label(inferred_sector)
    if not norm_query:
        return corpus.fallback_sector, True

    # Pass 1: Exact match against sector key, sector_id, display_name, or aliases.
    for key, sector in corpus.sectors.items():
        candidates = [key, sector.sector_id, sector.display_name, *sector.aliases]
        if any(_normalize_label(c) == norm_query for c in candidates if c):
            return sector, False

    # Pass 2: Partial keyword overlap or substring containment.
    query_tokens = _tokenize(norm_query)
    best_sector: SectorBaseline | None = None
    best_score = 0.0

    for key, sector in corpus.sectors.items():
        candidates = [key, sector.sector_id, sector.display_name, *sector.aliases]
        candidate_norms = [_normalize_label(c) for c in candidates if c]
        candidate_tokens: set[str] = set()
        for cand in candidate_norms:
            candidate_tokens.update(_tokenize(cand))

        overlap = len(query_tokens & candidate_tokens)
        substring_bonus = 0.5 if any(
            norm_query in cand or cand in norm_query
            for cand in candidate_norms
            if cand
        ) else 0.0
        score = float(overlap) + substring_bonus

        if score > best_score and (overlap > 0 or substring_bonus > 0.0):
            best_score = score
            best_sector = sector

    if best_sector is not None:
        return best_sector, False
    return corpus.fallback_sector, True


def canonicalize_tokens(
    font_class: str,
    palette: ColorPalette,
    tone_tags: list[str],
    belief_categories: list[str],
    motif_primitive: str,
) -> str:
    """Build a deterministic, length-normalized structural token string for NCD scoring."""
    pal_parts = [
        f"{role}:{_quantize_oklch(getattr(palette, role, ''), _FALLBACK_HEX_BY_ROLE[role])}"
        for role, _ in _PALETTE_WEIGHTS
    ]
    norm_font = _normalize_label(font_class).replace(" ", "-") or "geometric-sans"
    norm_motif = _normalize_label(motif_primitive).replace(" ", "-") or "grid"
    norm_tones = sorted({_normalize_label(t).replace(" ", "-") for t in tone_tags if t and t.strip()})
    norm_beliefs = sorted(
        {_normalize_label(b).replace(" ", "_") for b in belief_categories if b and b.strip()}
    )

    return (
        f"font={norm_font}"
        f"|motif={norm_motif}"
        f"|pal={','.join(pal_parts)}"
        f"|tones={','.join(norm_tones)}"
        f"|beliefs={','.join(norm_beliefs)}"
    )


def zlib_ncd(a: str, b: str) -> float:
    """Compute Normalized Compression Distance between two strings using zlib level 9."""
    ca = _compressed_len(a)
    cb = _compressed_len(b)
    cab = _compressed_len(a + "\n" + b)
    denom = max(ca, cb)
    if denom == 0:
        return 0.0
    ncd = (cab - min(ca, cb)) / denom
    return max(0.0, min(1.2, ncd))


def palette_delta_e(pal_a: ColorPalette, pal_b: ColorPalette) -> float:
    """Compute weighted mean CIEDE2000 color difference across primary/accent/background/secondary."""
    total = 0.0
    for role, weight in _PALETTE_WEIGHTS:
        fallback = _FALLBACK_HEX_BY_ROLE[role]
        col_a = _safe_color(getattr(pal_a, role, fallback), fallback)
        col_b = _safe_color(getattr(pal_b, role, fallback), fallback)
        try:
            de = float(col_a.delta_e(col_b, method="2000"))
            if math.isnan(de) or math.isinf(de):
                de = 50.0
        except (ValueError, TypeError, ArithmeticError):
            de = 50.0
        total += weight * max(0.0, min(150.0, de))
    return total


def _combined_distance(tok_a: str, pal_a: ColorPalette, tok_b: str, pal_b: ColorPalette) -> tuple[float, float, float]:
    """Return (ncd_distance, color_delta_e, combined_distance) for two canonicalized profiles."""
    ncd = zlib_ncd(tok_a, tok_b)
    de = palette_delta_e(pal_a, pal_b)
    combined = 0.6 * ncd + 0.4 * min(1.0, de / 50.0)
    return ncd, de, combined


def _interpolate_z_curve(anchor_scores: list[AnchorScore]) -> list[float]:
    """Linearly interpolate z-scores across integer slider positions 0..100."""
    if not anchor_scores:
        return [0.0] * 101

    ordered = sorted(anchor_scores, key=lambda a: a.anchor_level)
    curve: list[float] = []
    idx = 0
    last_idx = len(ordered) - 1

    for s in range(101):
        if s <= ordered[0].anchor_level:
            curve.append(round(ordered[0].z_score, 4))
            continue
        if s >= ordered[last_idx].anchor_level:
            curve.append(round(ordered[last_idx].z_score, 4))
            continue

        while idx + 1 < len(ordered) and ordered[idx + 1].anchor_level < s:
            idx += 1

        left = ordered[idx]
        right = ordered[idx + 1]
        span = right.anchor_level - left.anchor_level
        t = (s - left.anchor_level) / span if span > 0 else 0.0
        z_val = left.z_score + t * (right.z_score - left.z_score)
        curve.append(round(z_val, 4))

    return curve


def _find_green_ranges(z_by_slider: list[float]) -> list[tuple[int, int]]:
    """Find contiguous integer intervals in 0..100 where 1.0 <= z(s) <= 2.0."""
    ranges: list[tuple[int, int]] = []
    start: int | None = None
    for s, z_val in enumerate(z_by_slider):
        in_green = 1.0 <= z_val <= 2.0
        if in_green and start is None:
            start = s
        elif not in_green and start is not None:
            ranges.append((start, s - 1))
            start = None
    if start is not None:
        ranges.append((start, len(z_by_slider) - 1))
    return ranges


def score_anchors(
    anchors: BrandAnchorSet,
    inferred_sector: str,
    corpus: SectorBaselineCorpus,
    catalog: DesignCatalog,
    current_slider: int = 50,
    run_dir: Path | None = None,
) -> DeviationReport:
    """Compute sector baseline distribution and calibrate Z-scores for all 5 brand anchors."""
    sector, is_estimated = match_sector(inferred_sector, corpus)

    peer_items = [
        (
            canonicalize_tokens(
                peer.font_class,
                peer.palette,
                peer.tone_tags,
                peer.belief_categories,
                peer.motif_primitive,
            ),
            peer.palette,
        )
        for peer in sector.peers
    ]

    # Pairwise peer-to-peer baseline distribution.
    if len(peer_items) >= 2:
        peer_mean_distances: list[float] = []
        for i, (tok_i, pal_i) in enumerate(peer_items):
            dists = [
                _combined_distance(tok_i, pal_i, tok_j, pal_j)[2]
                for j, (tok_j, pal_j) in enumerate(peer_items)
                if j != i
            ]
            peer_mean_distances.append(statistics.mean(dists))
        sector_mean = statistics.mean(peer_mean_distances)
        sector_std = max(0.02, statistics.pstdev(peer_mean_distances))
    else:
        sector_mean = 0.5
        sector_std = 0.02

    font_class_by_id = {fp.id: fp.font_class for fp in catalog.font_pairings}
    ordered_anchors = sorted(anchors.anchors, key=lambda a: a.anchor_level)

    anchor_scores: list[AnchorScore] = []
    for anchor in ordered_anchors:
        font_class = font_class_by_id.get(anchor.font_pairing_id, "geometric-sans")
        belief_categories = [b.belief_category for b in anchor.belief_pillars]
        anchor_tok = canonicalize_tokens(
            font_class=font_class,
            palette=anchor.palette,
            tone_tags=anchor.tone_tags,
            belief_categories=belief_categories,
            motif_primitive=anchor.svg_motif.primitive,
        )

        if peer_items:
            ncds: list[float] = []
            des: list[float] = []
            combineds: list[float] = []
            for peer_tok, peer_pal in peer_items:
                ncd, de, comb = _combined_distance(anchor_tok, anchor.palette, peer_tok, peer_pal)
                ncds.append(ncd)
                des.append(de)
                combineds.append(comb)
            mean_ncd = statistics.mean(ncds)
            mean_de = statistics.mean(des)
            mean_combined = statistics.mean(combineds)
        else:
            mean_ncd = 0.5
            mean_de = 25.0
            mean_combined = 0.5

        z_score = (mean_combined - sector_mean) / sector_std
        anchor_scores.append(
            AnchorScore(
                anchor_level=anchor.anchor_level,
                ncd_distance=round(mean_ncd, 6),
                color_delta_e=round(mean_de, 4),
                combined_distance=round(mean_combined, 6),
                z_score=round(z_score, 4),
            )
        )

    interpolated_z = _interpolate_z_curve(anchor_scores)
    green_ranges = _find_green_ranges(interpolated_z)

    if green_ranges:
        widest = max(green_ranges, key=lambda r: (r[1] - r[0], -abs((r[0] + r[1]) // 2 - 50)))
        recommended_default = (widest[0] + widest[1]) // 2
    else:
        recommended_default = min(range(101), key=lambda s: abs(interpolated_z[s] - 1.5))

    clamped_slider = max(0, min(100, int(current_slider)))
    current_z = interpolated_z[clamped_slider]

    report = DeviationReport(
        run_id=anchors.run_id,
        sector_id=sector.sector_id,
        sector_display_name=sector.display_name,
        is_estimated_baseline=is_estimated,
        corpus_version=corpus.corpus_version,
        sector_mean=round(sector_mean, 6),
        sector_std=round(sector_std, 6),
        anchor_scores=anchor_scores,
        interpolated_z_by_slider=interpolated_z,
        green_zone_ranges=green_ranges,
        recommended_slider_default=recommended_default,
        current_slider=clamped_slider,
        current_z_score=current_z,
        zone_label=_zone_for_z(current_z),
    )

    if run_dir is not None:
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "03_scores.json").write_text(
            report.model_dump_json(indent=2),
            encoding="utf-8",
        )

    return report


def update_slider_score(report: DeviationReport, slider_value: int) -> DeviationReport:
    """Return an updated DeviationReport for a new slider position without re-scoring peers."""
    clamped = max(0, min(100, int(slider_value)))
    z_val = report.interpolated_z_by_slider[clamped]
    return report.model_copy(
        update={
            "current_slider": clamped,
            "current_z_score": z_val,
            "zone_label": _zone_for_z(z_val),
        }
    )
