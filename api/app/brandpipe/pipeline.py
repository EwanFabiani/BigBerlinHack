"""Stateless pipeline orchestrator coordinating Stages 1-5 and local run artifacts."""

from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel

from app.brandpipe.config import Settings
from app.brandpipe.ingest import normalize_input
from app.brandpipe.llm_client import GeminiClient
from app.brandpipe.schemas import (
    BrandAnchorSet,
    BrandDNA,
    CompanyProfile,
    DemoFixture,
    DesignCatalog,
    DeviationReport,
    SectorBaselineCorpus,
    TradeoffReport,
)
from app.brandpipe.stage1_extract import extract_profile
from app.brandpipe.stage2_synthesize import apply_assumption_overrides, synthesize_anchors
from app.brandpipe.stage3_deviation import score_anchors, update_slider_score
from app.brandpipe.stage4_render import render_brand_board_html, resolve_active_dna
from app.brandpipe.stage5_optional import run_concept_image, run_econ_psych_eval


class PipelineRunState(BaseModel):
    """In-memory and disk-backed state for an active brandpipe run."""

    run_id: str
    run_dir: Path
    is_offline_fixture: bool
    fixture_id: str | None = None
    profile: CompanyProfile
    anchors: BrandAnchorSet
    scores: DeviationReport
    active_dna: BrandDNA
    tradeoffs: TradeoffReport | None = None
    concept_image_b64: str | None = None


@lru_cache(maxsize=4)
def load_catalog(data_dir: Path) -> DesignCatalog:
    """Load and cache the curated design catalog."""
    return DesignCatalog.model_validate_json((data_dir / "design_catalog.json").read_text("utf-8"))


@lru_cache(maxsize=4)
def load_corpus(data_dir: Path) -> SectorBaselineCorpus:
    """Load and cache the static sector baseline corpus."""
    return SectorBaselineCorpus.model_validate_json(
        (data_dir / "sector_baselines.json").read_text("utf-8")
    )


@lru_cache(maxsize=4)
def load_fixtures(data_dir: Path) -> dict[str, DemoFixture]:
    """Load and cache offline demo fixtures keyed by fixture_id."""
    fixtures: dict[str, DemoFixture] = {}
    fixtures_dir = data_dir / "fixtures"
    if not fixtures_dir.exists():
        return fixtures
    for path in sorted(fixtures_dir.glob("fixture_*.json")):
        fixture = DemoFixture.model_validate_json(path.read_text("utf-8"))
        fixtures[fixture.fixture_id] = fixture
    return fixtures


def _write_json(path: Path, model: BaseModel) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(model.model_dump_json(indent=2), encoding="utf-8")


def run_first_pass(
    raw_text: str,
    settings: Settings | None = None,
    client: GeminiClient | None = None,
    fixture_id: str | None = None,
) -> PipelineRunState:
    """Execute Stages 1->2->3->4 in one pass with zero mandatory dialogue."""
    cfg = settings or Settings()
    catalog = load_catalog(cfg.data_dir)
    corpus = load_corpus(cfg.data_dir)

    run_id = uuid4().hex[:12]
    run_dir = cfg.runs_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    if fixture_id is not None:
        fixtures = load_fixtures(cfg.data_dir)
        if fixture_id not in fixtures:
            raise ValueError(f"Unknown offline demo fixture: {fixture_id}")
        fixture = fixtures[fixture_id]
        profile = fixture.profile.model_copy(update={"run_id": run_id})
        anchors = fixture.anchors.model_copy(update={"run_id": run_id})
        _write_json(run_dir / "01_profile.json", profile)
        _write_json(run_dir / "02_brand_anchors.json", anchors)
        is_offline = True
    else:
        llm = client or GeminiClient(cfg)
        if not llm.has_api_key():
            raise RuntimeError("GEMINI_API_KEY is not configured for Live Mode.")
        norm_input = normalize_input(raw_text, max_tokens=cfg.max_input_tokens)
        profile = extract_profile(norm_input, run_id=run_id, client=llm, run_dir=run_dir)
        anchors = synthesize_anchors(profile, corpus, catalog, client=llm, run_dir=run_dir)
        is_offline = False

    scores = score_anchors(
        anchors=anchors,
        inferred_sector=profile.inferred_sector,
        corpus=corpus,
        catalog=catalog,
        current_slider=50,
        run_dir=run_dir,
    )
    default_slider = scores.recommended_slider_default
    scores = update_slider_score(scores, default_slider)
    _write_json(run_dir / "03_scores.json", scores)
    active_dna = resolve_active_dna(
        anchors,
        default_slider,
        run_dir=run_dir,
        non_negotiable_refusals=profile.non_negotiable_refusals,
    )

    return PipelineRunState(
        run_id=run_id,
        run_dir=run_dir,
        is_offline_fixture=is_offline,
        fixture_id=fixture_id,
        profile=profile,
        anchors=anchors,
        scores=scores,
        active_dna=active_dna,
    )


def update_slider(state: PipelineRunState, slider_value: int) -> PipelineRunState:
    """Re-score deviation and interpolate active BrandDNA locally in <50ms."""
    clamped = max(0, min(100, int(slider_value)))
    updated_scores = update_slider_score(state.scores, clamped)
    _write_json(state.run_dir / "03_scores.json", updated_scores)
    updated_dna = resolve_active_dna(
        state.anchors,
        clamped,
        run_dir=state.run_dir,
        non_negotiable_refusals=state.profile.non_negotiable_refusals,
    )
    return state.model_copy(
        update={
            "scores": updated_scores,
            "active_dna": updated_dna,
        }
    )


def rerun_with_overrides(
    state: PipelineRunState,
    overrides: dict[str, str],
    settings: Settings | None = None,
    client: GeminiClient | None = None,
) -> PipelineRunState:
    """Patch 01_profile.json without re-ingesting raw text and re-run Stages 2->3->4."""
    cfg = settings or Settings()
    catalog = load_catalog(cfg.data_dir)
    corpus = load_corpus(cfg.data_dir)
    llm = client or GeminiClient(cfg)

    updated_profile = apply_assumption_overrides(state.profile, overrides)
    _write_json(state.run_dir / "01_profile.json", updated_profile)

    if not state.is_offline_fixture and llm.has_api_key():
        updated_anchors = synthesize_anchors(
            updated_profile, corpus, catalog, client=llm, run_dir=state.run_dir
        )
    else:
        new_name = updated_profile.working_name
        patched_anchors = [
            anchor.model_copy(update={"brand_name": new_name}) if new_name else anchor
            for anchor in state.anchors.anchors
        ]
        updated_anchors = state.anchors.model_copy(
            update={
                "sector_id": updated_profile.inferred_sector,
                "anchors": patched_anchors,
            }
        )
        _write_json(state.run_dir / "02_brand_anchors.json", updated_anchors)

    current_slider = state.scores.current_slider
    updated_scores = score_anchors(
        anchors=updated_anchors,
        inferred_sector=updated_profile.inferred_sector,
        corpus=corpus,
        catalog=catalog,
        current_slider=current_slider,
        run_dir=state.run_dir,
    )
    updated_dna = resolve_active_dna(
        updated_anchors,
        current_slider,
        run_dir=state.run_dir,
        non_negotiable_refusals=updated_profile.non_negotiable_refusals,
    )

    return state.model_copy(
        update={
            "profile": updated_profile,
            "anchors": updated_anchors,
            "scores": updated_scores,
            "active_dna": updated_dna,
            "tradeoffs": None,
        }
    )


def run_optional_tradeoffs(
    state: PipelineRunState,
    settings: Settings | None = None,
    client: GeminiClient | None = None,
) -> PipelineRunState:
    """Run opt-in Stage 5A economic-psychology tradeoff evaluation without mutating BrandDNA."""
    cfg = settings or Settings()
    if state.is_offline_fixture and state.fixture_id:
        fixtures = load_fixtures(cfg.data_dir)
        fixture = fixtures.get(state.fixture_id)
        if fixture is not None:
            report = fixture.tradeoffs.model_copy(
                update={"slider_evaluated": state.scores.current_slider}
            )
            _write_json(state.run_dir / "04_tradeoffs.json", report)
            return state.model_copy(update={"tradeoffs": report})

    llm = client or GeminiClient(cfg)
    if not llm.has_api_key():
        raise RuntimeError("GEMINI_API_KEY is required for Live Economic-Psychology Evaluation.")
    report = run_econ_psych_eval(
        profile=state.profile,
        active_dna=state.active_dna,
        scores=state.scores,
        client=llm,
        run_dir=state.run_dir,
    )
    return state.model_copy(update={"tradeoffs": report})


def run_optional_concept_image(
    state: PipelineRunState,
    settings: Settings | None = None,
    client: GeminiClient | None = None,
) -> tuple[PipelineRunState, str]:
    """Run opt-in Stage 5B Gemini Imagen generation, falling back cleanly to the SVG mark."""
    cfg = settings or Settings()
    llm = client or GeminiClient(cfg)
    if not llm.has_api_key():
        return (
            state,
            "GEMINI_API_KEY is not configured — keeping deterministic inline SVG mark fallback.",
        )

    img_bytes = run_concept_image(state.active_dna, state.profile, llm)
    if img_bytes is None:
        return (
            state,
            "Gemini image generation returned no image or timed out — keeping SVG mark fallback.",
        )

    (state.run_dir / "concept_image.png").write_bytes(img_bytes)
    img_b64 = base64.b64encode(img_bytes).decode("ascii")
    return (
        state.model_copy(update={"concept_image_b64": img_b64}),
        "Generated concept visual via Gemini Imagen.",
    )


def render_state_board(state: PipelineRunState, settings: Settings | None = None) -> str:
    """Render the active HTML/CSS + inline SVG Brand Board for the given run state."""
    cfg = settings or Settings()
    catalog = load_catalog(cfg.data_dir)
    return render_brand_board_html(
        dna=state.active_dna,
        scores=state.scores,
        catalog=catalog,
        concept_image_b64=state.concept_image_b64,
    )
