from __future__ import annotations

import hashlib
import json
import sys
import uuid
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parents[4])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from brand_crawler import canonicalize_url as _shared_canonicalize_url

from app.db import Database, utc_now_iso
from app.schemas import CandidateSignal, RawSignalRecord


def canonicalize_url(url: str | None) -> str | None:
    """Normalize a web or social URL for deterministic deduplication."""
    return _shared_canonicalize_url(url)


def compute_content_hash(url: str | None, title: str, content: str) -> str:
    """Compute a SHA-256 hex digest from canonical URL or normalized body."""
    canonical_url = canonicalize_url(url)
    if canonical_url:
        payload = f"url:{canonical_url}"
    else:
        normalized_content = " ".join(content.split()).lower()
        payload = f"body:{title.strip().lower()}::{normalized_content}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def insert_signal_if_new(
    db: Database,
    signal: CandidateSignal,
    *,
    is_trusted_source: bool,
    matched_trust_rule: str | None,
    cycle_run_id: str | None = None,
) -> tuple[RawSignalRecord | None, bool]:
    """Atomically insert a signal into ``raw_signals`` unless its content hash exists."""
    content_hash = compute_content_hash(signal.url, signal.title, signal.content)
    signal_id = f"sig-{uuid.uuid4().hex[:12]}"
    ingested_at = utc_now_iso()
    raw_meta_json = json.dumps(signal.raw_meta)

    with db.connect() as conn:
        with db.immediate_transaction(conn):
            cursor = conn.execute(
                """
                INSERT INTO raw_signals (
                    id, source_id, source_label, channel_hint, author, sender_email,
                    url, title, content, content_hash, published_at, ingested_at,
                    cycle_run_id, provenance_verified, is_trusted_source,
                    matched_trust_rule, raw_meta_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(content_hash) DO NOTHING
                """,
                (
                    signal_id,
                    signal.source_id,
                    signal.source_label,
                    signal.channel_hint,
                    signal.author,
                    signal.sender_email,
                    signal.url,
                    signal.title,
                    signal.content,
                    content_hash,
                    signal.published_at,
                    ingested_at,
                    cycle_run_id,
                    int(signal.provenance_verified),
                    int(is_trusted_source),
                    matched_trust_rule,
                    raw_meta_json,
                ),
            )
            if cursor.rowcount != 1:
                return None, False

    record = RawSignalRecord(
        id=signal_id,
        source_id=signal.source_id,
        source_label=signal.source_label,
        channel_hint=signal.channel_hint,
        author=signal.author,
        sender_email=signal.sender_email,
        url=signal.url,
        title=signal.title,
        content=signal.content,
        content_hash=content_hash,
        published_at=signal.published_at,
        ingested_at=ingested_at,
        cycle_run_id=cycle_run_id,
        provenance_verified=signal.provenance_verified,
        is_trusted_source=is_trusted_source,
        matched_trust_rule=matched_trust_rule,
        raw_meta=dict(signal.raw_meta),
    )
    return record, True
