"""Canonical Pydantic v2 data contracts shared across all pipeline stages."""

from typing import Literal

from pydantic import BaseModel, Field

FontClass = Literal[
    "editorial-serif",
    "geometric-sans",
    "technical-mono",
    "humanist-warm",
    "grotesque-bold",
]
MotifPrimitive = Literal["grid", "orbit", "prism", "monolith", "wave", "node"]
ZoneLabel = Literal["blends_in", "sweet_spot", "high_friction"]
CriterionId = Literal[
    "optimal_distinctiveness_maya",
    "processing_fluency",
    "costly_signaling",
    "asset_coherence",
]


class InterviewTurn(BaseModel):
    block_id: str
    question_type: Literal["primary", "probe"] = "primary"
    speaker: str = "founder"
    timestamp_ms: int = 0
    transcript: str


class InterviewRaw(BaseModel):
    schema_version: str = "1.0"
    session_id: str
    duration_sec: int
    turns: list[InterviewTurn]
    timeouts_or_skips: list[str] = Field(default_factory=list)


class NormalizedInput(BaseModel):
    raw_text: str
    source_type: Literal["plain_text", "interview_json"]
    input_hash: str
    redacted_count: int = 0
    was_truncated: bool = False
    skipped_blocks: list[str] = Field(default_factory=list)


class GroundedBelief(BaseModel):
    claim: str
    source_ref: str
    verbatim_quote: str
    confidence: Literal["high", "medium", "low"] = "high"
    quote_verified: bool = True
    belief_category: str = "craft"


class AssumptionFlag(BaseModel):
    field_name: str
    inferred_value: str
    reason: str
    confidence: Literal["low", "medium"] = "low"


class CompanyProfile(BaseModel):
    schema_version: str = "1.0"
    run_id: str
    input_hash: str
    inferred_sector: str
    sector_confidence: float = Field(ge=0.0, le=1.0)
    target_group: str
    working_name: str | None = None
    product_core_value: str
    switching_trigger: str | None = None
    operational_beliefs: list[GroundedBelief]
    non_negotiable_refusals: list[str] = Field(default_factory=list)
    tone_signals: list[str] = Field(default_factory=list)
    low_confidence_assumptions: list[AssumptionFlag] = Field(default_factory=list)


class ColorPalette(BaseModel):
    primary: str
    secondary: str
    accent: str
    background: str
    surface: str
    text_primary: str
    wcag_contrast_ratio: float = 4.5


class MotifSpec(BaseModel):
    primitive: MotifPrimitive
    angularity: float = Field(ge=0.0, le=1.0)
    stroke_weight: float = Field(ge=1.0, le=6.0)
    density: int = Field(ge=1, le=6)


class BrandExemplar(BaseModel):
    kind: Literal["good", "anti"]
    task_type: Literal["ui", "copy", "social", "deck", "general"] = "general"
    snippet: str
    why_it_works: str = ""


class BrandDNA(BaseModel):
    schema_version: str = "1.0"
    anchor_level: int = Field(ge=0, le=100)
    brand_name: str
    tagline: str
    positioning_statement: str
    messaging_rules: list[str]
    belief_pillars: list[GroundedBelief]
    tone_tags: list[str]
    font_pairing_id: str
    palette: ColorPalette
    svg_motif: MotifSpec
    exemplars: list[BrandExemplar] = Field(default_factory=list, max_length=2)


class BrandAnchorSet(BaseModel):
    schema_version: str = "1.0"
    run_id: str
    sector_id: str
    anchors: list[BrandDNA]


class PeerBrandProfile(BaseModel):
    peer_name: str
    font_class: FontClass
    palette: ColorPalette
    tone_tags: list[str]
    belief_categories: list[str]
    motif_primitive: MotifPrimitive


class SectorBaseline(BaseModel):
    sector_id: str
    display_name: str
    aliases: list[str] = Field(default_factory=list)
    description: str
    peers: list[PeerBrandProfile]


class SectorBaselineCorpus(BaseModel):
    corpus_version: str = "1.0"
    sectors: dict[str, SectorBaseline]
    fallback_sector: SectorBaseline


class FontPairing(BaseModel):
    id: str
    heading_font: str
    body_font: str
    google_fonts_css_url: str
    font_class: FontClass
    rationale: str


class DesignCatalog(BaseModel):
    catalog_version: str = "1.0"
    font_pairings: list[FontPairing]
    motif_primitives: list[MotifPrimitive]
    allowed_tone_tags: list[str]
    allowed_belief_categories: list[str]


class AnchorScore(BaseModel):
    anchor_level: int
    ncd_distance: float
    color_delta_e: float
    combined_distance: float
    z_score: float


class DeviationReport(BaseModel):
    schema_version: str = "1.0"
    run_id: str
    sector_id: str
    sector_display_name: str
    is_estimated_baseline: bool
    corpus_version: str
    sector_mean: float
    sector_std: float
    anchor_scores: list[AnchorScore]
    interpolated_z_by_slider: list[float]
    green_zone_ranges: list[tuple[int, int]]
    recommended_slider_default: int
    current_slider: int
    current_z_score: float
    zone_label: ZoneLabel


class CriterionAssessment(BaseModel):
    criterion_id: CriterionId
    criterion_name: str
    score_1_to_5: int = Field(ge=1, le=5)
    finding: str


class PairwiseTradeoff(BaseModel):
    axis_a: str
    axis_b: str
    gain: str
    cost: str
    affected_tokens: list[str]


class TradeoffReport(BaseModel):
    schema_version: str = "1.0"
    rubric_version: str = "1.0"
    slider_evaluated: int
    criteria: list[CriterionAssessment]
    tradeoffs: list[PairwiseTradeoff]
    summary_note: str


class DemoFixture(BaseModel):
    fixture_id: str
    title: str
    raw_input_text: str
    interview_raw: InterviewRaw | None = None
    profile: CompanyProfile
    anchors: BrandAnchorSet
    tradeoffs: TradeoffReport
