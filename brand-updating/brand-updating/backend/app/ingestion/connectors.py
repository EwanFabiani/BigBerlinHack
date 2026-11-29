from __future__ import annotations

import asyncio
import email
import email.policy
import imaplib
import inspect
import sys
from collections.abc import Awaitable, Callable
from email.utils import parseaddr
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from xml.etree.ElementTree import Element

import defusedxml.ElementTree as DefusedET
import httpx
from defusedxml.common import DefusedXmlException

_REPO_ROOT = str(Path(__file__).resolve().parents[4])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from brand_crawler import (
    crawl_brand_async,
    render_brand_query_template,
    search_vertical_signals_async,
)

from app.config import Settings
from app.db import utc_now_iso
from app.models import ConnectorKind
from app.schemas import BrandContextSnapshot, CandidateSignal, InformationSourceOut

ConnectorFn = Callable[
    [InformationSourceOut, BrandContextSnapshot],
    Awaitable[list[CandidateSignal]] | list[CandidateSignal],
]


class _HtmlTitleAndTextParser(HTMLParser):
    """Minimal HTML parser extracting <title> and visible body text."""

    def __init__(self) -> None:
        super().__init__()
        self._in_title = False
        self._skip_depth = 0
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        if lower == "title":
            self._in_title = True
        elif lower in ("script", "style", "noscript"):
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower == "title":
            self._in_title = False
        elif lower in ("script", "style", "noscript") and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        cleaned = data.strip()
        if not cleaned:
            return
        if self._in_title:
            self.title_parts.append(cleaned)
        elif self._skip_depth == 0:
            self.text_parts.append(cleaned)


def _local_tag(elem: Element) -> str:
    return elem.tag.rsplit("}", 1)[-1].lower()


def _child_text(parent: Element, *names: str) -> str:
    wanted = {n.lower() for n in names}
    for child in parent:
        if _local_tag(child) in wanted:
            text = "".join(child.itertext()).strip()
            if text:
                return text
    return ""


def _atom_link(entry: Element) -> str | None:
    fallback: str | None = None
    for child in entry:
        if _local_tag(child) == "link":
            href = (child.attrib.get("href") or "").strip()
            rel = (child.attrib.get("rel") or "alternate").strip().lower()
            text = (child.text or "").strip()
            candidate = href or text
            if candidate and rel == "alternate":
                return candidate
            if candidate and fallback is None:
                fallback = candidate
    return fallback


def _atom_author(entry: Element) -> str:
    for child in entry:
        if _local_tag(child) == "author":
            name = _child_text(child, "name", "email")
            if name:
                return name
            raw = "".join(child.itertext()).strip()
            if raw:
                return raw
    return "Feed Author"


def render_query_template(template: str, brand_context: BrandContextSnapshot) -> str:
    """Interpolate brand context fields into a Tavily search query template."""
    return render_brand_query_template(
        template,
        brand_name=brand_context.brand_name,
        canonical_domains=brand_context.canonical_domains,
        social_handles=brand_context.social_handles,
    )


def parse_feed_content(
    raw_text: str, *, source: InformationSourceOut, feed_url: str
) -> list[CandidateSignal]:
    """Parse RSS 2.0, Atom 1.0, or fallback HTML into CandidateSignal items."""
    stripped = raw_text.lstrip()
    if not stripped:
        return []

    try:
        root = DefusedET.fromstring(raw_text)
    except DefusedXmlException:
        # Reject unsafe XML (XXE / entity expansion) without falling back to HTML.
        return []
    except DefusedET.ParseError:
        return _parse_html_fallback(raw_text, source=source, feed_url=feed_url)

    root_name = _local_tag(root)
    if root_name == "html":
        return _parse_html_fallback(raw_text, source=source, feed_url=feed_url)

    now = utc_now_iso()
    signals: list[CandidateSignal] = []

    if root_name == "rss" or any(_local_tag(c) == "channel" for c in root):
        channels = [c for c in root if _local_tag(c) == "channel"] or [root]
        for channel in channels:
            for item in channel:
                if _local_tag(item) != "item":
                    continue
                title = _child_text(item, "title") or source.name
                link = _child_text(item, "link") or None
                content = (
                    _child_text(item, "encoded", "description", "summary") or title
                )
                published = _child_text(item, "pubdate", "published", "updated") or now
                author = _child_text(item, "author", "creator") or source.name
                signals.append(
                    CandidateSignal(
                        source_id=source.id,
                        source_label=source.name,
                        channel_hint="feed",
                        author=author,
                        url=link,
                        title=title,
                        content=content,
                        published_at=published,
                        provenance_verified=True,
                        raw_meta={"feed_url": feed_url, "format": "rss"},
                    )
                )
        return signals

    if root_name == "feed":
        for entry in root:
            if _local_tag(entry) != "entry":
                continue
            title = _child_text(entry, "title") or source.name
            link = _atom_link(entry)
            content = _child_text(entry, "content", "summary") or title
            published = _child_text(entry, "updated", "published") or now
            author = _atom_author(entry)
            signals.append(
                CandidateSignal(
                    source_id=source.id,
                    source_label=source.name,
                    channel_hint="feed",
                    author=author,
                    url=link,
                    title=title,
                    content=content,
                    published_at=published,
                    provenance_verified=True,
                    raw_meta={"feed_url": feed_url, "format": "atom"},
                )
            )
        return signals

    return _parse_html_fallback(raw_text, source=source, feed_url=feed_url)


def _parse_html_fallback(
    raw_html: str, *, source: InformationSourceOut, feed_url: str
) -> list[CandidateSignal]:
    parser = _HtmlTitleAndTextParser()
    parser.feed(raw_html)
    title = " ".join(parser.title_parts).strip()
    body_text = " ".join(parser.text_parts).strip()
    if not title and not body_text:
        return []
    return [
        CandidateSignal(
            source_id=source.id,
            source_label=source.name,
            channel_hint="feed",
            author=source.name,
            url=None,
            title=title or source.name,
            content=body_text[:2000] if body_text else title,
            published_at=utc_now_iso(),
            provenance_verified=True,
            raw_meta={"feed_url": feed_url, "format": "html"},
        )
    ]


class ConnectorRegistry:
    """Extensible registry dispatching source polling to built-in or runtime connectors."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._connectors: dict[str, ConnectorFn] = {}
        self.register(ConnectorKind.TAVILY_QUERY.value, self._fetch_tavily)
        self.register(ConnectorKind.URL_FEED.value, self._fetch_url_feed)
        self.register(ConnectorKind.BRAND_CRAWLER.value, self._fetch_brand_crawler)
        self.register(ConnectorKind.EMAIL_INBOX.value, self._fetch_email_inbox)
        self.register(ConnectorKind.INBOUND_WEBHOOK.value, self._fetch_inbound_noop)

    def register(self, kind_or_name: str, fn: ConnectorFn) -> None:
        """Register or override a connector handler by kind or custom name."""
        self._connectors[kind_or_name] = fn

    async def fetch_source(
        self,
        source: InformationSourceOut,
        brand_context: BrandContextSnapshot,
    ) -> list[CandidateSignal]:
        """Fetch CandidateSignal items for a source using its configured connector."""
        dispatch_key = str(source.config.get("connector_name") or source.kind.value)
        fn = self._connectors.get(dispatch_key)
        if fn is None:
            raise ValueError(f"No connector registered for '{dispatch_key}'")
        result = fn(source, brand_context)
        if inspect.isawaitable(result):
            return await result
        return result

    async def _fetch_inbound_noop(
        self,
        source: InformationSourceOut,
        brand_context: BrandContextSnapshot,
    ) -> list[CandidateSignal]:
        return []

    async def _fetch_tavily(
        self,
        source: InformationSourceOut,
        brand_context: BrandContextSnapshot,
    ) -> list[CandidateSignal]:
        channel_hint = str(source.config.get("channel_hint") or "web")

        if self.settings.use_mock_tavily:
            template = str(
                source.config.get("query_template")
                or source.config.get("query")
                or '"{brand_name}"'
            )
            query = render_query_template(template, brand_context)
            return self._mock_tavily_signals(source, brand_context, channel_hint, query)

        config_override: dict[str, Any] = {}
        for key in (
            "query_template",
            "query",
            "search_depth",
            "topic",
            "include_domains",
            "exclude_domains",
            "exclude_domains_mode",
            "time_range",
            "chunks_per_source",
            "include_raw_content",
            "max_results",
            "min_score",
        ):
            if key in source.config and source.config[key] is not None:
                val = source.config[key]
                if key in ("query_template", "query") and not str(val).strip():
                    continue
                config_override[key] = val

        if "query" in config_override and "query_template" not in config_override:
            config_override["query_template"] = config_override["query"]

        async with httpx.AsyncClient(timeout=20.0) as client:
            crawled_signals = await search_vertical_signals_async(
                vertical=channel_hint,
                tavily_api_key=self.settings.tavily_api_key,
                brand_name=brand_context.brand_name,
                canonical_domains=brand_context.canonical_domains,
                social_handles=brand_context.social_handles,
                config_override=config_override or None,
                include_hn_algolia=bool(source.config.get("include_hn_algolia", False)),
                client=client,
            )

        now = utc_now_iso()
        return [
            CandidateSignal(
                source_id=source.id,
                source_label=source.name,
                channel_hint=channel_hint,
                author=sig.author,
                url=sig.canonical_url or sig.url,
                title=sig.title,
                content=sig.content,
                published_at=sig.published_at or now,
                provenance_verified=True,
                raw_meta=dict(sig.raw_meta),
            )
            for sig in crawled_signals
        ]

    async def _fetch_brand_crawler(
        self,
        source: InformationSourceOut,
        brand_context: BrandContextSnapshot,
    ) -> list[CandidateSignal]:
        raw_url = str(source.config.get("url") or "").strip()
        if not raw_url:
            if not brand_context.canonical_domains:
                return []
            raw_url = f"https://{brand_context.canonical_domains[0]}"

        target_url = raw_url if "://" in raw_url else f"https://{raw_url}"
        hostname = (urlparse(target_url).hostname or "").lower()
        is_example_domain = hostname == "example" or hostname.endswith(".example")

        try:
            async with httpx.AsyncClient(
                timeout=15.0,
                follow_redirects=True,
                headers={"User-Agent": "Mozilla/5.0 BrandCrawler/1.0"},
            ) as client:
                result = await crawl_brand_async(
                    target_url,
                    mode="monitoring",
                    tavily_api_key=(
                        ""
                        if self.settings.use_mock_tavily
                        else self.settings.tavily_api_key
                    ),
                    brand_name=brand_context.brand_name,
                    max_pages=int(source.config.get("max_pages", 5)),
                    max_feed_items=int(source.config.get("max_feed_items", 10)),
                    client=client,
                )
        except (httpx.HTTPError, ValueError):
            if self.settings.use_mock_tavily and is_example_domain:
                return self._mock_brand_crawler_signals(
                    source, brand_context, target_url
                )
            return []

        now = utc_now_iso()
        signals: list[CandidateSignal] = []

        for item in result.feed_items:
            signals.append(
                CandidateSignal(
                    source_id=source.id,
                    source_label=source.name,
                    channel_hint="feed",
                    author=item.author or source.name,
                    url=item.url,
                    title=item.title or source.name,
                    content=item.content or item.title or source.name,
                    published_at=item.published_at or now,
                    provenance_verified=True,
                    raw_meta={"feed_url": item.feed_url, "format": item.format},
                )
            )

        for page in result.pages:
            if not (
                page.is_mutable_index
                or page.source_kind in ("llms_txt", "markdown_doc", "tavily_extract")
            ):
                continue
            content = (page.markdown_or_text or "").strip()
            if not content:
                continue
            signals.append(
                CandidateSignal(
                    source_id=source.id,
                    source_label=source.name,
                    channel_hint=str(source.config.get("channel_hint") or "website"),
                    author=brand_context.brand_name or source.name,
                    url=None,
                    title=page.title or source.name,
                    content=content[:2800],
                    published_at=now,
                    provenance_verified=True,
                    raw_meta={"feed_url": page.url, "source_kind": page.source_kind},
                )
            )

        return signals

    def _mock_brand_crawler_signals(
        self,
        source: InformationSourceOut,
        brand_context: BrandContextSnapshot,
        target_url: str,
    ) -> list[CandidateSignal]:
        parsed = urlparse(target_url)
        primary_domain = parsed.hostname or (
            brand_context.canonical_domains[0]
            if brand_context.canonical_domains
            else "brand.example"
        )
        brand = brand_context.brand_name
        return [
            CandidateSignal(
                source_id=source.id,
                source_label=source.name,
                channel_hint="website",
                author=f"{brand} Website",
                url=None,
                title=f"{brand} llms.txt & Site Index ({primary_domain})",
                content=(
                    f"First-party crawl of {primary_domain} for {brand}: updated "
                    "positioning, product documentation, and release highlights."
                ),
                published_at=utc_now_iso(),
                provenance_verified=True,
                raw_meta={
                    "feed_url": f"https://{primary_domain}/llms.txt",
                    "source_kind": "llms_txt",
                    "mock": True,
                },
            )
        ]

    def _mock_tavily_signals(
        self,
        source: InformationSourceOut,
        brand_context: BrandContextSnapshot,
        channel_hint: str,
        query: str,
    ) -> list[CandidateSignal]:
        brand = brand_context.brand_name
        brand_slug = brand.lower().replace(" ", "-")
        primary_domain = (
            brand_context.canonical_domains[0]
            if brand_context.canonical_domains
            else f"{brand_slug}.example"
        )
        ig_handle = brand_context.social_handles.get("instagram", f"@{brand_slug}_hq")
        tt_handle = brand_context.social_handles.get("tiktok", f"@{brand_slug}_audio")
        now = utc_now_iso()

        if channel_hint == "instagram":
            handle_slug = ig_handle.lstrip("@")
            return [
                CandidateSignal(
                    source_id=source.id,
                    source_label=source.name,
                    channel_hint="instagram",
                    author=ig_handle,
                    url=f"https://instagram.example/{handle_slug}/p/matte-studio-reel",
                    title=f"{brand} ({ig_handle}) showcases analog studio tape reel",
                    content=(
                        f"{brand} on Instagram ({ig_handle}): behind-the-scenes matte monochrome "
                        "modular synth photography and tactile waveform close-ups."
                    ),
                    published_at=now,
                    provenance_verified=True,
                    raw_meta={"query": query, "mock": True},
                )
            ]

        if channel_hint == "tiktok":
            handle_slug = tt_handle.lstrip("@")
            return [
                CandidateSignal(
                    source_id=source.id,
                    source_label=source.name,
                    channel_hint="tiktok",
                    author=tt_handle,
                    url=f"https://tiktok.example/{handle_slug}/video/90210",
                    title=f"{brand} ({tt_handle}) micro-sound design teardown",
                    content=(
                        f"{brand} TikTok clip by {tt_handle} demonstrating sub-10ms tactile "
                        "UI feedback clicks recorded in the Berlin listening room."
                    ),
                    published_at=now,
                    provenance_verified=True,
                    raw_meta={"query": query, "mock": True},
                )
            ]

        return [
            CandidateSignal(
                source_id=source.id,
                source_label=source.name,
                channel_hint=channel_hint,
                author=f"{brand} Newsroom",
                url=f"https://{primary_domain}/newsroom/spatial-sdk-release",
                title=f"{brand} publishes AudioSDK 4.2 release notes on {primary_domain}",
                content=(
                    f"Official {brand} release on {primary_domain}: updated acoustic "
                    "benchmarks, latency claims, and enterprise product integrations."
                ),
                published_at=now,
                provenance_verified=True,
                raw_meta={"query": query, "mock": True},
            )
        ]

    async def _fetch_url_feed(
        self,
        source: InformationSourceOut,
        brand_context: BrandContextSnapshot,
    ) -> list[CandidateSignal]:
        feed_url = str(source.config.get("url") or "").strip()
        if not feed_url:
            return []

        hostname = (urlparse(feed_url).hostname or "").lower()
        is_example_domain = hostname == "example" or hostname.endswith(".example")

        try:
            async with httpx.AsyncClient(timeout=5.0, follow_redirects=True) as client:
                response = await client.get(feed_url)
                response.raise_for_status()
            return parse_feed_content(response.text, source=source, feed_url=feed_url)
        except httpx.HTTPError:
            if is_example_domain or (self.settings.use_mock_tavily and is_example_domain):
                return self._mock_example_feed_signal(source, brand_context, feed_url)
            return []

    def _mock_example_feed_signal(
        self,
        source: InformationSourceOut,
        brand_context: BrandContextSnapshot,
        feed_url: str,
    ) -> list[CandidateSignal]:
        parsed = urlparse(feed_url)
        host = parsed.hostname or "intranet.klangwerk.example"
        brand = brand_context.brand_name
        return [
            CandidateSignal(
                source_id=source.id,
                source_label=source.name,
                channel_hint="feed",
                author=f"intranet-bot@{host}",
                url=f"https://{host}/announcements/q4-brand-facts",
                title=f"{brand} Intranet Fact Sheet: Q4 Studio Milestone",
                content=(
                    f"Internal announcement for {brand}: Berlin studio grew to 42 audio "
                    "engineers & designers, powering 14M daily active devices."
                ),
                published_at=utc_now_iso(),
                provenance_verified=True,
                raw_meta={"feed_url": feed_url, "mock": True},
            )
        ]

    async def _fetch_email_inbox(
        self,
        source: InformationSourceOut,
        brand_context: BrandContextSnapshot,
    ) -> list[CandidateSignal]:
        if not (
            self.settings.imap_host.strip()
            and self.settings.imap_user.strip()
            and self.settings.imap_password.strip()
        ):
            return []
        return await asyncio.to_thread(self._poll_imap_sync, source)

    def _poll_imap_sync(self, source: InformationSourceOut) -> list[CandidateSignal]:
        signals: list[CandidateSignal] = []
        mailbox = imaplib.IMAP4_SSL(self.settings.imap_host, self.settings.imap_port)
        try:
            mailbox.login(self.settings.imap_user, self.settings.imap_password)
            mailbox.select(self.settings.imap_folder)
            status, data = mailbox.search(None, "UNSEEN")
            if status != "OK" or not data or not data[0]:
                return []

            for msg_num in data[0].split():
                fetch_status, msg_data = mailbox.fetch(msg_num, "(RFC822)")
                if fetch_status != "OK" or not msg_data:
                    continue
                raw_bytes = next(
                    (
                        part[1]
                        for part in msg_data
                        if isinstance(part, tuple) and isinstance(part[1], (bytes, bytearray))
                    ),
                    None,
                )
                if raw_bytes is None:
                    continue

                parsed_msg = email.message_from_bytes(raw_bytes, policy=email.policy.default)
                _, sender_addr = parseaddr(str(parsed_msg.get("From", "")))
                sender = sender_addr or str(parsed_msg.get("From", "unknown@example"))
                subject = str(parsed_msg.get("Subject") or "(No Subject)")
                date_header = str(parsed_msg.get("Date") or utc_now_iso())

                body_part = parsed_msg.get_body(preferencelist=("plain", "html"))
                body = ""
                if body_part is not None:
                    body = str(body_part.get_content()).strip()
                elif not parsed_msg.is_multipart():
                    body = str(parsed_msg.get_content()).strip()

                signals.append(
                    CandidateSignal(
                        source_id=source.id,
                        source_label=source.name,
                        channel_hint="email",
                        author=sender,
                        sender_email=sender,
                        url=None,
                        title=subject,
                        content=body or subject,
                        published_at=date_header,
                        provenance_verified=True,
                        raw_meta={"imap_folder": self.settings.imap_folder},
                    )
                )
        finally:
            try:
                mailbox.logout()
            except Exception:
                pass
        return signals
