# brandrating

Log-scale brand strength score: ~20–100 for tiny local businesses, millions for global giants.

```
python brandrating.py <url> <brand name>
python brandrating.py stripe.com Stripe
python brandrating.py baeckerei-menrad.de "Bäckerei Menrad" --json report.json
```

Flags: `--json PATH` (full raw report), `--no-cache` (ignore 7-day API cache), `-v` (log failures).

No dependencies (Python 3.9+ stdlib). Keys go in `.env`:

```
TAVILY_API_KEY=...
GEMINI_API_KEY=...
# optional
SERPER_API_KEY=...        # real Google rank for the own-name check (otherwise Tavily order)
GEMINI_MODEL=gemini-3.5-flash
GEMINI_CONCURRENCY=2      # lower to 1 if you hit 429 rate limits
```

## How the score works

Each signal → 0..1 (log-normalized against a cap), weighted into three pillars, then
`BrandScore = 10 ** (1.3 + 5.7 * composite)` (composite 0 → 20, 1 → 10M).
Every +0.175 composite ≈ ×10.

| Pillar | Signals (source) |
|---|---|
| SEO 35% | Tranco rank (tranco-list.eu) · Wikipedia monthly views incl. redirects, en+de · category keyword visibility (Gemini makes 8 non-branded queries, Tavily searches them) · own-name rank · sitemap size |
| Social 35% | GDELT news articles 12m · Hacker News links/mentions · relevant third-party mentions (Tavily web/news/Reddit/X/LinkedIn/YouTube/Meta/TikTok) · official profiles · review sites |
| AI 30% | Gemini *without* web: unprompted category recall, factual accuracy vs grounded ground truth (judged by Gemini), name-only disambiguation, consistency over 3 samples, model's own size estimate (employees, visits) — with a fake "control" brand to catch overclaiming |

Name collisions (e.g. "Apex") are handled by having Gemini classify every third-party result as
about-this-brand or not; the relevance ratio also discounts GDELT/HN name counts.

## Calibration

Tune `SIGNAL_WEIGHTS`, `PILLAR_WEIGHTS`, `CAPS` and `SCALE_*` at the top of `brandrating.py`.
Reference runs (Nov 2026):

| Brand | Score |
|---|---|
| Bäckerei Menrad (local bakery) | 60 |
| Plausible Analytics (small SaaS) | 32,000 |
| Stripe | 660,000 |
| Nike | 780,000 |
| Apple | 1,500,000 |

If a source is down (GDELT rate-limits often), that signal shows `n/a` and the pillar re-weights
over the remaining signals instead of counting it as zero.

Cost per brand: ~25 Tavily credits, ~12 Gemini calls. Results are cached in `.cache/` for 7 days,
so re-running after tweaking weights is free.
