"""Brandit Brand-Intelligence-Engine (Teilimplementierung der QUONTEXT-Spezifikation).

Ehrlicher Stand: Echt implementiert sind Website-, Identity-, Visual-, Voice-, Social-Discovery-,
People-/Product-(JSON-LD) und Wayback-Agent. Agenten ohne Integration (LinkedIn, Presse, Reviews,
Wettbewerb, Community) melden 'inaccessible' mit Grund und erfinden nichts.
Persistenz: SQLite (brandit.db), normalisierte records/edges/sources mit Standard-Schema.
"""
import hashlib, hmac, json, os, re, secrets, sqlite3, threading, time, urllib.parse, urllib.request, uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser

S = {}  # vom Server injizierte Helfer (fetch, Page, logo_candidates, to_svg, ...)
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "brandit.db")
PRE_TTL, USER_TTL = 24 * 3600, 30 * 24 * 3600
_lock = threading.Lock()
JOBS = {}  # job_id -> {"events": [], "done": bool, "company": id, "session": id}


def bind(g): S.update(g)


def db():
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, email TEXT UNIQUE, salt TEXT, pw TEXT, created REAL);
        CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, user_id TEXT, state TEXT DEFAULT '{}', expires REAL, created REAL);
        CREATE TABLE IF NOT EXISTS companies(id TEXT PRIMARY KEY, session_id TEXT, user_id TEXT, url TEXT, name TEXT, created REAL);
        CREATE TABLE IF NOT EXISTS records(record_id TEXT PRIMARY KEY, company_id TEXT, entity_id TEXT, category TEXT, subcategory TEXT,
          title TEXT, content TEXT, normalized_value TEXT, source_url TEXT, source_platform TEXT, source_type TEXT, source_author TEXT,
          published_at TEXT, extracted_at REAL, last_verified_at REAL, evidence TEXT, evidence_ids TEXT, confidence_score REAL,
          verification_status TEXT, official_or_independent TEXT, relationships TEXT, tags TEXT, asset_references TEXT,
          embedding_reference TEXT, content_hash TEXT, version INTEGER DEFAULT 1, usage_permissions TEXT, review_status TEXT DEFAULT 'pending');
        CREATE INDEX IF NOT EXISTS rc ON records(company_id, category);
        CREATE TABLE IF NOT EXISTS edges(id TEXT PRIMARY KEY, company_id TEXT, src TEXT, rel TEXT, dst TEXT, evidence TEXT);
        CREATE TABLE IF NOT EXISTS agent_runs(company_id TEXT, agent TEXT, status TEXT, detail TEXT, found INTEGER DEFAULT 0, updated REAL, PRIMARY KEY(company_id, agent));
        """)


def now(): return time.time()
def uid(p): return p + "_" + uuid.uuid4().hex[:12]
def h256(s): return hashlib.sha256(s.encode()).hexdigest()


# ---------- Sessions / Auth ----------
def new_session(user_id=None):
    tok = secrets.token_urlsafe(32)
    with db() as c:
        c.execute("INSERT INTO sessions VALUES(?,?,?,?,?)", (h256(tok), user_id, "{}", now() + (USER_TTL if user_id else PRE_TTL), now()))
    return tok


def get_session(h):
    tok = h.headers.get("X-Session") or ""
    if not tok: return None
    with db() as c:
        r = c.execute("SELECT * FROM sessions WHERE id=?", (h256(tok),)).fetchone()
    return r if r and r["expires"] > now() else None


def pw_hash(pw, salt): return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000).hex()
_attempts = {}


def throttle(key, limit=10, window=900):
    t = now(); a = [x for x in _attempts.get(key, []) if t - x < window]
    a.append(t); _attempts[key] = a
    return len(a) <= limit


def can_access(sess, company_id):
    with db() as c:
        r = c.execute("SELECT * FROM companies WHERE id=?", (company_id,)).fetchone()
    if not r or not sess: return None
    if r["session_id"] == sess["id"] or (r["user_id"] and r["user_id"] == sess["user_id"]): return r
    return None


# ---------- Records ----------
def rec(cid, category, title, content=None, *, sub=None, norm=None, url=None, platform="website", stype="website_html", status="directly_observed",
        conf=0.9, evidence=None, official="official", tags=None, published=None, author=None, entity=None):
    ch = h256(json.dumps([category, sub, title, content, norm], sort_keys=True, default=str))
    with db() as c:
        if c.execute("SELECT 1 FROM records WHERE company_id=? AND content_hash=?", (cid, ch)).fetchone():
            return None  # Deduplizierung per Content-Hash
        rid = uid("rec")
        c.execute("INSERT INTO records VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            rid, cid, entity, category, sub, title, content if isinstance(content, str) or content is None else json.dumps(content),
            json.dumps(norm) if norm is not None else None, url, platform, stype, author, published, now(), now(),
            json.dumps(evidence or []), json.dumps([]), conf, status, official, json.dumps([]), json.dumps(tags or []),
            json.dumps([]), None, ch, 1, json.dumps({"use": "brand_context_only"}), "pending"))
    return rid


def edge(cid, src, rel, dst, ev=None):
    with db() as c:
        c.execute("INSERT OR IGNORE INTO edges VALUES(?,?,?,?,?,?)", (h256(f"{cid}|{src}|{rel}|{dst}")[:16], cid, src, rel, dst, json.dumps(ev or [])))


# ---------- Text-Parser ----------
SKIP = {"script", "style", "noscript", "svg", "template"}


class TextPage(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lang = None; self.title = ""; self.meta = {}; self.heads = []; self.paras = []; self.ctas = []; self.links = []; self.ld = []
        self._skip = 0; self._cur = None; self._buf = ""; self._a = None; self._ld = False; self._ldbuf = ""; self._ttl = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "html": self.lang = a.get("lang")
        if tag == "meta":
            k = (a.get("property") or a.get("name") or "").lower()
            if k and a.get("content"): self.meta.setdefault(k, a["content"])
        if tag == "script" and "ld+json" in (a.get("type") or ""): self._ld = True; self._ldbuf = ""; return
        if tag in SKIP: self._skip += 1; return
        if tag == "title": self._ttl = True
        if tag in ("h1", "h2", "h3", "p", "li", "button", "a"):
            self._cur, self._buf = tag, ""
            if tag == "a": self._a = a
            if tag == "button": self._a = a

    def handle_endtag(self, tag):
        if tag == "script" and self._ld: self.ld.append(self._ldbuf); self._ld = False; return
        if tag in SKIP: self._skip = max(0, self._skip - 1); return
        if tag == "title": self._ttl = False
        if tag == self._cur:
            t = re.sub(r"\s+", " ", self._buf).strip()
            if t:
                if tag in ("h1", "h2", "h3"): self.heads.append((tag, t[:200]))
                elif tag in ("p", "li") and len(t) > 25: self.paras.append(t[:600])
                elif tag == "a":
                    href = (self._a or {}).get("href")
                    if href: self.links.append((href, t[:80]))
                    cls = ((self._a or {}).get("class") or "").lower()
                    if len(t) <= 40 and re.search(r"btn|button|cta", cls): self.ctas.append(t)
                elif tag == "button" and len(t) <= 40: self.ctas.append(t)
            self._cur = None

    def handle_data(self, d):
        if self._ld: self._ldbuf += d
        elif self._ttl: self.title += d
        elif self._cur and not self._skip: self._buf += d


def ld_entities(blocks):
    out = []
    def walk(o):
        if isinstance(o, dict):
            if "@type" in o: out.append(o)
            for v in o.values(): walk(v)
        elif isinstance(o, list):
            for v in o: walk(v)
    for b in blocks:
        try: walk(json.loads(b))
        except Exception: pass
    return out


def types(o):
    t = o.get("@type"); return [t] if isinstance(t, str) else (t or [])


PLATFORMS = {"linkedin.com": "LinkedIn", "instagram.com": "Instagram", "x.com": "X", "twitter.com": "X", "facebook.com": "Facebook",
             "tiktok.com": "TikTok", "youtube.com": "YouTube", "youtu.be": "YouTube", "github.com": "GitHub", "threads.net": "Threads",
             "pinterest.com": "Pinterest", "bsky.app": "Bluesky", "reddit.com": "Reddit", "medium.com": "Medium", "crunchbase.com": "Crunchbase",
             "producthunt.com": "Product Hunt", "behance.net": "Behance", "dribbble.com": "Dribbble", "trustpilot.com": "Trustpilot",
             "g2.com": "G2", "glassdoor.com": "Glassdoor", "kununu.com": "Kununu", "apps.apple.com": "Apple App Store", "play.google.com": "Google Play"}
LOGIN_WALLED = {"LinkedIn", "Instagram", "X", "Facebook", "TikTok", "Threads"}
SHARE = re.compile(r"/(share|intent|sharer|shareArticle|login|signup|hashtag|search)\b", re.I)
STOP = set("""the and for with that this you your are our from have will can not but all more has was they their what when who how
 und der die das ist nicht mit für von den dem ein eine einen einem auf auch sich wir sie ihr ihre als oder wie bei zu im in an um aus""".split())


def sentences(t): return [s.strip() for s in re.split(r"(?<=[.!?])\s+", t) if len(s.split()) >= 3]


# ---------- Job-Runner ----------
def emit(job, **ev):
    ev["seq"] = len(job["events"]); ev["t"] = now()
    job["events"].append(ev)


def set_agent(job, cid, agent, status, detail=None, found=None):
    with db() as c:
        c.execute("INSERT INTO agent_runs VALUES(?,?,?,?,?,?) ON CONFLICT(company_id,agent) DO UPDATE SET status=excluded.status, detail=COALESCE(excluded.detail,detail), found=COALESCE(excluded.found,found), updated=excluded.updated",
                  (cid, agent, status, detail, found or 0, now()))
    emit(job, type="agent", agent=agent, status=status, detail=detail, found=found)


def start_job(session, url):
    url = S["safe_url"](url)
    cid = uid("co"); jid = uid("job")
    with db() as c:
        c.execute("INSERT INTO companies VALUES(?,?,?,?,?,?)", (cid, session["id"], session["user_id"], url, None, now()))
    JOBS[jid] = {"events": [], "done": False, "company": cid, "session": session["id"]}
    threading.Thread(target=run_job, args=(jid, cid, url), daemon=True).start()
    return jid, cid


def node(job, nid, label, kind, **extra): emit(job, type="node", id=nid, label=label, kind=kind, **extra)
def link(job, cid, a, rel, b, ev=None): edge(cid, a, rel, b, ev); emit(job, type="edge", src=a, rel=rel, dst=b)


def src(job, agent, url, purpose, status, detail=None, size=None):
    """Meldet jeden echten Abruf ans UI (nur tatsaechlich ausgefuehrte Requests)."""
    emit(job, type="source", agent=agent, url=url, purpose=purpose, status=status, detail=detail, bytes=size)


def fx(job, agent, url, purpose, binary=False):
    try:
        r = S["fetch"](url, binary=binary)
        src(job, agent, r[2] if len(r) > 2 else url, purpose, "ok", size=len(r[0]))
        return r
    except Exception as e:
        src(job, agent, url, purpose, "failed", detail=str(e)[:100]); raise


def emit_rec(job, rid, category, title, **extra):
    if not rid: return
    with db() as c:
        row = c.execute("SELECT source_url, source_platform, source_type, verification_status, confidence_score FROM records WHERE record_id=?", (rid,)).fetchone()
    if row: extra.setdefault("source", {"url": row[0], "platform": row[1], "type": row[2], "status": row[3], "conf": row[4]})
    emit(job, type="record", id=rid, category=category, title=title, **extra)


def run_job(jid, cid, url):
    job = JOBS[jid]
    ctx = {"pages": [], "texts": [], "socials": {}}
    try:
        emit(job, type="start", company=cid, url=url)
        node(job, cid, "Brand DNA", "company")
        agents = ["website", "identity", "visual", "voice", "social", "people_products", "history",
                  "linkedin", "press", "reviews", "competitors", "community"]
        for a in agents: set_agent(job, cid, a, "pending")
        set_agent(job, cid, "website", "running", "Discovering your website")
        try: website_agent(job, cid, url, ctx)
        except Exception as e:
            set_agent(job, cid, "website", "failed", str(e)[:160])
            raise
        with ThreadPoolExecutor(4) as ex:
            fs = [ex.submit(safe, job, cid, n, f, url, ctx) for n, f in
                  [("identity", identity_agent), ("visual", visual_agent), ("voice", voice_agent), ("social", social_agent),
                   ("people_products", people_products_agent), ("history", history_agent)]]
            for f in fs: f.result()
        for a, why in [("linkedin", "LinkedIn blockiert anonymen Abruf; keine autorisierte Integration konfiguriert."),
                       ("press", "Keine Such-/News-API konfiguriert; Presse und Erwähnungen wurden nicht durchsucht."),
                       ("reviews", "Keine Review-Integration (Trustpilot/G2/Google) konfiguriert."),
                       ("competitors", "Keine Such-API für Wettbewerbsanalyse konfiguriert."),
                       ("community", "Keine Reddit-/Forum-Integration konfiguriert.")]:
            set_agent(job, cid, a, "inaccessible", why)
        set_agent(job, cid, "validation", "running", "Validating & connecting")
        validate(job, cid)
        set_agent(job, cid, "validation", "completed")
        with db() as c:
            st = [r["status"] for r in c.execute("SELECT status FROM agent_runs WHERE company_id=?", (cid,))]
        emit(job, type="done", status="completed" if all(s in ("completed",) for s in st) else "partially_completed")
    except Exception as e:
        emit(job, type="done", status="failed", error=str(e)[:200])
    job["done"] = True


def safe(job, cid, name, fn, url, ctx):
    set_agent(job, cid, name, "running")
    try:
        r = fn(job, cid, url, ctx)
        if not (r or {}).get("handled"): set_agent(job, cid, name, "completed", found=(r or {}).get("found", 0))
    except Exception as e:
        set_agent(job, cid, name, "failed", str(e)[:160])


# ---------- Agenten ----------
PRIO = re.compile(r"about|ueber|über|team|company|product|produkt|pricing|preis|solution|loesung|lösung|blog|careers|jobs|contact|kontakt|mission|story|faq", re.I)


def website_agent(job, cid, url, ctx):
    html, _, final = fx(job, "website", url, "Homepage")
    base = final; host = urllib.parse.urlparse(base).hostname or ""
    root = re.sub(r"^www\.", "", host)
    ctx.update(base=base, host=root, home_html=html)
    pg = TextPage(); pg.feed(html); ctx["home"] = pg
    urls = {base}
    for l, _t in pg.links:
        u = urllib.parse.urljoin(base, l).split("#")[0]
        p = urllib.parse.urlparse(u)
        if p.scheme in ("http", "https") and re.sub(r"^www\.", "", p.hostname or "") == root and PRIO.search(p.path): urls.add(u)
    sm = []
    try:
        robots = fx(job, "website", urllib.parse.urljoin(base, "/robots.txt"), "robots.txt (sitemap hint)")[0]
        sm = re.findall(r"(?im)^sitemap:\s*(\S+)", robots)
    except Exception: pass
    sm = sm or [urllib.parse.urljoin(base, "/sitemap.xml")]
    allu = []
    for s in sm[:2]:
        try: allu += re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", fx(job, "website", s, "Sitemap")[0])[:500]
        except Exception: pass
    emit(job, type="stat", key="sitemap_urls", value=len(allu))
    for u in allu:
        if PRIO.search(urllib.parse.urlparse(u).path) and len(urls) < 14: urls.add(u)
    pages = [(base, html)]
    def get(u):
        try: return u, fx(job, "website", u, "Subpage")[0]
        except Exception: return u, None
    with ThreadPoolExecutor(6) as ex:
        for u, h in ex.map(get, [u for u in urls if u != base][:13]):
            if h: pages.append((u, h))
    emit(job, type="stat", key="pages_fetched", value=len(pages))
    for u, h in pages:
        p = TextPage(); p.feed(h); ctx["pages"].append((u, p))
        h1 = next((t for k, t in p.heads if k == "h1"), None)
        rid = rec(cid, "website_pages", p.title.strip()[:120] or u, p.meta.get("description"), url=u,
                  norm={"h1": h1, "headings": [t for _, t in p.heads[:8]], "lang": p.lang}, evidence=[{"url": u, "quote": (h1 or p.title)[:160]}])
        emit_rec(job, rid, "website_pages", p.title.strip()[:80] or u)
        for t in p.ctas[:6]:
            r2 = rec(cid, "copywriting_samples", t, None, sub="cta", url=u, evidence=[{"url": u, "quote": t}])
            emit_rec(job, r2, "copywriting_samples", t)
        for k, t in p.heads[:10]:
            rec(cid, "copywriting_samples", t, None, sub="headline_" + k, url=u, evidence=[{"url": u, "quote": t}])
        ctx["texts"] += [(u, x) for x in p.paras]
    set_agent(job, cid, "website", "completed", f"{len(pages)} pages", found=len(pages))


def identity_agent(job, cid, url, ctx):
    pg = ctx["home"]; ents = ld_entities(pg.ld); base = ctx["base"]
    org = next((e for e in ents if {"Organization", "Corporation", "LocalBusiness", "NewsMediaOrganization", "OnlineBusiness"} & set(types(e))), None)
    site = pg.meta.get("og:site_name") or (org or {}).get("name") or re.split(r"\s[|\-–—·:]\s", pg.title.strip())[0].strip()
    name = site if site and len(site) <= 40 else ctx["host"].split(".")[0].capitalize()
    desc = pg.meta.get("og:description") or pg.meta.get("description") or (org or {}).get("description")
    ctx["name"] = name
    with db() as c: c.execute("UPDATE companies SET name=? WHERE id=?", (name, cid))
    ev = [{"url": base, "quote": name}]
    cands = {x for x in [pg.meta.get("og:site_name"), (org or {}).get("name"), re.split(r"\s[|\-–—·:]\s", pg.title.strip())[0].strip()] if x}
    st = "verified" if len({c.lower() for c in cands}) == 1 and len(cands) >= 1 and (org or pg.meta.get("og:site_name")) else "directly_observed"
    rid = rec(cid, "corporate_identity", name, desc, sub="company_name", url=base, norm={"name": name, "candidates": sorted(cands), "domain": ctx["host"],
              "legal_name": (org or {}).get("legalName")}, evidence=ev, status=st, conf=0.9 if st == "verified" else 0.7, entity=cid)
    emit_rec(job, rid, "corporate_identity", name, name=name, description=desc)
    emit(job, type="identity", name=name, description=desc, domain=ctx["host"])
    node(job, "dom", ctx["host"], "domain"); link(job, cid, cid, "has_domain", "dom")
    for k in ("legalName", "alternateName", "foundingDate", "slogan"):
        if org and org.get(k):
            rec(cid, "corporate_identity", f"{k}: {org[k]}", str(org[k]), sub=k, url=base, status="self_reported", evidence=[{"url": base, "quote": str(org[k])[:160]}], norm={k: org[k]})
    if desc:
        rec(cid, "brand_strategy", "Positioning statement (self-described)", desc, sub="positioning", url=base, status="self_reported", conf=0.8, evidence=[{"url": base, "quote": desc[:200]}])
    if ctx["home"].lang: ctx["lang"] = ctx["home"].lang
    return {"found": 1}


def visual_agent(job, cid, url, ctx):
    html, base = ctx["home_html"], ctx["base"]
    pg = S["Page"](); pg.feed(html)
    css = "\n".join(pg.styles + pg.inline_style_attrs)
    sheets = [urllib.parse.urljoin(base, l["href"]) for l in pg.links if "stylesheet" in (l.get("rel") or "").lower() and l.get("href")]
    gfonts = [s for s in sheets if "fonts.googleapis" in s]
    for s in [s for s in sheets if "fonts.googleapis" not in s][:6]:
        try: css += "\n" + fx(job, "visual", s, "Stylesheet (colors, fonts, tokens)")[0][:700_000]
        except Exception: pass
    found = 0
    # Logo
    logo = None
    for kind, lu in S["logo_candidates"](pg, base):
        try:
            data, ct, fu = fx(job, "visual", lu, "Logo candidate (" + kind + ")", binary=True); r = S["to_svg"](data, ct, fu)
            if r: logo = {"svg": r[0], "mode": r[1], "source": kind, "url": fu, "palette": r[2]}; break
        except Exception: continue
    if logo:
        rid = rec(cid, "logos", "Primary logo", None, sub=logo["source"], url=logo["url"], norm={"svg": logo["svg"], "mode": logo["mode"], "palette": logo["palette"]},
                  evidence=[{"url": logo["url"], "quote": f"detected via {logo['source']}"}], status="directly_observed", conf=0.75 if logo["mode"] == "original-svg" else 0.6, tags=[logo["mode"]])
        emit_rec(job, rid, "logos", "Logo", logo_mode=logo["mode"]); found += 1
        emit(job, type="logo", svg=logo["svg"], mode=logo["mode"], source=logo["source"])
    # Farben
    cols = S["pick_colors"](css, pg.meta.get("theme-color", ""), (logo or {}).get("palette", []))
    cnt = Counter(S["norm_hex"](h) for h in S["HEX"].findall(css))
    for role, lst in (("primary", cols["primary"]), ("neutral", cols["neutral"])):
        for h in lst:
            r, g, b = (int(h[i:i + 2], 16) for i in (1, 3, 5))
            rid = rec(cid, "color_palettes", h, None, sub=role, url=base, norm={"hex": h, "rgb": [r, g, b], "role": role, "css_occurrences": cnt.get(h, 0)},
                      evidence=[{"url": base, "quote": f"{h} x{cnt.get(h,0)} in CSS"}], status="directly_observed", conf=0.8)
            emit_rec(job, rid, "color_palettes", h, hex=h, role=role); found += 1
    # Fonts
    for f in S["pick_fonts"](css, gfonts):
        rid = rec(cid, "typography", f, None, sub="font_family", url=base, norm={"family": f}, evidence=[{"url": base, "quote": f"font-family: {f}"}], conf=0.85)
        emit_rec(job, rid, "typography", f, family=f); found += 1
    # CSS-Variablen / Tokens
    vars_ = re.findall(r"(--[\w-]+)\s*:\s*([^;}{]{1,80})", css)
    seen = set()
    for k, v in vars_:
        v = v.strip()
        if k in seen or len(seen) >= 40: continue
        if re.match(r"^(#|rgb|hsl|\d+(\.\d+)?(px|rem|em)|\"|')", v) or re.search(r"(radius|space|spacing|font|shadow|color)", k):
            seen.add(k); rec(cid, "design_tokens", f"{k}: {v}", None, sub="css_variable", url=base, norm={"name": k, "value": v}, evidence=[{"url": base, "quote": f"{k}: {v}"}], conf=0.95, status="directly_observed")
    if seen: found += len(seen)
    for kind, pat in (("border_radius", r"border-radius\s*:\s*([^;}{]{1,30})"), ("box_shadow", r"box-shadow\s*:\s*([^;}{]{3,80})")):
        c = Counter(x.strip() for x in re.findall(pat, css) if x.strip() not in ("0", "none", "inherit", "0px"))
        for v, n in c.most_common(3):
            rec(cid, "design_tokens", f"{kind}: {v}", None, sub=kind, url=base, norm={"value": v, "occurrences": n}, evidence=[{"url": base, "quote": f"{kind}: {v} x{n}"}], conf=0.8)
    if re.search(r"@keyframes|transition\s*:", css):
        n_kf = len(re.findall(r"@keyframes", css)); n_tr = len(re.findall(r"transition\s*:", css))
        rec(cid, "motion_patterns", f"{n_kf} keyframes, {n_tr} transitions in CSS", None, url=base, norm={"keyframes": n_kf, "transitions": n_tr}, evidence=[{"url": base, "quote": f"@keyframes x{n_kf}, transition x{n_tr}"}])
    return {"found": found}


def voice_agent(job, cid, url, ctx):
    texts = ctx["texts"]; ctas = [t for _, p in ctx["pages"] for t in p.ctas]
    heads = [t for _, p in ctx["pages"] for k, t in p.heads if k in ("h1", "h2")]
    body = " ".join(t for _, t in texts)
    if len(body) < 200: return {"found": 0}
    sents = sentences(body); lens = [len(s.split()) for s in sents]
    words = [w.lower() for w in re.findall(r"[A-Za-zÄÖÜäöüß']{3,}", body)]
    top = [w for w, _ in Counter(w for w in words if w not in STOP).most_common(12)]
    emoji = len(re.findall("[\U0001F300-\U0001FAFF\u2600-\u27BF]", body))
    n = max(1, len(sents)); wc = max(1, len(words))
    you = len(re.findall(r"\b(you|your|du|dein\w*|sie|ihr\w*)\b", body, re.I)); we = len(re.findall(r"\b(we|our|us|wir|unser\w*)\b", body, re.I))
    stats = {"language": ctx.get("lang"), "avg_sentence_words": round(sum(lens) / n, 1), "question_rate": round(body.count("?") / n, 3),
             "exclamation_rate": round(body.count("!") / n, 3), "emoji_count": emoji, "second_person_per_100w": round(you * 100 / wc, 2),
             "first_person_plural_per_100w": round(we * 100 / wc, 2), "top_terms": top, "sample_size_sentences": len(sents)}
    ev = [{"url": u, "quote": t[:160]} for u, t in texts[:3]]
    rid = rec(cid, "brand_voice", "Linguistic profile", None, sub="stats", norm=stats, url=ctx["base"], status="inferred", conf=0.6, evidence=ev)
    emit_rec(job, rid, "brand_voice", "Linguistic profile"); emit(job, type="voice", stats=stats)
    def rule(t, why, c=0.55):
        r = rec(cid, "writing_rules", t, why, sub="inferred", url=ctx["base"], status="inferred", conf=c, evidence=ev)
        emit_rec(job, r, "writing_rules", t)
    rule("Sentences are short (avg %s words)." % stats["avg_sentence_words"] if stats["avg_sentence_words"] < 16 else "Sentences are long-form (avg %s words)." % stats["avg_sentence_words"], "computed over %d sentences from %d pages" % (len(sents), len(ctx["pages"])))
    if you > we: rule("Addresses the reader directly (you-form dominates over we-form).", f"you={you}, we={we}")
    else: rule("Speaks mostly about itself (we-form dominates).", f"you={you}, we={we}")
    rule("Uses emoji." if emoji > 3 else "No emoji in website copy.", f"emoji count={emoji}")
    rule("Uses exclamation marks." if stats["exclamation_rate"] > .05 else "Avoids exclamation marks.", f"rate={stats['exclamation_rate']}")
    if ctas: rec(cid, "copywriting_patterns", "Common CTAs: " + ", ".join(dict.fromkeys(ctas[:6])), None, sub="cta_patterns", norm={"ctas": list(dict.fromkeys(ctas))[:10]}, url=ctx["base"], evidence=[{"url": ctx["base"], "quote": c} for c in ctas[:3]])
    if heads: rec(cid, "copywriting_patterns", "Headline sample", None, sub="headlines", norm={"headlines": heads[:10]}, url=ctx["base"], evidence=[{"url": ctx["base"], "quote": h} for h in heads[:3]])
    # Mission/Werte nur wenn explizit auf Seiten beschrieben
    for u, p in ctx["pages"]:
        for i, (k, t) in enumerate(p.heads):
            if re.search(r"mission|vision|values|werte|purpose|unsere geschichte|our story", t, re.I):
                nxt = " ".join(x for x in p.paras[:2])
                r = rec(cid, "brand_values", t, nxt[:400] or None, sub="self_reported", url=u, status="self_reported", conf=0.6, evidence=[{"url": u, "quote": t}])
                emit_rec(job, r, "brand_values", t)
    return {"found": len(sents)}


def social_agent(job, cid, url, ctx):
    found = {}
    ents = ld_entities(ctx["home"].ld)
    cand = [(l, "html_link") for p in [ctx["home"]] + [x for _, x in ctx["pages"]] for l, _ in p.links]
    for e in ents:
        sa = e.get("sameAs")
        for s in ([sa] if isinstance(sa, str) else sa or []): cand.append((s, "json_ld_sameAs"))
    for l, how in cand:
        u = urllib.parse.urljoin(ctx["base"], l); p = urllib.parse.urlparse(u)
        h = re.sub(r"^(www\.|m\.|de\.)", "", p.hostname or "")
        plat = next((v for k, v in PLATFORMS.items() if h == k or h.endswith("." + k)), None)
        if not plat or SHARE.search(p.path) or len(p.path.strip("/")) < 1: continue
        key = (plat, p.path.rstrip("/").lower())
        if key in found: continue
        found[key] = (u, how)
    n = 0
    for (plat, _), (u, how) in found.items():
        pid = f"soc:{plat}:{h256(u)[:6]}"
        walled = plat in LOGIN_WALLED
        rid = rec(cid, "social_profiles", f"{plat}: {u}", None, sub=plat, url=u, platform=plat, stype=how, norm={"platform": plat, "url": u, "content_access": "requires_login_or_api" if walled else "not_fetched"},
                  evidence=[{"url": ctx["base"], "quote": u}], status="self_reported", conf=0.85, tags=["content_not_extracted"])
        emit_rec(job, rid, "social_profiles", plat, platform=plat, url=u, access="inaccessible" if walled else "discovered")
        node(job, pid, plat, "social", url=u); link(job, cid, cid, "has_profile", pid, [{"url": ctx["base"]}]); n += 1
    return {"found": n}


def people_products_agent(job, cid, url, ctx):
    n = 0
    ents = [e for _, p in [("", ctx["home"])] + ctx["pages"] for e in ld_entities(p.ld)]
    for e in ents:
        ts = set(types(e))
        for key, rel in (("founder", "founded_by"), ("founders", "founded_by"), ("employee", "employs"), ("member", "has_member")):
            v = e.get(key)
            for x in ([v] if isinstance(v, dict) else v or []):
                nm = x.get("name") if isinstance(x, dict) else x
                if isinstance(nm, str) and nm:
                    r = rec(cid, "people", nm, (x.get("jobTitle") if isinstance(x, dict) else None), sub=rel, url=ctx["base"], status="self_reported", evidence=[{"url": ctx["base"], "quote": nm}], norm={"name": nm, "relation": rel})
                    emit_rec(job, r, "people", nm); pid = "p:" + h256(nm)[:6]; node(job, pid, nm, "person"); link(job, cid, cid, rel, pid); n += 1
        if ts & {"Product", "Service", "SoftwareApplication"} and e.get("name"):
            r = rec(cid, "products", str(e["name"]), e.get("description"), sub="json_ld", url=ctx["base"], status="self_reported", evidence=[{"url": ctx["base"], "quote": str(e["name"])}])
            emit_rec(job, r, "products", str(e["name"])); pid = "pr:" + h256(str(e["name"]))[:6]; node(job, pid, str(e["name"]), "product"); link(job, cid, cid, "offers", pid); n += 1
    for u, p in ctx["pages"]:
        if re.search(r"pricing|preis|plans", urllib.parse.urlparse(u).path, re.I):
            rec(cid, "products", "Pricing page exists", p.meta.get("description"), sub="pricing", url=u, evidence=[{"url": u, "quote": p.title[:120]}])
    return {"found": n}


def history_agent(job, cid, url, ctx):
    host = ctx["host"]
    q = "https://web.archive.org/cdx/search/cdx?" + urllib.parse.urlencode({"url": host, "output": "json", "limit": 1, "fl": "timestamp,original", "filter": "statuscode:200", "collapse": "timestamp:6"})
    try:
        if urllib.parse.urlparse(q).scheme not in ("http", "https"):
            raise ValueError("Invalid archive URL scheme")
        req = urllib.request.Request(q, headers={"User-Agent": S["UA"]})
        with urllib.request.urlopen(req, timeout=12) as r: rows = json.loads(r.read())  # nosec B310
        src(job, "history", q, "Internet Archive CDX (first snapshot)", "ok")
    except Exception as e:
        src(job, "history", q, "Internet Archive CDX (first snapshot)", "failed", detail=str(e)[:100])
        set_agent(job, cid, "history", "inaccessible", "Internet Archive nicht erreichbar: " + str(e)[:80]); return {"handled": True}
    if len(rows) > 1:
        ts = rows[1][0]; d = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
        r = rec(cid, "historical_events", f"First Internet Archive snapshot of {host}: {d}", None, sub="first_snapshot", url=f"https://web.archive.org/web/{ts}/{rows[1][1]}",
                platform="Internet Archive", stype="archive", published=d, status="verified", official="independent", evidence=[{"url": f"https://web.archive.org/web/{ts}/{rows[1][1]}", "quote": ts}], norm={"date": d})
        emit_rec(job, r, "historical_events", f"First archived snapshot {d}")
        return {"found": 1}
    set_agent(job, cid, "history", "partially_completed", "Keine Snapshots gefunden"); return {"handled": True}


def validate(job, cid):
    with db() as c:
        n = c.execute("SELECT COUNT(*) FROM records WHERE company_id=?", (cid,)).fetchone()[0]
        dup = 0  # Duplikate werden beim Einfügen per content_hash verworfen
    emit(job, type="stat", key="records_total", value=n)


# ---------- Brand-Kontext & LLM ----------
def brand_context(cid):
    with db() as c:
        rows = c.execute("SELECT category, subcategory AS sub, title, content, normalized_value, verification_status, review_status FROM records WHERE company_id=? AND review_status!='rejected'", (cid,)).fetchall()
        co = c.execute("SELECT * FROM companies WHERE id=?", (cid,)).fetchone()
    g = lambda cat: [r for r in rows if r["category"] == cat]
    nv = lambda r: json.loads(r["normalized_value"]) if r["normalized_value"] else {}
    voice = next((nv(r) for r in g("brand_voice")), {})
    return {"name": co["name"], "url": co["url"], "positioning": next((r["content"] for r in g("brand_strategy")), None),
            "colors": [nv(r)["hex"] for r in g("color_palettes")], "fonts": [r["title"] for r in g("typography")],
            "voice_stats": voice, "writing_rules": [r["title"] for r in g("writing_rules")],
            "headlines": next((nv(r).get("headlines") for r in g("copywriting_patterns") if r["sub"] == "headlines"), []),
            "ctas": next((nv(r).get("ctas") for r in g("copywriting_patterns") if r["sub"] == "cta_patterns"), [])}


_cmp = Counter()


def llm(messages):
    key = os.environ.get("LLM_API_KEY")
    if not key: return None
    base = os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    target_url = base + "/chat/completions"
    if urllib.parse.urlparse(target_url).scheme not in ("http", "https"):
        raise ValueError("LLM_BASE_URL must use http or https")
    body = json.dumps({"model": os.environ.get("LLM_MODEL", "gpt-4o-mini"), "messages": messages, "max_tokens": 400, "temperature": 0.7}).encode()
    req = urllib.request.Request(target_url, body, {"Content-Type": "application/json", "Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=40) as r: return json.loads(r.read())["choices"][0]["message"]["content"].strip()  # nosec B310



# ---------- Publish in das zentrale Brand-System (api/ im Team-Repo) ----------
def brand_payload(cid):
    """Übersetzt Brandit-Records in BrandImportRequest. Nur belegte Werte, nichts erfunden."""
    with db() as c:
        rows = c.execute("SELECT category, subcategory AS sub, title, content, normalized_value, source_url FROM records WHERE company_id=? AND review_status!='rejected'", (cid,)).fetchall()
        co = c.execute("SELECT * FROM companies WHERE id=?", (cid,)).fetchone()
    g = lambda cat: [r for r in rows if r["category"] == cat]
    nv = lambda r: json.loads(r["normalized_value"]) if r["normalized_value"] else {}
    cols = sorted((nv(r) for r in g("color_palettes")), key=lambda x: -x.get("css_occurrences", 0))
    prim = [x["hex"] for x in cols if x.get("role") == "primary"]
    has_two_recurring = sum(1 for x in cols if x.get("css_occurrences", 0) >= 2) >= 2
    other = [
        x["hex"]
        for x in cols
        if x["hex"] not in prim[:1]
        and not (has_two_recurring and x.get("css_occurrences", 0) == 1)
    ]
    pos = next((r["content"] for r in g("brand_strategy")), "") or ""
    rules = [r["title"] for r in g("writing_rules")]
    pats = {r["sub"]: nv(r) for r in g("copywriting_patterns")}
    fonts = [r["title"] for r in g("typography")]
    dims = {}
    if pos: dims["positioning"] = pos
    if rules: dims["tone_of_voice"] = " ".join(rules)
    if pats.get("headlines", {}).get("headlines"): dims["messaging_pillars"] = "; ".join(pats["headlines"]["headlines"][:5])
    vis = []
    if cols: vis.append("Colors: " + ", ".join(x["hex"] for x in cols[:5]))
    if fonts: vis.append("Fonts: " + ", ".join(fonts))
    if vis: dims["visual_social_style"] = ". ".join(vis) + "."
    logos = [{"description": "Logo (extracted from website)", "url": r["source_url"]} for r in g("logos")
             if r["source_url"] and r["source_url"].startswith(("http://", "https://")) and re.search(r"\.(png|svg|jpe?g|webp)(\?|$)", r["source_url"], re.I)]
    return {"source_url": co["url"], "name": co["name"] or urllib.parse.urlparse(co["url"]).netloc,
            "font": fonts[0] if fonts else "", "primary_color": prim[0] if prim else "",
            "secondary_color": other[0] if other else "", "story": pos, "dimensions": dims, "logos": logos}


def publish(cid):
    """POST an das zentrale Brand-API. Zugang nur über Umgebungsvariablen BRAND_API_URL und BRAND_API_TOKEN."""
    base, tok = os.environ.get("BRAND_API_URL", "").rstrip("/"), os.environ.get("BRAND_API_TOKEN", "")
    if not base or not tok: return 503, {"error": "Central Brand API not configured (set BRAND_API_URL and BRAND_API_TOKEN). Nothing was sent."}
    target_url = base + "/api/v1/admin/brand/import"
    if urllib.parse.urlparse(target_url).scheme not in ("http", "https"):
        return 400, {"error": "BRAND_API_URL must use http or https"}
    payload = brand_payload(cid)
    req = urllib.request.Request(target_url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + tok})
    try:
        with urllib.request.urlopen(req, timeout=20) as r: return 200, {"sent": payload, "central": json.loads(r.read())}  # nosec B310
    except urllib.error.HTTPError as e: return e.code, {"error": "Central API rejected the import", "detail": e.read().decode()[:400]}
    except Exception as e: return 502, {"error": "Central API unreachable: " + str(e)[:120]}


# ---------- HTTP-Routing ----------
def handle(h, method, path, body):
    """True wenn behandelt. h.reply(code, obj)"""
    if not path.startswith("/api/"): return False
    q = urllib.parse.urlparse(path); p = q.path
    jb = {}
    if body:
        try: jb = json.loads(body)
        except Exception: jb = {}
    if p == "/api/session" and method == "POST":
        return h.reply(200, {"token": new_session(), "ttl_hours": PRE_TTL // 3600}) or True
    if p == "/api/config" and method == "GET":
        return h.reply(200, {"llm": bool(os.environ.get("LLM_API_KEY")), "google": False, "apple": False, "video": os.environ.get("INTRO_VIDEO") or None}) or True
    sess = get_session(h)
    if not sess: return h.reply(401, {"error": "Keine gültige Session."}) or True
    sid = sess["id"]
    if p == "/api/session" and method == "DELETE":
        with db() as c:
            for r in c.execute("SELECT id FROM companies WHERE session_id=? AND user_id IS NULL", (sid,)).fetchall():
                for t in ("records", "edges", "agent_runs"): c.execute(f"DELETE FROM {t} WHERE company_id=?", (r["id"],))
                c.execute("DELETE FROM companies WHERE id=?", (r["id"],))
            c.execute("DELETE FROM sessions WHERE id=?", (sid,))
        return h.reply(200, {"deleted": True}) or True
    if p == "/api/session/state":
        if method == "PUT":
            s = json.dumps(jb)[:50_000]
            with db() as c: c.execute("UPDATE sessions SET state=? WHERE id=?", (s, sid))
            return h.reply(200, {"ok": True}) or True
        return h.reply(200, {"state": json.loads(sess["state"] or "{}"), "user": bool(sess["user_id"]), "expires": sess["expires"]}) or True
    if p == "/api/jobs" and method == "POST":
        if sum(1 for j in JOBS.values() if j["session"] == sid and not j["done"]) >= 1: return h.reply(429, {"error": "Es läuft bereits eine Extraktion."}) or True
        try: jid, cid = start_job(sess, jb.get("url", ""))
        except ValueError as e: return h.reply(400, {"error": str(e)}) or True
        return h.reply(200, {"job": jid, "company": cid}) or True
    m = re.match(r"^/api/jobs/([\w]+)/events$", p)
    if m and method == "GET":
        job = JOBS.get(m.group(1))
        if not job or job["session"] != sid: return h.reply(404, {"error": "unbekannt"}) or True
        after = int(urllib.parse.parse_qs(q.query).get("after", ["-1"])[0])
        deadline = now() + 25
        while now() < deadline:
            ev = job["events"][after + 1:]
            if ev or job["done"]: break
            time.sleep(.3)
        return h.reply(200, {"events": job["events"][after + 1:], "done": job["done"] and after + 1 + len(job["events"][after + 1:]) >= len(job["events"])}) or True
    if p == "/api/signup" or p == "/api/login":
        email = (jb.get("email") or "").strip().lower(); pw = jb.get("password") or ""
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email) or len(pw) < 8: return h.reply(400, {"error": "Gültige E-Mail und Passwort (min. 8 Zeichen) nötig."}) or True
        if not throttle(email + h.client_address[0]): return h.reply(429, {"error": "Zu viele Versuche."}) or True
        with db() as c:
            u = c.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
            if p == "/api/signup":
                if u: return h.reply(409, {"error": "Konto existiert bereits."}) or True
                salt = secrets.token_hex(16); uidv = uid("usr")
                c.execute("INSERT INTO users VALUES(?,?,?,?,?)", (uidv, email, salt, pw_hash(pw, salt), now()))
            else:
                if not u or not hmac.compare_digest(u["pw"], pw_hash(pw, u["salt"])): return h.reply(401, {"error": "E-Mail oder Passwort falsch."}) or True
                uidv = u["id"]
            # Pre-Auth-Session übernehmen: Firmen + Zustand dem Nutzer zuordnen
            c.execute("UPDATE companies SET user_id=? WHERE session_id=?", (uidv, sid))
            c.execute("UPDATE sessions SET user_id=?, expires=? WHERE id=?", (uidv, now() + USER_TTL, sid))
        return h.reply(200, {"ok": True, "user": email}) or True
    if p == "/api/workspace" and method == "GET":
        if not sess["user_id"]: return h.reply(403, {"error": "Anmeldung nötig."}) or True
        with db() as c:
            cos = [dict(r) for r in c.execute("SELECT id,name,url,created FROM companies WHERE user_id=? ORDER BY created DESC", (sess["user_id"],))]
        return h.reply(200, {"companies": cos}) or True
    m = re.match(r"^/api/companies/([\w]+)/publish$", p)
    if m and method == "POST":
        co = can_access(sess, m.group(1))
        if not co: return h.reply(404, {"error": "unbekannt"}) or True
        code, out = publish(co["id"])
        return h.reply(code, out) or True
    m = re.match(r"^/api/companies/([\w]+)/(records|graph|agents|context)$", p)
    if m:
        co = can_access(sess, m.group(1))
        if not co: return h.reply(404, {"error": "unbekannt"}) or True
        cid, what = co["id"], m.group(2)
        with db() as c:
            if what == "records":
                rows = [dict(r) for r in c.execute("SELECT * FROM records WHERE company_id=? ORDER BY category, extracted_at", (cid,))]
                for r in rows:
                    for k in ("normalized_value", "evidence", "tags", "relationships", "usage_permissions"):
                        try: r[k] = json.loads(r[k]) if r[k] else None
                        except Exception: pass
                return h.reply(200, {"company": dict(co), "records": rows}) or True
            if what == "graph":
                return h.reply(200, {"edges": [dict(r) for r in c.execute("SELECT src,rel,dst FROM edges WHERE company_id=?", (cid,))]}) or True
            if what == "agents":
                return h.reply(200, {"agents": [dict(r) for r in c.execute("SELECT agent,status,detail,found FROM agent_runs WHERE company_id=?", (cid,))]}) or True
        return h.reply(200, brand_context(cid)) or True
    m = re.match(r"^/api/records/([\w]+)$", p)
    if m and method == "PATCH":
        with db() as c:
            r = c.execute("SELECT company_id FROM records WHERE record_id=?", (m.group(1),)).fetchone()
            if not r or not can_access(sess, r["company_id"]): return h.reply(404, {"error": "unbekannt"}) or True
            rs = jb.get("review_status")
            if rs not in ("approved", "rejected", "pending"): return h.reply(400, {"error": "ungültig"}) or True
            c.execute("UPDATE records SET review_status=? WHERE record_id=?", (rs, m.group(1)))
        return h.reply(200, {"ok": True}) or True
    if p == "/api/compare" and method == "POST":
        co = can_access(sess, jb.get("company", ""))
        if not co: return h.reply(404, {"error": "unbekannt"}) or True
        if not os.environ.get("LLM_API_KEY"): return h.reply(503, {"error": "not_configured"}) or True
        _cmp[sid] += 1
        if _cmp[sid] > 10: return h.reply(429, {"error": "Limit erreicht."}) or True
        task = (jb.get("task") or "Write a LinkedIn post announcing a new product.")[:300]
        ctx = brand_context(co["id"])
        sys_ctx = "You write for the company below. Use ONLY these facts; do not invent product details. Follow the voice rules.\n" + json.dumps(ctx, ensure_ascii=False)[:5000]
        try:
            a = llm([{"role": "user", "content": task}]); b = llm([{"role": "system", "content": sys_ctx}, {"role": "user", "content": task}])
        except Exception as e: return h.reply(502, {"error": "LLM-Aufruf fehlgeschlagen: " + str(e)[:100]}) or True
        return h.reply(200, {"task": task, "without": a, "with": b, "used_rules": ctx["writing_rules"], "used_colors": ctx["colors"]}) or True
    return h.reply(404, {"error": "unbekannt"}) or True
