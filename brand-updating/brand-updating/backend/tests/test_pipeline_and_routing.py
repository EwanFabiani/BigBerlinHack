from __future__ import annotations

import json
import httpx
import pytest

from app.config import Settings
from app.models import BrandDimension, RiskLevel, UpdateStatus
from app.pipeline.evaluator import BrandSignalEvaluator
from app.pipeline.prompts import build_evaluation_prompt
from app.pipeline.routing_policy import decide_route
from app.schemas import BrandContextSnapshot, CandidateSignal


def _make_brand_context() -> BrandContextSnapshot:
    return BrandContextSnapshot(
        brand_id="klangwerk-001",
        brand_name="Klangwerk Audio",
        canonical_domains=["klangwerk.example", "press.klangwerk.example"],
        social_handles={"instagram": "@klangwerk.example", "tiktok": "@klangwerk_audio"},
        version=3,
        dimensions={
            BrandDimension.POSITIONING.value: (
                "Precision acoustic & interactive audio design studio building spatial soundscapes for digital products."
            ),
            BrandDimension.TONE_OF_VOICE.value: (
                "Craft-obsessed, clear, understated, engineering-first; avoids marketing buzzwords."
            ),
            BrandDimension.MESSAGING_PILLARS.value: (
                "1) Tactile digital sound 2) Sub-10ms real-time audio engine 3) Bespoke brand acoustics"
            ),
            BrandDimension.VISUAL_SOCIAL_STYLE.value: (
                "Warm matte monochrome photography, tight waveform typography, studio hardware close-ups."
            ),
            BrandDimension.CLAIMS_AND_FACTS.value: (
                "Founded in Berlin; 38 audio engineers & designers; SDK powers 12M daily active devices."
            ),
            BrandDimension.DOS_AND_DONTS.value: (
                "Do: cite measurable latency and craft details. Don't: use hype adjectives or unverified benchmarks."
            ),
        },
        updated_at="2026-11-28T10:00:00+00:00",
    )


def _make_signal(
    *,
    source_label: str = "Klangwerk Press",
    channel_hint: str = "web",
    author: str = "Editorial Team",
    sender_email: str | None = None,
    url: str | None = "https://press.klangwerk.example/update",
    title: str = "Update",
    content: str = "Details",
    provenance_verified: bool = True,
) -> CandidateSignal:
    return CandidateSignal(
        source_id="src-1",
        source_label=source_label,
        channel_hint=channel_hint,
        author=author,
        sender_email=sender_email,
        url=url,
        title=title,
        content=content,
        published_at="2026-11-28T12:00:00+00:00",
        provenance_verified=provenance_verified,
    )


def test_build_evaluation_prompt_contains_brand_and_signal_fields() -> None:
    ctx = _make_brand_context()
    signal = _make_signal(
        title="AI-First Spatial Engine Launch",
        content="We are repositioning as an AI-first adaptive audio platform.",
        url="https://klangwerk.example/news/ai-first",
    )
    prompt = build_evaluation_prompt(signal, ctx)

    assert "Klangwerk Audio" in prompt
    assert "klangwerk.example" in prompt
    assert "reliability_score" in prompt
    assert "reliability_reason" in prompt
    assert "has_material_change" in prompt
    assert "before_value" in prompt
    assert "after_value" in prompt
    assert "risk_level" in prompt
    assert BrandDimension.POSITIONING.value in prompt
    assert ctx.dimensions[BrandDimension.POSITIONING.value] in prompt
    assert "AI-First Spatial Engine Launch" in prompt


@pytest.mark.anyio
async def test_evaluator_filters_unreliable_rumor() -> None:
    evaluator = BrandSignalEvaluator(Settings(mock_external_apis="true"))
    ctx = _make_brand_context()
    signal = _make_signal(
        source_label="Anonymous Gossip Board",
        channel_hint="forum",
        author="anon_42",
        url="https://gossip.example/rumor-thread",
        title="RUMOR: Unconfirmed leaked rebrand coming 100% guaranteed viral!",
        content="Anonymous tip says Klangwerk might secretly pivot next week, clickbait insiders claim.",
        provenance_verified=False,
    )

    result = await evaluator.evaluate(signal, ctx)

    assert result.reliability_score == pytest.approx(0.28)
    assert result.has_material_change is False
    assert result.drafts == []


@pytest.mark.anyio
async def test_evaluator_handles_noop_unrelated_noise() -> None:
    evaluator = BrandSignalEvaluator(Settings(mock_external_apis="true"))
    ctx = _make_brand_context()
    signal = _make_signal(
        source_label="Berlin Intranet Digest",
        channel_hint="email",
        sender_email="canteen@klangwerk.example",
        url=None,
        title="Tuesday Office Lunch & Weather Update",
        content="Rain expected in Berlin this afternoon; office lunch today features lentil soup and sourdough.",
        provenance_verified=True,
    )

    result = await evaluator.evaluate(signal, ctx)

    assert result.reliability_score == pytest.approx(0.85)
    assert result.has_material_change is False
    assert result.drafts == []


@pytest.mark.anyio
async def test_evaluator_detects_strategic_ai_first_high_risk_pivot() -> None:
    evaluator = BrandSignalEvaluator(Settings(mock_external_apis="true"))
    ctx = _make_brand_context()
    signal = _make_signal(
        source_label="CEO Memo",
        channel_hint="email",
        author="Mara Lindqvist, CEO",
        sender_email="ceo@klangwerk.example",
        url=None,
        title="Strategic Pivot: Becoming an AI-First Generative Audio Platform",
        content=(
            "Starting Q1 we are executing a company-wide reposition and AI-first pivot toward "
            "generative adaptive soundscapes for enterprise gaming and spatial computing."
        ),
        provenance_verified=True,
    )

    result = await evaluator.evaluate(signal, ctx)

    assert result.reliability_score == pytest.approx(0.92)
    assert result.has_material_change is True
    assert len(result.drafts) == 1
    draft = result.drafts[0]
    assert draft.dimension == BrandDimension.POSITIONING
    assert draft.risk_level == RiskLevel.HIGH
    assert draft.before_value == ctx.dimensions[BrandDimension.POSITIONING.value]
    assert draft.after_value
    assert draft.after_value != draft.before_value
    assert draft.citations == ["CEO Memo"]


@pytest.mark.anyio
async def test_evaluator_detects_social_visual_catch() -> None:
    evaluator = BrandSignalEvaluator(Settings(mock_external_apis="true"))
    ctx = _make_brand_context()
    signal = _make_signal(
        source_label="Instagram @klangwerk.example",
        channel_hint="instagram",
        author="@klangwerk.example",
        url="https://social.example/klangwerk/reel/881",
        title="New Neon Cyber-Kinetic Reel Aesthetic",
        content=(
            "Behind the scenes reel showcasing our electric cobalt and ultraviolet palette "
            "with kinetic motion graphics."
        ),
        provenance_verified=False,
    )

    result = await evaluator.evaluate(signal, ctx)

    assert result.reliability_score == pytest.approx(0.84)
    assert result.has_material_change is True
    assert len(result.drafts) == 1
    draft = result.drafts[0]
    assert draft.dimension == BrandDimension.VISUAL_SOCIAL_STYLE
    assert draft.risk_level == RiskLevel.MEDIUM
    assert draft.before_value == ctx.dimensions[BrandDimension.VISUAL_SOCIAL_STYLE.value]
    assert draft.citations == ["https://social.example/klangwerk/reel/881"]


@pytest.mark.anyio
async def test_evaluator_detects_tone_or_voice_shift() -> None:
    evaluator = BrandSignalEvaluator(Settings(mock_external_apis="true"))
    ctx = _make_brand_context()
    signal = _make_signal(
        source_label="Editorial Guidelines",
        channel_hint="web",
        url="https://intranet.klangwerk.example/editorial-voice",
        title="Updated Editorial Tone of Voice",
        content=(
            "Our editorial voice is shifting to warmer, story-driven phrasing for consumer creators "
            "while preserving technical clarity."
        ),
        provenance_verified=True,
    )

    result = await evaluator.evaluate(signal, ctx)

    assert result.reliability_score == pytest.approx(0.88)
    assert result.has_material_change is True
    assert len(result.drafts) == 1
    draft = result.drafts[0]
    assert draft.dimension in (BrandDimension.TONE_OF_VOICE, BrandDimension.MESSAGING_PILLARS)
    assert draft.risk_level == RiskLevel.MEDIUM
    assert draft.citations == ["https://intranet.klangwerk.example/editorial-voice"]


@pytest.mark.anyio
async def test_evaluator_detects_low_risk_trusted_factual_update() -> None:
    evaluator = BrandSignalEvaluator(Settings(mock_external_apis="true"))
    ctx = _make_brand_context()
    signal = _make_signal(
        source_label="Intranet Engineering Facts",
        channel_hint="web",
        url="https://intranet.klangwerk.example/facts/q4",
        title="Q4 Engineering Headcount and SDK Milestone",
        content=(
            "Klangwerk now employs 46 audio engineers across Berlin and Munich; "
            "AudioSDK v4.2 reduced latency to 4.8ms across 15M daily active devices."
        ),
        provenance_verified=True,
    )

    result = await evaluator.evaluate(signal, ctx)

    assert result.reliability_score == pytest.approx(0.90)
    assert result.has_material_change is True
    assert len(result.drafts) == 1
    draft = result.drafts[0]
    assert draft.dimension == BrandDimension.CLAIMS_AND_FACTS
    assert draft.risk_level == RiskLevel.LOW
    assert draft.before_value == ctx.dimensions[BrandDimension.CLAIMS_AND_FACTS.value]
    assert draft.citations == ["https://intranet.klangwerk.example/facts/q4"]


@pytest.mark.anyio
async def test_evaluator_falls_back_to_deterministic_on_http_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        mock_external_apis="false",
        gemini_api_key="test-gemini-key",
        openai_api_key="test-openai-key",
    )
    evaluator = BrandSignalEvaluator(settings)
    ctx = _make_brand_context()
    signal = _make_signal(
        url="https://intranet.klangwerk.example/facts/sdk",
        title="SDK Latency Milestone",
        content="AudioSDK now achieves 5.2ms latency across 14M daily active devices.",
    )

    class FailingAsyncClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self) -> FailingAsyncClient:
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

        async def post(self, *args, **kwargs):
            raise httpx.ConnectError("DNS lookup failed for example offline test")

    monkeypatch.setattr(httpx, "AsyncClient", FailingAsyncClient)

    result = await evaluator.evaluate(signal, ctx)

    assert result.reliability_score == pytest.approx(0.90)
    assert result.has_material_change is True
    assert len(result.drafts) == 1
    assert result.drafts[0].dimension == BrandDimension.CLAIMS_AND_FACTS


@pytest.mark.anyio
async def test_evaluator_parses_live_openai_json_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        mock_external_apis="false",
        gemini_api_key="",
        openai_api_key="test-openai-key",
    )
    evaluator = BrandSignalEvaluator(settings)
    ctx = _make_brand_context()
    signal = _make_signal(
        url="https://press.klangwerk.example/sdk-v5",
        title="SDK v5 Release",
        content="Released SDK v5 with 3ms latency.",
    )

    expected_payload = {
        "reliability_score": 0.95,
        "reliability_reason": "Official press release from canonical domain.",
        "has_material_change": True,
        "drafts": [
            {
                "dimension": "claims_and_facts",
                "title": "SDK v5 latency claim",
                "summary": "Update SDK claim to reflect 3ms latency in v5.",
                "before_value": ctx.dimensions[BrandDimension.CLAIMS_AND_FACTS.value],
                "after_value": "Founded in Berlin; SDK v5 delivers 3ms real-time audio latency.",
                "rationale": "Verified engineering release announcement.",
                "citations": ["https://press.klangwerk.example/sdk-v5"],
                "risk_level": "low",
                "risk_reason": "Objective product metric update.",
            }
        ],
    }

    class FakeResponse:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "choices": [
                    {"message": {"content": json.dumps(expected_payload)}}
                ]
            }

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self) -> FakeAsyncClient:
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

        async def post(self, url: str, *args, **kwargs) -> FakeResponse:
            assert "api.openai.com/v1/chat/completions" in url
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    result = await evaluator.evaluate(signal, ctx)

    assert result.reliability_score == pytest.approx(0.95)
    assert result.has_material_change is True
    assert len(result.drafts) == 1
    assert result.drafts[0].dimension == BrandDimension.CLAIMS_AND_FACTS
    assert result.drafts[0].risk_level == RiskLevel.LOW


@pytest.mark.parametrize(
    ("is_trusted", "reliability", "risk", "conflict", "expected"),
    [
        # Unreliable signals are always filtered, even if trusted & low risk
        (True, 0.28, RiskLevel.LOW, False, UpdateStatus.FILTERED_UNRELIABLE),
        (False, 0.49, RiskLevel.HIGH, True, UpdateStatus.FILTERED_UNRELIABLE),
        # Trusted + low risk + reliability >= 0.80 + no conflict -> AUTO_APPLIED
        (True, 0.90, RiskLevel.LOW, False, UpdateStatus.AUTO_APPLIED),
        (True, 0.80, RiskLevel.LOW, False, UpdateStatus.AUTO_APPLIED),
        # Conflict forces PENDING_REVIEW even when trusted & low risk & high reliability
        (True, 0.95, RiskLevel.LOW, True, UpdateStatus.PENDING_REVIEW),
        # Untrusted high-reliability social signal routes to PENDING_REVIEW
        (False, 0.84, RiskLevel.MEDIUM, False, UpdateStatus.PENDING_REVIEW),
        (False, 0.92, RiskLevel.LOW, False, UpdateStatus.PENDING_REVIEW),
        # Medium or High risk always routes to PENDING_REVIEW even if trusted
        (True, 0.92, RiskLevel.HIGH, False, UpdateStatus.PENDING_REVIEW),
        (True, 0.88, RiskLevel.MEDIUM, False, UpdateStatus.PENDING_REVIEW),
        # Borderline reliability (0.50 <= r < 0.80) routes to PENDING_REVIEW
        (True, 0.79, RiskLevel.LOW, False, UpdateStatus.PENDING_REVIEW),
        (True, 0.50, RiskLevel.LOW, False, UpdateStatus.PENDING_REVIEW),
    ],
)
def test_decide_route_all_branches(
    is_trusted: bool,
    reliability: float,
    risk: RiskLevel,
    conflict: bool,
    expected: UpdateStatus,
) -> None:
    status = decide_route(
        is_trusted_source=is_trusted,
        reliability_score=reliability,
        risk_level=risk,
        conflict_detected=conflict,
    )
    assert status == expected
