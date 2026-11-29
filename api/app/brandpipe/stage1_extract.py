"""Stage 1: Extract grounded CompanyProfile and deterministically verify verbatim quotes."""

from pathlib import Path

from app.brandpipe.llm_client import GeminiClient
from app.brandpipe.schemas import AssumptionFlag, CompanyProfile, NormalizedInput

_CANONICAL_SECTORS = (
    "healthtech",
    "baeckerei_meisterbetriebe",
    "b2b_devtools",
    "bigtech_startup",
)

_STAGE1_SYSTEM_INSTRUCTION = (
    "You are an operational business analyst, NOT a branding agency. "
    "Do NOT write marketing fluff, taglines, or creative brand copy. "
    "Extract only concrete operational realities, target customers, switching triggers, "
    "non-negotiable refusals, and operational beliefs strictly grounded in the source text. "
    "Every operational_belief MUST include an exact verbatim substring copied from the input."
)


def _normalize_ws(text: str) -> str:
    return " ".join(text.split()).lower()


def verify_quotes(profile: CompanyProfile, raw_text: str) -> CompanyProfile:
    """Deterministically verify each GroundedBelief verbatim_quote against normalized raw_text."""
    normalized_raw = _normalize_ws(raw_text)
    verified_beliefs = []
    for belief in profile.operational_beliefs:
        normalized_quote = _normalize_ws(belief.verbatim_quote)
        is_verified = bool(normalized_quote) and normalized_quote in normalized_raw
        verified_beliefs.append(belief.model_copy(update={"quote_verified": is_verified}))

    return profile.model_copy(update={"operational_beliefs": verified_beliefs})


def extract_profile(
    norm_input: NormalizedInput,
    run_id: str,
    client: GeminiClient,
    run_dir: Path | None = None,
) -> CompanyProfile:
    """Extract a grounded CompanyProfile from normalized input and verify quotes."""
    skipped_note = (
        f"Skipped/timed-out interview blocks: {', '.join(norm_input.skipped_blocks)}"
        if norm_input.skipped_blocks
        else "No skipped blocks."
    )

    prompt = (
        "Analyze the following founder/company operational input and output a CompanyProfile.\n\n"
        f"Metadata:\n"
        f"- run_id: {run_id}\n"
        f"- input_hash: {norm_input.input_hash}\n"
        f"- source_type: {norm_input.source_type}\n"
        f"- {skipped_note}\n\n"
        "Instructions:\n"
        f"1. For `inferred_sector`, prefer one of the canonical sector IDs "
        f"({', '.join(_CANONICAL_SECTORS)}) if the business clearly fits; otherwise use a concise "
        "lowercase snake_case slug.\n"
        "2. For every item in `operational_beliefs`, `verbatim_quote` MUST be an exact verbatim "
        "substring from the input text below, and `source_ref` must identify where it came from "
        "(e.g., `B3_INTERNAL_PROCEDURE` or `line_group_2`).\n"
        "3. Surface 2 to 3 `low_confidence_assumptions` for fields inferred under uncertainty "
        "(such as `working_name`, `inferred_sector`, `target_group`, or `switching_trigger`).\n"
        "4. Capture explicit constraints or things the founder rejects in `non_negotiable_refusals`.\n\n"
        "INPUT TEXT:\n"
        f"{norm_input.raw_text}"
    )

    extracted = client.generate_structured(
        prompt=prompt,
        schema=CompanyProfile,
        system_instruction=_STAGE1_SYSTEM_INSTRUCTION,
    )

    normalized_sector = extracted.inferred_sector.strip().lower().replace(" ", "_") or "unknown"
    profile = extracted.model_copy(
        update={
            "schema_version": "1.0",
            "run_id": run_id,
            "input_hash": norm_input.input_hash,
            "inferred_sector": normalized_sector,
        }
    )
    profile = verify_quotes(profile, norm_input.raw_text)

    word_count = len(norm_input.raw_text.split())
    if (word_count < 80 or bool(norm_input.skipped_blocks)) and len(
        profile.low_confidence_assumptions
    ) < 2:
        reasons = []
        if word_count < 80:
            reasons.append(f"short input ({word_count} words)")
        if norm_input.skipped_blocks:
            reasons.append(f"skipped blocks ({', '.join(norm_input.skipped_blocks)})")
        sparse_flag = AssumptionFlag(
            field_name="input_completeness",
            inferred_value="partial_context",
            reason=f"Context may be incomplete due to {' and '.join(reasons)}.",
            confidence="low",
        )
        profile = profile.model_copy(
            update={
                "low_confidence_assumptions": [
                    *profile.low_confidence_assumptions,
                    sparse_flag,
                ]
            }
        )

    if run_dir is not None:
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "01_profile.json").write_text(
            profile.model_dump_json(indent=2),
            encoding="utf-8",
        )

    return profile
