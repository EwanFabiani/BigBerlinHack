from __future__ import annotations

import asyncio
import logging
import uuid

from app.adapters.brand_sync import BrandSyncAdapter
from app.db import Database, utc_now_iso
from app.ingestion.connectors import ConnectorRegistry
from app.ingestion.dedup import insert_signal_if_new
from app.ingestion.trust import TrustEvaluator
from app.models import CycleTrigger, UpdateStatus
from app.pipeline.evaluator import BrandSignalEvaluator
from app.schemas import (
    BrandContextSnapshot,
    BrandUpdateOut,
    CandidateSignal,
    CycleRunOut,
    InformationSourceOut,
    IngestResponse,
    TrustRuleOut,
)
from app.services.governance import GovernanceService

logger = logging.getLogger(__name__)


class CycleAlreadyRunningError(Exception):
    """Raised when a brand-updating cycle is requested while one is already in flight."""


class CycleRunner:
    """Single-flight orchestrator running source polling, trust checks, dedup, evaluation, and governance."""

    def __init__(
        self,
        db: Database,
        adapter: BrandSyncAdapter,
        registry: ConnectorRegistry,
        evaluator: BrandSignalEvaluator,
        governance: GovernanceService,
    ) -> None:
        self.db = db
        self.adapter = adapter
        self.registry = registry
        self.evaluator = evaluator
        self.governance = governance
        self._lock = asyncio.Lock()

    @property
    def is_running(self) -> bool:
        return self._lock.locked()

    async def _process_candidate_signal(
        self,
        candidate: CandidateSignal,
        *,
        brand_ctx: BrandContextSnapshot,
        rules: list[TrustRuleOut],
        source: InformationSourceOut | None,
        cycle_run_id: str | None,
    ) -> tuple[str | None, bool, list[BrandUpdateOut]]:
        trust = TrustEvaluator.evaluate(
            candidate,
            rules,
            source=source,
            canonical_domains=brand_ctx.canonical_domains,
        )
        record, is_new = insert_signal_if_new(
            self.db,
            candidate,
            is_trusted_source=trust.is_trusted_source,
            matched_trust_rule=trust.matched_rule,
            cycle_run_id=cycle_run_id,
        )
        if not is_new or record is None:
            return None, True, []

        evaluation = await self.evaluator.evaluate(record, brand_ctx)
        updates = await self.governance.record_signal_evaluation(
            record, evaluation, brand_ctx
        )
        return record.id, False, updates

    async def ingest_signal(
        self,
        candidate: CandidateSignal,
        *,
        source: InformationSourceOut | None = None,
    ) -> IngestResponse:
        """Process a single inbound webhook, email, or simulator signal without holding the cycle lock."""
        brand_ctx = await self.adapter.fetch_brand_context()
        rules = self.db.list_trust_rules(enabled_only=True)
        resolved_source = source
        if resolved_source is None and candidate.source_id:
            resolved_source = self.db.get_source(candidate.source_id)

        signal_id, deduplicated, updates = await self._process_candidate_signal(
            candidate,
            brand_ctx=brand_ctx,
            rules=rules,
            source=resolved_source,
            cycle_run_id=None,
        )
        return IngestResponse(
            signal_id=signal_id,
            deduplicated=deduplicated,
            updates=updates,
        )

    async def run_cycle(
        self,
        *,
        trigger: CycleTrigger = CycleTrigger.MANUAL,
        source_ids: list[str] | None = None,
    ) -> CycleRunOut:
        """Run a single-flight monitoring cycle across enabled information sources."""
        if self._lock.locked():
            raise CycleAlreadyRunningError(
                "A brand monitoring cycle is already running."
            )

        async with self._lock:
            cycle_id = f"cyc-{uuid.uuid4().hex[:10]}"
            started_at = utc_now_iso()
            with self.db.connect() as conn:
                with self.db.immediate_transaction(conn):
                    conn.execute(
                        """
                        INSERT INTO cycle_runs (
                            id, trigger, status, signals_fetched, signals_new,
                            updates_created, auto_applied_count, pending_review_count,
                            filtered_count, error_message, started_at, finished_at
                        ) VALUES (?, ?, ?, 0, 0, 0, 0, 0, 0, NULL, ?, NULL)
                        """,
                        (cycle_id, trigger.value, "running", started_at),
                    )

            signals_fetched = 0
            signals_new = 0
            updates_created = 0
            auto_applied_count = 0
            pending_review_count = 0
            filtered_count = 0

            try:
                brand_ctx = await self.adapter.fetch_brand_context()
                sources = self.db.list_sources(enabled_only=True)
                if source_ids is not None:
                    allowed = set(source_ids)
                    sources = [s for s in sources if s.id in allowed]
                rules = self.db.list_trust_rules(enabled_only=True)

                for source in sources:
                    try:
                        candidates = await self.registry.fetch_source(source, brand_ctx)
                    except Exception as exc:
                        logger.warning(
                            "Source '%s' (%s) failed during cycle %s: %s",
                            source.id,
                            source.name,
                            cycle_id,
                            exc,
                        )
                        continue

                    for candidate in candidates:
                        signals_fetched += 1
                        _, deduplicated, created = await self._process_candidate_signal(
                            candidate,
                            brand_ctx=brand_ctx,
                            rules=rules,
                            source=source,
                            cycle_run_id=cycle_id,
                        )
                        if deduplicated:
                            continue
                        signals_new += 1
                        updates_created += len(created)
                        for upd in created:
                            if upd.status == UpdateStatus.AUTO_APPLIED:
                                auto_applied_count += 1
                            elif upd.status == UpdateStatus.PENDING_REVIEW:
                                pending_review_count += 1
                            elif upd.status == UpdateStatus.FILTERED_UNRELIABLE:
                                filtered_count += 1

                finished_at = utc_now_iso()
                with self.db.connect() as conn:
                    with self.db.immediate_transaction(conn):
                        conn.execute(
                            """
                            UPDATE cycle_runs
                            SET status = ?, signals_fetched = ?, signals_new = ?,
                                updates_created = ?, auto_applied_count = ?,
                                pending_review_count = ?, filtered_count = ?,
                                finished_at = ?
                            WHERE id = ?
                            """,
                            (
                                "completed",
                                signals_fetched,
                                signals_new,
                                updates_created,
                                auto_applied_count,
                                pending_review_count,
                                filtered_count,
                                finished_at,
                                cycle_id,
                            ),
                        )
                        row = conn.execute(
                            "SELECT * FROM cycle_runs WHERE id = ?", (cycle_id,)
                        ).fetchone()
                assert row is not None
                return self.db._row_to_cycle_run(row)

            except Exception as exc:
                finished_at = utc_now_iso()
                with self.db.connect() as conn:
                    with self.db.immediate_transaction(conn):
                        conn.execute(
                            """
                            UPDATE cycle_runs
                            SET status = ?, signals_fetched = ?, signals_new = ?,
                                updates_created = ?, auto_applied_count = ?,
                                pending_review_count = ?, filtered_count = ?,
                                error_message = ?, finished_at = ?
                            WHERE id = ?
                            """,
                            (
                                "failed",
                                signals_fetched,
                                signals_new,
                                updates_created,
                                auto_applied_count,
                                pending_review_count,
                                filtered_count,
                                str(exc),
                                finished_at,
                                cycle_id,
                            ),
                        )
                raise
