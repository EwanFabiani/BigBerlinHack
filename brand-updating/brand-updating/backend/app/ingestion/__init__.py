from __future__ import annotations

from app.ingestion.connectors import ConnectorFn, ConnectorRegistry
from app.ingestion.dedup import (
    canonicalize_url,
    compute_content_hash,
    insert_signal_if_new,
)
from app.ingestion.email_listener import normalize_inbound_email
from app.ingestion.trust import TrustDecision, TrustEvaluator

__all__ = [
    "ConnectorFn",
    "ConnectorRegistry",
    "TrustDecision",
    "TrustEvaluator",
    "canonicalize_url",
    "compute_content_hash",
    "insert_signal_if_new",
    "normalize_inbound_email",
]
