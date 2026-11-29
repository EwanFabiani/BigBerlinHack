from __future__ import annotations

import json
import uuid
from typing import Any, Protocol

from app.db import Database, utc_now_iso
from app.models import BrandDimension
from app.schemas import BrandContextSnapshot, BrandSyncResult


class BrandSyncAdapter(Protocol):
    """Pure adapter interface decoupling Brand Updating from the central Brand repo."""

    async def fetch_brand_context(self) -> BrandContextSnapshot:
        """Fetch central brand identity (name, domains, handles) and versioned dimensions."""
        ...

    async def push_brand_update(
        self,
        dimension: BrandDimension,
        new_value: str,
        expected_version: int,
        expected_before_value: str,
        metadata: dict[str, Any],
    ) -> BrandSyncResult:
        """Apply a confirmed update with Optimistic Concurrency Control."""
        ...

    async def revert_brand_update(
        self,
        update_id: str,
        dimension: BrandDimension,
        restore_value: str,
        expected_current_value: str,
        force: bool = False,
        reason: str = "",
    ) -> BrandSyncResult:
        """Revert a previously applied dimension change."""
        ...


class LocalStubBrandSyncAdapter:
    """SQLite-backed central Brand Context stub with atomic OCC for standalone operation."""

    def __init__(self, db: Database) -> None:
        self.db = db

    async def fetch_brand_context(self) -> BrandContextSnapshot:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM stub_brand_context WHERE id = 1").fetchone()
        if row is None:
            raise RuntimeError("stub_brand_context is not initialized")
        return BrandContextSnapshot(
            brand_id=row["brand_id"],
            brand_name=row["brand_name"],
            canonical_domains=json.loads(row["canonical_domains_json"]),
            social_handles=json.loads(row["social_handles_json"]),
            version=int(row["version"]),
            dimensions=json.loads(row["dimensions_json"]),
            updated_at=row["updated_at"],
        )

    async def push_brand_update(
        self,
        dimension: BrandDimension,
        new_value: str,
        expected_version: int,
        expected_before_value: str,
        metadata: dict[str, Any],
    ) -> BrandSyncResult:
        now = utc_now_iso()
        with self.db.connect() as conn:
            with self.db.immediate_transaction(conn):
                row = conn.execute(
                    "SELECT version, dimensions_json FROM stub_brand_context WHERE id = 1"
                ).fetchone()
                if row is None:
                    raise RuntimeError("stub_brand_context is not initialized")
                current_version = int(row["version"])
                dimensions: dict[str, str] = json.loads(row["dimensions_json"])
                current_dim_val = dimensions.get(dimension.value, "")

                # OCC: If global version advanced, allow clean rebase ONLY when this specific
                # dimension was not modified concurrently since candidate evaluation.
                if current_version != expected_version and current_dim_val != expected_before_value:
                    return BrandSyncResult(
                        applied=False,
                        conflict=True,
                        current_version=current_version,
                        current_dimension_value=current_dim_val,
                        message=(
                            f"Concurrent modification detected on '{dimension.value}' "
                            f"(expected v{expected_version}, live v{current_version})."
                        ),
                    )
                if current_dim_val != expected_before_value:
                    return BrandSyncResult(
                        applied=False,
                        conflict=True,
                        current_version=current_version,
                        current_dimension_value=current_dim_val,
                        message=f"Dimension '{dimension.value}' changed before update applied.",
                    )

                dimensions[dimension.value] = new_value
                new_version = current_version + 1
                sync_ref = f"stub-v{new_version}-{uuid.uuid4().hex[:8]}"
                conn.execute(
                    """
                    UPDATE stub_brand_context
                    SET version = ?, dimensions_json = ?, updated_at = ?
                    WHERE id = 1
                    """,
                    (new_version, json.dumps(dimensions), now),
                )
                return BrandSyncResult(
                    applied=True,
                    conflict=False,
                    new_version=new_version,
                    current_version=new_version,
                    current_dimension_value=new_value,
                    sync_ref=sync_ref,
                    message="Applied to local stub Brand Context.",
                )

    async def revert_brand_update(
        self,
        update_id: str,
        dimension: BrandDimension,
        restore_value: str,
        expected_current_value: str,
        force: bool = False,
        reason: str = "",
    ) -> BrandSyncResult:
        now = utc_now_iso()
        with self.db.connect() as conn:
            with self.db.immediate_transaction(conn):
                row = conn.execute(
                    "SELECT version, dimensions_json FROM stub_brand_context WHERE id = 1"
                ).fetchone()
                if row is None:
                    raise RuntimeError("stub_brand_context is not initialized")
                current_version = int(row["version"])
                dimensions: dict[str, str] = json.loads(row["dimensions_json"])
                current_dim_val = dimensions.get(dimension.value, "")

                if not force and current_dim_val != expected_current_value:
                    return BrandSyncResult(
                        applied=False,
                        conflict=True,
                        current_version=current_version,
                        current_dimension_value=current_dim_val,
                        message=(
                            f"Cannot undo '{update_id}' without force: '{dimension.value}' "
                            "was modified by a newer update."
                        ),
                    )

                dimensions[dimension.value] = restore_value
                new_version = current_version + 1
                sync_ref = f"stub-revert-v{new_version}-{uuid.uuid4().hex[:8]}"
                conn.execute(
                    """
                    UPDATE stub_brand_context
                    SET version = ?, dimensions_json = ?, updated_at = ?
                    WHERE id = 1
                    """,
                    (new_version, json.dumps(dimensions), now),
                )
                return BrandSyncResult(
                    applied=True,
                    conflict=False,
                    new_version=new_version,
                    current_version=new_version,
                    current_dimension_value=restore_value,
                    sync_ref=sync_ref,
                    message=reason or "Reverted in local stub Brand Context.",
                )


class PartnerBrandSyncAdapterTemplate:
    """Drop-in template for wiring the partner team's central Brand DB / API later.

    Replace the three methods below with calls to your team's central Brand client
    without changing ingestion, trust evaluation, AI summarization, governance, or UI.
    """

    async def fetch_brand_context(self) -> BrandContextSnapshot:
        raise NotImplementedError(
            "Wire fetch_brand_context() to the partner team's central Brand Context function."
        )

    async def push_brand_update(
        self,
        dimension: BrandDimension,
        new_value: str,
        expected_version: int,
        expected_before_value: str,
        metadata: dict[str, Any],
    ) -> BrandSyncResult:
        raise NotImplementedError(
            "Wire push_brand_update() to the partner team's central Brand update function."
        )

    async def revert_brand_update(
        self,
        update_id: str,
        dimension: BrandDimension,
        restore_value: str,
        expected_current_value: str,
        force: bool = False,
        reason: str = "",
    ) -> BrandSyncResult:
        raise NotImplementedError(
            "Wire revert_brand_update() to the partner team's central Brand rollback function."
        )


class CentralApiBrandSyncAdapter:
    """BrandSyncAdapter backed by the central Brand API (api/, admin JWT).

    Selected via BRAND_API_URL + BRAND_API_TOKEN. Dimensions live in
    CompanyBrand.dimensions and are versioned for optimistic concurrency.
    """

    def __init__(self, base_url: str, token: str, timeout: float = 15.0) -> None:
        import httpx

        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
        )

    async def fetch_brand_context(self) -> BrandContextSnapshot:
        r = await self._client.get("/api/v1/admin/brand")
        r.raise_for_status()
        b = r.json()
        return BrandContextSnapshot(
            brand_id=str(b["company_id"]),
            brand_name=b["name"],
            canonical_domains=b.get("canonical_domains") or [],
            social_handles=b.get("social_handles") or {},
            version=b.get("version", 1),
            dimensions=b.get("dimensions", {}),
            updated_at=b["updated_at"],
        )

    async def push_brand_update(
        self,
        dimension: BrandDimension,
        new_value: str,
        expected_version: int,
        expected_before_value: str,
        metadata: dict[str, Any],
    ) -> BrandSyncResult:
        r = await self._client.put(
            f"/api/v1/admin/brand/dimensions/{dimension.value}",
            json={
                "new_value": new_value,
                "expected_version": expected_version,
                "expected_before_value": expected_before_value,
            },
        )
        r.raise_for_status()
        d = r.json()
        return BrandSyncResult(
            applied=d["applied"],
            conflict=d["conflict"],
            new_version=d["version"] if d["applied"] else None,
            current_version=d["version"],
            current_dimension_value=d.get("value"),
            sync_ref=f"central-v{d['version']}" if d["applied"] else None,
            message=d.get("message") or "Applied to central Brand API.",
        )

    async def revert_brand_update(
        self,
        update_id: str,
        dimension: BrandDimension,
        restore_value: str,
        expected_current_value: str,
        force: bool = False,
        reason: str = "",
    ) -> BrandSyncResult:
        ctx = await self.fetch_brand_context()
        current = ctx.dimensions.get(dimension.value, "")
        if not force and current != expected_current_value:
            return BrandSyncResult(
                applied=False,
                conflict=True,
                current_version=ctx.version,
                current_dimension_value=current,
                message=f"Cannot undo '{update_id}' without force: value was modified by a newer update.",
            )
        res = await self.push_brand_update(
            dimension, restore_value, ctx.version, current, {"revert_of": update_id, "reason": reason}
        )
        if res.applied:
            res.message = reason or "Reverted in central Brand API."
        return res
