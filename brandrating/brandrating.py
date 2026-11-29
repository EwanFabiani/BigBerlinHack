#!/usr/bin/env python3
"""
brandrating.py - log-scale brand strength score (~20 for tiny brands ... millions for giants).

Usage:
    python brandrating.py <website-url> <brand name...> [--json out.json] [--no-cache] [-v]

Examples:
    python brandrating.py stripe.com Stripe
    python brandrating.py https://www.baeckerei-mueller.de "Bäckerei Müller"

Keys are read from .env next to this file (or the environment):
    TAVILY_API_KEY, GEMINI_API_KEY
Optional: GEMINI_MODEL (default gemini-3.5-flash)

Three pillars, each 0..1, combined and mapped exponentially:
    SEO     - own-name rank, category keyword visibility, Tranco rank, Wikipedia views, site size
    Social  - news volume (GDELT), Hacker News, third-party conversation, platform presence, reviews
    AI      - does Gemini know the brand unprompted (recall, factual accuracy, consistency)
    BrandScore = 10 ** (1.3 + 5.7 * composite)        -> 20 ... 10,000,000
Only the Python standard library is used.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import html
import json
import math
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE_DIR = HERE / ".cache"
CACHE_TTL_S = 7 * 24 * 3600
UA_BOT = "brandrating/0.1 (brand research script)"
UA_BROWSER = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")

# ----------------------------------------------------------------------------- config
# Tune these with a calibration set of brands whose "true" score you have an intuition for.
SCALE_MIN_LOG = 1.3     # 10^1.3 = 20   -> composite 0
SCALE_SPAN_LOG = 5.7    # 10^7.0 = 10M  -> composite 1

PILLAR_WEIGHTS = {"seo": 0.35, "social": 0.35, "ai": 0.30}

SIGNAL_WEIGHTS = {
    "seo": {
        "own_name_rank": 0.05,       # are you #1 for your own name (baseline, easy for unique names)
        "keyword_visibility": 0.15,  # do you show up for non-branded category queries
        "tranco": 0.40,              # global traffic popularity rank            (log-scale)
        "wikipedia_views": 0.30,     # monthly Wikipedia pageviews               (log-scale)
        "site_size": 0.10,           # pages in sitemap                          (log-scale)
    },
    "social": {
        "news_volume": 0.40,         # GDELT news articles, last 12 months       (log-scale)
        "hacker_news": 0.20,         # HN stories linking the domain / mentions  (log-scale)
        "conversation": 0.20,        # relevant third-party mentions (saturates ~70)
        "platform_presence": 0.10,   # official profiles / talk on social platforms
        "reviews": 0.10,             # trustpilot / g2 / glassdoor / kununu presence
    },
    "ai": {
        "recall": 0.20,              # brand appears when Gemini lists top companies in its category
        "knowledge": 0.20,           # accuracy of unprompted facts (penalized by control overclaim)
        "disambiguation": 0.10,      # name alone -> right company?
        "consistency": 0.05,         # stable answers across samples
        "prominence": 0.45,          # model's own size estimate: employees + web visits (log-scale)
    },
}

# Log caps: value at which a signal saturates to 1.0
CAPS = {
    "wikipedia_views": 1_000_000,   # monthly
    "site_size": 1_000_000,
    "news_volume": 200_000,         # articles / 12 months
    "hacker_news": 20_000,
    "conversation": 70,             # relevant results (bounded by search result counts)
    "ai_employees": 2_000_000,
    "ai_monthly_visits": 100_000_000_000,
}

SOCIAL_PLATFORMS = {
    "reddit": ["reddit.com"],
    "x": ["x.com", "twitter.com"],
    "linkedin": ["linkedin.com"],
    "youtube": ["youtube.com"],
    "meta_tiktok": ["instagram.com", "facebook.com", "tiktok.com"],
}
REVIEW_SITES = ["trustpilot.com", "g2.com", "glassdoor.com", "kununu.com", "capterra.com"]
WIKI_LANGS = ["en", "de"]

GEMINI_FALLBACKS = ["gemini-3.5-flash", "gemini-flash-latest", "gemini-flash-lite-latest"]
GEMINI_CONCURRENCY = int(os.environ.get("GEMINI_CONCURRENCY", "2"))
_gemini_sem = threading.Semaphore(GEMINI_CONCURRENCY)
_gdelt_lock = threading.Lock()

VERBOSE = False
USE_CACHE = True


def log(*a):
    if VERBOSE:
        print("  ·", *a, file=sys.stderr, flush=True)


# ----------------------------------------------------------------------------- env / http
def load_env():
    p = HERE / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _cache_path(key: str) -> Path:
    return CACHE_DIR / (hashlib.sha1(key.encode("utf-8")).hexdigest() + ".json")


def cached(key: str, fn):
    """Cache JSON-serializable results of fn() on disk. Failures (exceptions) are not cached."""
    if USE_CACHE:
        p = _cache_path(key)
        if p.exists() and time.time() - p.stat().st_mtime < CACHE_TTL_S:
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                pass
    val = fn()
    if USE_CACHE:
        CACHE_DIR.mkdir(exist_ok=True)
        _cache_path(key).write_text(json.dumps(val), encoding="utf-8")
    return val


def http(url, data=None, headers=None, timeout=40, retries=3, backoff=2.0, raw=False):
    hdrs = {"User-Agent": UA_BOT, "Accept-Encoding": "gzip"}
    hdrs.update(headers or {})
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=body, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                b = r.read()
                if r.headers.get("Content-Encoding") == "gzip" or b[:2] == b"\x1f\x8b":
                    b = gzip.decompress(b)
                return b if raw else b.decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                ra = e.headers.get("Retry-After") if e.headers else None
                wait = float(ra) if ra and ra.isdigit() else backoff * (2 ** attempt)
                time.sleep(min(wait, 60) + random.random())
                continue
            raise
        except Exception as e:  # timeouts, connection resets
            last = e
            time.sleep(backoff * (attempt + 1))
    raise last


def http_json(url, data=None, headers=None, **kw):
    return json.loads(http(url, data=data, headers=headers, **kw))


# ----------------------------------------------------------------------------- helpers
def norm_domain(url: str) -> str:
    if "://" not in url:
        url = "https://" + url
    host = urllib.parse.urlparse(url).netloc.lower().split(":")[0]
    return host[4:] if host.startswith("www.") else host


def host_of(url: str) -> str:
    return norm_domain(url) if url else ""


def is_own(url: str, domain: str) -> bool:
    h = host_of(url)
    return h == domain or h.endswith("." + domain)


def norm_name(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def lognorm(x: float, cap: float) -> float:
    if not x or x <= 0:
        return 0.0
    return max(0.0, min(1.0, math.log10(x + 1) / math.log10(cap + 1)))


def to_scale(c: float) -> float:
    return 10 ** (SCALE_MIN_LOG + SCALE_SPAN_LOG * max(0.0, min(1.0, c)))


def sig_round(x: float, digits=2) -> int:
    if x <= 0:
        return 0
    p = digits - int(math.floor(math.log10(x))) - 1
    return int(round(x, p)) if p < 0 else int(round(x))


def extract_json(text: str):
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    for open_c, close_c in (("{", "}"), ("[", "]")):
        i, j = text.find(open_c), text.rfind(close_c)
        if i != -1 and j > i:
            try:
                return json.loads(text[i:j + 1])
            except Exception:
                continue
    return None


def safe(fn, default, label):
    try:
        return fn()
    except Exception as e:
        log(f"{label} failed: {type(e).__name__}: {e}")
        return default


# ----------------------------------------------------------------------------- APIs
def tavily(query, max_results=10, **params):
    payload = {"query": query, "max_results": max_results, "search_depth": "basic", **params}
    key = "tavily:" + json.dumps(payload, sort_keys=True)

    def go():
        r = http_json("https://api.tavily.com/search", data=payload,
                      headers={"Authorization": "Bearer " + os.environ["TAVILY_API_KEY"]}, timeout=60)
        return [{"url": x.get("url", ""), "title": x.get("title", ""),
                 "content": (x.get("content") or "")[:400],
                 "published_date": x.get("published_date")} for x in r.get("results", [])]
    return cached(key, go)


def own_name_search(name):
    """Results for the bare brand name. Uses real Google SERP via Serper if SERPER_API_KEY is set."""
    if os.environ.get("SERPER_API_KEY"):
        def go():
            r = http_json("https://google.serper.dev/search", data={"q": name, "num": 20},
                          headers={"X-API-KEY": os.environ["SERPER_API_KEY"]}, timeout=30)
            return [{"url": x.get("link", ""), "title": x.get("title", ""), "content": x.get("snippet", "")}
                    for x in r.get("organic", [])]
        return {"source": "google (serper)", "results": cached("serper:" + name, go)}
    return {"source": "tavily", "results": tavily(name, max_results=20)}


def tavily_extract(url):
    def go():
        r = http_json("https://api.tavily.com/extract", data={"urls": [url]},
                      headers={"Authorization": "Bearer " + os.environ["TAVILY_API_KEY"]}, timeout=60)
        res = r.get("results") or []
        return (res[0].get("raw_content") or "")[:6000] if res else ""
    return cached("tavily_extract:" + url, go)


def gemini(prompt, *, json_mode=True, temperature=0.2, grounded=False, cache_tag=""):
    model_pref = os.environ.get("GEMINI_MODEL")
    models = ([model_pref] if model_pref else []) + [m for m in GEMINI_FALLBACKS if m != model_pref]
    gen = {"temperature": temperature}
    if json_mode and not grounded:
        gen["responseMimeType"] = "application/json"
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": gen}
    if grounded:
        body["tools"] = [{"google_search": {}}]
    key = "gemini:" + cache_tag + json.dumps(body, sort_keys=True)

    def go():
        last = None
        for m in models:
            try:
                with _gemini_sem:
                    r = http_json(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                                  data=body, headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
                                  timeout=150, retries=5, backoff=5)
                parts = r["candidates"][0]["content"].get("parts", [])
                text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                return {"text": text, "model": r.get("modelVersion", m)}
            except Exception as e:
                last = e
                log(f"gemini model {m} failed: {e}")
        raise last
    out = cached(key, go)
    if not json_mode:
        return out["text"]
    val = extract_json(out["text"])
    if isinstance(val, list):  # models sometimes wrap the object in a list
        val = next((v for v in val if isinstance(v, dict)), {})
    return val if isinstance(val, dict) else {}


# ----------------------------------------------------------------------------- collectors: SEO
def fetch_homepage(url):
    def go():
        try:
            raw = http(url, headers={"User-Agent": UA_BROWSER, "Accept": "text/html"}, timeout=25, retries=2)
            title = re.search(r"<title[^>]*>(.*?)</title>", raw, re.S | re.I)
            desc = re.search(r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']*)', raw, re.I)
            body = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
            text = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))).strip()
            return {"title": html.unescape(title.group(1).strip()) if title else "",
                    "description": html.unescape(desc.group(1)) if desc else "",
                    "text": text[:5000], "via": "direct"}
        except Exception as e:
            log(f"homepage direct fetch failed ({e}); trying Tavily extract")
            return {"title": "", "description": "", "text": tavily_extract(url), "via": "tavily"}
    return cached("homepage:" + url, go)


def sitemap_size(domain):
    def count_locs(xml):
        return len(re.findall(r"<loc>", xml, re.I)), re.findall(r"<sitemap>\s*<loc>\s*([^<\s]+)", xml, re.I)

    def go():
        base = f"https://{domain}"
        candidates = []
        try:
            robots = http(base + "/robots.txt", headers={"User-Agent": UA_BROWSER}, timeout=15, retries=1)
            candidates += re.findall(r"(?im)^\s*sitemap:\s*(\S+)", robots)
        except Exception:
            pass
        candidates += [base + "/sitemap.xml", base + "/sitemap_index.xml", f"https://www.{domain}/sitemap.xml"]
        seen, total = set(), 0
        for sm in candidates:
            if sm in seen:
                continue
            seen.add(sm)
            try:
                xml = http(sm, headers={"User-Agent": UA_BROWSER}, timeout=20, retries=1, raw=True).decode("utf-8", "replace")
            except Exception:
                continue
            n, children = count_locs(xml)
            if not children:
                total += n
                continue
            sample = children[:15]
            sub = []
            for c in sample:
                try:
                    cx = http(c, headers={"User-Agent": UA_BROWSER}, timeout=20, retries=1, raw=True).decode("utf-8", "replace")
                    sub.append(count_locs(cx)[0])
                except Exception:
                    pass
            if sub:
                total += int(sum(sub) / len(sub) * len(children))  # extrapolate over the index
            if total:
                break
        return total
    return cached("sitemap:" + domain, go)


def tranco_rank(domain):
    def go():
        r = http_json(f"https://tranco-list.eu/api/ranks/domain/{domain}", timeout=20)
        ranks = [x["rank"] for x in r.get("ranks", []) if x.get("rank")]
        return min(ranks[:7]) if ranks else None
    return cached("tranco:" + domain, go)


def _views_incl_redirects(api, title):
    """30-day views of an article plus all redirects to it (catches renamed articles and aliases)."""
    q = urllib.parse.urlencode({"action": "query", "titles": title, "prop": "redirects", "rdlimit": "max", "format": "json"})
    page = next(iter(http_json(f"{api}?{q}", timeout=20)["query"]["pages"].values()))
    titles = [title] + [r["title"] for r in page.get("redirects", [])]
    total = 0
    for i in range(0, len(titles), 50):
        params = {"action": "query", "titles": "|".join(titles[i:i + 50]),
                  "prop": "pageviews", "pvipdays": 30, "format": "json"}
        views: dict = {}
        for _ in range(20):  # pageviews are paged via "continue"
            r = http_json(f"{api}?{urllib.parse.urlencode(params)}", timeout=20)
            for pg in r["query"]["pages"].values():
                pv = pg.get("pageviews")
                if pv:
                    views[pg["title"]] = sum(v or 0 for v in pv.values())
            if "continue" not in r:
                break
            params.update(r["continue"])
        total += sum(views.values())
    return total


def wikipedia_views(name, domain):
    """Find a Wikipedia article (en/de) that links the brand's domain; return monthly views."""
    def go():
        found = []
        for lang in WIKI_LANGS:
            api = f"https://{lang}.wikipedia.org/w/api.php"
            q = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": name,
                                        "srlimit": 5, "format": "json"})
            try:
                hits = http_json(f"{api}?{q}", timeout=20)["query"]["search"]
            except Exception:
                continue
            for h in hits:
                title = h["title"]
                q2 = urllib.parse.urlencode({"action": "query", "titles": title, "prop": "extlinks|pageviews",
                                             "ellimit": "max", "pvipdays": 30, "format": "json", "redirects": 1})
                try:
                    page = next(iter(http_json(f"{api}?{q2}", timeout=20)["query"]["pages"].values()))
                except Exception:
                    continue
                links = [list(l.values())[0] for l in page.get("extlinks", [])]
                if any(is_own(l, domain) for l in links):
                    found.append({"lang": lang, "title": page.get("title", title),
                                  "monthly_views": _views_incl_redirects(api, page.get("title", title))})
                    break
        return found
    return cached("wiki:" + name + "|" + domain, go)


# ----------------------------------------------------------------------------- collectors: social
def gdelt_volume(name):
    def go():
        if len(name) < 3:
            return None  # GDELT rejects very short terms
        term = f'"{name}"' if " " in name.strip() else name  # quoted phrases must be multi-word
        q = urllib.parse.urlencode({"query": term, "mode": "timelinevolraw",
                                    "timespan": "12m", "format": "json"})
        with _gdelt_lock:  # GDELT allows ~1 request / 5s
            txt = http(f"https://api.gdeltproject.org/api/v2/doc/doc?{q}", timeout=40, retries=4, backoff=8)
        data = extract_json(txt)
        if not isinstance(data, dict):
            log(f"GDELT said: {txt[:120]}")
            return None
        series = (data.get("timeline") or [{}])[0].get("data", [])
        return int(sum(d.get("value", 0) for d in series))
    return cached("gdelt:" + name, go)


def hacker_news(name, domain):
    def go():
        base = "https://hn.algolia.com/api/v1/search?"
        url_hits = http_json(base + urllib.parse.urlencode(
            {"query": domain, "restrictSearchableAttributes": "url", "tags": "story", "hitsPerPage": 0}))["nbHits"]
        name_hits = http_json(base + urllib.parse.urlencode(
            {"query": f'"{name}"', "hitsPerPage": 0}))["nbHits"]
        return {"url_hits": url_hits, "name_hits": name_hits}
    return cached("hn:" + name + "|" + domain, go)


# ----------------------------------------------------------------------------- collectors: AI
PROBE_PROMPT = """Answer only from your own knowledge (no browsing). Tell me what you know about the \
company/brand "{name}"{site}. If you do not recognize it, say so honestly -- do not guess.
Return JSON: {{"recognized": true/false, "confidence": 0.0-1.0, "description": "...", "industry": "...",
"founded": "year or null", "headquarters": "city, country or null", "founders": ["..."],
"products": ["..."], "competitors": ["..."],
"estimated_employees": number or null, "estimated_monthly_website_visits": number or null}}
(give your best order-of-magnitude estimates for the two numbers only if you recognize the company)"""


def fake_brand(name):
    rnd = random.Random(hashlib.md5(name.encode()).hexdigest())
    syl = ["vel", "mor", "ta", "quin", "dra", "lex", "o", "ri", "zan", "tek", "nu", "sol", "ver", "ka"]
    return "".join(rnd.choice(syl) for _ in range(3)).capitalize() + " " + rnd.choice(["Labs", "Group", "GmbH", "Systems", "Co."])


def ai_probes(name, domain):
    jobs = {
        **{f"probe_{i}": (PROBE_PROMPT.format(name=name, site=f" (website: {domain})"), 0.9, f"s{i}") for i in range(3)},
        "name_only": (PROBE_PROMPT.format(name=name, site=""), 0.2, "n"),
        "control": (PROBE_PROMPT.format(name=fake_brand(name), site=""), 0.2, "c"),
    }
    with ThreadPoolExecutor(5) as ex:
        futs = {k: ex.submit(safe, lambda p=p, t=t, c=c: gemini(p, temperature=t, cache_tag=c), None, k)
                for k, (p, t, c) in jobs.items()}
        return {k: f.result() for k, f in futs.items()}


def ground_truth(name, domain, homepage):
    prompt = f"""Use Google Search to research the company/brand "{name}" with the website {domain}.
Homepage excerpt: {homepage.get('title','')} -- {homepage.get('description','')} -- {homepage.get('text','')[:1500]}
Return ONLY a JSON object: {{"description": "...", "industry": "...", "founded": "...", "headquarters": "...",
"founders": ["..."], "products": ["..."], "competitors": ["..."], "size_hint": "e.g. employees/revenue if known"}}
Use null for anything you cannot verify."""
    return gemini(prompt, grounded=True, cache_tag="truth")


def analyze_brand(name, domain, homepage):
    prompt = f"""You are a market analyst. Based on this homepage, describe the business behind "{name}" ({domain}).
Title: {homepage.get('title','')}
Meta description: {homepage.get('description','')}
Text: {homepage.get('text','')[:3500]}

Return JSON:
{{"summary": "one sentence in English on what they do",
  "category": "short market category in English, e.g. 'online payment processing' or 'artisan bakery'",
  "market": "primary geographic market, e.g. 'global', 'Germany', 'Munich'",
  "keywords": ["8 realistic NON-branded search queries a potential customer would type to find a business
               like this (do not include the brand name), in the language of the market"]}}"""
    return gemini(prompt, cache_tag="analysis") or {}


def ai_recall(name, domain, analysis):
    cat, market = analysis.get("category", ""), analysis.get("market", "global")
    if not cat:
        return {"found": False, "variants": []}
    variants = [f"globally", f"in {market}"] if market and market.lower() != "global" else ["globally"]
    out = []
    for v in variants:
        prompt = (f"From your own knowledge, list the 30 most well-known companies/brands in the category "
                  f"'{cat}' {v}, most prominent first. Return JSON: "
                  f'{{"companies": [{{"name": "...", "website": "domain or null"}}]}}')
        res = safe(lambda: gemini(prompt, temperature=0.2, cache_tag="recall"), {}, "recall") or {}
        companies = res.get("companies", []) if isinstance(res, dict) else []
        pos = None
        for i, c in enumerate(companies, 1):
            w = c.get("website") or ""
            n1, n2 = norm_name(c.get("name")), norm_name(name)
            if (w and is_own(w, domain)) or (n1 and n2 and (n1 == n2 or (len(n2) >= 4 and n2 in n1))):
                pos = i
                break
        out.append({"variant": v, "position": pos, "listed": len(companies)})
    return {"category": cat, "variants": out}


def judge_knowledge(name, domain, truth, probes, analysis):
    prompt = f"""You grade how well an AI model knows a company WITHOUT web access.
Company: "{name}" ({domain}). What it actually is: {analysis.get('summary','')}
Ground truth (from web research): {json.dumps(truth, ensure_ascii=False)[:3000]}

Model answers given the name + website (3 independent samples):
{json.dumps([probes.get(f'probe_{i}') for i in range(3)], ensure_ascii=False)[:5000]}

Model answer given ONLY the name (no website):
{json.dumps(probes.get('name_only'), ensure_ascii=False)[:1500]}

Grade strictly. "I don't know"/unrecognized answers score 0 accuracy. Generic statements that merely
restate the name or domain earn little. Wrong facts reduce the score.
Return JSON: {{"accuracy": [a1, a2, a3] (each 0-1, factual correctness and depth vs ground truth),
"consistency": 0-1 (do the 3 samples agree with each other on facts; 0 if none recognized it),
"name_only": "correct" | "partial" | "wrong_entity" | "unknown",
"notes": "one short sentence"}}"""
    return gemini(prompt, cache_tag="judge") or {}


def classify_results(name, domain, analysis, items):
    """Ask Gemini which third-party results are actually about this brand (name-collision filter)."""
    if not items:
        return {"relevant": [], "official": []}
    lines = [f"[{i}] {it['url']} | {it['title'][:100]} | {it['content'][:220]}" for i, it in enumerate(items)]
    prompt = f"""Brand: "{name}" (website {domain}). It is: {analysis.get('summary','unknown')}
Below are search results. Decide which are genuinely ABOUT or MENTIONING this specific brand
(not a different entity with a similar name, not unrelated pages).
Also mark which results are the brand's OWN official profile/account pages (e.g. its LinkedIn company page,
its X account, its YouTube channel).
{chr(10).join(lines)}
Return JSON: {{"relevant": [indices], "official": [indices]}}"""
    res = gemini(prompt, cache_tag="classify") or {}
    return {"relevant": [i for i in res.get("relevant", []) if isinstance(i, int) and 0 <= i < len(items)],
            "official": [i for i in res.get("official", []) if isinstance(i, int) and 0 <= i < len(items)]}


# ----------------------------------------------------------------------------- orchestration
def rate(url: str, name: str):
    if not url.startswith("http"):
        url = "https://" + url
    domain = norm_domain(url)
    raw: dict = {"input": {"url": url, "domain": domain, "name": name}}
    ex = ThreadPoolExecutor(12)

    # ---- phase 1: independent collectors
    step("collecting web, social and AI signals")
    f = {
        "homepage": ex.submit(fetch_homepage, url),
        "sitemap": ex.submit(safe, lambda: sitemap_size(domain), 0, "sitemap"),
        "tranco": ex.submit(safe, lambda: tranco_rank(domain), None, "tranco"),
        "wiki": ex.submit(safe, lambda: wikipedia_views(name, domain), [], "wikipedia"),
        "gdelt": ex.submit(safe, lambda: gdelt_volume(name), None, "gdelt"),
        "hn": ex.submit(safe, lambda: hacker_news(name, domain), {"url_hits": 0, "name_hits": 0}, "hn"),
        "own_search": ex.submit(safe, lambda: own_name_search(name), {"source": "none", "results": []}, "own-name search"),
        "mentions": ex.submit(safe, lambda: tavily(f'"{name}"', max_results=20, exclude_domains=[domain]), [], "tavily mentions"),
        "news": ex.submit(safe, lambda: tavily(f'"{name}"', max_results=15, topic="news", time_range="year"), [], "tavily news"),
        "reviews": ex.submit(safe, lambda: tavily(f'"{name}" reviews', max_results=10, include_domains=REVIEW_SITES), [], "tavily reviews"),
        "probes": ex.submit(ai_probes, name, domain),
    }
    for plat, doms in SOCIAL_PLATFORMS.items():
        f["social_" + plat] = ex.submit(safe, lambda d=doms: tavily(f'"{name}"', max_results=10, include_domains=d), [], "tavily " + plat)

    homepage = f["homepage"].result()
    step("analysing business category")
    f["truth"] = ex.submit(safe, lambda: ground_truth(name, domain, homepage), {}, "ground truth")
    analysis = safe(lambda: analyze_brand(name, domain, homepage), {}, "analysis")
    raw["analysis"] = analysis

    # ---- phase 2: things that need the category
    step("checking keyword visibility & AI recall")
    kw_list = [k for k in (analysis.get("keywords") or []) if isinstance(k, str)][:8]
    kw_futs = [(k, ex.submit(safe, lambda q=k: tavily(q, max_results=10), [], "tavily kw")) for k in kw_list]
    recall_f = ex.submit(ai_recall, name, domain, analysis)

    # ---- gather
    R = {k: v.result() for k, v in f.items() if k not in ("homepage", "truth")}
    truth = f["truth"].result() or {}
    if not truth:  # grounded search unavailable -> use search snippets as ground truth
        truth = {"search_snippets": [f"{r['title']}: {r['content'][:300]}" for r in
                                     (R["own_search"]["results"][:8] + R["news"][:4])]}
    keyword_hits = []
    for k, fut in kw_futs:
        res = fut.result()
        pos = next((i for i, r in enumerate(res, 1) if is_own(r["url"], domain)), None)
        keyword_hits.append({"query": k, "position": pos})
    recall = recall_f.result()

    # ---- phase 3: relevance filtering & judging
    step("filtering name collisions & grading AI knowledge")
    third_party = []
    buckets = {"mentions": R["mentions"], "news": R["news"], "reviews": R["reviews"],
               **{p: R["social_" + p] for p in SOCIAL_PLATFORMS}}
    seen = set()
    for bucket, results in buckets.items():
        for r in results:
            if r["url"] in seen or is_own(r["url"], domain):
                continue
            seen.add(r["url"])
            third_party.append({**r, "bucket": bucket})
    cls_f = ex.submit(safe, lambda: classify_results(name, domain, analysis, third_party),
                      {"relevant": [], "official": []}, "classify")
    judge_f = ex.submit(safe, lambda: judge_knowledge(name, domain, truth, R["probes"], analysis), {}, "judge")
    cls, judge = cls_f.result(), judge_f.result()
    ex.shutdown()

    relevant = [third_party[i] for i in cls["relevant"]]
    official = [third_party[i] for i in cls["official"]]

    # ============================================================== scoring
    # --- SEO
    own_pos = next((i for i, r in enumerate(R["own_search"]["results"], 1) if is_own(r["url"], domain)), None)
    if R["own_search"]["source"].startswith("google"):
        own_rank_score = 0.0 if own_pos is None else (1.0 if own_pos == 1 else 0.7 if own_pos <= 3 else 0.4 if own_pos <= 10 else 0.15)
    else:  # Tavily ranks by relevance, not like Google -> softer curve
        own_rank_score = 0.0 if own_pos is None else (1.0 if own_pos <= 3 else 0.8 if own_pos <= 10 else 0.6)
    kw_score = (sum((11 - h["position"]) / 10 for h in keyword_hits if h["position"]) / len(keyword_hits)) if keyword_hits else 0.0
    tr = R["tranco"]
    tranco_score = 0.0 if not tr else max(0.0, min(1.0, 0.1 + 0.9 * (6 - math.log10(tr)) / 5))
    wiki_views = sum(w["monthly_views"] for w in R["wiki"])
    wiki_score = lognorm(wiki_views, CAPS["wikipedia_views"]) if R["wiki"] else 0.0
    site_score = lognorm(R["sitemap"], CAPS["site_size"])
    seo = {"own_name_rank": own_rank_score, "keyword_visibility": kw_score, "tranco": tranco_score,
           "wikipedia_views": wiki_score, "site_size": site_score}

    # --- Social
    general = [r for r in third_party if r["bucket"] in ("mentions", "news")]
    rel_general = [r for r in relevant if r["bucket"] in ("mentions", "news")]
    rel_ratio = (len(rel_general) / len(general)) if general else 0.5
    news_raw = R["gdelt"]
    news_adj = (news_raw or 0) * rel_ratio
    hn = R["hn"]
    hn_adj = max(hn["url_hits"], hn["name_hits"] * rel_ratio)
    platforms_with_official = {r["bucket"] for r in official if r["bucket"] in SOCIAL_PLATFORMS}
    platforms_with_talk = {r["bucket"] for r in relevant if r["bucket"] in SOCIAL_PLATFORMS}
    review_hits = [r for r in relevant if r["bucket"] == "reviews"]
    social = {
        "news_volume": None if news_raw is None else lognorm(news_adj, CAPS["news_volume"]),  # None = GDELT down
        "hacker_news": lognorm(hn_adj, CAPS["hacker_news"]),
        "conversation": lognorm(len(relevant), CAPS["conversation"]),
        "platform_presence": (len(platforms_with_official) + len(platforms_with_talk)) / (2 * len(SOCIAL_PLATFORMS)),
        "reviews": min(1.0, len(review_hits) / 6),
    }

    # --- AI
    positions = [v["position"] for v in recall.get("variants", []) if v.get("position")]
    best = min(positions) if positions else None
    recall_score = 0.0 if best is None else max(0.4, 1.0 - (best - 1) * 0.02)
    acc = [a for a in (judge.get("accuracy") or []) if isinstance(a, (int, float))]
    accuracy = sum(acc) / len(acc) if acc else 0.0
    ctrl = R["probes"].get("control") or {}
    overclaim = float(ctrl.get("confidence") or 0) if ctrl.get("recognized") else 0.0
    knowledge_score = max(0.0, accuracy * (1 - 0.5 * overclaim))
    disamb = {"correct": 1.0, "partial": 0.5}.get(judge.get("name_only"), 0.0)
    def median_num(key):
        vals = []
        for i in range(3):
            pr = R["probes"].get(f"probe_{i}") or {}
            v = pr.get(key)
            if pr.get("recognized") and isinstance(v, (int, float)) and v > 0:
                vals.append(float(v))
        return sorted(vals)[len(vals) // 2] if vals else 0.0
    est_emp, est_visits = median_num("estimated_employees"), median_num("estimated_monthly_website_visits")
    trust = min(1.0, accuracy * 1.5)  # only believe size estimates when the facts were right
    prominence = trust * (0.6 * lognorm(est_emp, CAPS["ai_employees"]) + 0.4 * lognorm(est_visits, CAPS["ai_monthly_visits"]))
    ai = {"prominence": prominence, "recall": recall_score, "knowledge": knowledge_score, "disambiguation": disamb,
          "consistency": float(judge.get("consistency") or 0) if accuracy > 0 else 0.0}

    pillars = {}
    for p, sigs in (("seo", seo), ("social", social), ("ai", ai)):
        w = {k: v for k, v in SIGNAL_WEIGHTS[p].items() if sigs.get(k) is not None}  # skip unavailable
        pillars[p] = sum(sigs[k] * w[k] for k in w) / sum(w.values())
    composite = sum(pillars[p] * PILLAR_WEIGHTS[p] for p in pillars) / sum(PILLAR_WEIGHTS.values())

    raw.update({
        "seo_raw": {"own_name_position": own_pos, "own_name_source": R["own_search"]["source"], "keywords": keyword_hits, "tranco_rank": tr,
                    "wikipedia": R["wiki"], "sitemap_pages": R["sitemap"]},
        "social_raw": {"gdelt_articles_12m": news_raw, "name_relevance_ratio": round(rel_ratio, 2),
                       "hacker_news": hn, "relevant_mentions": len(relevant), "third_party_results": len(third_party),
                       "official_profiles": sorted({r["url"] for r in official}),
                       "platforms_talking": sorted(platforms_with_talk), "review_hits": len(review_hits),
                       "sample_mentions": [r["url"] for r in relevant[:12]]},
        "ai_raw": {"recall": recall, "judge": judge, "control_brand": fake_brand(name),
                   "control_overclaim": overclaim,
                   "est_employees": est_emp, "est_monthly_visits": est_visits, "ground_truth": truth},
        "signals": {"seo": seo, "social": social, "ai": ai},
        "pillars": {p: {"score01": round(v, 4), "scaled": sig_round(to_scale(v))} for p, v in pillars.items()},
        "composite": round(composite, 4),
        "brand_score": sig_round(to_scale(composite)),
        "date": date.today().isoformat(),
    })
    return raw


# ----------------------------------------------------------------------------- output
def step(msg):
    print(f"  > {msg}...", file=sys.stderr, flush=True)


def bar(x, n=12):
    k = int(round(max(0, min(1, x)) * n))
    return "█" * k + "░" * (n - k)


def fmt(n):
    return f"{n:,}"


def print_report(r):
    s, i = r["signals"], r["input"]
    sr, so, ar = r["seo_raw"], r["social_raw"], r["ai_raw"]
    a = r.get("analysis", {})
    print()
    print(f"  {i['name']}  ({i['domain']})")
    if a.get("summary"):
        print(f"  {a['summary']}  [{a.get('category','?')} · {a.get('market','?')}]")
    print()
    print(f"  BRAND SCORE  {fmt(r['brand_score'])}")
    print(f"  {'─' * 64}")
    labels = {"seo": "SEO", "social": "Social", "ai": "AI knowledge"}
    for p in ("seo", "social", "ai"):
        pp = r["pillars"][p]
        print(f"  {labels[p]:<13} {bar(pp['score01'])} {fmt(pp['scaled']):>12}")
        for k, v in s[p].items():
            print(f"      {k:<20} {bar(v, 8)} {v:.2f}" if v is not None else f"      {k:<20} {'n/a (source unavailable)'}")
    print(f"  {'─' * 64}")
    kw_found = sum(1 for k in sr["keywords"] if k["position"])
    wiki = ", ".join(f"{w['lang']}:{w['title']} ({fmt(w['monthly_views'])}/mo)" for w in sr["wikipedia"]) or "none"
    print(f"  own-name rank #{sr['own_name_position'] or '-'} ({sr['own_name_source']}) · keywords {kw_found}/{len(sr['keywords'])} · "
          f"Tranco {fmt(sr['tranco_rank']) if sr['tranco_rank'] else 'unlisted'} · sitemap {fmt(sr['sitemap_pages'])} pages")
    print(f"  Wikipedia: {wiki}")
    g = so["gdelt_articles_12m"]
    print(f"  news 12m: {fmt(g) if g is not None else 'n/a'} (relevance {so['name_relevance_ratio']}) · "
          f"HN: {so['hacker_news']['url_hits']} links / {so['hacker_news']['name_hits']} mentions · "
          f"relevant mentions {so['relevant_mentions']}/{so['third_party_results']}")
    print(f"  platforms talking: {', '.join(so['platforms_talking']) or 'none'} · official profiles: {len(so['official_profiles'])}")
    rec = "; ".join(f"{v['variant']}: {'#' + str(v['position']) if v['position'] else 'not listed'}"
                    for v in ar["recall"].get("variants", [])) or "n/a"
    print(f"  AI recall ({ar['recall'].get('category','?')}): {rec} · AI size guess: "
          f"{fmt(int(ar.get('est_employees') or 0))} employees, {fmt(int(ar.get('est_monthly_visits') or 0))} visits/mo")
    j = ar["judge"]
    if j:
        print(f"  AI judge: {j.get('notes','')}")
    print()


def main():
    global VERBOSE, USE_CACHE
    ap = argparse.ArgumentParser(description="Log-scale brand strength score")
    ap.add_argument("url", help="brand website, e.g. stripe.com")
    ap.add_argument("name", nargs="+", help="brand / company name")
    ap.add_argument("--json", metavar="PATH", help="also write the full report as JSON")
    ap.add_argument("--no-cache", action="store_true", help="ignore the 7-day API cache")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    VERBOSE, USE_CACHE = args.verbose, not args.no_cache

    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    load_env()
    missing = [k for k in ("TAVILY_API_KEY", "GEMINI_API_KEY") if not os.environ.get(k)]
    if missing:
        sys.exit(f"Missing {', '.join(missing)} (put them in {HERE / '.env'})")

    name = " ".join(args.name)
    t0 = time.time()
    report = rate(args.url, name)
    print_report(report)
    print(f"  ({time.time() - t0:.0f}s)", file=sys.stderr)
    out = args.json
    if out:
        Path(out).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"  full report -> {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
