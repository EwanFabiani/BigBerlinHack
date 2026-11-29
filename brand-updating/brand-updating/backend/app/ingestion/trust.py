from __future__ import annotations

import sys
from email.utils import parseaddr
from pathlib import Path
from urllib.parse import urlparse

from pydantic import BaseModel

_REPO_ROOT = str(Path(__file__).resolve().parents[4])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from brand_crawler import is_shared_social_host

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
        *,
        canonical_domains: list[str] | None = None,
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

        if canonical_domains:
            effective_url = signal.url or (
                str(signal.raw_meta["feed_url"])
                if signal.raw_meta.get("feed_url")
                else None
            )
            if effective_url:
                hostname = urlparse(effective_url.strip()).hostname
                if hostname:
                    host_lower = hostname.lower().strip(".")
                    if not is_shared_social_host(host_lower):
                        host_norm = (
                            host_lower[4:]
                            if host_lower.startswith("www.")
                            else host_lower
                        )
                        for raw_dom in canonical_domains:
                            dom = raw_dom.strip().lower().lstrip(".")
                            if dom.startswith("www."):
                                dom = dom[4:]
                            if not dom or is_shared_social_host(dom):
                                continue
                            if (
                                host_lower == dom
                                or host_lower.endswith("." + dom)
                                or host_norm == dom
                                or host_norm.endswith("." + dom)
                            ):
                                return TrustDecision(
                                    is_trusted_source=True,
                                    matched_rule=f"canonical_domain:{dom}",
                                )

        return TrustDecision(is_trusted_source=False, matched_rule=None)


def _rule_matches(signal: CandidateSignal, kind: TrustRuleKind, pattern: str) -> bool:
    if kind == TrustRuleKind.SOURCE_ID:
        return signal.source_id is not None and signal.source_id == pattern

    effective_url = signal.url or (
        str(signal.raw_meta["feed_url"])
        if signal.raw_meta.get("feed_url")
        else None
    )

    if kind == TrustRuleKind.URL_PREFIX:
        if not effective_url:
            return False
        parsed_sig = urlparse(effective_url.strip())
        parsed_pat = urlparse(pattern.strip())
        if (
            not parsed_sig.scheme
            or not parsed_sig.hostname
            or not parsed_pat.scheme
            or not parsed_pat.hostname
        ):
            return False
        if parsed_sig.scheme.lower() != parsed_pat.scheme.lower():
            return False
        if parsed_sig.hostname.lower() != parsed_pat.hostname.lower():
            return False
        if parsed_pat.port is not None and parsed_sig.port != parsed_pat.port:
            return False
        pat_path = parsed_pat.path.rstrip("/").lower()
        sig_path = parsed_sig.path.rstrip("/").lower()
        if not pat_path:
            return True
        return sig_path == pat_path or sig_path.startswith(pat_path + "/")

    if kind == TrustRuleKind.URL_DOMAIN:
        if not effective_url:
            return False
        hostname = urlparse(effective_url.strip()).hostname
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
