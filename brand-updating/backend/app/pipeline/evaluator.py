from __future__ import annotations

import json
import logging
import re

import httpx
from pydantic import ValidationError

from app.config import Settings
from app.models import BrandDimension, RiskLevel
from app.pipeline.prompts import build_evaluation_prompt
from app.schemas import (
    BrandContextSnapshot,
    CandidateSignal,
    EvaluatedDraft,
    SignalEvaluation,
)

logger = logging.getLogger(__name__)

_RUMOR_RE = re.compile(
    r"\b(?:rumou?rs?|unconfirmed|leaked?|clickbait|anonymous\s+tip|gossip|unverified\s+scoop"
    r"|third[-\s]?party|external\s+review|unaffiliated|fan\s+repost|aggregator)\b"
    r"|100%\s+guaranteed\s+viral",
    re.IGNORECASE,
)
_REVIEW_FRICTION_RE = re.compile(
    r"\b(?:customer(?:s)?\s+(?:report|say|complain)|user\s+review|belief\s+friction"
    r"|mismatch\s+with\s+claim|broken\s+promise|confusing\s+onboarding)\b",
    re.IGNORECASE,
)
_PIVOT_RE = re.compile(
    r"\b(?:ai[-\s]?first|rebrand(?:ing)?|reposition(?:ing)?|pivot(?:ing)?|new\s+target\s+market|strategic\s+shift)\b",
    re.IGNORECASE,
)
_NOOP_NOISE_RE = re.compile(
    r"\b(?:weather|forecast|office\s+lunch|lunch\s+menu|cafeteria|canteen|parking\s+lot|birthday\s+cake|coffee\s+machine)\b",
    re.IGNORECASE,
)
_VISUAL_RE = re.compile(
    r"\b(?:visual|aesthetic|reel|palette|motion|typography|monochrome|colorway|neon)\b",
    re.IGNORECASE,
)
_TONE_RE = re.compile(
    r"\b(?:tone|voice|editorial|messaging|pillars?|tagline|copywriting)\b",
    re.IGNORECASE,
)
_MESSAGING_RE = re.compile(r"\b(?:messaging|pillars?|tagline)\b", re.IGNORECASE)
_FACTUAL_RE = re.compile(
    r"\b(?:headcount|engineers?|employees?|staff|team\s+grew|new\s+office|opened\s+(?:an?\s+)?office"
    r"|relocated|headquarters|sdk|latency|ms|devices?|milestone|launched|announced|factual|fact\s+sheet"
    r"|v\d+(?:\.\d+)*)\b",
    re.IGNORECASE,
)

_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
_OPENAI_ENDPOINT = "https://api.openai.com/v1/chat/completions"


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _crisp_after_value(signal: CandidateSignal, fallback_prefix: str) -> str:
    content = " ".join(signal.content.split())
    title = " ".join(signal.title.split())
    text = content or title or fallback_prefix
    if len(text) <= 200:
        return text
    truncated = text[:197].rsplit(" ", 1)[0].rstrip(".,;:")
    return f"{truncated}..."


class BrandSignalEvaluator:
    """Two-stage signal reliability evaluator, summarizer, and risk scorer."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def evaluate(
        self,
        signal: CandidateSignal,
        brand_context: BrandContextSnapshot,
    ) -> SignalEvaluation:
        """Evaluate a candidate signal using a configured LLM or deterministic fallback."""
        if not self.settings.use_mock_llm:
            prompt = build_evaluation_prompt(signal, brand_context)
            try:
                if self.settings.gemini_api_key.strip():
                    return await self._call_gemini(prompt)
                if self.settings.openai_api_key.strip():
                    return await self._call_openai(prompt)
            except (
                httpx.HTTPError,
                ValidationError,
                ValueError,
                KeyError,
                IndexError,
                TypeError,
            ) as exc:
                logger.warning(
                    "Live LLM evaluation failed (%s); falling back to deterministic analyzer.",
                    exc,
                )

        return self._evaluate_deterministic(signal, brand_context)

    async def _call_gemini(self, prompt: str) -> SignalEvaluation:
        model = self.settings.gemini_model.strip() or "gemini-flash-latest"
        endpoint = f"{_GEMINI_BASE_URL}/{model}:generateContent"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
            },
        }
        headers = {
            "x-goog-api-key": self.settings.gemini_api_key.strip(),
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=25.0) as client:
            response = await client.post(
                endpoint,
                headers=headers,
                json=payload,
            )
            response.raise_for_status()
            data = response.json()

        raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
        return SignalEvaluation.model_validate(json.loads(_strip_json_fences(raw_text)))

    async def _call_openai(self, prompt: str) -> SignalEvaluation:
        payload = {
            "model": "gpt-4o-mini",
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": "You are a precise brand governance evaluator returning strict JSON.",
                },
                {"role": "user", "content": prompt},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self.settings.openai_api_key.strip()}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(_OPENAI_ENDPOINT, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()

        raw_text = data["choices"][0]["message"]["content"]
        return SignalEvaluation.model_validate(json.loads(_strip_json_fences(raw_text)))

    def _evaluate_deterministic(
        self,
        signal: CandidateSignal,
        brand_context: BrandContextSnapshot,
    ) -> SignalEvaluation:
        combined = f"{signal.title}\n{signal.content}"
        channel = signal.channel_hint.strip().lower()
        citations = [signal.url] if signal.url else [signal.source_label]

        if channel in ("reviews", "customer_feedback") or (
            not _RUMOR_RE.search(combined) and _REVIEW_FRICTION_RE.search(combined)
        ):
            return self._build_single_draft_evaluation(
                brand_context=brand_context,
                dimension=BrandDimension.CLAIMS_AND_FACTS,
                reliability_score=0.78,
                reliability_reason=(
                    "Customer review or feedback indicates belief friction against stated brand claims."
                ),
                title="Belief × Customer Review Friction",
                summary=(
                    "Customer review/feedback diverges from documented brand claims and needs human review."
                ),
                after_value=_crisp_after_value(
                    signal, "Review friction detected against stated brand claims."
                ),
                rationale=(
                    "Observed user feedback highlights friction or mismatch with current claims_and_facts."
                ),
                citations=citations,
                risk_level=RiskLevel.MEDIUM,
                risk_reason=(
                    "Belief × Customer Review Friction carries moderate reputational risk and requires human review."
                ),
            )

        if _RUMOR_RE.search(combined):
            return SignalEvaluation(
                reliability_score=0.28,
                reliability_reason=(
                    "Blocked: non-official third-party or unverified external mention (excluded from internal brand updating)."
                ),
                has_material_change=False,
                drafts=[],
            )

        if _PIVOT_RE.search(combined):
            return self._build_single_draft_evaluation(
                brand_context=brand_context,
                dimension=BrandDimension.POSITIONING,
                reliability_score=0.92,
                reliability_reason="High-confidence strategic positioning signal from leadership/brand channel.",
                title=signal.title.strip() or "Strategic brand positioning shift",
                summary="Proposed core positioning update reflecting strategic market pivot.",
                after_value=_crisp_after_value(signal, "AI-first adaptive brand positioning."),
                rationale="Signal indicates a directional repositioning affecting core brand identity.",
                citations=citations,
                risk_level=RiskLevel.HIGH,
                risk_reason="Core positioning changes carry high brand-equity risk and require human approval.",
            )

        if _NOOP_NOISE_RE.search(combined):
            return SignalEvaluation(
                reliability_score=0.85,
                reliability_reason="Source appears legitimate, but content is routine non-brand operational chatter.",
                has_material_change=False,
                drafts=[],
            )

        if channel in ("instagram", "tiktok") or _VISUAL_RE.search(combined):
            return self._build_single_draft_evaluation(
                brand_context=brand_context,
                dimension=BrandDimension.VISUAL_SOCIAL_STYLE,
                reliability_score=0.84,
                reliability_reason="Consistent social/visual signal capturing an emerging creative direction.",
                title=signal.title.strip() or "Visual & social style shift",
                summary="Detected emerging visual/motion aesthetic on social channels.",
                after_value=_crisp_after_value(signal, "Updated social visual aesthetic and motion palette."),
                rationale="Observed visual styling diverges from documented monochrome guidelines.",
                citations=citations,
                risk_level=RiskLevel.MEDIUM,
                risk_reason="Visual and social style shifts require creative review before replacing guidelines.",
            )

        if _TONE_RE.search(combined):
            dimension = (
                BrandDimension.MESSAGING_PILLARS
                if _MESSAGING_RE.search(combined)
                else BrandDimension.TONE_OF_VOICE
            )
            return self._build_single_draft_evaluation(
                brand_context=brand_context,
                dimension=dimension,
                reliability_score=0.88,
                reliability_reason="Credible editorial guidance update affecting brand voice or messaging.",
                title=signal.title.strip() or "Editorial voice / messaging update",
                summary="Proposed update to brand tone of voice or messaging pillars.",
                after_value=_crisp_after_value(signal, "Updated editorial voice and messaging guidance."),
                rationale="Signal outlines a deliberate adjustment in communication style or messaging.",
                citations=citations,
                risk_level=RiskLevel.MEDIUM,
                risk_reason="Voice and messaging updates carry moderate consistency risk and require review.",
            )

        if _FACTUAL_RE.search(combined):
            return self._build_single_draft_evaluation(
                brand_context=brand_context,
                dimension=BrandDimension.CLAIMS_AND_FACTS,
                reliability_score=0.90,
                reliability_reason="Concrete factual announcement with verifiable operational or product metrics.",
                title=signal.title.strip() or "Factual brand claims update",
                summary="Updated verifiable company facts, headcount, office, or product metrics.",
                after_value=_crisp_after_value(signal, "Updated verified company and product metrics."),
                rationale="Concrete factual milestone should be reflected in claims_and_facts.",
                citations=citations,
                risk_level=RiskLevel.LOW,
                risk_reason="Objective factual updates have low brand risk and qualify for auto-apply when trusted.",
            )

        return SignalEvaluation(
            reliability_score=0.85,
            reliability_reason="Signal evaluated as benign operational content with no material brand impact.",
            has_material_change=False,
            drafts=[],
        )

    @staticmethod
    def _build_single_draft_evaluation(
        *,
        brand_context: BrandContextSnapshot,
        dimension: BrandDimension,
        reliability_score: float,
        reliability_reason: str,
        title: str,
        summary: str,
        after_value: str,
        rationale: str,
        citations: list[str],
        risk_level: RiskLevel,
        risk_reason: str,
    ) -> SignalEvaluation:
        before_value = brand_context.dimensions.get(dimension.value, "")
        draft = EvaluatedDraft(
            dimension=dimension,
            title=title,
            summary=summary,
            before_value=before_value,
            after_value=after_value,
            rationale=rationale,
            citations=citations,
            risk_level=risk_level,
            risk_reason=risk_reason,
        )
        return SignalEvaluation(
            reliability_score=reliability_score,
            reliability_reason=reliability_reason,
            has_material_change=True,
            drafts=[draft],
        )
