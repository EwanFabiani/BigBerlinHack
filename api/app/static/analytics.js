// Analytics dashboard. Data: GET /api/v1/admin/analytics. Theme: brand profile colours.
const token = getToken();
if (!token) location.replace("login.html");
const $ = (id) => document.getElementById(id);
const root = $("an");
const st = { data: null, tab: "emp", q: "" };

const NS = "http://www.w3.org/2000/svg";
const hexOk = (h) => /^#[0-9a-f]{6}$/i.test(h || "");
const mix = (a, b, t) => {
  const p = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const [x, y] = [p(a), p(b)];
  return "#" + x.map((v, i) => Math.round(v + (y[i] - v) * t).toString(16).padStart(2, "0")).join("");
};
const lum = (h) => { const [r, g, b] = [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255); return .2126 * r + .7152 * g + .0722 * b; };

function applyTheme(profile) {
  let p = hexOk(profile?.primary_color) ? profile.primary_color : "#00753c";
  let s = hexOk(profile?.secondary_color) ? profile.secondary_color : "#19e783";
  if (lum(p) > lum(s)) [p, s] = [s, p];            // b1 = darker, b2 = lighter
  if (lum(p) > .45) p = mix(p, "#000000", .45);    // keep white text on the gradient card readable
  const v = root.style;
  v.setProperty("--b1", p); v.setProperty("--b2", s); v.setProperty("--bmid", mix(p, s, .22));
  v.setProperty("--ink", mix(p, "#000000", .86));
  v.setProperty("--page", mix(s, "#ffffff", .92));
  v.setProperty("--card", mix(s, "#ffffff", .96));
  v.setProperty("--tile", mix(s, "#ffffff", .8));
  if (profile?.main_font && /^[\w \-]+$/.test(profile.main_font) && profile.main_font !== "Poppins" && !/^(-apple|system)/i.test(profile.main_font)) {
    // Poppins ships with the app; other brand fonts are only used if installed on the viewer's machine.
    v.setProperty("font-family", `"${profile.main_font}", sans-serif`);
  }
}

const el = (tag, attrs = {}, parent) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
};
const kfmt = (n) => (n >= 1000 ? (n / 1000).toFixed(1).replace(/\.0$/, "") + "k" : String(n));
const dshort = (iso) => new Date(iso + "T00:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });

// Monotone cubic path (Fritsch-Carlson): smooth, never overshoots the data.
function smooth(p) {
  const n = p.length; if (n < 3) return p.map((q, i) => `${i ? "L" : "M"}${q[0]} ${q[1]}`).join("");
  const dx = [], m = [], t = new Array(n);
  for (let i = 0; i < n - 1; i++) { dx[i] = p[i + 1][0] - p[i][0]; m[i] = (p[i + 1][1] - p[i][1]) / dx[i]; }
  t[0] = m[0]; t[n - 1] = m[n - 2];
  for (let i = 1; i < n - 1; i++) t[i] = m[i - 1] * m[i] <= 0 ? 0 : (m[i - 1] + m[i]) / 2;
  for (let i = 0; i < n - 1; i++) if (m[i] === 0) t[i] = t[i + 1] = 0; else {
    const a = t[i] / m[i], b = t[i + 1] / m[i], s = a * a + b * b;
    if (s > 9) { const k = 3 / Math.sqrt(s); t[i] = k * a * m[i]; t[i + 1] = k * b * m[i]; }
  }
  let d = `M${p[0][0].toFixed(1)} ${p[0][1].toFixed(1)}`;
  for (let i = 0; i < n - 1; i++) { const h = dx[i] / 3;
    d += `C${(p[i][0] + h).toFixed(1)} ${(p[i][1] + t[i] * h).toFixed(1)} ${(p[i + 1][0] - h).toFixed(1)} ${(p[i + 1][1] - t[i + 1] * h).toFixed(1)} ${p[i + 1][0].toFixed(1)} ${p[i + 1][1].toFixed(1)}`; }
  return d;
}

/* ---- X/Y graph: x = day, y = cumulative brand-context items ---- */
function drawChart(timeline) {
  const host = $("chart");
  host.innerHTML = "";
  const W = 320, H = 150, L = 26, R = 6, T = 8, B = 20;
  const max = Math.max(4, ...timeline.map((r) => r.total));
  const yMax = Math.ceil(max / 4) * 4;
  const x = (i) => L + (i / (timeline.length - 1)) * (W - L - R);
  const y = (v) => T + (1 - v / yMax) * (H - T - B);
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", role: "img",
    "aria-label": `Brand context items over the last ${timeline.length} days, now ${timeline.at(-1).total}` });
  for (let g = 0; g <= 4; g++) {
    const v = (yMax / 4) * g;
    el("line", { class: "ax", x1: L, x2: W - R, y1: y(v), y2: y(v), "stroke-dasharray": g ? "2 3" : "0" }, svg);
    const t = el("text", { class: "tk", x: L - 5, y: y(v) + 3, "text-anchor": "end" }, svg); t.textContent = Math.round(v);
  }
  const ticks = [0, Math.floor((timeline.length - 1) / 2), timeline.length - 1];
  ticks.forEach((i, k) => {
    const t = el("text", { class: "tk", x: x(i), y: H - 5, "text-anchor": k === 0 ? "start" : k === 2 ? "end" : "middle" }, svg);
    t.textContent = dshort(timeline[i].date);
  });
  const series = [["total", "#ffffff", 2.6], ["blocks", "#bff5d7", 1.6], ["files", "#0f2a1d", 1.6]];
  for (const [k, c, w] of series) {
    const d = smooth(timeline.map((r, i) => [x(i), y(r[k])]));
    if (k === "total") el("path", { d: d + `L${x(timeline.length - 1)} ${y(0)}L${x(0)} ${y(0)}Z`, fill: "#fff", "fill-opacity": ".12" }, svg);
    el("path", { class: "ln", d, stroke: c, "stroke-width": w, "vector-effect": "non-scaling-stroke" }, svg);
  }
  const last = timeline.at(-1);
  el("circle", { cx: x(timeline.length - 1), cy: y(last.total), r: 3.4, fill: "#fff" }, svg);
  const tip = document.createElement("div"); tip.className = "tip";
  const cursor = el("line", { y1: T, y2: H - B, stroke: "#fff", "stroke-opacity": ".5", "stroke-width": 1, visibility: "hidden" }, svg);
  const hit = el("rect", { class: "hit", x: L, y: T, width: W - L - R, height: H - T - B }, svg);
  hit.addEventListener("pointermove", (e) => {
    const r = svg.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W;
    const i = Math.max(0, Math.min(timeline.length - 1, Math.round(((px - L) / (W - L - R)) * (timeline.length - 1))));
    const row = timeline[i];
    cursor.setAttribute("x1", x(i)); cursor.setAttribute("x2", x(i)); cursor.setAttribute("visibility", "visible");
    tip.textContent = `${dshort(row.date)} · ${row.total} items (${row.blocks} blocks, ${row.assets} assets, ${row.files} files)`;
    tip.style.left = `${(x(i) / W) * 100}%`; tip.style.top = `${(y(row.total) / H) * 100}%`; tip.style.opacity = 1;
  });
  hit.addEventListener("pointerleave", () => { tip.style.opacity = 0; cursor.setAttribute("visibility", "hidden"); });
  host.append(svg, tip);
}

function drawDonut(f) {
  const host = $("donut"); host.innerHTML = "";
  const parts = [[f.skills, "var(--b1)"], [f.other_markdown, "var(--b2)"], [f.non_markdown, "#cfd8d3"]];
  const total = parts.reduce((a, p) => a + p[0], 0);
  const svg = el("svg", { viewBox: "0 0 150 150", role: "img", "aria-label": `${f.skills} skills, ${f.other_markdown} other markdown, ${f.non_markdown} other files` });
  const r = 58, C = 2 * Math.PI * r;
  el("circle", { cx: 75, cy: 75, r, fill: "none", stroke: "#fff", "stroke-width": 14 }, svg);
  let off = 0;
  if (total) for (const [n, c] of parts) {
    if (!n) continue;
    const len = (n / total) * C, gap = parts.filter((p) => p[0]).length > 1 ? 6 : 0;
    el("circle", { cx: 75, cy: 75, r, fill: "none", stroke: c, "stroke-width": 14, "stroke-linecap": "round",
      "stroke-dasharray": `${Math.max(1, len - gap)} ${C}`, "stroke-dashoffset": -off }, svg);
    off += len;
  }
  const mid = document.createElement("div"); mid.className = "mid";
  mid.innerHTML = `<div><b>${f.total}</b><small>files</small></div>`;
  host.append(svg, mid);
}

function drawBars(week) {
  const host = $("bars"); host.innerHTML = "";
  const max = Math.max(1, ...week.map((w) => w.total));
  const peak = week.reduce((m, w, i) => (w.total > week[m].total ? i : m), 0);
  week.forEach((w, i) => {
    const col = document.createElement("div"); col.className = "col";
    const bar = document.createElement("div");
    bar.className = "bar" + (w.total && i === peak ? " hi" : "");
    bar.style.height = `${Math.max(8, (w.total / max) * 100)}%`;
    bar.title = `${w.weekday} ${dshort(w.date)}: ${w.blocks} blocks, ${w.assets} assets, ${w.files} files, ${w.requests} requests`;
    const d = document.createElement("span"); d.className = "d"; d.textContent = w.weekday[0];
    col.append(bar, d); host.append(col);
  });
}

const ICON_EXT = '<svg viewBox="0 0 12 12"><path d="M4.5 2H2v8h8V7.5M7 2h3v3M10 2L5.5 6.5"/></svg>';
const initials = (n) => (n || "?").split(/\s+/).map((s) => s[0]).join("").slice(0, 2);
const rel = (iso) => (iso ? fmt(iso) : "never");

function drawRows() {
  const d = st.data, q = st.q.trim().toLowerCase();
  const host = $("rows");
  let html = "";
  if (st.tab === "emp") {
    const items = d.employees.items.filter((e) => !q || e.name.toLowerCase().includes(q));
    if (!d.employees.items.length) html = `<div class="empty">No employee tokens yet. <a href="dashboard.html#employees">Create the first one</a> to see activity here.</div>`;
    else if (!items.length) html = `<div class="empty">No employee matches “${esc(st.q)}”.</div>`;
    items.sort((a, b) => (b.last_used_at || "").localeCompare(a.last_used_at || ""));
    html += items.map((e, i) => {
      const cls = e.status === "active" ? "up" : e.status === "revoked" ? "dn" : "idle";
      return `<div class="tr${i === 0 ? " hl" : ""}"><div class="th">${esc(initials(e.name))}</div>
        <div><div class="tt"><span>${esc(e.name)}</span>${ICON_EXT}</div><div class="ss">Token ${esc(e.token_prefix)}…</div></div>
        <div class="cat">Last seen ${esc(rel(e.last_used_at))}</div><div class="au" title="Pending requests">${e.pending_requests}</div>
        <div class="n">${e.pending_requests} open</div><div><span class="pill ${cls}">${esc(e.status)}</span></div><div class="more">•••</div></div>`;
    }).join("");
  } else {
    const items = d.requests.items.filter((r) => !q || (r.employee_name + r.key + r.label).toLowerCase().includes(q));
    if (!d.requests.items.length) html = `<div class="empty">No open requests. Employees propose brand changes through the API or MCP; they show up here.</div>`;
    else if (!items.length) html = `<div class="empty">No request matches “${esc(st.q)}”.</div>`;
    html += items.map((r, i) => `<div class="tr${i === 0 ? " hl" : ""}"><div class="th">${esc(initials(r.employee_name))}</div>
        <div><div class="tt"><span>${esc(r.label || r.key)}</span>${ICON_EXT}</div><div class="ss">${esc(r.employee_name)} · ${esc(rel(r.created_at))}</div></div>
        <div class="cat">${esc(r.category)}</div><div class="au">${esc(initials(r.employee_name))}</div>
        <div class="n">${esc(r.action)}</div><div><span class="pill idle">open</span></div>
        <a class="more" href="dashboard.html#requests" aria-label="Review">•••</a></div>`).join("");
  }
  host.innerHTML = html;
}

function drawSkills(f) {
  const host = $("skills");
  host.innerHTML = f.skill_items.length
    ? f.skill_items.slice(0, 4).map((s) => `<div class="sk"><span class="ic"><svg viewBox="0 0 24 24"><path d="M13 3L5 14h6l-1 7 8-11h-6z"/></svg></span><span title="${esc(s.path)}">${esc(s.title)}</span><em>${kfmt(s.size_bytes)}B</em></div>`).join("")
      + (f.skill_items.length > 4 ? `<div class="none">+ ${f.skill_items.length - 4} more in skills/</div>` : "")
    : `<div class="none">No skills yet. Upload a .md file into skills/.</div>`;
}

function render() {
  const d = st.data, c = d.context, f = d.files;
  applyTheme(d.profile);
  $("site").textContent = d.website_url ? d.website_url.replace(/^https?:\/\//, "") : d.brand_name;
  $("fav").textContent = (d.brand_name || "B")[0];
  document.title = `Analytics · ${d.brand_name}`;
  $("ctx-total").textContent = c.total;
  $("ctx-sub").textContent = `items of brand context · ${c.essentials_filled} of ${c.essentials_total} essentials filled`;
  $("l-blocks").textContent = c.blocks; $("l-assets").textContent = c.assets; $("l-files").textContent = c.files;
  drawChart(c.timeline);
  $("md-total").innerHTML = `${f.markdown}<small>markdown files</small>`;
  $("n-skills").textContent = f.skills; $("n-md").textContent = f.other_markdown;
  drawDonut(f); drawSkills(f); drawBars(c.week);
  $("ess").textContent = `${c.essentials_filled}/${c.essentials_total}`;
  const pend = d.requests.pending;
  $("m-req").textContent = kfmt(pend);
  $("m-req-bar").style.width = `${Math.min(100, pend * 10)}%`;
  $("m-emp").textContent = kfmt(d.employees.active_7d);
  $("m-emp-bar").style.width = d.employees.total ? `${(d.employees.active_7d / d.employees.total) * 100}%` : "0";
  for (const id of ["bell-n", "side-badge"]) { const b = $(id); b.textContent = pend; b.style.display = pend ? "grid" : "none"; }
  drawRows();
}

async function load() {
  try {
    const [data, bundle, me] = await Promise.all([
      api("GET", "/api/v1/admin/analytics?days=30", { token }),
      api("GET", "/api/v1/admin/brand", { token }),
      api("GET", "/api/v1/auth/me", { token }),
    ]);
    data.profile = bundle.profile;
    st.data = data;
    $("me-av").textContent = (me.username || "?").slice(0, 2);
    render();
  } catch (err) {
    if (err.status === 401) { setToken(null); location.replace("login.html"); return; }
    $("an-error").innerHTML = `<div class="an-err" role="alert">${esc(err.message)}</div>`;
  }
}

document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => {
  st.tab = b.dataset.tab;
  document.querySelectorAll(".tabs button").forEach((x) => { const on = x === b; x.classList.toggle("on", on); x.setAttribute("aria-selected", on); });
  if (st.data) drawRows();
}));
$("q").addEventListener("input", (e) => { st.q = e.target.value; if (st.data) drawRows(); });
$("bell").addEventListener("click", () => { st.tab = "req"; document.querySelector('[data-tab="req"]').click(); $("rows").scrollIntoView({ behavior: "smooth", block: "center" }); });
$("fs").addEventListener("click", () => (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen?.()));
$("logout").addEventListener("click", (e) => { e.preventDefault(); setToken(null); location.replace("index.html"); });

$("up-skill").addEventListener("click", () => $("up-input").click());
$("up-input").addEventListener("change", async (e) => {
  const files = [...e.target.files]; if (!files.length) return;
  const fd = new FormData(); fd.append("folder", "skills"); files.forEach((f) => fd.append("files", f));
  const btn = $("up-skill"); btn.disabled = true; btn.textContent = "Uploading…";
  try {
    const res = await fetch(API_BASE + "/api/v1/admin/files/upload", { method: "POST", headers: { Authorization: `Bearer ${token}` }, body: fd });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `Upload failed (${res.status})`);
    await load();
  } catch (err) { $("an-error").innerHTML = `<div class="an-err" role="alert">${esc(err.message)}</div>`; }
  btn.disabled = false; btn.textContent = "Upload skill"; e.target.value = "";
});

// knot: layered brand-coloured rings (decorative)
(() => {
  const k = $("knot");
  const defs = el("defs", {}, k);
  const g = el("linearGradient", { id: "kg", x1: 0, y1: 0, x2: 1, y2: 1 }, defs);
  el("stop", { offset: "0", "stop-color": "var(--b2)" }, g); el("stop", { offset: ".55", "stop-color": "#ffd34d" }, g); el("stop", { offset: "1", "stop-color": "var(--b1)" }, g);
  [[0, 0], [14, 4], [28, 8]].forEach(([dx], i) => el("ellipse", { cx: 36 + dx, cy: 50, rx: 22, ry: 34, fill: "none", stroke: "url(#kg)", "stroke-width": 11 - i * 2, transform: `rotate(${-24 + i * 22} ${36 + dx} 50)`, opacity: 1 - i * .12 }, k));
})();

load();
setInterval(() => { if (!document.hidden) load(); }, 30000);
