"""Hybrid Brand Output Verifier: deterministic science checks + Gemini/lexical taste & escalation."""

from __future__ import annotations

import json
import logging
import math
import re
from pathlib import Path
from typing import Any, Literal

from coloraide import Color
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from app.brandpipe.config import Settings
from app.brandpipe.pipeline import load_catalog
from app.brandpipe.sorter import _contradicts_refusal

_HEX_COLOR_RE = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
_CSS_BLOCK_RE = re.compile(r"(?:style\s*=\s*[\"']([^\"']+)[\"']|\{([^}]+)\})", re.IGNORECASE)
_FG_COLOR_RE = re.compile(r"(?<![a-zA-Z-])color\s*:\s*(#[0-9a-fA-F]{3,6})\b", re.IGNORECASE)
_BG_COLOR_RE = re.compile(
    r"background(?:-color)?\s*:\s*(#[0-9a-fA-F]{3,6})\b",
    re.IGNORECASE,
)
_FONT_FAMILY_RE = re.compile(r"font-family\s*:\s*([^;}\n\"']+|\"[^\"]+\"|'[^']+')", re.IGNORECASE)
_TAG_STRIP_RE = re.compile(r"<[^>]+>")
_STYLE_STRIP_RE = re.compile(r"<style[^>]*>.*?</style>", re.IGNORECASE | re.DOTALL)

_NEUTRAL_HEXES = frozenset({"#FFFFFF", "#000000", "#F9FAFB", "#111827"})
_SLOP_CLICHES: tuple[str, ...] = (
    "seamless workflow",
    "paradigm shift",
    "synergistic",
    "100% guaranteed",
    "synergy",
    "clickbait",
)
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "into",
        "is",
        "it",
        "of",
        "on",
        "or",
        "our",
        "that",
        "the",
        "their",
        "this",
        "to",
        "we",
        "with",
        "you",
        "your",
    }
)


class _SoftEvalResponse(BaseModel):
    score: float = Field(ge=0.0, le=1.0)
    notes: list[str] = Field(default_factory=list)
    auto_fixes: list[str] = Field(default_factory=list)


def _normalize_hex(hex_str: str) -> str | None:
    cleaned = (hex_str or "").strip().upper()
    if not cleaned.startswith("#"):
        if re.fullmatch(r"[0-9A-F]{3}|[0-9A-F]{6}", cleaned):
            cleaned = f"#{cleaned}"
        else:
            return None
    if len(cleaned) == 4 and re.fullmatch(r"#[0-9A-F]{3}", cleaned):
        cleaned = f"#{cleaned[1]*2}{cleaned[2]*2}{cleaned[3]*2}"
    if not re.fullmatch(r"#[0-9A-F]{6}", cleaned):
        return None
    return cleaned


def _get_field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _parse_json_field(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}


def _extract_brand_context(brand_record: Any, data_dir: Path | None = None) -> dict[str, Any]:
    brand_dna = _parse_json_field(_get_field(brand_record, "brand_dna"))
    if not brand_dna:
        brand_dna = _parse_json_field(_get_field(brand_record, "brand_dna_json"))
    dimensions = _parse_json_field(_get_field(brand_record, "dimensions"))

    palette_raw = brand_dna.get("palette") if isinstance(brand_dna.get("palette"), dict) else {}
    palette_hexes: list[str] = []
    for role in ("primary", "secondary", "accent", "background", "surface", "text_primary"):
        norm = _normalize_hex(str(palette_raw.get(role, "")))
        if norm and norm not in palette_hexes:
            palette_hexes.append(norm)
    for flat_field in ("primary_color", "secondary_color"):
        norm = _normalize_hex(str(_get_field(brand_record, flat_field, "")))
        if norm and norm not in palette_hexes:
            palette_hexes.append(norm)
    if not palette_hexes:
        palette_hexes = ["#111827", "#2563EB"]

    allowed_fonts: list[str] = []
    flat_font = str(_get_field(brand_record, "font", "") or "").strip()
    if flat_font:
        for part in re.split(r"[,/|]+", flat_font):
            cleaned = part.strip().strip("\"'")
            if cleaned and cleaned.lower() not in {f.lower() for f in allowed_fonts}:
                allowed_fonts.append(cleaned)

    font_pairing_id = str(brand_dna.get("font_pairing_id", "") or "").strip()
    if font_pairing_id:
        cfg_dir = data_dir or Settings().data_dir
        try:
            catalog = load_catalog(cfg_dir)
            for fp in catalog.font_pairings:
                if fp.id == font_pairing_id:
                    for fname in (fp.heading_font, fp.body_font):
                        if fname.lower() not in {f.lower() for f in allowed_fonts}:
                            allowed_fonts.append(fname)
                    break
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).debug("Catalog load skipped during font check: %s", exc)

    refusal_phrases: list[str] = []
    dos_and_donts = str(dimensions.get("dos_and_donts", "") or "")
    for line in re.split(r"[|\n;]+", dos_and_donts):
        stripped = line.strip()
        low = stripped.lower()
        if not stripped:
            continue
        if any(marker in low for marker in ("don't", "dont", "avoid", "never", "ban", "refuse", "no ")):
            cleaned = re.sub(
                r"^(?:don't|dont|do\s+not|avoid|never|ban|refuse)\s*:?\s*",
                "",
                stripped,
                flags=re.IGNORECASE,
            ).strip()
            cleaned = re.sub(r"^(?:no)\s+", "", cleaned, flags=re.IGNORECASE).strip()
            if len(cleaned) >= 4:
                refusal_phrases.append(cleaned)

    for rule in brand_dna.get("messaging_rules") or []:
        if isinstance(rule, str):
            low = rule.lower().strip()
            if any(low.startswith(prefix) for prefix in ("never ", "avoid ", "do not ", "don't ", "no ")):
                cleaned = re.sub(
                    r"^(?:never|avoid|do\s+not|don't|no)\s+(?:say|use|claim)?\s*",
                    "",
                    rule.strip(),
                    flags=re.IGNORECASE,
                ).strip(" .\"'")
                if len(cleaned) >= 4:
                    refusal_phrases.append(cleaned)

    return {
        "name": str(_get_field(brand_record, "name", "") or brand_dna.get("brand_name", "") or ""),
        "story": str(_get_field(brand_record, "story", "") or ""),
        "values": str(_get_field(brand_record, "values", "") or ""),
        "target_customers": str(_get_field(brand_record, "target_customers", "") or ""),
        "palette_hexes": palette_hexes,
        "allowed_fonts": allowed_fonts,
        "refusal_phrases": refusal_phrases,
        "brand_dna": brand_dna,
        "dimensions": dimensions,
    }


def _check_colors_and_contrast(
    content: str,
    palette_hexes: list[str],
    mode: Literal["80_guardrail", "20_creative"],
    hard_violations: list[dict[str, Any]],
    auto_fixes: list[str],
) -> None:
    threshold = 12.0 if mode == "80_guardrail" else 28.0
    palette_cols = [(hx, Color(hx).convert("srgb")) for hx in palette_hexes]

    found_hexes: list[str] = []
    for match in _HEX_COLOR_RE.findall(content):
        norm = _normalize_hex(match)
        if norm and norm not in found_hexes:
            found_hexes.append(norm)

    for hx in found_hexes:
        if hx in _NEUTRAL_HEXES:
            continue
        cand_col = Color(hx).convert("srgb")
        min_de = math.inf
        nearest_pal = palette_hexes[0]
        for pal_hx, pal_col in palette_cols:
            de = float(cand_col.delta_e(pal_col, method="2000"))
            if de < min_de:
                min_de = de
                nearest_pal = pal_hx
        if min_de > threshold:
            hard_violations.append(
                {
                    "rule": "color_delta_e",
                    "severity": "error",
                    "found": hx,
                    "nearest_palette": nearest_pal,
                    "delta_e": round(min_de, 2),
                    "threshold": threshold,
                    "message": (
                        f"Color {hx} deviates from brand palette by ΔE={min_de:.1f} "
                        f"(limit {threshold:.1f} in {mode})."
                    ),
                }
            )
            auto_fixes.append(f"Replace {hx} with brand palette color {nearest_pal}.")

    # WCAG 2.1 contrast check when CSS color: and background/background-color: appear
    pairs: list[tuple[str, str]] = []
    for m in _CSS_BLOCK_RE.finditer(content):
        block = m.group(1) or m.group(2) or ""
        fgs = [_normalize_hex(c) for c in _FG_COLOR_RE.findall(block)]
        bgs = [_normalize_hex(c) for c in _BG_COLOR_RE.findall(block)]
        for fg in fgs:
            for bg in bgs:
                if fg and bg:
                    pairs.append((fg, bg))

    if not pairs:
        fgs = [_normalize_hex(c) for c in _FG_COLOR_RE.findall(content)]
        bgs = [_normalize_hex(c) for c in _BG_COLOR_RE.findall(content)]
        for fg in fgs:
            for bg in bgs:
                if fg and bg:
                    pairs.append((fg, bg))

    seen_pairs: set[tuple[str, str]] = set()
    for fg, bg in pairs:
        if (fg, bg) in seen_pairs:
            continue
        seen_pairs.add((fg, bg))
        ratio = float(Color(fg).convert("srgb").contrast(Color(bg).convert("srgb"), method="wcag21"))
        if ratio < 4.5:
            hard_violations.append(
                {
                    "rule": "wcag_contrast",
                    "severity": "error",
                    "foreground": fg,
                    "background": bg,
                    "contrast_ratio": round(ratio, 2),
                    "threshold": 4.5,
                    "message": f"WCAG 2.1 contrast between {fg} and {bg} is {ratio:.2f}:1 (minimum 4.5:1).",
                }
            )
            auto_fixes.append(f"Increase contrast between {fg} and {bg} to at least 4.5:1.")


def _check_fonts(
    content: str,
    allowed_fonts: list[str],
    hard_violations: list[dict[str, Any]],
    auto_fixes: list[str],
) -> None:
    if not allowed_fonts:
        return
    declarations = _FONT_FAMILY_RE.findall(content)
    if not declarations:
        return
    allowed_lower = [f.lower() for f in allowed_fonts]
    for decl in declarations:
        decl_low = decl.lower()
        if not any(af in decl_low for af in allowed_lower):
            hard_violations.append(
                {
                    "rule": "typography",
                    "severity": "error",
                    "found": decl.strip(),
                    "expected": allowed_fonts,
                    "message": f"font-family '{decl.strip()}' does not reference approved brand fonts ({', '.join(allowed_fonts)}).",
                }
            )
            auto_fixes.append(f"Use approved brand font-family: {allowed_fonts[0]}.")


def _check_banned_phrases(
    content: str,
    refusal_phrases: list[str],
    hard_violations: list[dict[str, Any]],
    auto_fixes: list[str],
) -> None:
    plain = _TAG_STRIP_RE.sub(" ", _STYLE_STRIP_RE.sub(" ", content))
    lowered = " ".join(plain.lower().split())

    for cliche in _SLOP_CLICHES:
        if cliche in lowered:
            hard_violations.append(
                {
                    "rule": "ai_slop",
                    "severity": "error",
                    "phrase": cliche,
                    "message": f"Generic AI slop phrase detected: '{cliche}'.",
                }
            )
            auto_fixes.append(f"Remove generic cliche '{cliche}' and use grounded product facts.")

    for phrase in refusal_phrases:
        low_phrase = phrase.lower().strip()
        if not low_phrase:
            continue
        direct_hit = low_phrase in lowered and not re.search(
            rf"\b(?:no|never|not|without|avoid)\s+{re.escape(low_phrase)}",
            lowered,
        )
        semantic_hit = _contradicts_refusal(lowered, [phrase]) is not None
        if direct_hit or semantic_hit:
            hard_violations.append(
                {
                    "rule": "brand_refusal",
                    "severity": "error",
                    "phrase": phrase,
                    "message": f"Content violates brand refusal / don't rule: '{phrase}'.",
                }
            )
            auto_fixes.append(f"Remove or rewrite copy conflicting with refusal '{phrase}'.")


def _deterministic_soft_score(content: str, ctx: dict[str, Any]) -> tuple[float, list[str]]:
    """Compute lexical alignment score (0.0..1.0) against brand story, values, tone, and beliefs."""
    plain = _TAG_STRIP_RE.sub(" ", _STYLE_STRIP_RE.sub(" ", content))
    content_tokens = {
        tok for tok in re.findall(r"[a-z0-9]+", plain.lower()) if len(tok) >= 3 and tok not in _STOPWORDS
    }

    brand_dna = ctx["brand_dna"]
    ref_parts = [
        ctx["name"],
        ctx["story"],
        ctx["values"],
        ctx["target_customers"],
        str(brand_dna.get("tagline", "") or ""),
        str(brand_dna.get("positioning_statement", "") or ""),
        " ".join(brand_dna.get("tone_tags") or []),
        " ".join(brand_dna.get("messaging_rules") or []),
    ]
    for pillar in brand_dna.get("belief_pillars") or []:
        if isinstance(pillar, dict):
            ref_parts.append(str(pillar.get("claim", "") or ""))
            ref_parts.append(str(pillar.get("verbatim_quote", "") or ""))

    ref_tokens = {
        tok
        for tok in re.findall(r"[a-z0-9]+", " ".join(ref_parts).lower())
        if len(tok) >= 3 and tok not in _STOPWORDS
    }

    if not content_tokens:
        return 0.65, ["Minimal readable copy found; visual-only check scored conservatively."]

    overlap = content_tokens & ref_tokens
    brand_name_hit = bool(ctx["name"].strip() and ctx["name"].strip().lower() in plain.lower())

    overlap_ratio = len(overlap) / max(1, min(len(content_tokens), 12))
    score = 0.52 + min(0.36, overlap_ratio * 0.45) + (0.10 if brand_name_hit else 0.0)
    score = round(max(0.0, min(0.98, score)), 2)

    notes: list[str] = []
    if overlap:
        sample = ", ".join(sorted(overlap)[:5])
        notes.append(f"Lexical alignment matches brand concepts: {sample}.")
    else:
        notes.append("Low lexical overlap with brand story, values, or belief pillars.")
    return score, notes


def _gemini_soft_eval(
    content: str,
    task_type: str,
    mode: str,
    ctx: dict[str, Any],
    gemini_api_key: str,
) -> tuple[float, list[str], list[str]] | None:
    if not gemini_api_key.strip():
        return None
    try:
        client = genai.Client(api_key=gemini_api_key.strip())
        brand_dna = ctx["brand_dna"]
        prompt = (
            f"Evaluate this {task_type} output in {mode} mode for brand voice & taste alignment.\n"
            f"Brand Name: {ctx['name']}\n"
            f"Story: {ctx['story']}\n"
            f"Values: {ctx['values']}\n"
            f"Tagline: {brand_dna.get('tagline', '')}\n"
            f"Tone Tags: {brand_dna.get('tone_tags', [])}\n\n"
            f"OUTPUT TO EVALUATE:\n{content[:4000]}"
        )
        response = client.models.generate_content(
            model=Settings().gemini_text_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=_SoftEvalResponse,
                temperature=0.2,
            ),
        )
        parsed = _SoftEvalResponse.model_validate_json((response.text or "").strip())
        return round(parsed.score, 2), parsed.notes, parsed.auto_fixes
    except Exception:  # noqa: BLE001
        return None


def verify_brand_output(
    content: str,
    task_type: str,
    mode: Literal["80_guardrail", "20_creative"],
    brand_record: Any,
    gemini_api_key: str = "",
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """Verify generated UI/copy/asset against deterministic brand science and soft taste."""
    ctx = _extract_brand_context(brand_record, data_dir=data_dir)
    hard_violations: list[dict[str, Any]] = []
    auto_fixes: list[str] = []

    _check_colors_and_contrast(content, ctx["palette_hexes"], mode, hard_violations, auto_fixes)
    _check_fonts(content, ctx["allowed_fonts"], hard_violations, auto_fixes)
    _check_banned_phrases(content, ctx["refusal_phrases"], hard_violations, auto_fixes)

    gemini_result = _gemini_soft_eval(content, task_type, mode, ctx, gemini_api_key)
    if gemini_result is not None:
        score, soft_notes, llm_fixes = gemini_result
        for fix in llm_fixes:
            if fix not in auto_fixes:
                auto_fixes.append(fix)
    else:
        score, soft_notes = _deterministic_soft_score(content, ctx)

    borderline = 0.55 <= score < 0.78
    human_review_required = (mode == "20_creative") or borderline

    escalation_reason: str | None = None
    if mode == "20_creative" and hard_violations:
        escalation_reason = "20% creative mode output has hard brand guardrail deviations requiring human review."
    elif mode == "20_creative":
        escalation_reason = "20% creative mode requires human taste review before publishing."
    elif borderline:
        escalation_reason = f"Borderline brand alignment score ({score:.2f}); human review recommended."

    passed = (len(hard_violations) == 0) and (score >= 0.55)

    return {
        "passed": passed,
        "score": score,
        "mode": mode,
        "task_type": task_type,
        "hard_violations": hard_violations,
        "soft_notes": soft_notes,
        "human_review_required": human_review_required,
        "escalation_reason": escalation_reason,
        "auto_fixes": auto_fixes,
    }
