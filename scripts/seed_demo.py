"""Seed a local demo company so the analytics dashboard has something to show.

Usage: API_BASE_URL=http://localhost:8010 python3 scripts/seed_demo.py
Creates a demo account (idempotent). Password comes from SEED_DEMO_PASSWORD (required); local dev only.
Every record is clearly demo data, written through the public API only.
"""
import json, os, urllib.request, urllib.error, uuid

BASE = os.environ.get("API_BASE_URL", "http://localhost:8000")
EMAIL = os.environ.get("SEED_DEMO_EMAIL", "demo@northwind-demo.dev")
PW = os.environ["SEED_DEMO_PASSWORD"]


def call(method, path, body=None, token=None, raw=None, headers=None):
    h = dict(headers or {})
    data = raw
    if body is not None:
        h["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    if token:
        h["Authorization"] = f"Bearer {token}"
    r = urllib.request.Request(BASE + path, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r) as resp:
            t = resp.read().decode()
            return resp.status, (json.loads(t) if t else None)
    except urllib.error.HTTPError as e:
        t = e.read().decode()
        try: return e.code, json.loads(t)
        except Exception: return e.code, t


code, r = call("POST", "/api/v1/auth/register", {"username": "northwind", "email": EMAIL, "password": PW})
if code != 201:
    code, r = call("POST", "/api/v1/auth/login", {"email": EMAIL, "password": PW})
assert code in (200, 201), r
tok = r["access_token"]

call("PUT", "/api/v1/admin/brand/profile", {
    "display_name": "Handy Performance", "brand_stage": "established", "website_url": "https://handy-performance.de",
    "primary_color": "#00753C", "secondary_color": "#00E676", "main_font": "-apple-system",
    "tagline": "Dein Handy. Dein bester Deal.",
    "ai_summary_markdown": "## Demo\nSeeded demo data styled with the handy-performance.de palette. Not real company data."}, tok)

blocks = [
    ("identity", "story", "Origin & Brand Story", "markdown", "Northwind started as a two-person studio."),
    ("identity", "values", "Core Values", "tags", ["Clarity", "Craft", "Speed"]),
    ("identity", "target_audience", "Target Audience & ICP", "text", "Mid-size B2B teams."),
    ("voice", "tone_of_voice", "Tone of Voice & Personality", "text", "Direct, warm, no hype."),
    ("typography", "main_font", "Primary Typeface", "font", "Poppins"),
    ("colors", "accent_color", "Accent / Highlight Color", "color", "#F15F9C"),
]
for cat, key, label, vt, val in blocks:
    call("POST", "/api/v1/admin/brand/blocks", {"category": cat, "key": key, "label": label, "value_type": vt, "value": val}, tok)

for kind, title, url in [("logo", "Primary wordmark", "https://northwind.test/logo.svg"),
                         ("image", "Hero photo", "https://northwind.test/hero.jpg")]:
    call("POST", "/api/v1/admin/assets/url", {"kind": kind, "title": title, "description": "demo", "url": url}, tok)

skill = open(os.path.join(os.path.dirname(__file__), "..", "skills", "brand-context-check.md"), "rb").read()
b = uuid.uuid4().hex
body = (f"--{b}\r\nContent-Disposition: form-data; name=\"folder\"\r\n\r\nskills\r\n"
        f"--{b}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"brand-context-check.md\"\r\n"
        f"Content-Type: text/markdown\r\n\r\n").encode() + skill + f"\r\n--{b}--\r\n".encode()
print("skill upload:", call("POST", "/api/v1/admin/files/upload", token=tok, raw=body,
      headers={"Content-Type": f"multipart/form-data; boundary={b}"})[0])
call("PUT", "/api/v1/admin/files/text", {"path": "guidelines/tone.md", "content": "# Tone\nShort sentences. No superlatives."}, tok)

code, emps = call("GET", "/api/v1/admin/employees", token=tok)
if not emps:
    for name in ("Mara Keller", "Jonas Weber", "Priya Nair", "Lena Fischer"):
        c, e = call("POST", "/api/v1/admin/employees", {"name": name}, tok)
        etok = e.get("token") or e.get("employee_token")
        if etok:
            call("GET", "/api/v1/employee/context", token=etok)
            if name != "Priya Nair":
                call("POST", "/api/v1/employee/requests", {"category": "voice", "key": "dos_and_donts",
                     "label": "Messaging Do's & Don'ts", "value_type": "markdown",
                     "proposed_value": f"Proposed by {name}: avoid 'synergy'.", "reason": "demo"}, etok)
print("seeded; login as", EMAIL)

# --- optional: spread demo timestamps over the last 3 weeks so the graph shows a history (local SQLite only) ---
if os.environ.get("SEED_BACKDATE_DB"):
    import sqlite3, random, datetime as dt
    random.seed(7)
    con = sqlite3.connect(os.environ["SEED_BACKDATE_DB"])
    now = dt.datetime.now(dt.timezone.utc)
    def ago(d, h=10): return (now - dt.timedelta(days=d)).replace(hour=h, minute=0, second=0, microsecond=0).strftime("%Y-%m-%d %H:%M:%S.000000")
    for i, (bid,) in enumerate(con.execute("select id from brand_blocks order by sort_order, key").fetchall()):
        con.execute("update brand_blocks set updated_at=? where id=?", (ago([24, 21, 15, 9, 4, 1][i % 6]), bid))
    for i, (aid,) in enumerate(con.execute("select id from brand_assets").fetchall()):
        con.execute("update brand_assets set created_at=? where id=?", (ago([18, 6][i % 2]), aid))
    for i, (eid,) in enumerate(con.execute("select id from employees order by name").fetchall()):
        con.execute("update employees set created_at=?, last_used_at=? where id=?", (ago(20 - i * 4), ago([0, 2, 9][i % 3], 9), eid))
    for i, (rid,) in enumerate(con.execute("select id from brand_change_requests").fetchall()):
        con.execute("update brand_change_requests set created_at=? where id=?", (ago([3, 1][i % 2], 14), rid))
    con.commit(); con.close()
    root = os.environ.get("SEED_BACKDATE_FILES")
    if root:
        for dp, _, fns in os.walk(root):
            for j, fn in enumerate(sorted(fns)):
                t = (now - dt.timedelta(days=[12, 5][j % 2])).timestamp(); os.utime(os.path.join(dp, fn), (t, t))
    print("backdated demo timestamps")
