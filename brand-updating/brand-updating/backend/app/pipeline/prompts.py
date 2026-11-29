from __future__ import annotations

import json

from app.models import BrandDimension, RiskLevel
from app.schemas import BrandContextSnapshot, CandidateSignal


def build_evaluation_prompt(
    signal: CandidateSignal,
    brand_context: BrandContextSnapshot,
) -> str:
    """Build a structured JSON evaluation prompt against the current brand context."""
    dimensions_json = json.dumps(brand_context.dimensions, indent=2, ensure_ascii=False)
    valid_dimensions = ", ".join(dim.value for dim in BrandDimension)
    valid_risk_levels = ", ".join(level.value for level in RiskLevel)
    domains = ", ".join(brand_context.canonical_domains) or "none"
    handles = json.dumps(brand_context.social_handles, ensure_ascii=False)

    return (
        "You are an AI Brand Governance Evaluator.\n"
        "Analyze the incoming candidate signal against the authoritative brand context and return STRICT JSON only.\n\n"
        "=== BRAND CONTEXT ===\n"
        f"Brand Name: {brand_context.brand_name} (ID: {brand_context.brand_id}, Version: {brand_context.version})\n"
        f"Canonical Domains: {domains}\n"
        f"Social Handles: {handles}\n"
        f"Current Dimensions:\n{dimensions_json}\n\n"
        "=== CANDIDATE SIGNAL ===\n"
        f"Source Label: {signal.source_label}\n"
        f"Channel Hint: {signal.channel_hint}\n"
        f"Author: {signal.author}\n"
        f"Sender Email: {signal.sender_email or 'N/A'}\n"
        f"URL: {signal.url or 'N/A'}\n"
        f"Published At: {signal.published_at}\n"
        f"Provenance Verified: {signal.provenance_verified}\n"
        f"Title: {signal.title}\n"
        f"Content:\n{signal.content}\n\n"
        "=== OUTPUT REQUIREMENTS ===\n"
        "Return a single JSON object matching this exact schema (no markdown, no extra commentary):\n"
        "{\n"
        '  "reliability_score": <float between 0.0 and 1.0>,\n'
        '  "reliability_reason": "<concise justification of source credibility and corroboration>",\n'
        '  "has_material_change": <boolean: true only if the signal requires updating a brand dimension>,\n'
        '  "drafts": [\n'
        "    {\n"
        f'      "dimension": "<one of: {valid_dimensions}>",\n'
        '      "title": "<short human-readable title>",\n'
        '      "summary": "<1-2 sentence summary of the proposed update>",\n'
        '      "before_value": "<exact current value from brand_context.dimensions[dimension]>",\n'
        '      "after_value": "<crisp updated value for that dimension>",\n'
        '      "rationale": "<why this signal warrants updating this dimension>",\n'
        '      "citations": ["<source url or source label>"],\n'
        f'      "risk_level": "<one of: {valid_risk_levels}>",\n'
        '      "risk_reason": "<why this risk level applies>"\n'
        "    }\n"
        "  ]\n"
        "}\n"
        "Rules:\n"
        "- For rumors, unconfirmed leaks, clickbait, or anonymous gossip: set reliability_score < 0.50, has_material_change = false, drafts = [].\n"
        "- For routine noise with no brand impact: set has_material_change = false, drafts = [].\n"
        "- Strategic positioning pivots are HIGH risk; tone/visual style shifts are MEDIUM risk; concrete verified factual updates are LOW risk.\n"
    )
