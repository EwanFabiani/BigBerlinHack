from __future__ import annotations

from app.models import RiskLevel, UpdateStatus


def decide_route(
    *,
    is_trusted_source: bool,
    reliability_score: float,
    risk_level: RiskLevel,
    conflict_detected: bool = False,
) -> UpdateStatus:
    """Determine update routing status from trust, reliability, risk, and OCC conflict state."""
    if reliability_score < 0.50:
        return UpdateStatus.FILTERED_UNRELIABLE
    if (
        is_trusted_source
        and risk_level == RiskLevel.LOW
        and reliability_score >= 0.80
        and not conflict_detected
    ):
        return UpdateStatus.AUTO_APPLIED
    return UpdateStatus.PENDING_REVIEW
