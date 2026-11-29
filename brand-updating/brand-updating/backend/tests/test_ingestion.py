from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.config import Settings
from app.db import Database
from app.ingestion.connectors import ConnectorRegistry
from app.ingestion.dedup import (
    canonicalize_url,
    compute_content_hash,
    insert_signal_if_new,
)
from app.ingestion.email_listener import normalize_inbound_email
from app.ingestion.trust import TrustDecision, TrustEvaluator
from app.models import ConnectorKind, TrustRuleKind
from app.schemas import (
    BrandContextSnapshot,
    CandidateSignal,
    EmailIngestRequest,
    InformationSourceOut,
    TrustRuleOut,
)


@pytest.fixture
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "test_ingestion.db")
    database.initialize()
    return database


@pytest.fixture
def brand_context() -> BrandContextSnapshot:
    return BrandContextSnapshot(
        brand_id="brand-klangwerk",
        brand_name="Klangwerk",
        canonical_domains=["klangwerk.example", "intranet.klangwerk.example"],
        social_handles={
            "instagram": "@klangwerk_hq",
            "tiktok": "@klangwerk_audio",
        },
        version=1,
        dimensions={"positioning": "Spatial audio design studio."},
        updated_at="2026-11-28T12:00:00+00:00",
    )


def _make_signal(**overrides: Any) -> CandidateSignal:
    defaults: dict[str, Any] = {
        "source_id": "src-1",
        "source_label": "Test Source",
        "channel_hint": "web",
        "author": "Editor",
        "sender_email": None,
        "url": "https://klangwerk.example/news/launch",
        "title": "Klangwerk Launches Spatial Engine 2.0",
        "content": "Sub-5ms spatial audio engine for interactive products.",
        "published_at": "2026-11-28T10:00:00+00:00",
        "provenance_verified": True,
        "raw_meta": {},
    }
    defaults.update(overrides)
    return CandidateSignal(**defaults)


def _make_source(**overrides: Any) -> InformationSourceOut:
    defaults: dict[str, Any] = {
        "id": "src-custom",
        "name": "Custom Source",
        "kind": ConnectorKind.URL_FEED,
        "config": {},
        "enabled": True,
        "default_trusted": False,
        "created_at": "2026-11-28T10:00:00+00:00",
    }
    defaults.update(overrides)
    return InformationSourceOut(**defaults)


def _make_rule(
    rule_id: str,
    kind: TrustRuleKind,
    pattern: str,
    *,
    enabled: bool = True,
    name: str = "Test Rule",
) -> TrustRuleOut:
    return TrustRuleOut(
        id=rule_id,
        name=name,
        kind=kind,
        pattern=pattern,
        enabled=enabled,
        created_at="2026-11-28T10:00:00+00:00",
    )


# ---------------------------------------------------------------------------
# 1. Deduplication & URL Canonicalization
# ---------------------------------------------------------------------------


def test_canonicalize_url_normalizes_scheme_host_params_fragment_and_trailing_slash() -> None:
    assert canonicalize_url(None) is None
    assert canonicalize_url("   ") is None
    assert (
        canonicalize_url("HTTPS://Klangwerk.EXAMPLE/News/Release/?utm_source=x&b=2&utm_medium=social&a=1#top")
        == "https://klangwerk.example/News/Release?a=1&b=2"
    )
    assert canonicalize_url("https://KLANGWERK.example/") == "https://klangwerk.example/"
    assert canonicalize_url("https://KLANGWERK.example") == "https://klangwerk.example/"


def test_compute_content_hash_uses_canonical_url_or_normalized_body() -> None:
    h1 = compute_content_hash(
        "https://klangwerk.example/post/?utm_campaign=fall&z=9&a=1#section",
        "Title A",
        "Body A",
    )
    h2 = compute_content_hash(
        "HTTPS://KLANGWERK.EXAMPLE/post?a=1&z=9",
        "Completely Different Title",
        "Completely Different Body",
    )
    assert h1 == h2
    assert len(h1) == 64

    body_h1 = compute_content_hash(None, "  Brand Update  ", "Hello   World\nToday")
    body_h2 = compute_content_hash("", "brand update", "hello world today")
    assert body_h1 == body_h2
    assert body_h1 != h1


def test_insert_signal_if_new_deduplicates_sequentially(db: Database) -> None:
    sig1 = _make_signal(url="https://klangwerk.example/blog/1/?utm_source=newsletter#hero")
    sig2 = _make_signal(url="https://KLANGWERK.EXAMPLE/blog/1")

    rec1, inserted1 = insert_signal_if_new(
        db,
        sig1,
        is_trusted_source=True,
        matched_trust_rule="url_domain:klangwerk.example",
        cycle_run_id="cyc-1",
    )
    assert inserted1 is True
    assert rec1 is not None
    assert rec1.is_trusted_source is True
    assert rec1.matched_trust_rule == "url_domain:klangwerk.example"
    assert rec1.cycle_run_id == "cyc-1"

    rec2, inserted2 = insert_signal_if_new(
        db,
        sig2,
        is_trusted_source=True,
        matched_trust_rule="url_domain:klangwerk.example",
        cycle_run_id="cyc-2",
    )
    assert inserted2 is False
    assert rec2 is None

    with db.connect() as conn:
        count = conn.execute("SELECT COUNT(*) FROM raw_signals").fetchone()[0]
    assert count == 1


@pytest.mark.anyio
async def test_insert_signal_if_new_is_atomic_under_concurrency(db: Database) -> None:
    variants = [
        _make_signal(
            url=f"https://klangwerk.example/press/q4/?utm_source=worker{i}#frag{i}"
        )
        for i in range(12)
    ]

    results = await asyncio.gather(
        *[
            asyncio.to_thread(
                insert_signal_if_new,
                db,
                sig,
                is_trusted_source=True,
                matched_trust_rule="url_domain:klangwerk.example",
                cycle_run_id=f"cyc-{idx}",
            )
            for idx, sig in enumerate(variants)
        ]
    )

    inserted_flags = [inserted for _, inserted in results]
    records = [rec for rec, inserted in results if inserted]
    assert inserted_flags.count(True) == 1
    assert inserted_flags.count(False) == 11
    assert len(records) == 1

    with db.connect() as conn:
        count = conn.execute("SELECT COUNT(*) FROM raw_signals").fetchone()[0]
    assert count == 1


# ---------------------------------------------------------------------------
# 2. Trust Evaluation & Anti-Spoofing
# ---------------------------------------------------------------------------


def test_trust_evaluator_anti_spoofing_blocks_unverified_provenance() -> None:
    spoofed = _make_signal(
        source_id="src-intranet",
        sender_email="ceo@klangwerk.example",
        url="https://intranet.klangwerk.example/announcement",
        provenance_verified=False,
    )
    source = _make_source(id="src-intranet", default_trusted=True)
    rules = [
        _make_rule("r1", TrustRuleKind.SOURCE_ID, "src-intranet"),
        _make_rule("r2", TrustRuleKind.URL_PREFIX, "https://intranet.klangwerk.example/"),
        _make_rule("r3", TrustRuleKind.URL_DOMAIN, "klangwerk.example"),
        _make_rule("r4", TrustRuleKind.EMAIL_DOMAIN, "@klangwerk.example"),
    ]

    decision = TrustEvaluator.evaluate(spoofed, rules, source=source)
    assert decision == TrustDecision(is_trusted_source=False, matched_rule=None)


def test_trust_evaluator_source_default_trusted() -> None:
    sig = _make_signal(url="https://external-blog.example/post", provenance_verified=True)
    source = _make_source(id="src-verified-partner", default_trusted=True)

    decision = TrustEvaluator.evaluate(sig, [], source=source)
    assert decision.is_trusted_source is True
    assert decision.matched_rule == "source:src-verified-partner"


def test_trust_evaluator_exact_domain_and_prefix_and_email_and_rejects_lookalikes() -> None:
    rules = [
        _make_rule("r-src", TrustRuleKind.SOURCE_ID, "src-trusted-hook"),
        _make_rule("r-prefix", TrustRuleKind.URL_PREFIX, "https://intranet.klangwerk.example/official/"),
        _make_rule("r-dom", TrustRuleKind.URL_DOMAIN, "klangwerk.example"),
        _make_rule("r-email", TrustRuleKind.EMAIL_DOMAIN, "@klangwerk.example"),
        _make_rule("r-disabled", TrustRuleKind.URL_DOMAIN, "disabled.example", enabled=False),
    ]

    # Exact domain and subdomain match
    assert TrustEvaluator.evaluate(
        _make_signal(url="https://klangwerk.example/about"), rules
    ).is_trusted_source is True
    assert TrustEvaluator.evaluate(
        _make_signal(url="https://blog.klangwerk.example/post"), rules
    ).is_trusted_source is True

    # Lookalike domains MUST be rejected
    assert TrustEvaluator.evaluate(
        _make_signal(url="https://evil-klangwerk.example/fake-news"), rules
    ).is_trusted_source is False
    assert TrustEvaluator.evaluate(
        _make_signal(url="https://klangwerk.example.evil.example/fake-news"), rules
    ).is_trusted_source is False

    # URL prefix case-insensitive match
    prefix_decision = TrustEvaluator.evaluate(
        _make_signal(url="HTTPS://INTRANET.KLANGWERK.EXAMPLE/OFFICIAL/memo-1"),
        [_make_rule("r-prefix", TrustRuleKind.URL_PREFIX, "https://intranet.klangwerk.example/official/")],
    )
    assert prefix_decision.is_trusted_source is True

    # Email domain match and lookalike rejection
    assert TrustEvaluator.evaluate(
        _make_signal(url=None, sender_email="anna@klangwerk.example"), rules
    ).is_trusted_source is True
    assert TrustEvaluator.evaluate(
        _make_signal(url=None, sender_email="anna@evil-klangwerk.example"), rules
    ).is_trusted_source is False

    # Source ID exact match
    assert TrustEvaluator.evaluate(
        _make_signal(source_id="src-trusted-hook", url="https://thirdparty.example/p"), rules
    ).is_trusted_source is True

    # Disabled rule ignored
    assert TrustEvaluator.evaluate(
        _make_signal(url="https://disabled.example/post"), rules
    ).is_trusted_source is False


# ---------------------------------------------------------------------------
# 3. Connectors (Tavily, URL Feed with defusedxml, Email Inbox, Custom)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_tavily_connector_interpolates_context_in_mock_mode(
    brand_context: BrandContextSnapshot,
) -> None:
    settings = Settings(mock_external_apis="true")
    registry = ConnectorRegistry(settings)

    for channel, template in [
        ("news", '"{brand_name}" site:{primary_domain} OR announcement'),
        ("instagram", "site:instagram.com {brand_name} OR {instagram_handle}"),
        ("tiktok", "site:tiktok.com {brand_name} OR {tiktok_handle}"),
    ]:
        source = _make_source(
            id=f"src-{channel}",
            name=f"Tavily {channel}",
            kind=ConnectorKind.TAVILY_QUERY,
            config={"channel_hint": channel, "query_template": template},
        )
        signals = await registry.fetch_source(source, brand_context)
        assert len(signals) >= 1
        for sig in signals:
            assert sig.provenance_verified is True
            assert sig.channel_hint == channel
            assert sig.source_id == source.id
            assert brand_context.brand_name in (sig.title + " " + sig.content)
            assert sig.url is not None and ".example" in sig.url
            assert "query" in sig.raw_meta
            assert "{brand_name}" not in sig.raw_meta["query"]
            assert "{instagram_handle}" not in sig.raw_meta["query"]
            assert "{tiktok_handle}" not in sig.raw_meta["query"]
            assert "{primary_domain}" not in sig.raw_meta["query"]


@pytest.mark.anyio
async def test_tavily_connector_live_mode_posts_interpolated_query(
    monkeypatch: pytest.MonkeyPatch,
    brand_context: BrandContextSnapshot,
) -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = request.content.decode("utf-8")
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Klangwerk unveils spatial SDK",
                        "url": "https://klangwerk.example/news/spatial-sdk",
                        "content": "Klangwerk announced sub-5ms audio spatialization.",
                        "score": 0.95,
                    }
                ]
            },
        )

    transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient

    def patched_client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", patched_client)

    settings = Settings(mock_external_apis="false", tavily_api_key="tvly-test-key")
    registry = ConnectorRegistry(settings)
    source = _make_source(
        id="src-tavily-live",
        name="Tavily Live",
        kind=ConnectorKind.TAVILY_QUERY,
        config={
            "channel_hint": "news",
            "query_template": "{brand_name} {primary_domain} {instagram_handle}",
        },
    )

    signals = await registry.fetch_source(source, brand_context)
    assert captured["url"] == "https://api.tavily.com/search"
    assert "Klangwerk" in captured["body"]
    assert "klangwerk.example" in captured["body"]
    assert "@klangwerk_hq" in captured["body"]
    assert len(signals) == 1
    assert signals[0].provenance_verified is True
    assert signals[0].url == "https://klangwerk.example/news/spatial-sdk"


@pytest.mark.anyio
async def test_url_feed_parses_rss_and_atom_via_defusedxml(
    monkeypatch: pytest.MonkeyPatch,
    brand_context: BrandContextSnapshot,
) -> None:
    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0">
      <channel>
        <title>Klangwerk Intranet</title>
        <item>
          <title>New Acoustic Lab in Berlin</title>
          <link>https://intranet.klangwerk.example/posts/berlin-lab</link>
          <description>We opened our 4th listening room in Berlin-Kreuzberg.</description>
          <pubDate>2026-11-28T09:00:00Z</pubDate>
          <author>ops@klangwerk.example</author>
        </item>
      </channel>
    </rss>"""

    atom_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <title>Klangwerk Engineering</title>
      <entry>
        <title>Latency drops to 4.2ms</title>
        <link rel="alternate" href="https://intranet.klangwerk.example/posts/latency-4ms"/>
        <summary>Measured across 12M daily active devices.</summary>
        <updated>2026-11-28T11:30:00Z</updated>
        <author><name>Dr. Weber</name></author>
      </entry>
    </feed>"""

    def handler(request: httpx.Request) -> httpx.Response:
        if "rss" in str(request.url):
            return httpx.Response(200, text=rss_xml, headers={"content-type": "application/xml"})
        return httpx.Response(200, text=atom_xml, headers={"content-type": "application/atom+xml"})

    transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: real_async_client(*a, **{**kw, "transport": transport}),
    )

    registry = ConnectorRegistry(Settings(mock_external_apis="false"))
    rss_source = _make_source(
        id="src-rss",
        name="Intranet RSS",
        kind=ConnectorKind.URL_FEED,
        config={"url": "https://intranet.klangwerk.example/rss.xml"},
    )
    atom_source = _make_source(
        id="src-atom",
        name="Intranet Atom",
        kind=ConnectorKind.URL_FEED,
        config={"url": "https://intranet.klangwerk.example/atom.xml"},
    )

    rss_signals = await registry.fetch_source(rss_source, brand_context)
    assert len(rss_signals) == 1
    assert rss_signals[0].title == "New Acoustic Lab in Berlin"
    assert rss_signals[0].url == "https://intranet.klangwerk.example/posts/berlin-lab"
    assert rss_signals[0].provenance_verified is True

    atom_signals = await registry.fetch_source(atom_source, brand_context)
    assert len(atom_signals) == 1
    assert atom_signals[0].title == "Latency drops to 4.2ms"
    assert atom_signals[0].url == "https://intranet.klangwerk.example/posts/latency-4ms"
    assert atom_signals[0].author == "Dr. Weber"
    assert atom_signals[0].provenance_verified is True


@pytest.mark.anyio
async def test_url_feed_blocks_xxe_and_falls_back_cleanly_for_offline_example_domain(
    monkeypatch: pytest.MonkeyPatch,
    brand_context: BrandContextSnapshot,
) -> None:
    def failing_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("DNS resolution failed for .example", request=request)

    transport = httpx.MockTransport(failing_handler)
    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: real_async_client(*a, **{**kw, "transport": transport}),
    )

    registry = ConnectorRegistry(Settings(mock_external_apis="true"))
    source = _make_source(
        id="src-intranet-feed",
        name="Company Intranet Announcements",
        kind=ConnectorKind.URL_FEED,
        config={"url": "https://intranet.klangwerk.example/announcements.xml"},
    )
    signals = await registry.fetch_source(source, brand_context)
    assert len(signals) >= 1
    assert signals[0].provenance_verified is True
    assert signals[0].url is not None
    assert "klangwerk.example" in signals[0].url

    # Also verify defusedxml blocks XXE payloads instead of expanding external entities
    xxe_payload = """<?xml version="1.0"?>
    <!DOCTYPE foo [ <!ENTITY xxe SYSTEM "file:///etc/passwd"> ]>
    <rss><channel><item><title>&xxe;</title></item></channel></rss>"""

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: real_async_client(
            *a,
            **{
                **kw,
                "transport": httpx.MockTransport(
                    lambda req: httpx.Response(200, text=xxe_payload)
                ),
            },
        ),
    )
    # Should safely reject/fallback without expanding entities
    xxe_signals = await registry.fetch_source(source, brand_context)
    for s in xxe_signals:
        assert "root:" not in s.title and "root:" not in s.content


@pytest.mark.anyio
async def test_url_feed_html_title_fallback(
    monkeypatch: pytest.MonkeyPatch,
    brand_context: BrandContextSnapshot,
) -> None:
    html_page = """<!doctype html>
    <html>
      <head><title>Klangwerk Press Kit 2026</title></head>
      <body><h1>Official Press Facts</h1><p>Berlin spatial audio studio.</p></body>
    </html>"""

    transport = httpx.MockTransport(
        lambda req: httpx.Response(200, text=html_page, headers={"content-type": "text/html"})
    )
    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: real_async_client(*a, **{**kw, "transport": transport}),
    )

    registry = ConnectorRegistry(Settings(mock_external_apis="false"))
    source = _make_source(
        id="src-html",
        name="Press Page",
        kind=ConnectorKind.URL_FEED,
        config={"url": "https://klangwerk.example/press"},
    )
    signals = await registry.fetch_source(source, brand_context)
    assert len(signals) == 1
    assert signals[0].title == "Klangwerk Press Kit 2026"
    assert "Berlin spatial audio studio." in signals[0].content
    assert signals[0].provenance_verified is True


@pytest.mark.anyio
async def test_email_inbox_connector_returns_empty_when_unconfigured(
    brand_context: BrandContextSnapshot,
) -> None:
    registry = ConnectorRegistry(Settings(imap_host="", imap_user="", imap_password=""))
    source = _make_source(
        id="src-imap",
        name="IMAP Inbox",
        kind=ConnectorKind.EMAIL_INBOX,
        config={},
    )
    signals = await registry.fetch_source(source, brand_context)
    assert signals == []


@pytest.mark.anyio
async def test_connector_registry_supports_runtime_custom_connector_registration(
    brand_context: BrandContextSnapshot,
) -> None:
    registry = ConnectorRegistry(Settings())

    async def custom_slack_connector(
        source: InformationSourceOut, ctx: BrandContextSnapshot
    ) -> list[CandidateSignal]:
        return [
            _make_signal(
                source_id=source.id,
                source_label=source.name,
                channel_hint="slack",
                url="https://slack.klangwerk.example/archives/C123",
                title=f"{ctx.brand_name} Brand Sync",
                content="Updated messaging pillar #1 in #brand-council.",
                provenance_verified=True,
            )
        ]

    registry.register("custom_slack", custom_slack_connector)
    source = _make_source(
        id="src-slack",
        name="Brand Council Slack",
        kind=ConnectorKind.INBOUND_WEBHOOK,
        config={"connector_name": "custom_slack"},
    )
    signals = await registry.fetch_source(source, brand_context)
    assert len(signals) == 1
    assert signals[0].channel_hint == "slack"
    assert signals[0].title == "Klangwerk Brand Sync"


# ---------------------------------------------------------------------------
# 4. Inbound Email Listener Normalization
# ---------------------------------------------------------------------------


def test_normalize_inbound_email() -> None:
    payload = EmailIngestRequest(
        sender="brand-lead@klangwerk.example",
        recipient="bot@klangwerk.example",
        subject="New Q4 Positioning Statement",
        body="Effective Dec 1: Klangwerk is an AI-first spatial audio studio.",
        received_at="2026-11-28T15:00:00+00:00",
    )
    signal = normalize_inbound_email(
        payload, provenance_verified=True, source_id="src-email-bot"
    )
    assert signal.channel_hint == "email"
    assert signal.source_label == "bot@ Internal Mailing List"
    assert signal.sender_email == "brand-lead@klangwerk.example"
    assert signal.author == "brand-lead@klangwerk.example"
    assert signal.title == "New Q4 Positioning Statement"
    assert signal.content == "Effective Dec 1: Klangwerk is an AI-first spatial audio studio."
    assert signal.published_at == "2026-11-28T15:00:00+00:00"
    assert signal.provenance_verified is True
    assert signal.source_id == "src-email-bot"
    assert signal.url is None


# ---------------------------------------------------------------------------
# 5. Review Focus Regressions (URL_PREFIX boundary, Tavily query/live error, HTML/RSS dedup)
# ---------------------------------------------------------------------------


def test_url_prefix_trust_rule_rejects_lookalike_hosts_and_path_prefix_collisions() -> None:
    rules = [
        _make_rule("r-prefix-noslash", TrustRuleKind.URL_PREFIX, "https://intranet.klangwerk.example"),
        _make_rule("r-prefix-path", TrustRuleKind.URL_PREFIX, "https://klangwerk.example/news"),
    ]

    assert TrustEvaluator.evaluate(
        _make_signal(url="https://intranet.klangwerk.example/memo-1"), rules
    ).is_trusted_source is True
    assert TrustEvaluator.evaluate(
        _make_signal(url="https://klangwerk.example/news/q4"), rules
    ).is_trusted_source is True

    # Lookalike hosts and sibling paths must NOT match URL_PREFIX
    assert TrustEvaluator.evaluate(
        _make_signal(url="https://intranet.klangwerk.example.evil.example/memo-1"), rules
    ).is_trusted_source is False
    assert TrustEvaluator.evaluate(
        _make_signal(url="https://intranet.klangwerk.example@evil.example/memo-1"), rules
    ).is_trusted_source is False
    assert TrustEvaluator.evaluate(
        _make_signal(url="https://klangwerk.example/newsletter-spam"), rules
    ).is_trusted_source is False


@pytest.mark.anyio
async def test_tavily_connector_reads_query_key_and_does_not_fabricate_mock_in_live_mode(
    monkeypatch: pytest.MonkeyPatch,
    brand_context: BrandContextSnapshot,
) -> None:
    captured: dict[str, Any] = {}

    def ok_handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.content.decode("utf-8")
        return httpx.Response(200, json={"results": []})

    transport_ok = httpx.MockTransport(ok_handler)
    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *args, **kwargs: real_async_client(transport=transport_ok, **{k: v for k, v in kwargs.items() if k != "transport"}),
    )

    settings_live = Settings(tavily_api_key="tvly-test-key", mock_external_apis="false")
    registry = ConnectorRegistry(settings_live)
    src = _make_source(
        id="src-ui-tavily",
        name="UI Tavily",
        kind=ConnectorKind.TAVILY_QUERY,
        config={"query": "site:github.com {brand_name}"},
    )
    await registry.fetch_source(src, brand_context)
    assert "site:github.com Klangwerk" in captured["body"]

    # On HTTP error in live mode, _fetch_tavily MUST raise rather than emitting fake mock signals
    def err_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "unavailable"})

    transport_err = httpx.MockTransport(err_handler)
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *args, **kwargs: real_async_client(transport=transport_err, **{k: v for k, v in kwargs.items() if k != "transport"}),
    )
    with pytest.raises(httpx.HTTPError):
        await registry.fetch_source(src, brand_context)


def test_parse_feed_content_html_and_linkless_rss_avoid_feed_url_dedup_collision() -> None:
    from app.ingestion.connectors import parse_feed_content

    src = _make_source(id="src-html", name="Changelog", kind=ConnectorKind.URL_FEED)
    html_v1 = "<html><head><title>Changelog</title></head><body><p>Release 1.0</p></body></html>"
    html_v2 = "<html><head><title>Changelog</title></head><body><p>Release 2.0</p></body></html>"

    sig_v1 = parse_feed_content(html_v1, source=src, feed_url="https://klangwerk.example/changelog")[0]
    sig_v2 = parse_feed_content(html_v2, source=src, feed_url="https://klangwerk.example/changelog")[0]
    assert sig_v1.url is None
    assert sig_v1.raw_meta["feed_url"] == "https://klangwerk.example/changelog"
    assert compute_content_hash(sig_v1.url, sig_v1.title, sig_v1.content) != compute_content_hash(
        sig_v2.url, sig_v2.title, sig_v2.content
    )

    rss_linkless = """<?xml version="1.0"?><rss version="2.0"><channel><title>Notes</title>
        <item><title>Note A</title><description>Alpha details</description></item>
        <item><title>Note B</title><description>Beta details</description></item>
    </channel></rss>"""
    items = parse_feed_content(rss_linkless, source=src, feed_url="https://klangwerk.example/rss.xml")
    assert len(items) == 2
    assert items[0].url is None and items[1].url is None
    assert compute_content_hash(items[0].url, items[0].title, items[0].content) != compute_content_hash(
        items[1].url, items[1].title, items[1].content
    )


# ---------------------------------------------------------------------------
# 6. Unified brand_crawler Integration Regressions
# ---------------------------------------------------------------------------


def test_canonicalize_url_delegates_social_variants() -> None:
    # X / Twitter status variants canonicalize identically
    x1 = canonicalize_url("https://twitter.com/klangwerk_hq/status/18990011223344/photo/1?s=20&t=abc")
    x2 = canonicalize_url("https://mobile.x.com/KLANGWERK_HQ/status/18990011223344?utm_source=share")
    assert x1 == "https://x.com/klangwerk_hq/status/18990011223344"
    assert x1 == x2
    assert compute_content_hash(x1, "A", "B") == compute_content_hash(x2, "C", "D")

    # Instagram reel / p variants
    ig1 = canonicalize_url("https://www.instagram.com/klangwerk_hq/reel/C8xYz123Ab/?igsh=foo")
    ig2 = canonicalize_url("https://instagram.com/p/C8xYz123Ab/?utm_medium=copy_link")
    assert ig1 == "https://instagram.com/p/C8xYz123Ab"
    assert ig1 == ig2

    # LinkedIn activity URN and post slug variants
    li1 = canonicalize_url(
        "https://de.linkedin.com/posts/klangwerk-audio_spatial-launch-activity-7265000000000000000-AbCd?trk=public_post"
    )
    li2 = canonicalize_url(
        "https://www.linkedin.com/feed/update/urn:li:activity:7265000000000000000/?rcm=xyz"
    )
    assert li1 == "https://www.linkedin.com/feed/update/urn:li:activity:7265000000000000000"
    assert li1 == li2


def test_trust_evaluator_canonical_domains_first_party_and_rejects_shared_social_hosts() -> None:
    domains = ["klangwerk.example", "www.docs.klangwerk.example"]

    # First-party direct URL & subdomain match
    d1 = TrustEvaluator.evaluate(
        _make_signal(url="https://www.klangwerk.example/news/q4"),
        [],
        canonical_domains=domains,
    )
    assert d1.is_trusted_source is True
    assert d1.matched_rule == "canonical_domain:klangwerk.example"

    # First-party mutable index page (url=None, raw_meta["feed_url"])
    d2 = TrustEvaluator.evaluate(
        _make_signal(
            url=None,
            raw_meta={"feed_url": "https://docs.klangwerk.example/llms.txt", "source_kind": "llms_txt"},
        ),
        [],
        canonical_domains=["www.docs.klangwerk.example"],
    )
    assert d2.is_trusted_source is True
    assert d2.matched_rule == "canonical_domain:docs.klangwerk.example"

    # Unverified provenance MUST still be rejected even on canonical domain
    assert (
        TrustEvaluator.evaluate(
            _make_signal(url="https://klangwerk.example/news/q4", provenance_verified=False),
            [],
            canonical_domains=domains,
        ).is_trusted_source
        is False
    )

    # Lookalikes MUST be rejected
    assert (
        TrustEvaluator.evaluate(
            _make_signal(url="https://evil-klangwerk.example/news"),
            [],
            canonical_domains=domains,
        ).is_trusted_source
        is False
    )
    assert (
        TrustEvaluator.evaluate(
            _make_signal(url="https://klangwerk.example.evil.com/news"),
            [],
            canonical_domains=domains,
        ).is_trusted_source
        is False
    )

    # Shared social hosts MUST NEVER be auto-trusted via canonical_domains or is_official_channel
    for social_url in [
        "https://www.linkedin.com/company/klangwerk",
        "https://x.com/klangwerk_hq/status/12345",
        "https://instagram.com/p/C8xYz123Ab",
    ]:
        decision = TrustEvaluator.evaluate(
            _make_signal(url=social_url, raw_meta={"is_official_channel": True}),
            [],
            canonical_domains=[*domains, "linkedin.com", "x.com", "instagram.com"],
        )
        assert decision.is_trusted_source is False
        assert decision.matched_rule is None


@pytest.mark.anyio
async def test_brand_crawler_connector_emits_feeds_and_mutable_pages(
    monkeypatch: pytest.MonkeyPatch,
    brand_context: BrandContextSnapshot,
) -> None:
    homepage_html = """<!doctype html>
    <html>
      <head>
        <title>Klangwerk — Spatial Audio</title>
        <link rel="alternate" type="application/rss+xml" href="/rss/changelog.xml" />
      </head>
      <body>
        <h1>Precision Spatial Audio</h1>
        <p>Sub-5ms deterministic spatial audio SDK for interactive digital products.</p>
      </body>
    </html>"""
    llms_txt = "# Klangwerk\n\n> Precision spatial audio studio based in Berlin.\n\n## Docs\n- [About](https://klangwerk.example/about.md)"
    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0">
      <channel>
        <title>Klangwerk Changelog</title>
        <item>
          <title>AudioSDK 5.0 Released</title>
          <link>https://klangwerk.example/changelog/sdk-5-0</link>
          <description>Introduces hardware-accelerated neural acoustics.</description>
          <pubDate>2026-11-29T00:00:00Z</pubDate>
        </item>
      </channel>
    </rss>"""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path in ("", "/"):
            return httpx.Response(200, text=homepage_html, headers={"content-type": "text/html"})
        if path == "/llms.txt":
            return httpx.Response(200, text=llms_txt, headers={"content-type": "text/plain"})
        if path == "/rss/changelog.xml":
            return httpx.Response(200, text=rss_xml, headers={"content-type": "application/xml"})
        return httpx.Response(404, text="Not Found")

    transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: real_async_client(*a, **{**kw, "transport": transport}),
    )

    registry = ConnectorRegistry(Settings(mock_external_apis="false"))
    source = _make_source(
        id="src-brand-crawler",
        name="First-Party Site Crawler",
        kind=ConnectorKind.BRAND_CRAWLER,
        config={"url": "https://klangwerk.example", "max_pages": 3},
    )

    signals = await registry.fetch_source(source, brand_context)
    feed_sigs = [s for s in signals if s.url is not None]
    mutable_sigs = [s for s in signals if s.url is None]

    assert len(feed_sigs) == 1
    assert feed_sigs[0].url == "https://klangwerk.example/changelog/sdk-5-0"
    assert feed_sigs[0].raw_meta["feed_url"] == "https://klangwerk.example/rss/changelog.xml"
    assert feed_sigs[0].raw_meta["format"] == "rss"
    assert feed_sigs[0].provenance_verified is True

    assert len(mutable_sigs) >= 2
    feed_urls = {s.raw_meta.get("feed_url") for s in mutable_sigs}
    assert "https://klangwerk.example/llms.txt" in feed_urls
    assert "https://klangwerk.example" in feed_urls
    assert all(s.provenance_verified is True for s in mutable_sigs)

    # Verify offline .example mock fallback when httpx fails in mock mode
    def failing_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline .example", request=request)

    fail_transport = httpx.MockTransport(failing_handler)
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: real_async_client(*a, **{**kw, "transport": fail_transport}),
    )
    mock_registry = ConnectorRegistry(Settings(mock_external_apis="true"))
    mock_signals = await mock_registry.fetch_source(source, brand_context)
    assert len(mock_signals) == 1
    assert mock_signals[0].url is None
    assert mock_signals[0].raw_meta["feed_url"] == "https://klangwerk.example/llms.txt"
    assert "Klangwerk" in mock_signals[0].title


@pytest.mark.anyio
async def test_tavily_connector_preserves_include_domains_scrubs_boilerplate_and_raises_503(
    monkeypatch: pytest.MonkeyPatch,
    brand_context: BrandContextSnapshot,
) -> None:
    import json

    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Login wall noise",
                        "url": "https://www.instagram.com/accounts/login/",
                        "content": "Log in Sign up to see photos and videos from Klangwerk.",
                        "raw_content": "Log in Sign up to see photos from Klangwerk on Instagram.",
                        "score": 0.91,
                    },
                    {
                        "title": "Klangwerk Studio Reel",
                        "url": "https://www.instagram.com/klangwerk_hq/reel/C8xYz123Ab/?igsh=track1",
                        "content": "Behind the scenes at Klangwerk Berlin recording tactile synth percussion.",
                        "raw_content": "Behind the scenes at Klangwerk Berlin recording tactile synth percussion for AudioSDK.",
                        "score": 0.89,
                    },
                ]
            },
        )

    transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: real_async_client(*a, **{**kw, "transport": transport}),
    )

    registry = ConnectorRegistry(Settings(mock_external_apis="false", tavily_api_key="tvly-key"))
    source = _make_source(
        id="src-tavily-ig",
        name="Instagram Tavily",
        kind=ConnectorKind.TAVILY_QUERY,
        config={
            "channel_hint": "instagram",
            "query_template": 'site:instagram.com "{instagram_handle}"',
            "include_domains": ["instagram.com"],
            "search_depth": "advanced",
            "include_raw_content": "markdown",
        },
    )

    signals = await registry.fetch_source(source, brand_context)
    assert captured["payload"]["include_domains"] == ["instagram.com"]
    assert captured["payload"]["search_depth"] == "advanced"
    assert captured["payload"]["include_raw_content"] == "markdown"
    # Auth-wall boilerplate result must be scrubbed; clean result canonicalized
    assert len(signals) == 1
    assert signals[0].url == "https://instagram.com/p/C8xYz123Ab"
    assert signals[0].provenance_verified is True

    # 503 error must raise httpx.HTTPError
    err_transport = httpx.MockTransport(
        lambda req: httpx.Response(503, json={"error": "service unavailable"})
    )
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: real_async_client(*a, **{**kw, "transport": err_transport}),
    )
    with pytest.raises(httpx.HTTPError):
        await registry.fetch_source(source, brand_context)
