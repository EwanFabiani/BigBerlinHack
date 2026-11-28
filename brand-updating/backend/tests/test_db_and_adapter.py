from __future__ import annotations

from pathlib import Path

import pytest

from app.adapters.brand_sync import (
    LocalStubBrandSyncAdapter,
    PartnerBrandSyncAdapterTemplate,
)
from app.db import Database
from app.models import (
    BrandDimension,
    ConnectorKind,
    TrustRuleKind,
)
from app.schemas import InformationSourceCreate, TrustRuleCreate


@pytest.fixture
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "test_brand_updating.db")
    database.initialize()
    return database


def test_sqlite_initializes_in_wal_mode_with_expected_tables(db: Database) -> None:
    with db.connect() as conn:
        journal_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert str(journal_mode).lower() == "wal"

        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table';"
        ).fetchall()
        table_names = {row["name"] for row in rows}

    assert {
        "information_sources",
        "trust_rules",
        "raw_signals",
        "brand_updates",
        "audit_logs",
        "cycle_runs",
        "stub_brand_context",
    }.issubset(table_names)


@pytest.mark.anyio
async def test_stub_adapter_fetches_central_brand_context(db: Database) -> None:
    adapter = LocalStubBrandSyncAdapter(db)
    ctx = await adapter.fetch_brand_context()

    assert ctx.brand_name == "Klangwerk"
    assert ctx.version == 1
    assert "klangwerk.example" in ctx.canonical_domains
    assert "@klangwerk_hq" in ctx.social_handles.values()
    assert set(ctx.dimensions.keys()) == {d.value for d in BrandDimension}


@pytest.mark.anyio
async def test_stub_adapter_occ_rebases_different_dimension_and_blocks_same_dimension(
    db: Database,
) -> None:
    adapter = LocalStubBrandSyncAdapter(db)
    initial = await adapter.fetch_brand_context()
    orig_positioning = initial.dimensions[BrandDimension.POSITIONING.value]
    orig_claims = initial.dimensions[BrandDimension.CLAIMS_AND_FACTS.value]

    # Advance positioning from v1 -> v2
    res1 = await adapter.push_brand_update(
        dimension=BrandDimension.POSITIONING,
        new_value="AI-first sonic design studio for enterprise workflows.",
        expected_version=1,
        expected_before_value=orig_positioning,
        metadata={"update_id": "upd-1"},
    )
    assert res1.applied is True
    assert res1.conflict is False
    assert res1.new_version == 2

    # Concurrent update on a DIFFERENT unchanged dimension with stale expected_version=1 rebases cleanly -> v3
    res_other = await adapter.push_brand_update(
        dimension=BrandDimension.CLAIMS_AND_FACTS,
        new_value="Berlin HQ opened Q4 2026; 45 team members.",
        expected_version=1,
        expected_before_value=orig_claims,
        metadata={"update_id": "upd-2"},
    )
    assert res_other.applied is True
    assert res_other.conflict is False
    assert res_other.new_version == 3

    # Concurrent update on the SAME modified dimension (positioning) with stale before_value is blocked!
    res_same = await adapter.push_brand_update(
        dimension=BrandDimension.POSITIONING,
        new_value="Audio agency for startups.",
        expected_version=1,
        expected_before_value=orig_positioning,
        metadata={"update_id": "upd-3"},
    )
    assert res_same.applied is False
    assert res_same.conflict is True
    assert res_same.current_version == 3

    latest = await adapter.fetch_brand_context()
    assert latest.dimensions[BrandDimension.POSITIONING.value] == (
        "AI-first sonic design studio for enterprise workflows."
    )


@pytest.mark.anyio
async def test_stub_adapter_revert_guards_overwritten_dimension(db: Database) -> None:
    adapter = LocalStubBrandSyncAdapter(db)
    v1 = await adapter.fetch_brand_context()
    orig_tone = v1.dimensions[BrandDimension.TONE_OF_VOICE.value]

    await adapter.push_brand_update(
        dimension=BrandDimension.TONE_OF_VOICE,
        new_value="Direct, technical, concise.",
        expected_version=1,
        expected_before_value=orig_tone,
        metadata={"update_id": "upd-a"},
    )
    await adapter.push_brand_update(
        dimension=BrandDimension.TONE_OF_VOICE,
        new_value="Warm, visionary, engineering-led.",
        expected_version=2,
        expected_before_value="Direct, technical, concise.",
        metadata={"update_id": "upd-b"},
    )

    # Attempting to revert upd-a without force fails because upd-b overwrote tone_of_voice
    conflict_revert = await adapter.revert_brand_update(
        update_id="upd-a",
        dimension=BrandDimension.TONE_OF_VOICE,
        restore_value=orig_tone,
        expected_current_value="Direct, technical, concise.",
        force=False,
        reason="undo older",
    )
    assert conflict_revert.applied is False
    assert conflict_revert.conflict is True

    # Reverting latest upd-b succeeds and restores upd-a value
    ok_revert = await adapter.revert_brand_update(
        update_id="upd-b",
        dimension=BrandDimension.TONE_OF_VOICE,
        restore_value="Direct, technical, concise.",
        expected_current_value="Warm, visionary, engineering-led.",
        force=False,
        reason="undo latest",
    )
    assert ok_revert.applied is True
    assert ok_revert.new_version == 4
    latest = await adapter.fetch_brand_context()
    assert latest.dimensions[BrandDimension.TONE_OF_VOICE.value] == "Direct, technical, concise."


@pytest.mark.anyio
async def test_partner_adapter_template_raises_not_implemented() -> None:
    template = PartnerBrandSyncAdapterTemplate()
    with pytest.raises(NotImplementedError):
        await template.fetch_brand_context()


def test_dynamic_sources_and_trust_rules_crud_supports_zero_to_n(db: Database) -> None:
    # Works cleanly even when all sources are deleted (0 sources)
    initial_sources = db.list_sources()
    for src in initial_sources:
        assert db.delete_source(src.id) is True
    assert db.list_sources() == []

    # Add arbitrary custom intranet & tavily sources
    s1 = db.create_source(
        InformationSourceCreate(
            name="Internal Notion / Intranet Release Notes",
            kind=ConnectorKind.URL_FEED,
            config={"url": "https://intranet.klangwerk.example/releases.xml"},
            enabled=True,
            default_trusted=False,
        )
    )
    s2 = db.create_source(
        InformationSourceCreate(
            name="TikTok Brand Catching",
            kind=ConnectorKind.TAVILY_QUERY,
            config={"query_template": "site:tiktok.com {brand_name} OR {tiktok_handle}"},
            enabled=True,
            default_trusted=False,
        )
    )
    assert len(db.list_sources()) == 2
    assert {s.id for s in db.list_sources()} == {s1.id, s2.id}

    rule = db.create_trust_rule(
        TrustRuleCreate(
            name="Company Intranet Prefix",
            kind=TrustRuleKind.URL_PREFIX,
            pattern="https://intranet.klangwerk.example/",
            enabled=True,
        )
    )
    rules = db.list_trust_rules()
    assert any(r.id == rule.id for r in rules)
    assert db.delete_trust_rule(rule.id) is True
