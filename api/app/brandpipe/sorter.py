"""Inbound & Bottom-Up Branding Sorter: separates intentional brand signals from shortcuts/slop."""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from typing import Any

from coloraide import Color

_BUZZWORD_PHRASES: tuple[str, ...] = (
    "100% guaranteed",
    "synergy",
    "synergistic",
    "paradigm shift",
    "seamless workflow",
    "unverified scoop",
    "clickbait",
)

_NEGATION_PREFIX_RE = re.compile(
    r"^(?:no|never|do\s+not|don't|dont|avoid|refuse|zero|skip)\s+",
    re.IGNORECASE,
)
_ITEM_NEGATION_RE = re.compile(
    r"\b(?:no|never|not|without|zero|refuse|refuses|skip|skips|avoid|avoids|don't|do not)\b",
    re.IGNORECASE,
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
        "with",
        "your",
    }
)
_COLOR_KINDS = frozenset({"color", "hex", "palette", "css_color"})
_HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


def _stem_token(tok: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if len(tok) > len(suffix) + 3 and tok.endswith(suffix):
            return tok[: -len(suffix)]
    return tok


def _content_tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {_stem_token(w) for w in words if len(w) >= 3 and w not in _STOPWORDS}


def _is_valid_color(value: str) -> bool:
    cleaned = value.strip()
    if not cleaned:
        return False
    if cleaned.startswith("#") and not _HEX_RE.fullmatch(cleaned):
        return False
    try:
        col = Color(cleaned).convert("srgb")
        return not any(math.isnan(c) for c in col.coords())
    except (ValueError, TypeError, ArithmeticError):
        return False


def _contradicts_refusal(text: str, refusals: Sequence[str]) -> str | None:
    """Return the matched refusal if text promotes a forbidden concept from non_negotiable_refusals."""
    lowered = text.lower().strip()
    if not lowered:
        return None

    item_tokens = _content_tokens(lowered)
    has_item_negation = bool(_ITEM_NEGATION_RE.search(lowered))

    for refusal in refusals:
        cleaned_ref = refusal.strip()
        if not cleaned_ref:
            continue
        stripped_ref = _NEGATION_PREFIX_RE.sub("", cleaned_ref.lower()).strip()
        if not stripped_ref:
            continue

        # Direct substring match of forbidden concept without negation in candidate text.
        if stripped_ref in lowered and not has_item_negation:
            return cleaned_ref

        ref_tokens = _content_tokens(stripped_ref)
        if not ref_tokens:
            continue
        overlap = item_tokens & ref_tokens
        if has_item_negation:
            continue
        if len(ref_tokens) <= 2 and overlap == ref_tokens:
            return cleaned_ref
        if len(overlap) >= max(2, math.ceil(len(ref_tokens) * 0.5)):
            return cleaned_ref

    return None


def sort_brand_candidates(
    items: list[dict[str, Any]],
    non_negotiable_refusals: Sequence[str] = (),
) -> dict[str, list[dict[str, Any]]]:
    """Filter inbound/bottom-up brand candidates into `accepted` and `quarantined` buckets."""
    accepted: list[dict[str, Any]] = []
    quarantined: list[dict[str, Any]] = []

    for raw_item in items:
        item = dict(raw_item)
        kind = str(item.get("kind", "")).strip().lower()
        value = str(item.get("value", "")).strip()
        lowered = value.lower()

        reason: str | None = None

        if not value:
            reason = "Empty candidate value."
        elif kind in _COLOR_KINDS or value.startswith("#"):
            if not _is_valid_color(value):
                reason = f"Invalid color token: {value}"
            elif item.get("occurrences") is not None and int(item["occurrences"]) == 1:
                reason = f"One-off CSS color shortcut (occurrences == 1): {value}"
            elif item.get("contrast_ratio") is not None and float(item["contrast_ratio"]) < 3.0:
                reason = f"Unreadable color contrast ratio ({item['contrast_ratio']} < 3.0): {value}"
        else:
            if item.get("contrast_ratio") is not None and float(item["contrast_ratio"]) < 3.0:
                reason = f"Unreadable contrast ratio ({item['contrast_ratio']} < 3.0)."
            else:
                for phrase in _BUZZWORD_PHRASES:
                    if phrase in lowered:
                        reason = f"Ungrounded hype/buzzword detected: '{phrase}'."
                        break
                if reason is None and non_negotiable_refusals:
                    matched_refusal = _contradicts_refusal(value, non_negotiable_refusals)
                    if matched_refusal is not None:
                        reason = f"Contradicts non-negotiable refusal: '{matched_refusal}'."

        if reason is not None:
            item["reason"] = reason
            quarantined.append(item)
        else:
            accepted.append(item)

    return {"accepted": accepted, "quarantined": quarantined}
