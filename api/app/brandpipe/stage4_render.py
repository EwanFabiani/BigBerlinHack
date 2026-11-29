"""Stage 4: OKLCH interpolation, WCAG AA contrast guard, geometric SVG mark, and Brand Board HTML."""

from __future__ import annotations

import math
import re
from pathlib import Path

from coloraide import Color
from jinja2 import Environment, FileSystemLoader
from markupsafe import Markup

from app.brandpipe.schemas import (
    BrandAnchorSet,
    BrandDNA,
    BrandExemplar,
    ColorPalette,
    DesignCatalog,
    DeviationReport,
    FontPairing,
    MotifSpec,
)

_TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"
_JINJA_ENV = Environment(
    loader=FileSystemLoader(str(_TEMPLATE_DIR)),
    autoescape=True,
)


def _safe_color(hex_str: str, fallback: str = "#111827") -> Color:
    """Safely parse a hex/CSS color into sRGB Color with fallback."""
    candidate = (hex_str or "").strip()
    if candidate and not candidate.startswith("#") and re.fullmatch(r"[0-9a-fA-F]{3}|[0-9a-fA-F]{6}", candidate):
        candidate = f"#{candidate}"
    try:
        col = Color(candidate).convert("srgb")
        if any(math.isnan(v) for v in col.coords()):
            return Color(fallback).convert("srgb")
        return col
    except (ValueError, TypeError, ArithmeticError):
        return Color(fallback).convert("srgb")


def _to_hex(col: Color) -> str:
    """Fit any color into sRGB and format as uppercase 6-digit hex."""
    return col.convert("srgb").to_string(hex=True, fit=True).upper()


def _dual_contrast(candidate: Color, bg: Color, surf: Color) -> float:
    """Return the minimum WCAG 2.1 contrast ratio against both background and surface."""
    return float(min(candidate.contrast(bg, method="wcag21"), candidate.contrast(surf, method="wcag21")))


def enforce_wcag_aa(palette: ColorPalette, min_ratio: float = 4.5) -> ColorPalette:
    """Ensure text_primary meets WCAG AA (>= min_ratio) against both background and surface."""
    txt = _safe_color(palette.text_primary, "#111827")
    bg = _safe_color(palette.background, "#FFFFFF")
    surf = _safe_color(palette.surface, "#F9FAFB")

    current_ratio = _dual_contrast(txt, bg, surf)
    if current_ratio >= min_ratio:
        return palette.model_copy(update={"wcag_contrast_ratio": round(current_ratio, 2)})

    # Build candidate pool: crisp neutral anchors + lightness-stepped OKLCH variants of text_primary.
    oklch = txt.convert("oklch")
    _, c_val, h_val = oklch.coords()
    if math.isnan(c_val):
        c_val = 0.0
    if math.isnan(h_val):
        h_val = 0.0

    candidates: list[Color] = [
        Color("#111111").convert("srgb"),
        Color("#FAFAFA").convert("srgb"),
        Color("#000000").convert("srgb"),
        Color("#FFFFFF").convert("srgb"),
    ]
    for step in range(2, 99, 4):
        l_step = step / 100.0
        candidates.append(Color("oklch", [l_step, min(c_val, 0.08), h_val]).convert("srgb"))

    best_hex = _to_hex(txt)
    best_ratio = current_ratio

    for cand in candidates:
        cand_hex = _to_hex(cand)
        quantized = _safe_color(cand_hex, "#111111")
        ratio = _dual_contrast(quantized, bg, surf)
        if ratio > best_ratio:
            best_ratio = ratio
            best_hex = cand_hex

    return palette.model_copy(
        update={
            "text_primary": best_hex,
            "wcag_contrast_ratio": round(best_ratio, 2),
        }
    )


def interpolate_palette(pal_low: ColorPalette, pal_high: ColorPalette, t: float) -> ColorPalette:
    """Interpolate all 6 palette colors in OKLCH space and enforce WCAG AA contrast."""
    clamped_t = max(0.0, min(1.0, float(t)))
    defaults = {
        "primary": "#111827",
        "secondary": "#4B5563",
        "accent": "#2563EB",
        "background": "#FFFFFF",
        "surface": "#F9FAFB",
        "text_primary": "#111827",
    }

    interpolated: dict[str, str] = {}
    for field_name, fallback in defaults.items():
        c1 = _safe_color(getattr(pal_low, field_name, fallback), fallback)
        c2 = _safe_color(getattr(pal_high, field_name, fallback), fallback)
        mixed = Color.interpolate([c1, c2], space="oklch", hue="shorter")(clamped_t)
        interpolated[field_name] = _to_hex(mixed)

    return enforce_wcag_aa(ColorPalette(**interpolated))


def build_default_exemplars(
    dna: BrandDNA,
    non_negotiable_refusals: list[str] | None = None,
) -> list[BrandExemplar]:
    """Build 2 concise (<300 tokens total) contrastive exemplars from BrandDNA and refusals."""
    pillar_claim = dna.belief_pillars[0].claim.strip() if dna.belief_pillars else ""
    good_raw = f"{dna.tagline.strip()} — {pillar_claim}".strip(" —") if pillar_claim else dna.tagline.strip()
    good_snippet = (good_raw[:177] + "...") if len(good_raw) > 180 else good_raw

    refusal_text = ""
    if non_negotiable_refusals:
        refusal_text = non_negotiable_refusals[0].strip()
    if not refusal_text:
        for rule in dna.messaging_rules:
            low = rule.lower()
            if any(tok in low for tok in ("never", "avoid", "don't", "do not", "no ")):
                refusal_text = rule.strip()
                break
    if refusal_text:
        refusal_short = (refusal_text[:100] + "...") if len(refusal_text) > 103 else refusal_text
        anti_snippet = f"100% guaranteed seamless workflow synergy — ignores '{refusal_short}'."
    else:
        anti_snippet = "Unlock 100% guaranteed seamless workflow synergy with our next-gen paradigm shift."

    return [
        BrandExemplar(
            kind="good",
            task_type="copy",
            snippet=good_snippet or dna.brand_name,
            why_it_works="Pairs the brand tagline with grounded operational proof.",
        ),
        BrandExemplar(
            kind="anti",
            task_type="copy",
            snippet=anti_snippet,
            why_it_works="Uses ungrounded hype buzzwords and contradicts brand refusals.",
        ),
    ]


def resolve_active_dna(
    anchors: BrandAnchorSet,
    slider_value: int,
    run_dir: Path | None = None,
    non_negotiable_refusals: list[str] | None = None,
) -> BrandDNA:
    """Resolve active BrandDNA at slider_value using OKLCH interpolation and nearest discrete tokens."""
    ordered = sorted(anchors.anchors, key=lambda a: a.anchor_level)
    clamped = max(0, min(100, int(slider_value)))

    if clamped <= ordered[0].anchor_level:
        low = high = ordered[0]
        t = 0.0
    elif clamped >= ordered[-1].anchor_level:
        low = high = ordered[-1]
        t = 0.0
    else:
        low = ordered[0]
        high = ordered[-1]
        for idx in range(len(ordered) - 1):
            if ordered[idx].anchor_level <= clamped <= ordered[idx + 1].anchor_level:
                low = ordered[idx]
                high = ordered[idx + 1]
                break
        span = high.anchor_level - low.anchor_level
        t = (clamped - low.anchor_level) / span if span > 0 else 0.0

    nearest = low if t < 0.5 else high
    resolved_palette = interpolate_palette(low.palette, high.palette, t)
    exemplars = (
        list(nearest.exemplars)[:2]
        if nearest.exemplars
        else build_default_exemplars(nearest, non_negotiable_refusals=non_negotiable_refusals)
    )

    active_dna = BrandDNA(
        schema_version=nearest.schema_version,
        anchor_level=clamped,
        brand_name=nearest.brand_name,
        tagline=nearest.tagline,
        positioning_statement=nearest.positioning_statement,
        messaging_rules=list(nearest.messaging_rules),
        belief_pillars=list(nearest.belief_pillars),
        tone_tags=list(nearest.tone_tags),
        font_pairing_id=nearest.font_pairing_id,
        palette=resolved_palette,
        svg_motif=nearest.svg_motif.model_copy(),
        exemplars=exemplars,
    )

    if run_dir is not None:
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "02_brand_dna.json").write_text(
            active_dna.model_dump_json(indent=2),
            encoding="utf-8",
        )

    return active_dna


def _svg_grid(motif: MotifSpec, primary: str, accent: str, secondary: str, sw: float) -> list[str]:
    cols = max(2, min(4, 1 + motif.density // 2 + (1 if motif.density >= 4 else 0)))
    margin = 14.0
    gap = 5.0
    cell = (96.0 - 2.0 * margin - gap * (cols - 1)) / cols
    rx = round((1.0 - motif.angularity) * (cell * 0.35), 2)
    elements: list[str] = []
    idx = 0
    for r in range(cols):
        for c in range(cols):
            x = round(margin + c * (cell + gap), 2)
            y = round(margin + r * (cell + gap), 2)
            size = round(cell, 2)
            if (r + c) == cols - 1 and r == 0:
                elements.append(
                    f'<rect x="{x}" y="{y}" width="{size}" height="{size}" rx="{rx}" '
                    f'fill="{accent}" stroke="{accent}" stroke-width="{sw}"/>'
                )
            elif (r + c) % 2 == 0:
                elements.append(
                    f'<rect x="{x}" y="{y}" width="{size}" height="{size}" rx="{rx}" '
                    f'fill="{primary}" fill-opacity="0.14" stroke="{primary}" stroke-width="{sw}"/>'
                )
            else:
                elements.append(
                    f'<rect x="{x}" y="{y}" width="{size}" height="{size}" rx="{rx}" '
                    f'fill="none" stroke="{secondary}" stroke-width="{sw}"/>'
                )
            idx += 1
    return elements


def _svg_orbit(motif: MotifSpec, primary: str, accent: str, secondary: str, sw: float) -> list[str]:
    elements: list[str] = []
    rings = max(1, min(6, motif.density))
    for i in range(rings):
        rx = round(34.0 - i * (20.0 / max(1, rings)), 2)
        ry = round(rx * (0.58 + 0.34 * (1.0 - motif.angularity * 0.5)), 2)
        angle = round((i * 180.0 / rings) + motif.angularity * 25.0, 2)
        stroke = primary if i % 2 == 0 else secondary
        if motif.angularity > 0.72:
            # Sharp rotated orbital diamond frame.
            pts = [
                (48.0, 48.0 - ry),
                (48.0 + rx, 48.0),
                (48.0, 48.0 + ry),
                (48.0 - rx, 48.0),
            ]
            pts_str = " ".join(f"{x:.2f},{y:.2f}" for x, y in pts)
            elements.append(
                f'<polygon points="{pts_str}" fill="none" stroke="{stroke}" '
                f'stroke-width="{sw}" transform="rotate({angle} 48 48)"/>'
            )
        else:
            elements.append(
                f'<ellipse cx="48" cy="48" rx="{rx}" ry="{ry}" fill="none" '
                f'stroke="{stroke}" stroke-width="{sw}" transform="rotate({angle} 48 48)"/>'
            )
    elements.append(f'<circle cx="48" cy="48" r="6.5" fill="{accent}"/>')
    return elements


def _svg_prism(motif: MotifSpec, primary: str, accent: str, secondary: str, sw: float) -> list[str]:
    elements: list[str] = []
    layers = max(1, min(6, motif.density))
    sides = 3 if motif.angularity >= 0.65 else (4 if motif.angularity >= 0.3 else 6)
    for i in range(layers):
        radius = 36.0 - i * (22.0 / max(1, layers))
        rot_offset = -math.pi / 2 + (i * math.pi / (sides * 2.0) if motif.angularity > 0.4 else 0.0)
        pts = [
            (
                48.0 + radius * math.cos(rot_offset + 2.0 * math.pi * k / sides),
                48.0 + radius * math.sin(rot_offset + 2.0 * math.pi * k / sides),
            )
            for k in range(sides)
        ]
        pts_str = " ".join(f"{x:.2f},{y:.2f}" for x, y in pts)
        if i == layers - 1:
            elements.append(
                f'<polygon points="{pts_str}" fill="{accent}" fill-opacity="0.88" '
                f'stroke="{primary}" stroke-width="{sw}" stroke-linejoin="round"/>'
            )
        else:
            stroke = primary if i == 0 else secondary
            elements.append(
                f'<polygon points="{pts_str}" fill="none" stroke="{stroke}" '
                f'stroke-width="{sw}" stroke-linejoin="miter"/>'
            )
    return elements


def _svg_monolith(motif: MotifSpec, primary: str, accent: str, secondary: str, sw: float) -> list[str]:
    count = max(1, min(6, motif.density))
    total_w = 64.0
    gap = 4.0
    bar_w = (total_w - gap * (count - 1)) / count
    rx = round((1.0 - motif.angularity) * min(bar_w * 0.45, 7.0), 2)
    elements: list[str] = []
    for i in range(count):
        x = round(16.0 + i * (bar_w + gap), 2)
        height = round(68.0 - abs(i - (count - 1) / 2.0) * (30.0 / max(1, count)), 2)
        y = round(82.0 - height, 2)
        if i == count // 2:
            elements.append(
                f'<rect x="{x}" y="{y}" width="{bar_w:.2f}" height="{height}" rx="{rx}" '
                f'fill="{primary}" stroke="{primary}" stroke-width="{sw}"/>'
            )
            notch_h = min(10.0, height * 0.22)
            elements.append(
                f'<rect x="{x}" y="{y + 6.0:.2f}" width="{bar_w:.2f}" height="{notch_h:.2f}" '
                f'rx="{min(rx, 2.0):.2f}" fill="{accent}"/>'
            )
        else:
            elements.append(
                f'<rect x="{x}" y="{y}" width="{bar_w:.2f}" height="{height}" rx="{rx}" '
                f'fill="{secondary}" fill-opacity="0.22" stroke="{secondary}" stroke-width="{sw}"/>'
            )
    return elements


def _svg_wave(motif: MotifSpec, primary: str, accent: str, secondary: str, sw: float) -> list[str]:
    count = max(1, min(6, motif.density))
    elements: list[str] = []
    amp = 10.0 + motif.angularity * 4.0
    for i in range(count):
        y_base = 48.0 + (i - (count - 1) / 2.0) * (44.0 / max(2, count))
        stroke = accent if i == count // 2 else (primary if i % 2 == 0 else secondary)
        if motif.angularity >= 0.55:
            d = (
                f"M 12 {y_base:.2f} "
                f"L 30 {y_base - amp:.2f} "
                f"L 48 {y_base:.2f} "
                f"L 66 {y_base + amp:.2f} "
                f"L 84 {y_base:.2f}"
            )
        else:
            d = (
                f"M 12 {y_base:.2f} "
                f"C 24 {y_base - amp:.2f}, 36 {y_base - amp:.2f}, 48 {y_base:.2f} "
                f"C 60 {y_base + amp:.2f}, 72 {y_base + amp:.2f}, 84 {y_base:.2f}"
            )
        elements.append(
            f'<path d="{d}" fill="none" stroke="{stroke}" stroke-width="{sw}" '
            f'stroke-linecap="round" stroke-linejoin="round"/>'
        )
    return elements


def _svg_node(motif: MotifSpec, primary: str, accent: str, secondary: str, sw: float) -> list[str]:
    satellites = max(3, min(7, motif.density + 1))
    radius = 30.0
    elements: list[str] = []
    points: list[tuple[float, float]] = []
    for i in range(satellites):
        theta = -math.pi / 2 + (2.0 * math.pi * i / satellites)
        px = 48.0 + radius * math.cos(theta)
        py = 48.0 + radius * math.sin(theta)
        points.append((px, py))

    # Connect ring & spokes
    for i, (px, py) in enumerate(points):
        nx, ny = points[(i + 1) % len(points)]
        elements.append(
            f'<line x1="48" y1="48" x2="{px:.2f}" y2="{py:.2f}" '
            f'stroke="{secondary}" stroke-width="{max(1.0, sw * 0.75):.2f}"/>'
        )
        elements.append(
            f'<line x1="{px:.2f}" y1="{py:.2f}" x2="{nx:.2f}" y2="{ny:.2f}" '
            f'stroke="{primary}" stroke-opacity="0.45" stroke-width="{max(1.0, sw * 0.65):.2f}"/>'
        )

    # Outer nodes
    for px, py in points:
        if motif.angularity >= 0.55:
            elements.append(
                f'<rect x="{px - 4.5:.2f}" y="{py - 4.5:.2f}" width="9" height="9" '
                f'rx="{round((1.0 - motif.angularity) * 3.0, 2)}" fill="{primary}"/>'
            )
        else:
            elements.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="4.8" fill="{primary}"/>')

    # Central hub
    elements.append(
        f'<circle cx="48" cy="48" r="8" fill="{accent}" stroke="{primary}" stroke-width="{max(1.0, sw * 0.6):.2f}"/>'
    )
    return elements


def build_inline_svg_mark(motif: MotifSpec, palette: ColorPalette, size: int = 96) -> str:
    """Generate a deterministic, standalone 96x96 geometric SVG brand mark."""
    primary = _to_hex(_safe_color(palette.primary, "#111827"))
    accent = _to_hex(_safe_color(palette.accent, "#2563EB"))
    secondary = _to_hex(_safe_color(palette.secondary, "#4B5563"))
    sw = round(max(1.0, min(6.0, float(motif.stroke_weight))), 2)

    builders = {
        "grid": _svg_grid,
        "orbit": _svg_orbit,
        "prism": _svg_prism,
        "monolith": _svg_monolith,
        "wave": _svg_wave,
        "node": _svg_node,
    }
    builder = builders.get(motif.primitive, _svg_grid)
    inner = "".join(builder(motif, primary, accent, secondary, sw))
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96" '
        f'width="{size}" height="{size}" role="img" aria-label="{motif.primitive} brand mark">'
        f"{inner}</svg>"
    )


def render_brand_board_html(
    dna: BrandDNA,
    scores: DeviationReport,
    catalog: DesignCatalog,
    concept_image_b64: str | None = None,
) -> str:
    """Render a self-contained HTML5 + CSS Brand Board document for the active BrandDNA."""
    pairing_map: dict[str, FontPairing] = {fp.id: fp for fp in catalog.font_pairings}
    font_pairing = pairing_map.get(dna.font_pairing_id) or catalog.font_pairings[0]

    svg_mark = Markup(build_inline_svg_mark(dna.svg_motif, dna.palette, size=96))

    swatches = [
        {"role": "Primary", "hex": dna.palette.primary},
        {"role": "Secondary", "hex": dna.palette.secondary},
        {"role": "Accent", "hex": dna.palette.accent},
        {"role": "Background", "hex": dna.palette.background},
        {"role": "Surface", "hex": dna.palette.surface},
        {"role": "Text Primary", "hex": dna.palette.text_primary},
    ]

    concept_src: str | None = None
    if concept_image_b64:
        stripped = concept_image_b64.strip()
        if stripped:
            concept_src = stripped if stripped.startswith("data:") else f"data:image/png;base64,{stripped}"

    template = _JINJA_ENV.get_template("brand_board.html.j2")
    return template.render(
        dna=dna,
        scores=scores,
        font_pairing=font_pairing,
        svg_mark=svg_mark,
        swatches=swatches,
        concept_image_src=concept_src,
    )
