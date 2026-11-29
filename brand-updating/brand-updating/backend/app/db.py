from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.models import (
    AuditAction,
    BrandDimension,
    ConnectorKind,
    CycleTrigger,
    RiskLevel,
    TrustRuleKind,
    UpdateStatus,
)
from app.schemas import (
    AuditEntryOut,
    BrandUpdateOut,
    CycleRunOut,
    InformationSourceCreate,
    InformationSourceOut,
    InformationSourcePatch,
    TrustRuleCreate,
    TrustRuleOut,
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


DEFAULT_DIMENSIONS: dict[str, str] = {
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
}


class Database:
    """SQLite WAL operational persistence for Brand Updating."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.execute("PRAGMA foreign_keys=ON;")
            yield conn
        finally:
            conn.close()

    @contextmanager
    def immediate_transaction(self, conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        else:
            if conn.in_transaction:
                conn.execute("COMMIT")

    def initialize(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS information_sources (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    config_json TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    default_trusted INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS trust_rules (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    pattern TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS raw_signals (
                    id TEXT PRIMARY KEY,
                    source_id TEXT NULL,
                    source_label TEXT NOT NULL,
                    channel_hint TEXT NOT NULL,
                    author TEXT NOT NULL,
                    sender_email TEXT NULL,
                    url TEXT NULL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    content_hash TEXT NOT NULL UNIQUE,
                    published_at TEXT NOT NULL,
                    ingested_at TEXT NOT NULL,
                    cycle_run_id TEXT NULL,
                    provenance_verified INTEGER NOT NULL DEFAULT 0,
                    is_trusted_source INTEGER NOT NULL DEFAULT 0,
                    matched_trust_rule TEXT NULL,
                    raw_meta_json TEXT NOT NULL DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS brand_updates (
                    id TEXT PRIMARY KEY,
                    signal_id TEXT NOT NULL REFERENCES raw_signals(id),
                    dimension TEXT NOT NULL,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    before_value TEXT NOT NULL,
                    after_value TEXT NOT NULL,
                    rationale TEXT NOT NULL,
                    citations_json TEXT NOT NULL,
                    reliability_score REAL NOT NULL,
                    reliability_reason TEXT NOT NULL,
                    risk_level TEXT NOT NULL,
                    risk_reason TEXT NOT NULL,
                    status TEXT NOT NULL,
                    base_version INTEGER NOT NULL,
                    conflict_detected INTEGER NOT NULL DEFAULT 0,
                    reviewed_by TEXT NULL,
                    created_at TEXT NOT NULL,
                    applied_at TEXT NULL,
                    reverted_at TEXT NULL,
                    external_sync_ref TEXT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_logs (
                    id TEXT PRIMARY KEY,
                    update_id TEXT NOT NULL REFERENCES brand_updates(id),
                    action TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    note TEXT NOT NULL,
                    before_snapshot_json TEXT NULL,
                    after_snapshot_json TEXT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS cycle_runs (
                    id TEXT PRIMARY KEY,
                    trigger TEXT NOT NULL,
                    status TEXT NOT NULL,
                    signals_fetched INTEGER NOT NULL DEFAULT 0,
                    signals_new INTEGER NOT NULL DEFAULT 0,
                    updates_created INTEGER NOT NULL DEFAULT 0,
                    auto_applied_count INTEGER NOT NULL DEFAULT 0,
                    pending_review_count INTEGER NOT NULL DEFAULT 0,
                    filtered_count INTEGER NOT NULL DEFAULT 0,
                    error_message TEXT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT NULL
                );

                CREATE TABLE IF NOT EXISTS stub_brand_context (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    brand_id TEXT NOT NULL,
                    brand_name TEXT NOT NULL,
                    canonical_domains_json TEXT NOT NULL,
                    social_handles_json TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    dimensions_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            with self.immediate_transaction(conn):
                existing_ctx = conn.execute(
                    "SELECT id FROM stub_brand_context WHERE id = 1"
                ).fetchone()
                if existing_ctx is None:
                    now = utc_now_iso()
                    conn.execute(
                        """
                        INSERT INTO stub_brand_context (
                            id, brand_id, brand_name, canonical_domains_json,
                            social_handles_json, version, dimensions_json, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            1,
                            "brand-klangwerk",
                            "Klangwerk",
                            json.dumps(["klangwerk.example", "intranet.klangwerk.example"]),
                            json.dumps(
                                {
                                    "instagram": "@klangwerk_hq",
                                    "tiktok": "@klangwerk_audio",
                                }
                            ),
                            1,
                            json.dumps(DEFAULT_DIMENSIONS),
                            now,
                        ),
                    )
                    self._seed_defaults_in_tx(conn, now)

    def _seed_defaults_in_tx(self, conn: sqlite3.Connection, now: str) -> None:
        default_sources = [
            (
                "src-intranet-feed",
                "Company Intranet Announcements",
                ConnectorKind.URL_FEED.value,
                json.dumps({"url": "https://intranet.klangwerk.example/announcements.xml"}),
                1,
                1,
            ),
            (
                "src-tavily-news",
                "Official Company Newsroom (Tavily)",
                ConnectorKind.TAVILY_QUERY.value,
                json.dumps(
                    {
                        "channel_hint": "newsroom",
                        "query_template": "site:{primary_domain} announcement OR release OR product",
                        "search_depth": "advanced",
                        "include_raw_content": "markdown",
                    }
                ),
                1,
                0,
            ),
            (
                "src-tavily-instagram",
                "Official Instagram Channel (Tavily)",
                ConnectorKind.TAVILY_QUERY.value,
                json.dumps(
                    {
                        "channel_hint": "instagram",
                        "query_template": 'site:instagram.com "{instagram_handle}"',
                        "include_domains": ["instagram.com"],
                        "search_depth": "advanced",
                        "include_raw_content": "markdown",
                    }
                ),
                1,
                0,
            ),
            (
                "src-tavily-tiktok",
                "Official TikTok Channel (Tavily)",
                ConnectorKind.TAVILY_QUERY.value,
                json.dumps(
                    {
                        "channel_hint": "tiktok",
                        "query_template": 'site:tiktok.com "{tiktok_handle}"',
                        "include_domains": ["tiktok.com"],
                        "search_depth": "advanced",
                        "include_raw_content": "markdown",
                    }
                ),
                1,
                0,
            ),
        ]
        for row in default_sources:
            conn.execute(
                """
                INSERT INTO information_sources (id, name, kind, config_json, enabled, default_trusted, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (*row, now),
            )

        default_rules = [
            (
                "rule-intranet-prefix",
                "Internal Intranet Prefix",
                TrustRuleKind.URL_PREFIX.value,
                "https://intranet.klangwerk.example/",
                1,
            ),
            (
                "rule-company-domain",
                "Official Company Domain",
                TrustRuleKind.URL_DOMAIN.value,
                "klangwerk.example",
                1,
            ),
            (
                "rule-internal-email",
                "Internal Mailing List Domain",
                TrustRuleKind.EMAIL_DOMAIN.value,
                "@klangwerk.example",
                1,
            ),
        ]
        for row in default_rules:
            conn.execute(
                """
                INSERT INTO trust_rules (id, name, kind, pattern, enabled, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (*row, now),
            )

    def _row_to_source(self, row: sqlite3.Row) -> InformationSourceOut:
        return InformationSourceOut(
            id=row["id"],
            name=row["name"],
            kind=ConnectorKind(row["kind"]),
            config=json.loads(row["config_json"]),
            enabled=bool(row["enabled"]),
            default_trusted=bool(row["default_trusted"]),
            created_at=row["created_at"],
        )

    def _row_to_trust_rule(self, row: sqlite3.Row) -> TrustRuleOut:
        return TrustRuleOut(
            id=row["id"],
            name=row["name"],
            kind=TrustRuleKind(row["kind"]),
            pattern=row["pattern"],
            enabled=bool(row["enabled"]),
            created_at=row["created_at"],
        )

    def _row_to_update(self, row: sqlite3.Row) -> BrandUpdateOut:
        return BrandUpdateOut(
            id=row["id"],
            signal_id=row["signal_id"],
            source_id=row["source_id"],
            source_label=row["source_label"],
            channel_hint=row["channel_hint"],
            author=row["author"],
            source_url=row["source_url"],
            is_trusted_source=bool(row["is_trusted_source"]),
            provenance_verified=bool(row["provenance_verified"]),
            matched_trust_rule=row["matched_trust_rule"],
            dimension=BrandDimension(row["dimension"]),
            title=row["title"],
            summary=row["summary"],
            before_value=row["before_value"],
            after_value=row["after_value"],
            rationale=row["rationale"],
            citations=json.loads(row["citations_json"]),
            reliability_score=float(row["reliability_score"]),
            reliability_reason=row["reliability_reason"],
            risk_level=RiskLevel(row["risk_level"]),
            risk_reason=row["risk_reason"],
            status=UpdateStatus(row["status"]),
            base_version=int(row["base_version"]),
            conflict_detected=bool(row["conflict_detected"]),
            reviewed_by=row["reviewed_by"],
            created_at=row["created_at"],
            applied_at=row["applied_at"],
            reverted_at=row["reverted_at"],
            external_sync_ref=row["external_sync_ref"],
        )

    def _row_to_cycle_run(self, row: sqlite3.Row) -> CycleRunOut:
        return CycleRunOut(
            id=row["id"],
            trigger=CycleTrigger(row["trigger"]),
            status=row["status"],
            signals_fetched=int(row["signals_fetched"]),
            signals_new=int(row["signals_new"]),
            updates_created=int(row["updates_created"]),
            auto_applied_count=int(row["auto_applied_count"]),
            pending_review_count=int(row["pending_review_count"]),
            filtered_count=int(row["filtered_count"]),
            error_message=row["error_message"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
        )

    def list_sources(self, enabled_only: bool = False) -> list[InformationSourceOut]:
        sql = "SELECT * FROM information_sources"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY created_at ASC"
        with self.connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [self._row_to_source(r) for r in rows]

    def get_source(self, source_id: str) -> InformationSourceOut | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM information_sources WHERE id = ?", (source_id,)
            ).fetchone()
        return self._row_to_source(row) if row else None

    def create_source(self, payload: InformationSourceCreate) -> InformationSourceOut:
        source_id = f"src-{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        with self.connect() as conn:
            with self.immediate_transaction(conn):
                conn.execute(
                    """
                    INSERT INTO information_sources (id, name, kind, config_json, enabled, default_trusted, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        source_id,
                        payload.name,
                        payload.kind.value,
                        json.dumps(payload.config),
                        int(payload.enabled),
                        int(payload.default_trusted),
                        now,
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM information_sources WHERE id = ?", (source_id,)
                ).fetchone()
        assert row is not None
        return self._row_to_source(row)

    def patch_source(
        self, source_id: str, patch: InformationSourcePatch
    ) -> InformationSourceOut | None:
        with self.connect() as conn:
            with self.immediate_transaction(conn):
                existing = conn.execute(
                    "SELECT * FROM information_sources WHERE id = ?", (source_id,)
                ).fetchone()
                if existing is None:
                    return None
                new_name = patch.name if patch.name is not None else existing["name"]
                new_config = (
                    json.dumps(patch.config)
                    if patch.config is not None
                    else existing["config_json"]
                )
                new_enabled = (
                    int(patch.enabled)
                    if patch.enabled is not None
                    else existing["enabled"]
                )
                new_trusted = (
                    int(patch.default_trusted)
                    if patch.default_trusted is not None
                    else existing["default_trusted"]
                )
                conn.execute(
                    """
                    UPDATE information_sources
                    SET name = ?, config_json = ?, enabled = ?, default_trusted = ?
                    WHERE id = ?
                    """,
                    (new_name, new_config, new_enabled, new_trusted, source_id),
                )
                updated = conn.execute(
                    "SELECT * FROM information_sources WHERE id = ?", (source_id,)
                ).fetchone()
        assert updated is not None
        return self._row_to_source(updated)

    def delete_source(self, source_id: str) -> bool:
        with self.connect() as conn:
            with self.immediate_transaction(conn):
                cur = conn.execute(
                    "DELETE FROM information_sources WHERE id = ?", (source_id,)
                )
                return cur.rowcount > 0

    def list_trust_rules(self, enabled_only: bool = False) -> list[TrustRuleOut]:
        sql = "SELECT * FROM trust_rules"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY created_at ASC"
        with self.connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [self._row_to_trust_rule(r) for r in rows]

    def create_trust_rule(self, payload: TrustRuleCreate) -> TrustRuleOut:
        rule_id = f"rule-{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        with self.connect() as conn:
            with self.immediate_transaction(conn):
                conn.execute(
                    """
                    INSERT INTO trust_rules (id, name, kind, pattern, enabled, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rule_id,
                        payload.name,
                        payload.kind.value,
                        payload.pattern.strip(),
                        int(payload.enabled),
                        now,
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM trust_rules WHERE id = ?", (rule_id,)
                ).fetchone()
        assert row is not None
        return self._row_to_trust_rule(row)

    def delete_trust_rule(self, rule_id: str) -> bool:
        with self.connect() as conn:
            with self.immediate_transaction(conn):
                cur = conn.execute("DELETE FROM trust_rules WHERE id = ?", (rule_id,))
                return cur.rowcount > 0

    def get_update(self, update_id: str) -> BrandUpdateOut | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT u.*, s.source_id, s.source_label, s.channel_hint, s.author,
                       s.url AS source_url, s.is_trusted_source, s.provenance_verified,
                       s.matched_trust_rule
                FROM brand_updates u
                JOIN raw_signals s ON s.id = u.signal_id
                WHERE u.id = ?
                """,
                (update_id,),
            ).fetchone()
        return self._row_to_update(row) if row else None

    def list_updates(self, status_filter: str = "all") -> list[BrandUpdateOut]:
        base = """
            SELECT u.*, s.source_id, s.source_label, s.channel_hint, s.author,
                   s.url AS source_url, s.is_trusted_source, s.provenance_verified,
                   s.matched_trust_rule
            FROM brand_updates u
            JOIN raw_signals s ON s.id = u.signal_id
        """
        params: tuple[Any, ...] = ()
        if status_filter == "pending_review":
            base += " WHERE u.status = ?"
            params = (UpdateStatus.PENDING_REVIEW.value,)
        elif status_filter == "applied":
            base += " WHERE u.status IN (?, ?)"
            params = (UpdateStatus.AUTO_APPLIED.value, UpdateStatus.APPROVED.value)
        elif status_filter == "filtered":
            base += " WHERE u.status = ?"
            params = (UpdateStatus.FILTERED_UNRELIABLE.value,)
        base += " ORDER BY u.created_at DESC"
        with self.connect() as conn:
            rows = conn.execute(base, params).fetchall()
        return [self._row_to_update(r) for r in rows]

    def list_audit_entries(self) -> list[AuditEntryOut]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT a.*, u.dimension, u.title AS update_title, u.status AS update_status
                FROM audit_logs a
                JOIN brand_updates u ON u.id = a.update_id
                ORDER BY a.created_at DESC, a.rowid DESC
                """
            ).fetchall()
        entries: list[AuditEntryOut] = []
        for row in rows:
            status = UpdateStatus(row["update_status"])
            action = AuditAction(row["action"])
            can_undo = (
                status in (UpdateStatus.AUTO_APPLIED, UpdateStatus.APPROVED)
                and action
                in (
                    AuditAction.AUTO_APPLIED,
                    AuditAction.APPROVED,
                    AuditAction.EDITED_AND_APPROVED,
                )
            )
            entries.append(
                AuditEntryOut(
                    id=row["id"],
                    update_id=row["update_id"],
                    action=action,
                    actor=row["actor"],
                    note=row["note"],
                    dimension=BrandDimension(row["dimension"]),
                    update_title=row["update_title"],
                    update_status=status,
                    can_undo=can_undo,
                    before_snapshot=(
                        json.loads(row["before_snapshot_json"])
                        if row["before_snapshot_json"]
                        else None
                    ),
                    after_snapshot=(
                        json.loads(row["after_snapshot_json"])
                        if row["after_snapshot_json"]
                        else None
                    ),
                    created_at=row["created_at"],
                )
            )
        return entries

    def list_recent_cycles(self, limit: int = 10) -> list[CycleRunOut]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM cycle_runs ORDER BY started_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._row_to_cycle_run(r) for r in rows]
