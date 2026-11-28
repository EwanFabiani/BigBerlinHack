from __future__ import annotations

from email.utils import parseaddr
from urllib.parse import urlparse

from pydantic import BaseModel

from app.models import TrustRuleKind
from app.schemas import CandidateSignal, InformationSourceOut, TrustRuleOut


class TrustDecision(BaseModel):
    """Result of evaluating provenance and configured trust rules for a signal."""

    is_trusted_source: bool
    matched_rule: str | None = None


class TrustEvaluator:
    """Evaluates whether an ingested signal comes from a trusted source."""

    @staticmethod
    def evaluate(
        signal: CandidateSignal,
        rules: list[TrustRuleOut],
        source: InformationSourceOut | None = None,
    ) -> TrustDecision:
        # Anti-spoofing: unverified provenance can never be elevated to trusted.
        if not signal.provenance_verified:
            return TrustDecision(is_trusted_source=False, matched_rule=None)

        if source is not None and source.default_trusted:
            return TrustDecision(
                is_trusted_source=True,
                matched_rule=f"source:{source.id}",
            )

        for rule in rules:
            if not rule.enabled:
                continue
            pattern = rule.pattern.strip()
            if not pattern:
                continue

            if _rule_matches(signal, rule.kind, pattern):
                return TrustDecision(
                    is_trusted_source=True,
                    matched_rule=f"{rule.kind.value}:{pattern}",
                )

        return TrustDecision(is_trusted_source=False, matched_rule=None)


def _rule_matches(signal: CandidateSignal, kind: TrustRuleKind, pattern: str) -> bool:
    if kind == TrustRuleKind.SOURCE_ID:
        return signal.source_id is not None and signal.source_id == pattern

    if kind == TrustRuleKind.URL_PREFIX:
        if not signal.url:
            return False
        return signal.url.strip().lower().startswith(pattern.lower())

    if kind == TrustRuleKind.URL_DOMAIN:
        if not signal.url:
            return False
        hostname = urlparse(signal.url.strip()).hostname
        domain = pattern.lower().lstrip(".")
        if not hostname or not domain:
            return False
        host_lower = hostname.lower()
        return host_lower == domain or host_lower.endswith("." + domain)

    if kind == TrustRuleKind.EMAIL_DOMAIN:
        if not signal.sender_email:
            return False
        _, parsed_addr = parseaddr(signal.sender_email)
        candidate = (parsed_addr or signal.sender_email).strip()
        if "@" not in candidate:
            return False
        sender_domain = candidate.rsplit("@", 1)[1].lower()
        domain = pattern.lstrip("@").lower()
        return bool(domain) and sender_domain == domain

    return False
