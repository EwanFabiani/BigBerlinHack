"""Input normalization, PII/secret redaction, truncation, and hashing."""

import hashlib
import re

from pydantic import ValidationError

from app.brandpipe.schemas import InterviewRaw, NormalizedInput

_REDACTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Bearer\s+[A-Za-z0-9._-]+"),
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"AIza[0-9A-Za-z_-]{20,}"),
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
)


def _redact_secrets_and_pii(text: str) -> tuple[str, int]:
    """Redact emails, API keys, and Bearer tokens, returning (text, count)."""
    total_redacted = 0
    current = text
    for pattern in _REDACTION_PATTERNS:
        current, count = pattern.subn("[REDACTED]", current)
        total_redacted += count
    return current, total_redacted


def normalize_input(raw_content: str, max_tokens: int = 10000) -> NormalizedInput:
    """Normalize plain text or InterviewRaw JSON into a deterministic, redacted input."""
    stripped = raw_content.strip()
    if not stripped:
        raise ValueError("Input content must not be empty.")

    source_type: str = "plain_text"
    skipped_blocks: list[str] = []
    normalized_body = stripped

    if stripped.startswith("{"):
        try:
            interview = InterviewRaw.model_validate_json(stripped)
            lines = [
                f"[{turn.block_id}] ({turn.question_type}) {turn.transcript.strip()}"
                for turn in interview.turns
                if turn.transcript.strip()
            ]
            formatted = "\n".join(lines).strip()
            if not formatted:
                raise ValueError("Interview JSON contains no non-empty turn transcripts.")
            normalized_body = formatted
            source_type = "interview_json"
            skipped_blocks = list(interview.timeouts_or_skips)
        except ValidationError:
            source_type = "plain_text"

    redacted_text, redacted_count = _redact_secrets_and_pii(normalized_body)

    max_chars = max(1, max_tokens * 4)
    was_truncated = len(redacted_text) > max_chars
    if was_truncated:
        redacted_text = redacted_text[:max_chars]

    input_hash = hashlib.sha256(redacted_text.encode("utf-8")).hexdigest()

    return NormalizedInput(
        raw_text=redacted_text,
        source_type="interview_json" if source_type == "interview_json" else "plain_text",
        input_hash=input_hash,
        redacted_count=redacted_count,
        was_truncated=was_truncated,
        skipped_blocks=skipped_blocks,
    )
