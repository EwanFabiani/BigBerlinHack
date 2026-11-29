"""Canonical brand catalog, recommended attribute definitions, and response mappers."""

import re
from typing import Any, Iterable

ALLOWED_VALUE_TYPES: tuple[str, ...] = (
    "text",
    "markdown",
    "tags",
    "color",
    "font",
    "url",
    "json",
)

ALLOWED_ASSET_KINDS: tuple[str, ...] = (
    "logo",
    "icon",
    "image",
    "pdf",
    "document",
    "url",
)

PROFILE_MUTABLE_FIELDS: tuple[str, ...] = (
    "display_name",
    "brand_stage",
    "website_url",
    "primary_color",
    "secondary_color",
    "main_font",
    "tagline",
    "ai_summary_markdown",
)

# 8 canonical "should-have" attributes: (category, key, label, value_type, hint)
RECOMMENDED_BRAND_BLOCKS: tuple[tuple[str, str, str, str, str], ...] = (
    (
        "identity",
        "story",
        "Origin & Brand Story",
        "markdown",
        "Why the company exists, how it started, and the core narrative.",
    ),
    (
        "identity",
        "values",
        "Core Values",
        "tags",
        "3–6 guiding principles that shape product and communication.",
    ),
    (
        "identity",
        "target_audience",
        "Target Audience & ICP",
        "text",
        "Who you build for, their roles, and what problems matter most to them.",
    ),
    (
        "identity",
        "differentiators",
        "What Makes Us Uniquely Us",
        "markdown",
        "Your unfair edge, positioning, and why customers choose you.",
    ),
    (
        "voice",
        "tone_of_voice",
        "Tone of Voice & Personality",
        "text",
        "How the brand sounds (e.g. crisp, technical, warm, bold).",
    ),
    (
        "voice",
        "dos_and_donts",
        "Messaging Do's & Don'ts",
        "markdown",
        "Phrases and stylistic habits to embrace vs. buzzwords to avoid.",
    ),
    (
        "typography",
        "main_font",
        "Primary Typeface",
        "font",
        "Main UI and body font family.",
    ),
    (
        "colors",
        "accent_color",
        "Accent / Highlight Color",
        "color",
        "Supporting accent or call-to-action hex color.",
    ),
)

RECOMMENDED_BY_PAIR: dict[tuple[str, str], tuple[str, str, str, str, str]] = {
    (cat, key): (cat, key, label, value_type, hint)
    for cat, key, label, value_type, hint in RECOMMENDED_BRAND_BLOCKS
}


def slugify_identifier(raw: str, fallback: str = "custom") -> str:
    """Normalize a category or key into lowercase underscore snake_case."""
    cleaned = re.sub(r"[^a-z0-9_]+", "_", raw.strip().lower().replace("-", "_").replace(" ", "_"))
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned or fallback


def is_empty_block_value(val: Any) -> bool:
    """Return True when a BrandBlock's JSON value is empty/unfilled."""
    if val is None:
        return True
    if isinstance(val, str):
        return not val.strip()
    if isinstance(val, (list, tuple, set, dict)):
        return len(val) == 0
    return False


def compute_missing_recommended(blocks: Iterable[Any]) -> list[dict[str, str]]:
    """Return missing or empty canonical brand block definitions."""
    filled_pairs: set[tuple[str, str]] = set()
    for block in blocks:
        cat = str(getattr(block, "category", "") or (block.get("category", "") if isinstance(block, dict) else ""))
        key = str(getattr(block, "key", "") or (block.get("key", "") if isinstance(block, dict) else ""))
        val = getattr(block, "value_json", None) if not isinstance(block, dict) else block.get("value")
        if hasattr(block, "value") and not hasattr(block, "value_json"):
            val = getattr(block, "value")
        if cat and key and not is_empty_block_value(val):
            filled_pairs.add((cat.strip().lower(), key.strip().lower()))

    missing: list[dict[str, str]] = []
    for cat, key, label, value_type, hint in RECOMMENDED_BRAND_BLOCKS:
        if (cat, key) not in filled_pairs:
            missing.append(
                {
                    "category": cat,
                    "key": key,
                    "qualified_key": f"{cat}:{key}",
                    "label": label,
                    "value_type": value_type,
                    "hint": hint,
                }
            )
    return missing
