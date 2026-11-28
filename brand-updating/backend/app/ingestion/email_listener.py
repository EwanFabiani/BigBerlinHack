from __future__ import annotations

from app.db import utc_now_iso
from app.schemas import CandidateSignal, EmailIngestRequest


def normalize_inbound_email(
    payload: EmailIngestRequest,
    *,
    provenance_verified: bool,
    source_id: str | None = None,
) -> CandidateSignal:
    """Normalize an inbound mailing-list email webhook into a CandidateSignal."""
    return CandidateSignal(
        source_id=source_id,
        source_label="bot@ Internal Mailing List",
        channel_hint="email",
        author=payload.sender,
        sender_email=payload.sender,
        url=None,
        title=payload.subject,
        content=payload.body,
        published_at=payload.received_at or utc_now_iso(),
        provenance_verified=provenance_verified,
        raw_meta={"recipient": payload.recipient},
    )
