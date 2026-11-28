from __future__ import annotations

import asyncio
import json
import sqlite3
import uuid
from typing import Any

from app.adapters.brand_sync import BrandSyncAdapter
from app.db import Database, utc_now_iso
from app.models import AuditAction, BrandDimension, RiskLevel, UpdateStatus
from app.pipeline.routing_policy import decide_route
from app.schemas import (
    BrandContextSnapshot,
    BrandUpdateOut,
    EvaluatedDraft,
    RawSignalRecord,
    SignalEvaluation,
)


class UpdateNotFoundError(Exception):
    """Raised when a requested brand update record does not exist."""


class ConflictError(Exception):
    """Raised on CAS state mismatch or optimistic concurrency conflict."""


class GovernanceService:
    """Concurrency-safe governance service for routing, approving, rejecting, and undoing updates."""

    def __init__(self, db: Database, adapter: BrandSyncAdapter) -> None:
        self.db = db
        self.adapter = adapter
        self._update_locks: dict[str, asyncio.Lock] = {}

    def _lock_for(self, update_id: str) -> asyncio.Lock:
        lock = self._update_locks.get(update_id)
        if lock is None:
            lock = asyncio.Lock()
            self._update_locks[update_id] = lock
        return lock

    @staticmethod
    def _insert_audit_in_tx(
        conn: sqlite3.Connection,
        *,
        update_id: str,
        action: AuditAction,
        actor: str,
        note: str,
        before_snapshot: dict[str, Any] | None = None,
        after_snapshot: dict[str, Any] | None = None,
        created_at: str | None = None,
    ) -> None:
        audit_id = f"aud-{uuid.uuid4().hex[:10]}"
        conn.execute(
            """
            INSERT INTO audit_logs (
                id, update_id, action, actor, note,
                before_snapshot_json, after_snapshot_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                audit_id,
                update_id,
                action.value,
                actor,
                note,
                json.dumps(before_snapshot) if before_snapshot is not None else None,
                json.dumps(after_snapshot) if after_snapshot is not None else None,
                created_at or utc_now_iso(),
            ),
        )

    def _insert_update_and_audit(
        self,
        *,
        signal_id: str,
        dimension: BrandDimension,
        title: str,
        summary: str,
        before_value: str,
        after_value: str,
        rationale: str,
        citations: list[str],
        reliability_score: float,
        reliability_reason: str,
        risk_level: RiskLevel,
        risk_reason: str,
        status: UpdateStatus,
        base_version: int,
        conflict_detected: bool,
        reviewed_by: str | None = None,
        applied_at: str | None = None,
        external_sync_ref: str | None = None,
        audit_action: AuditAction,
        audit_actor: str,
        audit_note: str,
        before_snapshot: dict[str, Any] | None = None,
        after_snapshot: dict[str, Any] | None = None,
    ) -> BrandUpdateOut:
        update_id = f"upd-{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        with self.db.connect() as conn:
            with self.db.immediate_transaction(conn):
                conn.execute(
                    """
                    INSERT INTO brand_updates (
                        id, signal_id, dimension, title, summary, before_value, after_value,
                        rationale, citations_json, reliability_score, reliability_reason,
                        risk_level, risk_reason, status, base_version, conflict_detected,
                        reviewed_by, created_at, applied_at, reverted_at, external_sync_ref
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        update_id,
                        signal_id,
                        dimension.value,
                        title,
                        summary,
                        before_value,
                        after_value,
                        rationale,
                        json.dumps(citations),
                        reliability_score,
                        reliability_reason,
                        risk_level.value,
                        risk_reason,
                        status.value,
                        base_version,
                        int(conflict_detected),
                        reviewed_by,
                        now,
                        applied_at,
                        None,
                        external_sync_ref,
                    ),
                )
                self._insert_audit_in_tx(
                    conn,
                    update_id=update_id,
                    action=audit_action,
                    actor=audit_actor,
                    note=audit_note,
                    before_snapshot=before_snapshot,
                    after_snapshot=after_snapshot,
                    created_at=now,
                )
        created = self.db.get_update(update_id)
        if created is None:
            raise RuntimeError(f"Failed to load newly inserted update '{update_id}'")
        return created

    async def record_signal_evaluation(
        self,
        signal_record: RawSignalRecord,
        evaluation: SignalEvaluation,
        base_brand_context: BrandContextSnapshot,
    ) -> list[BrandUpdateOut]:
        """Persist evaluated drafts or reliability-filtered entries and apply eligible low-risk updates."""
        if evaluation.reliability_score < 0.50:
            citations = (
                [signal_record.url] if signal_record.url else [signal_record.source_label]
            )
            filtered = self._insert_update_and_audit(
                signal_id=signal_record.id,
                dimension=BrandDimension.CLAIMS_AND_FACTS,
                title=signal_record.title,
                summary=evaluation.reliability_reason,
                before_value="",
                after_value="",
                rationale=evaluation.reliability_reason,
                citations=citations,
                reliability_score=evaluation.reliability_score,
                reliability_reason=evaluation.reliability_reason,
                risk_level=RiskLevel.LOW,
                risk_reason="Filtered by reliability gate",
                status=UpdateStatus.FILTERED_UNRELIABLE,
                base_version=base_brand_context.version,
                conflict_detected=False,
                audit_action=AuditAction.FILTERED,
                audit_actor="system:reliability_gate",
                audit_note=evaluation.reliability_reason,
            )
            return [filtered]

        if not evaluation.has_material_change or not evaluation.drafts:
            return []

        created_updates: list[BrandUpdateOut] = []
        for draft in evaluation.drafts:
            created = await self._route_and_persist_draft(
                signal_record=signal_record,
                evaluation=evaluation,
                draft=draft,
                base_brand_context=base_brand_context,
            )
            created_updates.append(created)
        return created_updates

    async def _route_and_persist_draft(
        self,
        *,
        signal_record: RawSignalRecord,
        evaluation: SignalEvaluation,
        draft: EvaluatedDraft,
        base_brand_context: BrandContextSnapshot,
    ) -> BrandUpdateOut:
        route = decide_route(
            is_trusted_source=signal_record.is_trusted_source,
            reliability_score=evaluation.reliability_score,
            risk_level=draft.risk_level,
            conflict_detected=False,
        )

        if route == UpdateStatus.AUTO_APPLIED:
            before_ctx = await self.adapter.fetch_brand_context()
            sync_res = await self.adapter.push_brand_update(
                dimension=draft.dimension,
                new_value=draft.after_value,
                expected_version=base_brand_context.version,
                expected_before_value=draft.before_value,
                metadata={"signal_id": signal_record.id},
            )
            if sync_res.conflict or not sync_res.applied:
                return self._insert_update_and_audit(
                    signal_id=signal_record.id,
                    dimension=draft.dimension,
                    title=draft.title,
                    summary=draft.summary,
                    before_value=draft.before_value,
                    after_value=draft.after_value,
                    rationale=draft.rationale,
                    citations=draft.citations,
                    reliability_score=evaluation.reliability_score,
                    reliability_reason=evaluation.reliability_reason,
                    risk_level=draft.risk_level,
                    risk_reason=draft.risk_reason,
                    status=UpdateStatus.PENDING_REVIEW,
                    base_version=base_brand_context.version,
                    conflict_detected=True,
                    audit_action=AuditAction.CONFLICT_QUEUED,
                    audit_actor="system:occ_guard",
                    audit_note=sync_res.message
                    or "OCC conflict blocked auto-apply; queued for human review.",
                    before_snapshot=before_ctx.model_dump(),
                    after_snapshot=None,
                )

            after_ctx = await self.adapter.fetch_brand_context()
            now = utc_now_iso()
            return self._insert_update_and_audit(
                signal_id=signal_record.id,
                dimension=draft.dimension,
                title=draft.title,
                summary=draft.summary,
                before_value=draft.before_value,
                after_value=draft.after_value,
                rationale=draft.rationale,
                citations=draft.citations,
                reliability_score=evaluation.reliability_score,
                reliability_reason=evaluation.reliability_reason,
                risk_level=draft.risk_level,
                risk_reason=draft.risk_reason,
                status=UpdateStatus.AUTO_APPLIED,
                base_version=sync_res.new_version or base_brand_context.version,
                conflict_detected=False,
                reviewed_by="system:auto_policy",
                applied_at=now,
                external_sync_ref=sync_res.sync_ref,
                audit_action=AuditAction.AUTO_APPLIED,
                audit_actor="system:auto_policy",
                audit_note="Auto-applied by low-risk trusted source policy.",
                before_snapshot=before_ctx.model_dump(),
                after_snapshot=after_ctx.model_dump(),
            )

        live_ctx = await self.adapter.fetch_brand_context()
        conflict = live_ctx.dimensions.get(draft.dimension.value, "") != draft.before_value
        return self._insert_update_and_audit(
            signal_id=signal_record.id,
            dimension=draft.dimension,
            title=draft.title,
            summary=draft.summary,
            before_value=draft.before_value,
            after_value=draft.after_value,
            rationale=draft.rationale,
            citations=draft.citations,
            reliability_score=evaluation.reliability_score,
            reliability_reason=evaluation.reliability_reason,
            risk_level=draft.risk_level,
            risk_reason=draft.risk_reason,
            status=UpdateStatus.PENDING_REVIEW,
            base_version=base_brand_context.version,
            conflict_detected=conflict,
            audit_action=(
                AuditAction.CONFLICT_QUEUED if conflict else AuditAction.QUEUED
            ),
            audit_actor="system:occ_guard" if conflict else "system:triage",
            audit_note=(
                "Live dimension diverged before review; flagged as OCC conflict."
                if conflict
                else "Queued for human review."
            ),
            before_snapshot=live_ctx.model_dump(),
            after_snapshot=None,
        )

    async def approve_update(
        self,
        update_id: str,
        *,
        edited_after_value: str | None = None,
        edited_summary: str | None = None,
        note: str = "",
        force_overwrite: bool = False,
        actor: str = "reviewer",
    ) -> BrandUpdateOut:
        """Approve (and optionally edit) a pending update using per-update lock + CAS + OCC."""
        async with self._lock_for(update_id):
            upd = self.db.get_update(update_id)
            if upd is None:
                raise UpdateNotFoundError(f"Update '{update_id}' not found.")
            if upd.status != UpdateStatus.PENDING_REVIEW:
                raise ConflictError(
                    f"Update '{update_id}' is '{upd.status.value}' and cannot be approved."
                )

            final_after = (
                edited_after_value
                if edited_after_value is not None and edited_after_value.strip()
                else upd.after_value
            )
            final_summary = (
                edited_summary
                if edited_summary is not None and edited_summary.strip()
                else upd.summary
            )
            is_edited = (final_after != upd.after_value) or (final_summary != upd.summary)

            before_ctx = await self.adapter.fetch_brand_context()
            live_before = before_ctx.dimensions.get(upd.dimension.value, "")
            expected_before = live_before if force_overwrite else upd.before_value
            expected_version = (
                before_ctx.version if force_overwrite else upd.base_version
            )

            sync_res = await self.adapter.push_brand_update(
                dimension=upd.dimension,
                new_value=final_after,
                expected_version=expected_version,
                expected_before_value=expected_before,
                metadata={
                    "update_id": upd.id,
                    "signal_id": upd.signal_id,
                    "force_overwrite": force_overwrite,
                },
            )
            if sync_res.conflict or not sync_res.applied:
                with self.db.connect() as conn:
                    with self.db.immediate_transaction(conn):
                        conn.execute(
                            """
                            UPDATE brand_updates
                            SET conflict_detected = 1
                            WHERE id = ? AND status = ?
                            """,
                            (update_id, UpdateStatus.PENDING_REVIEW.value),
                        )
                raise ConflictError(
                    sync_res.message
                    or f"OCC conflict detected while approving '{update_id}'."
                )

            after_ctx = await self.adapter.fetch_brand_context()
            now = utc_now_iso()
            action = (
                AuditAction.EDITED_AND_APPROVED if is_edited else AuditAction.APPROVED
            )

            with self.db.connect() as conn:
                with self.db.immediate_transaction(conn):
                    cur = conn.execute(
                        """
                        UPDATE brand_updates
                        SET status = ?,
                            before_value = ?,
                            after_value = ?,
                            summary = ?,
                            base_version = ?,
                            conflict_detected = 0,
                            reviewed_by = ?,
                            applied_at = ?,
                            external_sync_ref = ?
                        WHERE id = ? AND status = ?
                        """,
                        (
                            UpdateStatus.APPROVED.value,
                            expected_before,
                            final_after,
                            final_summary,
                            sync_res.new_version or after_ctx.version,
                            actor,
                            now,
                            sync_res.sync_ref,
                            update_id,
                            UpdateStatus.PENDING_REVIEW.value,
                        ),
                    )
                    if cur.rowcount != 1:
                        raise ConflictError(
                            f"Concurrent state change prevented approving '{update_id}'."
                        )
                    self._insert_audit_in_tx(
                        conn,
                        update_id=update_id,
                        action=action,
                        actor=actor,
                        note=note,
                        before_snapshot=before_ctx.model_dump(),
                        after_snapshot=after_ctx.model_dump(),
                        created_at=now,
                    )

            updated = self.db.get_update(update_id)
            if updated is None:
                raise UpdateNotFoundError(f"Update '{update_id}' disappeared after approve.")
            return updated

    async def reject_update(
        self,
        update_id: str,
        *,
        note: str = "",
        actor: str = "reviewer",
    ) -> BrandUpdateOut:
        """Reject a pending update using per-update lock + SQLite CAS."""
        async with self._lock_for(update_id):
            upd = self.db.get_update(update_id)
            if upd is None:
                raise UpdateNotFoundError(f"Update '{update_id}' not found.")
            if upd.status != UpdateStatus.PENDING_REVIEW:
                raise ConflictError(
                    f"Update '{update_id}' is '{upd.status.value}' and cannot be rejected."
                )

            now = utc_now_iso()
            with self.db.connect() as conn:
                with self.db.immediate_transaction(conn):
                    cur = conn.execute(
                        """
                        UPDATE brand_updates
                        SET status = ?, reviewed_by = ?
                        WHERE id = ? AND status = ?
                        """,
                        (
                            UpdateStatus.REJECTED.value,
                            actor,
                            update_id,
                            UpdateStatus.PENDING_REVIEW.value,
                        ),
                    )
                    if cur.rowcount != 1:
                        raise ConflictError(
                            f"Concurrent state change prevented rejecting '{update_id}'."
                        )
                    self._insert_audit_in_tx(
                        conn,
                        update_id=update_id,
                        action=AuditAction.REJECTED,
                        actor=actor,
                        note=note,
                        created_at=now,
                    )

            updated = self.db.get_update(update_id)
            if updated is None:
                raise UpdateNotFoundError(f"Update '{update_id}' disappeared after reject.")
            return updated

    async def undo_update(
        self,
        update_id: str,
        *,
        note: str = "",
        force: bool = False,
        actor: str = "reviewer",
    ) -> BrandUpdateOut:
        """Revert an auto-applied or approved update with overwrite protection and CAS."""
        async with self._lock_for(update_id):
            upd = self.db.get_update(update_id)
            if upd is None:
                raise UpdateNotFoundError(f"Update '{update_id}' not found.")
            if upd.status not in (UpdateStatus.AUTO_APPLIED, UpdateStatus.APPROVED):
                raise ConflictError(
                    f"Update '{update_id}' has status '{upd.status.value}' and cannot be undone."
                )

            before_ctx = await self.adapter.fetch_brand_context()
            sync_res = await self.adapter.revert_brand_update(
                update_id=upd.id,
                dimension=upd.dimension,
                restore_value=upd.before_value,
                expected_current_value=upd.after_value,
                force=force,
                reason=note or f"Undo update {upd.id}",
            )
            if sync_res.conflict or not sync_res.applied:
                raise ConflictError(
                    sync_res.message
                    or f"Cannot undo '{update_id}' without force: dimension was modified."
                )

            after_ctx = await self.adapter.fetch_brand_context()
            now = utc_now_iso()

            with self.db.connect() as conn:
                with self.db.immediate_transaction(conn):
                    cur = conn.execute(
                        """
                        UPDATE brand_updates
                        SET status = ?, reverted_at = ?, external_sync_ref = ?
                        WHERE id = ? AND status IN (?, ?)
                        """,
                        (
                            UpdateStatus.REVERTED.value,
                            now,
                            sync_res.sync_ref or upd.external_sync_ref,
                            update_id,
                            UpdateStatus.AUTO_APPLIED.value,
                            UpdateStatus.APPROVED.value,
                        ),
                    )
                    if cur.rowcount != 1:
                        raise ConflictError(
                            f"Concurrent state change prevented undoing '{update_id}'."
                        )
                    self._insert_audit_in_tx(
                        conn,
                        update_id=update_id,
                        action=AuditAction.UNDONE,
                        actor=actor,
                        note=note,
                        before_snapshot=before_ctx.model_dump(),
                        after_snapshot=after_ctx.model_dump(),
                        created_at=now,
                    )

            updated = self.db.get_update(update_id)
            if updated is None:
                raise UpdateNotFoundError(f"Update '{update_id}' disappeared after undo.")
            return updated
