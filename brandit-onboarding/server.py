#!/usr/bin/env python3
"""Brandit: statischer Server + /api/extract (Website -> Branddaten) + /api/vectorize (Bild -> SVG).
Start: .venv/bin/python server.py [port]
"""
import urllib.error
import io, ipaddress, json, os, re, socket, sys, tempfile, urllib.request, urllib.parse
from collections import Counter
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import vtracer
import engine
from PIL import Image

ROOT = os.path.dirname(os.path.abspath(__file__))
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
MAX_BYTES = 3_000_000
GENERIC = {"serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui", "inherit", "initial", "unset",
           "ui-sans-serif", "ui-serif", "ui-monospace", "-apple-system", "blinkmacsystemfont", "emoji", "math", "var"}


# ---------- Netz ----------
def _blocked(ip):
    ip = ipaddress.ip_address(ip)
    if getattr(ip, "ipv4_mapped", None): ip = ip.ipv4_mapped
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        safe_url(newurl)  # jede Weiterleitung neu prüfen (SSRF)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(SafeRedirect)


def safe_url(u):
    u = u.strip()
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    p = urllib.parse.urlparse(u)
    if not p.hostname:
        raise ValueError("Ungültige URL")
    if p.scheme not in ("http", "https"):
        raise ValueError("Nur http/https erlaubt")
    for info in socket.getaddrinfo(p.hostname, None):
        if _blocked(info[4][0]):
            raise ValueError("Interne Adressen sind nicht erlaubt")
    return u


def fetch(url, binary=False):
    url = safe_url(url)
    if urllib.parse.urlparse(url).scheme not in ("http", "https"):
        raise ValueError("Nur http/https erlaubt")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*", "Accept-Language": "de,en;q=0.8"})
    with OPENER.open(req, timeout=10) as r:  # nosec B310
        data = r.read(MAX_BYTES)
        ctype = r.headers.get("Content-Type", "")
        final = r.geturl()
    return (data if binary else data.decode(r.headers.get_content_charset() or "utf-8", "replace")), ctype, final


# ---------- HTML ----------
class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta, self.links, self.imgs, self.styles, self.scripts_ld = {}, [], [], [], []
        self.title, self.h = "", []
        self._tag = None; self._buf = ""; self._hdr = 0; self.inline_style_attrs = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("header", "nav"): self._hdr += 1
        if tag == "meta":
            k = (a.get("property") or a.get("name") or "").lower()
            if k and a.get("content"): self.meta.setdefault(k, a["content"])
        elif tag == "link":
            self.links.append(a)
        elif tag == "img":
            self.imgs.append({**a, "_hdr": self._hdr > 0})
        elif tag in ("title", "h1", "h2", "style") or (tag == "script" and "ld+json" in (a.get("type") or "")):
            self._tag, self._buf = tag, ""
        if a.get("style"): self.inline_style_attrs.append(a["style"])

    def handle_endtag(self, tag):
        if tag in ("header", "nav"): self._hdr = max(0, self._hdr - 1)
        if tag == self._tag:
            t = self._buf.strip()
            if tag == "title": self.title = t
            elif tag in ("h1", "h2") and t: self.h.append(t[:140])
            elif tag == "style": self.styles.append(self._buf)
            elif tag == "script": self.scripts_ld.append(self._buf)
            self._tag = None

    def handle_data(self, d):
        if self._tag: self._buf += d


def find_ld_logo(blocks):
    def walk(o):
        if isinstance(o, dict):
            lg = o.get("logo")
            if isinstance(lg, dict): lg = lg.get("url")
            if isinstance(lg, str): return lg
            for v in o.values():
                r = walk(v)
                if r: return r
        elif isinstance(o, list):
            for v in o:
                r = walk(v)
                if r: return r
    for b in blocks:
        try:
            r = walk(json.loads(b))
            if r: return r
        except Exception:
            pass


def logo_candidates(pg, base):
    c = []
    ld = find_ld_logo(pg.scripts_ld)
    if ld: c.append(("json-ld", ld))
    for i in pg.imgs:
        blob = " ".join(str(i.get(k, "")) for k in ("src", "alt", "class", "id")).lower()
        if "logo" in blob and i.get("src") and not i["src"].startswith("data:"):
            c.append(("img-logo", i["src"]))
    for i in pg.imgs:
        if i["_hdr"] and i.get("src") and not i["src"].startswith("data:"):
            c.append(("img-header", i["src"]))
    best = {}
    for l in pg.links:
        rel = (l.get("rel") or "").lower()
        if "mask-icon" in rel: c.append(("mask-icon", l.get("href")))
        elif "apple-touch-icon" in rel: best["apple"] = l.get("href")
        elif "icon" in rel: best.setdefault("icon", l.get("href"))
    if best.get("apple"): c.append(("apple-touch-icon", best["apple"]))
    if best.get("icon"): c.append(("icon", best["icon"]))
    if pg.meta.get("og:image"): c.append(("og:image", pg.meta["og:image"]))
    c.append(("favicon.ico", "/favicon.ico"))
    out, seen = [], set()
    for k, u in c:
        if not u: continue
        u = urllib.parse.urljoin(base, u)
        if u not in seen: seen.add(u); out.append((k, u))
    return out


# ---------- Logo -> SVG ----------
def sanitize_svg(s):
    s = re.sub(r"<script.*?</script>", "", s, flags=re.S | re.I)
    s = re.sub(r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*')", "", s, flags=re.I)
    s = re.sub(r"(href|xlink:href)\s*=\s*(\"\s*javascript:[^\"]*\"|'\s*javascript:[^']*')", "", s, flags=re.I)
    return s


def to_svg(data, ctype="", url=""):
    """Gibt (svg_text, 'original-svg'|'vectorized', palette) oder None."""
    head = data[:400].lstrip().lower()
    if "svg" in ctype or url.lower().split("?")[0].endswith(".svg") or head.startswith(b"<svg") or b"<svg" in head:
        txt = data.decode("utf-8", "replace")
        if "<svg" in txt.lower():
            return sanitize_svg(txt), "original-svg", svg_colors(txt)
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        return None
    im = im.convert("RGBA")
    if im.width < 16 or im.height < 16: return None
    im.thumbnail((512, 512))
    bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
    flat = Image.alpha_composite(bg, im) if im.getchannel("A").getextrema()[0] == 255 else im
    with tempfile.TemporaryDirectory() as d:
        i, o = os.path.join(d, "in.png"), os.path.join(d, "out.svg")
        flat.save(i)
        vtracer.convert_image_to_svg_py(i, o, colormode="color", hierarchical="stacked", mode="spline",
                                        filter_speckle=4, color_precision=6, layer_difference=16,
                                        corner_threshold=60, length_threshold=4.0, splice_threshold=45, path_precision=3)
        svg = open(o).read()
    return svg, "vectorized", palette(im)


def palette(im, n=5):
    sm = im.convert("RGBA").resize((64, 64))
    px = [p[:3] for p in sm.getdata() if p[3] > 200]
    px = [p for p in px if not (min(p) > 240 or max(p) < 15)]
    if not px: return []
    q = Counter((r // 24 * 24 + 12, g // 24 * 24 + 12, b // 24 * 24 + 12) for r, g, b in px)
    return ["#%02x%02x%02x" % c for c, _ in q.most_common(n)]


def svg_colors(txt):
    return list(dict.fromkeys(norm_hex(h) for h in re.findall(r"#[0-9a-fA-F]{3,6}\b", txt)))[:5]


# ---------- Farben / Fonts ----------
HEX = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")


def norm_hex(h):
    h = h.lower()
    if len(h) == 4: h = "#" + "".join(c * 2 for c in h[1:])
    return h


def sat(h):
    r, g, b = (int(h[i:i + 2], 16) for i in (1, 3, 5))
    mx, mn = max(r, g, b), min(r, g, b)
    return 0 if mx == 0 else (mx - mn) / mx


def lum(h):
    return (int(h[1:3], 16) * 299 + int(h[3:5], 16) * 587 + int(h[5:7], 16) * 114) / 1000


def pick_colors(css, theme, logo_pal):
    cnt = Counter(norm_hex(h) for h in HEX.findall(css))
    brand = [h for h, _ in cnt.most_common(60) if sat(h) > .25 and 30 < lum(h) < 235]
    neutrals = [h for h, _ in cnt.most_common(60) if sat(h) <= .25]
    out = []
    for h in ([norm_hex(theme)] if theme and HEX.fullmatch(theme) else []) + list(logo_pal) + brand[:6]:
        h = norm_hex(h)
        if sat(h) < .2: continue
        if h not in out and all(abs(lum(h) - lum(o)) > 6 or abs(sat(h) - sat(o)) > .1 for o in out): out.append(h)
    return {"primary": out[:5], "neutral": neutrals[:3]}


def pick_fonts(css, links):
    c = Counter()
    for m in re.finditer(r"font-family\s*:\s*([^;}{]+)", css, re.I):
        for f in m.group(1).split(","):
            f = f.strip().strip("'\"").strip()
            if f and f.lower() not in GENERIC and not f.startswith(("var(", "--")): c[f] += 1
    for l in links:
        for fam in re.findall(r"family=([^&:]+)", urllib.parse.unquote_plus(l)):
            c[fam.replace("+", " ")] += 3
    return [f for f, _ in c.most_common(4)]


# ---------- Extract ----------
def extract(url):
    html, _, final = fetch(url)
    pg = Page(); pg.feed(html)
    base = final
    css = "\n".join(pg.styles + pg.inline_style_attrs)
    sheets = [urllib.parse.urljoin(base, l["href"]) for l in pg.links
              if "stylesheet" in (l.get("rel") or "").lower() and l.get("href")]
    gfonts = [s for s in sheets if "fonts.googleapis" in s]
    for s in [s for s in sheets if "fonts.googleapis" not in s][:4]:
        try: css += "\n" + fetch(s)[0][:600_000]
        except Exception: pass
    host = re.sub(r"^www\.", "", urllib.parse.urlparse(base).hostname or "")
    cand = pg.meta.get("og:site_name") or pg.meta.get("application-name") or re.split(r"\s[|\-–—·:]\s", pg.title)[0].strip()
    name = cand if cand and len(cand) <= 30 else host.split(".")[0].capitalize()
    desc = pg.meta.get("og:description") or pg.meta.get("description") or ""
    logo = None
    for kind, lu in logo_candidates(pg, base):
        try:
            data, ct, fu = fetch(lu, binary=True)
            r = to_svg(data, ct, fu)
            if r:
                logo = {"svg": r[0], "mode": r[1], "source": kind, "url": fu, "palette": r[2]}
                break
        except Exception:
            continue
    colors = pick_colors(css, pg.meta.get("theme-color", ""), (logo or {}).get("palette", []))
    return {
        "url": base, "name": name, "title": pg.title, "description": desc,
        "tone": {"headlines": pg.h[:3], "keywords": [k.strip() for k in pg.meta.get("keywords", "").split(",") if k.strip()][:8]},
        "colors": colors, "fonts": pick_fonts(css, gfonts), "logo": logo,
    }


# ---------- HTTP ----------
class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=ROOT, **k)

    def reply(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def _local_ok(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        origin = self.headers.get("Origin")
        return host in ("localhost", "127.0.0.1") and not (origin and urllib.parse.urlparse(origin).hostname not in ("localhost", "127.0.0.1"))

    def _api(self, method):
        if not self._local_ok(): return self.reply(403, {"error": "Forbidden"})
        n = int(self.headers.get("Content-Length", 0))
        if n > 10_000_000: return self.reply(413, {"error": "Datei zu groß"})
        body = self.rfile.read(n) if n else b""
        try:
            if method == "POST" and self.path == "/api/extract":
                self.reply(200, extract(json.loads(body)["url"]))
            elif method == "POST" and self.path == "/api/vectorize":
                r = to_svg(body, self.headers.get("Content-Type", ""), self.headers.get("X-Filename", ""))
                if not r: return self.reply(422, {"error": "Kein lesbares Bild"})
                self.reply(200, {"svg": r[0], "mode": r[1], "palette": r[2]})
            else:
                engine.handle(self, method, self.path, body)
        except Exception as e:
            self.reply(502, {"error": str(e)[:200] if isinstance(e, (ValueError, urllib.error.URLError, socket.gaierror)) else "Anfrage fehlgeschlagen."})

    def do_POST(self): self._api("POST")
    def do_PUT(self): self._api("PUT")
    def do_PATCH(self): self._api("PATCH")
    def do_DELETE(self): self._api("DELETE")

    def do_GET(self):
        if self.path.startswith("/api/"): return self._api("GET")
        super().do_GET()

    def log_message(self, *a): pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store"); super().end_headers()


engine.bind(dict(fetch=fetch, safe_url=safe_url, Page=Page, logo_candidates=logo_candidates, to_svg=to_svg, pick_colors=pick_colors,
                 pick_fonts=pick_fonts, norm_hex=norm_hex, HEX=HEX, UA=UA))
engine.init_db()

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8003
    print(f"http://localhost:{port}/", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
