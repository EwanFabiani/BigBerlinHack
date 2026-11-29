"""Stage 5 (optional): Economic-psychological evaluation and concept image generation."""

from pathlib import Path

from app.brandpipe.llm_client import GeminiClient
from app.brandpipe.schemas import (
    BrandDNA,
    CompanyProfile,
    CriterionId,
    DeviationReport,
    TradeoffReport,
)

_RUBRIC_CRITERIA: tuple[CriterionId, ...] = (
    "optimal_distinctiveness_maya",
    "processing_fluency",
    "costly_signaling",
    "asset_coherence",
)

_EVAL_SYSTEM_INSTRUCTION = (
    "You are an economic and behavioral brand strategist evaluating a BrandDNA configuration "
    "without altering any tokens. Assess it strictly on the 4-criterion rubric and surface concrete "
    "pairwise tradeoffs citing exact token names and values."
)


def run_econ_psych_eval(
    profile: CompanyProfile,
    active_dna: BrandDNA,
    scores: DeviationReport,
    client: GeminiClient,
    run_dir: Path | None = None,
) -> TradeoffReport:
    """Evaluate active BrandDNA on the 4-criterion econ/psych rubric without mutating it."""
    prompt = (
        "Evaluate the active BrandDNA configuration using the fixed 4-criterion rubric and "
        "return a TradeoffReport.\n\n"
        "FIXED RUBRIC CRITERIA (include all 4 criterion_id values exactly once):\n"
        "1. optimal_distinctiveness_maya — Balance between category familiarity and memorable differentiation.\n"
        "2. processing_fluency — Cognitive ease of typography, palette contrast, and motif legibility.\n"
        "3. costly_signaling — Credibility of operational proof and restraint vs cheap generic claims.\n"
        "4. asset_coherence — Alignment across palette, font_pairing_id, tone_tags, motif, and verbal rules.\n\n"
        "REQUIREMENTS:\n"
        f"- Set slider_evaluated = {scores.current_slider}.\n"
        "- Include concrete PairwiseTradeoff records in `tradeoffs` referencing actual tokens "
        "(e.g., `palette`, `font_pairing_id`, `tone_tags`, `current_z_score`) in `affected_tokens`.\n"
        "- Do NOT propose mutating the tokens; only evaluate what is active.\n\n"
        f"DEVIATION METRICS:\n"
        f"- sector_id: {scores.sector_id} ({scores.sector_display_name})\n"
        f"- current_slider: {scores.current_slider}\n"
        f"- current_z_score: {scores.current_z_score:.3f}\n"
        f"- zone_label: {scores.zone_label}\n"
        f"- recommended_slider_default: {scores.recommended_slider_default}\n\n"
        f"ACTIVE BRAND DNA:\n{active_dna.model_dump_json(indent=2)}\n\n"
        f"COMPANY PROFILE:\n{profile.model_dump_json(indent=2)}"
    )

    report = client.generate_structured(
        prompt=prompt,
        schema=TradeoffReport,
        system_instruction=_EVAL_SYSTEM_INSTRUCTION,
    )

    criterion_order = {cid: idx for idx, cid in enumerate(_RUBRIC_CRITERIA)}
    sorted_criteria = sorted(
        report.criteria,
        key=lambda item: criterion_order.get(item.criterion_id, len(_RUBRIC_CRITERIA)),
    )

    final_report = report.model_copy(
        update={
            "schema_version": "1.0",
            "rubric_version": "1.0",
            "slider_evaluated": scores.current_slider,
            "criteria": sorted_criteria,
        }
    )

    if run_dir is not None:
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "04_tradeoffs.json").write_text(
            final_report.model_dump_json(indent=2),
            encoding="utf-8",
        )

    return final_report


def build_image_prompt(active_dna: BrandDNA, profile: CompanyProfile) -> str:
    """Build a text-free geometric brand-mark and moodboard prompt locked to BrandDNA tokens."""
    palette = active_dna.palette
    motif = active_dna.svg_motif
    tones = ", ".join(active_dna.tone_tags) if active_dna.tone_tags else "minimal, precise"
    sector = profile.inferred_sector.replace("_", " ")

    return (
        f"Minimalist abstract geometric brand mark and tactile material moodboard for a {sector} "
        f"venture, centered around a {motif.primitive} geometric composition "
        f"(angularity {motif.angularity:.2f}, structural density {motif.density}/6). "
        f"Mood and aesthetic: {tones}. "
        f"Strictly locked color palette: background {palette.background}, surface {palette.surface}, "
        f"primary forms {palette.primary}, secondary shapes {palette.secondary}, "
        f"and restrained highlight accent {palette.accent}. "
        "Clean flat studio lighting, crisp vector-inspired composition, high craft. "
        "NO text, NO letters, NO words, NO typography, NO numbers, NO watermarks, NO logos with writing."
    )


def run_concept_image(
    active_dna: BrandDNA,
    profile: CompanyProfile,
    client: GeminiClient,
) -> bytes | None:
    """Generate a concept image for the active BrandDNA, returning None if unavailable."""
    prompt = build_image_prompt(active_dna, profile)
    return client.generate_concept_image(prompt)
