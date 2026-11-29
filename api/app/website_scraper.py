"""SSRF-safe website verification and HTML/CSS asset downloader."""

import asyncio
import ipaddress
import re
import socket
import ssl
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlunparse

import httpx
from fastapi.concurrency import run_in_threadpool

from app.schemas import WebsiteCheckResponse

MAX_REDIRECTS = 5
MAX_HTML_BYTES = 1_500_000
MAX_CSS_BYTES = 400_000
MAX_CSS_FILES = 8
MAX_HTML_CHARS = 80_000
MAX_CSS_CHARS_PER_FILE = 35_000
MAX_TOTAL_CSS_CHARS = 160_000

_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
_CSS_HEADERS = {
    "User-Agent": _BROWSER_HEADERS["User-Agent"],
    "Accept": "text/css,*/*;q=0.1",
}
_CSS_IMPORT_RE = re.compile(
    r"""@import\s+(?:url\(\s*(['"]?)([^)'"\s]+)\1\s*\)|(['"])([^'"]+)\3)""",
    re.IGNORECASE,
)


class WebsiteFetchError(Exception):
    """Raised when a website URL fails validation or cannot yield a 2xx HTML page."""


@dataclass
class WebsiteBundle:
    final_url: str
    title: str | None
    html_text: str
    html_bytes_len: int
    css_files: list[tuple[str, str, str, int]]  # (css_url, short_name, css_text, css_bytes_len)
    logo_urls: list[tuple[str, str]]  # (logo_url, description)


def normalize_website_url(raw_url: str) -> str:
    """Normalize a user-entered website URL, defaulting to https:// if no scheme is given."""
    cleaned = raw_url.strip()
    if not cleaned:
        raise WebsiteFetchError("Please enter a website URL.")
    if "://" not in cleaned:
        cleaned = f"https://{cleaned}"

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https"):
        raise WebsiteFetchError("Website URL must start with http:// or https://.")
    if not parsed.hostname:
        raise WebsiteFetchError("Website URL is missing a valid domain name.")

    path = parsed.path or "/"
    normalized = parsed._replace(
        scheme=parsed.scheme.lower(),
        path=path,
        fragment="",
    )
    return urlunparse(normalized)


def _is_disallowed_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


async def validate_public_url(url: str) -> None:
    """Reject internal/private hosts and resolve DNS to ensure only public IPs are targeted."""
    parsed = urlparse(url)
    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise WebsiteFetchError("Website URL is missing a hostname.")
    if hostname == "localhost" or "." not in hostname:
        raise WebsiteFetchError("Please enter a public domain name (local or internal hostnames are not allowed).")

    try:
        ip_literal = ipaddress.ip_address(hostname)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if _is_disallowed_ip(ip_literal):
            raise WebsiteFetchError("Private or local IP addresses are not allowed.")
        return

    try:
        addr_infos = await run_in_threadpool(socket.getaddrinfo, hostname, None, socket.AF_UNSPEC, socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise WebsiteFetchError(f"Could not resolve domain '{hostname}'.") from exc

    if not addr_infos:
        raise WebsiteFetchError(f"Could not resolve domain '{hostname}'.")

    for info in addr_infos:
        ip_str = info[4][0].split("%")[0]
        try:
            resolved_ip = ipaddress.ip_address(ip_str)
        except ValueError as exc:
            raise WebsiteFetchError(f"Invalid IP address resolved for '{hostname}'.") from exc
        if _is_disallowed_ip(resolved_ip):
            raise WebsiteFetchError(f"Domain '{hostname}' resolves to a private or restricted IP address.")


async def _read_stream_capped(response: httpx.Response, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    async for chunk in response.aiter_bytes():
        if not chunk:
            continue
        remaining = max_bytes - total
        if remaining <= 0:
            break
        if len(chunk) > remaining:
            chunks.append(chunk[:remaining])
            total += remaining
            break
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks)


async def _fetch_public_bytes(
    client: httpx.AsyncClient,
    url: str,
    max_bytes: int,
    headers: dict[str, str],
) -> tuple[str, int, str, bytes]:
    """Fetch URL with manual redirect validation so every hop stays on public hosts."""
    current_url = url
    for _ in range(MAX_REDIRECTS + 1):
        await validate_public_url(current_url)
        async with client.stream("GET", current_url, headers=headers) as response:
            if response.status_code in (301, 302, 303, 307, 308):
                location = response.headers.get("location")
                if not location:
                    raise WebsiteFetchError(f"Website returned HTTP {response.status_code} redirect without Location header.")
                next_url = urljoin(current_url, location.strip())
                parsed_next = urlparse(next_url)
                if parsed_next.scheme.lower() not in ("http", "https"):
                    raise WebsiteFetchError("Website redirected to a non-HTTP URL.")
                current_url = urlunparse(parsed_next._replace(fragment=""))
                continue

            content_type = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
            data = await _read_stream_capped(response, max_bytes)
            return current_url, response.status_code, content_type, data

    raise WebsiteFetchError("Website exceeded the maximum number of redirects.")


def _is_html_response(content_type: str, data: bytes) -> bool:
    if content_type in ("text/html", "application/xhtml+xml"):
        return True
    if content_type in ("", "text/plain", "application/octet-stream"):
        head = data[:2048].decode("utf-8", errors="ignore").lstrip().lower()
        return head.startswith("<!doctype html") or head.startswith("<html") or "<html" in head[:512]
    return False


class _StylesheetAndTitleParser(HTMLParser):
    """Extract document <title>, <link rel='stylesheet'>, <style> @import URLs, and logo/icon URLs."""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self._in_title = False
        self._in_style = False
        self._title_parts: list[str] = []
        self._style_parts: list[str] = []
        self.css_urls: list[str] = []
        self._seen_urls: set[str] = set()
        self.logo_urls: list[tuple[str, str]] = []
        self._seen_logos: set[str] = set()

    def _resolve_http_url(self, raw_href: str | None) -> str | None:
        href = (raw_href or "").strip()
        if not href or href.startswith("data:") or href.startswith("javascript:"):
            return None
        resolved = urljoin(self.base_url, href)
        parsed = urlparse(resolved)
        if parsed.scheme.lower() not in ("http", "https"):
            return None
        return urlunparse(parsed._replace(fragment=""))

    def _add_css_url(self, raw_href: str | None) -> None:
        clean = self._resolve_http_url(raw_href)
        if clean and clean not in self._seen_urls:
            self._seen_urls.add(clean)
            self.css_urls.append(clean)

    def _add_logo_url(self, raw_href: str | None, desc: str) -> None:
        if len(self.logo_urls) >= 5:
            return
        clean = self._resolve_http_url(raw_href)
        if clean and clean not in self._seen_logos:
            self._seen_logos.add(clean)
            self.logo_urls.append((clean, desc[:200]))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        attr_map = {k.lower(): v for k, v in attrs if k}
        if tag_lower == "title" and not self._title_parts:
            self._in_title = True
        elif tag_lower == "style":
            self._in_style = True
            self._style_parts = []
        elif tag_lower == "link":
            rel = (attr_map.get("rel") or "").lower().split()
            if "stylesheet" in rel:
                self._add_css_url(attr_map.get("href"))
            elif "icon" in rel or "apple-touch-icon" in rel:
                self._add_logo_url(attr_map.get("href"), "Website favicon / icon")
        elif tag_lower == "img":
            alt = attr_map.get("alt") or ""
            cls_attr = attr_map.get("class") or ""
            id_attr = attr_map.get("id") or ""
            src = attr_map.get("src") or ""
            marker = f"{alt} {cls_attr} {id_attr} {src}".lower()
            if "logo" in marker or "brand" in marker:
                label = alt.strip() or "Detected website logo"
                self._add_logo_url(src, label)

    def handle_endtag(self, tag: str) -> None:
        tag_lower = tag.lower()
        if tag_lower == "title":
            self._in_title = False
        elif tag_lower == "style" and self._in_style:
            self._in_style = False
            style_text = "".join(self._style_parts)
            for match in _CSS_IMPORT_RE.finditer(style_text):
                self._add_css_url(match.group(2) or match.group(4))
            self._style_parts = []

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)
        elif self._in_style:
            self._style_parts.append(data)

    @property
    def title(self) -> str | None:
        collapsed = " ".join("".join(self._title_parts).split()).strip()
        if not collapsed:
            return None
        return collapsed[:120]


def _extract_html_metadata(base_url: str, html_bytes: bytes) -> tuple[str | None, list[str], list[tuple[str, str]], str]:
    html_text = html_bytes.decode("utf-8", errors="replace")
    parser = _StylesheetAndTitleParser(base_url)
    try:
        parser.feed(html_text)
        parser.close()
    except Exception:
        pass
    return parser.title, parser.css_urls, parser.logo_urls, html_text


def _is_cert_verify_error(exc: BaseException) -> bool:
    """Detect TLS certificate verification failures (e.g. corporate TLS inspection proxies)."""
    cur: BaseException | None = exc
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(cur):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


async def _fetch_public_with_tls_fallback(
    url: str,
    max_bytes: int,
    headers: dict[str, str],
    timeout_secs: float,
    verify_ssl: bool = True,
) -> tuple[str, int, str, bytes, bool]:
    """Fetch public URL with strict TLS first, falling back to verify=False only on cert-chain errors."""
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_secs),
            follow_redirects=False,
            verify=verify_ssl,
        ) as client:
            final_url, status_code, ct, data = await _fetch_public_bytes(client, url, max_bytes, headers)
            return final_url, status_code, ct, data, verify_ssl
    except httpx.ConnectError as exc:
        if verify_ssl and _is_cert_verify_error(exc):
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(timeout_secs),
                follow_redirects=False,
                verify=False,
            ) as fallback_client:
                final_url, status_code, ct, data = await _fetch_public_bytes(
                    fallback_client, url, max_bytes, headers
                )
                return final_url, status_code, ct, data, False
        raise


async def check_website_url(raw_url: str) -> WebsiteCheckResponse:
    """Verify that raw_url returns a 2xx HTML document and count linked stylesheets."""
    normalized = raw_url.strip()
    try:
        normalized = normalize_website_url(raw_url)
        final_url, status_code, content_type, data, _ = await _fetch_public_with_tls_fallback(
            normalized,
            MAX_HTML_BYTES,
            _BROWSER_HEADERS,
            10.0,
        )
    except WebsiteFetchError as exc:
        return WebsiteCheckResponse(ok=False, normalized_url=normalized, error=str(exc))
    except httpx.TimeoutException:
        return WebsiteCheckResponse(
            ok=False,
            normalized_url=normalized,
            error="Timed out waiting for the website to respond.",
        )
    except httpx.HTTPError as exc:
        return WebsiteCheckResponse(
            ok=False,
            normalized_url=normalized,
            error=f"Could not connect to website: {str(exc)[:180]}",
        )
    except Exception as exc:
        return WebsiteCheckResponse(
            ok=False,
            normalized_url=normalized,
            error=f"Website check failed: {str(exc)[:180]}",
        )

    if not (200 <= status_code < 300):
        return WebsiteCheckResponse(
            ok=False,
            normalized_url=final_url,
            status_code=status_code,
            content_type=content_type or None,
            error=f"Website returned HTTP {status_code} (expected a 2xx response).",
        )

    if not _is_html_response(content_type, data):
        return WebsiteCheckResponse(
            ok=False,
            normalized_url=final_url,
            status_code=status_code,
            content_type=content_type or None,
            error=f"Expected an HTML page, but received '{content_type or 'unknown'}'.",
        )

    title, css_urls, _, _ = _extract_html_metadata(final_url, data)
    return WebsiteCheckResponse(
        ok=True,
        normalized_url=final_url,
        status_code=status_code,
        content_type=content_type or "text/html",
        title=title,
        stylesheet_count=len(css_urls),
    )


def _short_css_name(css_url: str, index: int) -> str:
    parsed = urlparse(css_url)
    name = Path(parsed.path).name
    if name:
        return name[:80]
    return f"stylesheet-{index + 1}.css"


async def _fetch_single_css(
    client: httpx.AsyncClient,
    css_url: str,
    index: int,
    verify_ssl: bool,
) -> tuple[str, str, str, int] | None:
    try:
        final_css_url, status_code, _, raw = await _fetch_public_bytes(
            client,
            css_url,
            MAX_CSS_BYTES,
            _CSS_HEADERS,
        )
    except httpx.ConnectError as exc:
        if verify_ssl and _is_cert_verify_error(exc):
            try:
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(8.0),
                    follow_redirects=False,
                    verify=False,
                ) as fallback_client:
                    final_css_url, status_code, _, raw = await _fetch_public_bytes(
                        fallback_client,
                        css_url,
                        MAX_CSS_BYTES,
                        _CSS_HEADERS,
                    )
            except Exception:
                return None
        else:
            return None
    except Exception:
        return None

    if not (200 <= status_code < 300) or not raw or b"\x00" in raw[:2048]:
        return None

    text = raw.decode("utf-8", errors="replace").strip()
    if not text:
        return None
    if len(text) > MAX_CSS_CHARS_PER_FILE:
        text = f"{text[:MAX_CSS_CHARS_PER_FILE]}\n\n/* ...[truncated after {MAX_CSS_CHARS_PER_FILE} characters] */"

    return final_css_url, _short_css_name(final_css_url, index), text, len(raw)


async def download_website_bundle(raw_url: str) -> WebsiteBundle:
    """Download verified website HTML and up to MAX_CSS_FILES linked CSS files."""
    normalized = normalize_website_url(raw_url)
    try:
        final_url, status_code, content_type, html_bytes, verify_ssl = await _fetch_public_with_tls_fallback(
            normalized,
            MAX_HTML_BYTES,
            _BROWSER_HEADERS,
            12.0,
        )

        if not (200 <= status_code < 300):
            raise WebsiteFetchError(
                f"Website returned HTTP {status_code} (expected a 2xx response)."
            )
        if not _is_html_response(content_type, html_bytes):
            raise WebsiteFetchError(
                f"Expected an HTML page, but received '{content_type or 'unknown'}'."
            )

        title, css_urls, logo_urls, html_text = _extract_html_metadata(final_url, html_bytes)
        html_text = html_text.strip()
        if len(html_text) > MAX_HTML_CHARS:
            html_text = (
                f"{html_text[:MAX_HTML_CHARS]}\n\n"
                f"<!-- ...[truncated after {MAX_HTML_CHARS} characters] -->"
            )

        selected_css_urls = css_urls[:MAX_CSS_FILES]
        css_results: list[tuple[str, str, str, int]] = []
        if selected_css_urls:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(8.0),
                follow_redirects=False,
                verify=verify_ssl,
            ) as css_client:
                fetched = await asyncio.gather(
                    *[
                        _fetch_single_css(css_client, u, idx, verify_ssl)
                        for idx, u in enumerate(selected_css_urls)
                    ]
                )
            total_css_chars = 0
            for item in fetched:
                if item is None:
                    continue
                css_url, short_name, css_text, css_len = item
                if total_css_chars + len(css_text) > MAX_TOTAL_CSS_CHARS:
                    remaining = MAX_TOTAL_CSS_CHARS - total_css_chars
                    if remaining <= 200:
                        break
                    css_text = f"{css_text[:remaining]}\n/* ...[total CSS budget reached] */"
                total_css_chars += len(css_text)
                css_results.append((css_url, short_name, css_text, css_len))

        return WebsiteBundle(
            final_url=final_url,
            title=title,
            html_text=html_text,
            html_bytes_len=len(html_bytes),
            css_files=css_results,
            logo_urls=logo_urls,
        )
    except WebsiteFetchError:
        raise
    except httpx.TimeoutException as exc:
        raise WebsiteFetchError("Timed out while downloading the website.") from exc
    except httpx.HTTPError as exc:
        raise WebsiteFetchError(f"Could not download website: {str(exc)[:180]}") from exc
