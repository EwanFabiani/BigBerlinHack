from __future__ import annotations

from enum import Enum


class BrandDimension(str, Enum):
    POSITIONING = "positioning"
    TONE_OF_VOICE = "tone_of_voice"
    MESSAGING_PILLARS = "messaging_pillars"
    VISUAL_SOCIAL_STYLE = "visual_social_style"
    CLAIMS_AND_FACTS = "claims_and_facts"
    DOS_AND_DONTS = "dos_and_donts"


class ConnectorKind(str, Enum):
    TAVILY_QUERY = "tavily_query"
    URL_FEED = "url_feed"
    BRAND_CRAWLER = "brand_crawler"
    EMAIL_INBOX = "email_inbox"
    INBOUND_WEBHOOK = "inbound_webhook"


class TrustRuleKind(str, Enum):
    URL_PREFIX = "url_prefix"
    URL_DOMAIN = "url_domain"
    EMAIL_DOMAIN = "email_domain"
    SOURCE_ID = "source_id"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class UpdateStatus(str, Enum):
    PENDING_REVIEW = "pending_review"
    AUTO_APPLIED = "auto_applied"
    APPROVED = "approved"
    REJECTED = "rejected"
    REVERTED = "reverted"
    FILTERED_UNRELIABLE = "filtered_unreliable"


class CycleTrigger(str, Enum):
    SCHEDULED = "scheduled"
    MANUAL = "manual"
    WEBHOOK = "webhook"


class AuditAction(str, Enum):
    FILTERED = "filtered"
    QUEUED = "queued"
    CONFLICT_QUEUED = "conflict_queued"
    AUTO_APPLIED = "auto_applied"
    APPROVED = "approved"
    EDITED_AND_APPROVED = "edited_and_approved"
    REJECTED = "rejected"
    UNDONE = "undone"
