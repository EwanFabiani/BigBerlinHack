// Unified Brand OS frontend. Plain JS, no build step.
// Talks to: Central API (same origin /api/*), Updating (/updating-api/*), Brandit (/brandit-api/*), MCP probe.
// Rule: every number and value shown comes from a backend response. Endpoints that the
// backend has not shipped yet (detected via /openapi.json) render an explicit "not available" state.
(() => {
"use strict";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const safeHref = (u) => (/^https?:\/\//i.test(String(u || "")) ? esc(u) : "#");
const HEX = /^#[0-9a-f]{3,8}$/i;
const DIMS = { positioning: "Positioning", tone_of_voice: "Tone of voice", messaging_pillars: "Messaging pillars", visual_social_style: "Visual & social style", claims_and_facts: "Claims & facts", dos_and_donts: "Dos & don'ts" };

// ---------- state ----------
const ST = { jwt: localStorage.getItem("admin_jwt"), me: null, brand: null, paths: null, schemas: {}, svc: {}, updFilter: "pending_review", crawl: null, conflicts: new Set() };
const setJwt = (t) => { ST.jwt = t; t ? localStorage.setItem("admin_jwt", t) : localStorage.removeItem("admin_jwt"); };

// ---------- http ----------
function detail(d) {
  if (!d) return "";
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map((x) => `${(x.loc || []).filter((y) => y !== "body").join(".")}: ${String(x.msg || "").replace(/^Value error, /, "")}`).join(" · ");
  return JSON.stringify(d);
}
async function http(method, url, { body, token, headers = {}, raw } = {}) {
  const h = { ...headers };
  if (body !== undefined && !raw) h["Content-Type"] = "application/json";
  if (token) h.Authorization = `Bearer ${token}`;
  let res;
  try { res = await fetch(url, { method, headers: h, body: body === undefined ? undefined : raw ? body : JSON.stringify(body) }); }
  catch { const e = new Error("Network error"); e.status = 0; throw e; }
  const text = await res.text();
  let data = null; try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) {
    const e = new Error(detail(data?.detail) || data?.error || `${res.status} ${res.statusText}`);
    e.status = res.status; e.data = data; throw e;
  }
  return data;
}
const central = (m, p, o = {}) => http(m, p, { token: ST.jwt, ...o });
const updating = (m, p, o = {}) => http(m, "/updating-api" + p, o);
let BT = localStorage.getItem("bt_unified");
async function brandit(m, p, o = {}) {
  const go = () => http(m, "/brandit-api" + p, { ...o, headers: { "X-Session": BT || "" } });
  if (!BT) await newBranditSession();
  try { return await go(); }
  catch (e) { if (e.status === 401) { await newBranditSession(); return go(); } throw e; }
}
async function newBranditSession() { const d = await http("POST", "/brandit-api/session"); BT = d.token; localStorage.setItem("bt_unified", BT); }

// ---------- ui helpers ----------
function toast(msg, kind = "") {
  const el = document.createElement("div"); el.className = `toast ${kind}`; el.textContent = msg;
  el.setAttribute("role", kind === "error" ? "alert" : "status");
  $("#toasts").appendChild(el); setTimeout(() => el.remove(), kind === "error" ? 6000 : 3000);
}
async function busy(btn, fn) {
  if (!btn) return fn();
  const t = btn.textContent; btn.disabled = true; btn.textContent = "…";
  try { return await fn(); } finally { btn.disabled = false; btn.textContent = t; }
}
const fmt = (d) => { if (!d) return "—"; const s = (Date.now() - new Date(d)) / 1000; if (s < 60) return "just now"; if (s < 3600) return `${Math.floor(s / 60)} min ago`; if (s < 86400) return `${Math.floor(s / 3600)} h ago`; return new Date(d).toLocaleDateString(); };
const na = (what, hint = "") => `<div class="na"><b>Not available yet</b><span>${esc(what)} is in the contract (STRATEGY.md) but the backend does not expose it yet.${hint ? " " + esc(hint) : ""}</span></div>`;
const down = (svc) => `<div class="na down"><b>${esc(svc)} is not reachable</b><span>Start it on its fixed port (see System).</span></div>`;
async function copy(t) { try { await navigator.clipboard.writeText(t); toast("Copied", "ok"); } catch { toast("Copy failed. Select and copy manually.", "error"); } }

// ---------- contract detection ----------
async function loadContract() {
  try {
    const o = await http("GET", "/openapi.json");
    ST.paths = o.paths || {}; ST.schemas = o.components?.schemas || {};
  } catch { ST.paths = null; ST.schemas = {}; }
}
const has = (path, method) => !!ST.paths && !!ST.paths[path] && (!method || !!ST.paths[path][method]);
const hasPrefix = (pre) => !!ST.paths && Object.keys(ST.paths).some((p) => p.startsWith(pre));
const brandHas = (field) => !!ST.schemas.AdminBrandResponse?.properties?.[field];
const CONTRACT = [
  ["Auth: register / login / me", () => has("/api/v1/auth/register") && has("/api/v1/auth/login") && has("/api/v1/auth/me")],
  ["Auth: 2FA (TOTP)", () => hasPrefix("/api/v1/auth/2fa")],
  ["Brand: GET/PUT/PATCH", () => has("/api/v1/admin/brand", "get") && has("/api/v1/admin/brand", "patch")],
  ["Brand: dimensions + version", () => brandHas("dimensions") && brandHas("version")],
  ["Brand: brand_dna", () => brandHas("brand_dna")],
  ["Brand: exemplars", () => brandHas("exemplars")],
  ["/admin/brand/import", () => has("/api/v1/admin/brand/import")],
  ["/admin/brand/onboard", () => has("/api/v1/admin/brand/onboard")],
  ["/admin/brand/crawl", () => has("/api/v1/admin/brand/crawl")],
  ["/admin/requests/*", () => hasPrefix("/api/v1/admin/requests")],
  ["/employee/context", () => has("/api/v1/employee/context")],
  ["/employee/context?task_type&mode", () => (ST.paths?.["/api/v1/employee/context"]?.get?.parameters || []).some((p) => p.name === "task_type")],
  ["/employee/verify", () => has("/api/v1/employee/verify")],
];

// ---------- service health ----------
const SERVICES = [
  ["central", "Central Brand API", ":8000", async () => { const h = await http("GET", "/health"); return h.database === "connected" ? "db connected" : JSON.stringify(h); }],
  ["mcp", "Employee MCP", ":8001", async () => {
    const r = await fetch("/mcp-probe", { method: "GET", headers: { Accept: "text/event-stream" } });
    if (r.status === 502) throw new Error("down");
    const t = await r.text().catch(() => "");
    // Brandit's stdlib server answers 404 HTML; a FastMCP streamable-http server answers 4xx JSON/SSE.
    if (/<html|Error response/i.test(t)) throw new Error("port 8001 is held by a different server");
    return `responds (${r.status})`;
  }],
  ["updating", "Brand Updating", ":8002", async () => { const h = await updating("GET", "/health"); return `${h.mode} mode`; }],
  ["brandit", "Brandit extractor", ":8003", async () => { const c = await http("GET", "/brandit-api/config"); return c.llm ? "LLM configured" : "running"; }],
];
async function checkServices() {
  await Promise.all(SERVICES.map(async ([k, , , fn]) => {
    try { ST.svc[k] = { ok: true, note: await fn() }; } catch (e) { ST.svc[k] = { ok: false, note: e.message === "Network error" || e.status === 502 ? "unreachable" : e.message }; }
  }));
  const html = SERVICES.map(([k, n, p]) => `<span class="svc ${ST.svc[k].ok ? "up" : "dn"}" title="${esc(n + ": " + ST.svc[k].note)}"><i></i>${esc(p)}</span>`).join("");
  $("#svc-side").innerHTML = html; $("#svc-auth").innerHTML = html;
}

// ---------- auth ----------
function authTab(id) {
  $$("[data-auth-tab]").forEach((b) => b.classList.toggle("on", b.dataset.authTab === id));
  $("#f-login").classList.toggle("hidden", id !== "login");
  $("#f-register").classList.toggle("hidden", id !== "register");
}
$$("[data-auth-tab]").forEach((b) => (b.onclick = () => authTab(b.dataset.authTab)));
$("#f-login").onsubmit = (e) => { e.preventDefault(); busy(e.submitter, async () => {
  const f = Object.fromEntries(new FormData(e.target)); $("#login-err").textContent = "";
  const body = { email: f.email, password: f.password }; if (f.otp) body.otp = f.otp;
  try { const r = await http("POST", "/api/v1/auth/login", { body }); setJwt(r.access_token); boot(); }
  catch (err) {
    // A 2FA-enabled backend may ask for a code; show the field only when it does.
    if (/2fa|otp|totp/i.test(err.message)) { $("#otp-row").classList.remove("hidden"); $("#login-err").textContent = "Enter your 6-digit 2FA code."; }
    else $("#login-err").textContent = err.status === 401 ? "Wrong email or password." : err.message;
  }
}); };
$("#f-register").onsubmit = (e) => { e.preventDefault(); busy(e.submitter, async () => {
  $("#register-err").textContent = "";
  try { const r = await http("POST", "/api/v1/auth/register", { body: Object.fromEntries(new FormData(e.target)) }); setJwt(r.access_token); location.hash = "onboard"; boot(); }
  catch (err) { $("#register-err").textContent = err.message; }
}); };
$("#logout").onclick = () => { setJwt(null); location.hash = ""; boot(); };

// ---------- routing ----------
const PAGES = { onboard: renderOnboard, brand: renderBrand, updates: renderUpdates, requests: renderRequests, team: renderTeam, verify: renderVerify, system: renderSystem };
function route() {
  if (!ST.me) return;
  const page = PAGES[location.hash.slice(1)] ? location.hash.slice(1) : (ST.brand ? "brand" : "onboard");
  $$("[data-section]").forEach((s) => s.classList.toggle("hidden", s.dataset.section !== page));
  $$("#nav a").forEach((a) => a.classList.toggle("on", a.dataset.page === page));
  PAGES[page]().catch((e) => toast(e.message, "error"));
}
addEventListener("hashchange", route);

async function loadBrand() {
  try { ST.brand = await central("GET", "/api/v1/admin/brand"); }
  catch (e) { if (e.status === 404) ST.brand = null; else throw e; }
}
async function refreshCounts() {
  try { const r = await central("GET", "/api/v1/admin/requests"); const c = $("#cnt-requests"); c.textContent = r.length; c.classList.toggle("hidden", !r.length); } catch {}
  if (ST.svc.updating?.ok) try { const u = await updating("GET", "/updates?status=pending_review"); const c = $("#cnt-updates"); c.textContent = u.length; c.classList.toggle("hidden", !u.length); } catch {}
}

// ================= ONBOARDING =================
async function renderOnboard() {
  $("#brandit-pill").className = "pill " + (ST.svc.brandit?.ok ? "up" : "dn");
  const ob = has("/api/v1/admin/brand/onboard");
  $("#onboard-pill").className = "pill " + (ob ? "up" : "dn");
  $("#onboard-btn").disabled = !ob;
  if (!ob) $("#onboard-result").innerHTML = na("Interview / document onboarding (/api/v1/admin/brand/onboard)", "Upload is disabled until it ships.");
  if (!ST.svc.brandit?.ok && !has("/api/v1/admin/brand/crawl")) $("#crawl-status").innerHTML = down("Brandit (:8003)");
}
$("#f-crawl").onsubmit = (e) => { e.preventDefault(); busy(e.submitter, () => crawl(new FormData(e.target).get("url"))); };
async function crawl(url) {
  $("#crawl-result").innerHTML = "";
  const box = $("#crawl-status");
  box.innerHTML = `<div class="feed"><div class="muted small">Starting extraction for ${esc(url)}…</div></div>`;
  let job;
  try { job = await brandit("POST", "/jobs", { body: { url } }); }
  catch (e) { box.innerHTML = e.status === 502 ? down("Brandit (:8003)") : `<p class="err">${esc(e.message)}</p>`; return; }
  ST.crawl = { company: job.company, sources: 0, records: 0, failed: 0 };
  const feed = $(".feed", box), counters = document.createElement("div");
  counters.className = "counters"; box.prepend(counters);
  const paint = () => (counters.innerHTML = `<span><b>${ST.crawl.sources}</b> requests</span><span><b>${ST.crawl.failed}</b> failed</span><span><b>${ST.crawl.records}</b> records</span>`);
  paint();
  let after = -1, done = false;
  while (!done) {
    let r;
    try { r = await brandit("GET", `/jobs/${encodeURIComponent(job.job)}/events?after=${after}`); }
    catch (e) { feed.insertAdjacentHTML("afterbegin", `<div class="err">${esc(e.message)}</div>`); return; }
    for (const ev of r.events) {
      after++;
      if (ev.type === "source") { ST.crawl.sources++; if (ev.ok === false || ev.status === "failed") ST.crawl.failed++; feed.insertAdjacentHTML("afterbegin", `<div class="small"><span class="tag">${esc(ev.agent || "")}</span> ${esc(ev.purpose || "")} <span class="muted">${esc(ev.url || "")}</span></div>`); }
      if (ev.type === "record") ST.crawl.records++;
      if (ev.type === "agent" && ev.status !== "running") feed.insertAdjacentHTML("afterbegin", `<div class="small"><span class="chip ${esc(ev.status)}">${esc(ev.status)}</span> ${esc(ev.agent)} ${ev.detail ? `<span class="muted">${esc(ev.detail)}</span>` : ""}</div>`);
      if (ev.type === "done") { done = true; feed.insertAdjacentHTML("afterbegin", `<div><b>Extraction ${esc(ev.status)}</b>${ev.error ? ` <span class="err">${esc(ev.error)}</span>` : ""}</div>`); }
    }
    paint();
    if (r.done) done = true;
  }
  await showCrawlResult();
}

// Map Brandit records to the central BrandImportRequest. Only extracted values; empty stays empty.
function importPayload(recs) {
  const nv = (r) => (r.normalized_value && typeof r.normalized_value === "object" ? r.normalized_value : {});
  const live = recs.records.filter((r) => r.review_status !== "rejected");
  const g = (c) => live.filter((r) => r.category === c);
  const cols = g("color_palettes").map(nv).filter((x) => HEX.test(x.hex || "")).sort((a, b) => (b.css_occurrences || 0) - (a.css_occurrences || 0));
  const prim = cols.filter((x) => x.role === "primary").map((x) => x.hex);
  const other = cols.map((x) => x.hex).filter((h) => h !== prim[0]);
  const fonts = g("typography").map((r) => r.title);
  const pos = g("brand_strategy")[0]?.content || "";
  const rules = g("writing_rules").map((r) => r.title);
  const heads = g("copywriting_patterns").find((r) => r.subcategory === "headlines");
  const dims = {};
  if (pos) dims.positioning = pos;
  if (rules.length) dims.tone_of_voice = rules.join(" ");
  if (heads && nv(heads).headlines?.length) dims.messaging_pillars = nv(heads).headlines.slice(0, 5).join("; ");
  const vis = []; if (cols.length) vis.push("Colors: " + cols.slice(0, 5).map((x) => x.hex).join(", ")); if (fonts.length) vis.push("Fonts: " + fonts.join(", "));
  if (vis.length) dims.visual_social_style = vis.join(". ") + ".";
  const logos = g("logos").filter((r) => /^https?:\/\//.test(r.source_url || "") && /\.(png|svg|jpe?g|webp)(\?|$)/i.test(r.source_url)).map((r) => ({ description: "Logo (extracted from website)", url: r.source_url }));
  const co = recs.company || {};
  let host = ""; try { host = new URL(co.url).hostname; } catch {}
  return { source_url: co.url || "", name: co.name || host || "Untitled brand", font: fonts[0] || "", primary_color: prim[0] || "", secondary_color: other[0] || "", story: pos, dimensions: dims, logos };
}
async function showCrawlResult() {
  const recs = await brandit("GET", `/companies/${encodeURIComponent(ST.crawl.company)}/records`);
  const p = importPayload(recs);
  const sw = (h) => (h ? `<span class="sw" style="background:${esc(h)}"></span><code>${esc(h)}</code>` : `<span class="muted">not found</span>`);
  $("#crawl-result").innerHTML = `
    <h3 style="margin-top:16px">Ready to import</h3>
    <p class="muted small">${recs.records.length} records extracted. This is exactly what will be sent to the Brand Board.</p>
    <dl class="kv">
      <dt>Name</dt><dd>${esc(p.name)}</dd>
      <dt>Font</dt><dd>${p.font ? esc(p.font) : '<span class="muted">not found</span>'}</dd>
      <dt>Primary</dt><dd>${sw(p.primary_color)}</dd><dt>Secondary</dt><dd>${sw(p.secondary_color)}</dd>
      <dt>Dimensions</dt><dd>${Object.keys(p.dimensions).map((k) => `<span class="tag">${esc(DIMS[k] || k)}</span>`).join(" ") || '<span class="muted">none extracted</span>'}</dd>
      <dt>Logos</dt><dd>${p.logos.length}</dd>
    </dl>
    <div class="row"><button class="btn" id="do-import">Import into Brand Board</button><button class="btn ghost" id="do-publish" title="Brandit sends it server-side (needs BRAND_API_URL/BRAND_API_TOKEN on :8003)">Publish via Brandit</button></div>
    <details><summary class="small muted">Payload</summary><pre class="out">${esc(JSON.stringify(p, null, 2))}</pre></details>`;
  $("#do-import").onclick = (e) => busy(e.target, async () => {
    if (!p.primary_color || !p.font) {
      if (!ST.brand && !confirm("Font or primary color was not found. The backend will fill defaults (Inter / #000000) you should fix on the Brand Board. Continue?")) return;
    }
    try { ST.brand = await central("POST", "/api/v1/admin/brand/import", { body: p }); toast(`Imported. Brand version ${ST.brand.version}.`, "ok"); location.hash = "brand"; }
    catch (err) { toast(err.message, "error"); }
  });
  $("#do-publish").onclick = (e) => busy(e.target, async () => {
    try { await brandit("POST", `/companies/${encodeURIComponent(ST.crawl.company)}/publish`); toast("Published by Brandit.", "ok"); await loadBrand(); }
    catch (err) { toast(err.message, "error"); }
  });
}
$("#f-onboard").onsubmit = (e) => { e.preventDefault(); busy(e.submitter, async () => {
  const fd = new FormData(e.target); const file = fd.get("file");
  let text = String(fd.get("text") || "");
  if (file && file.size) text = await file.text();
  if (!text.trim()) return toast("Paste text or choose a file.", "error");
  let body; try { body = JSON.parse(text); } catch { body = { text }; }
  try { const r = await central("POST", "/api/v1/admin/brand/onboard", { body }); $("#onboard-result").innerHTML = `<pre class="out">${esc(JSON.stringify(r, null, 2))}</pre>`; await loadBrand(); }
  catch (err) { $("#onboard-result").innerHTML = `<p class="err">${esc(err.message)}</p>`; }
}); };

// ================= BRAND BOARD =================
const CORE = [["name", "Name"], ["font", "Font"], ["primary_color", "Primary color"], ["secondary_color", "Secondary color"], ["story", "Story"], ["target_customers", "Target customers"], ["values", "Values"]];
async function renderBrand() {
  await loadBrand();
  const b = ST.brand;
  $("#brand-empty").classList.toggle("hidden", !!b);
  $("#brand-version").textContent = b ? `v${b.version} · ${fmt(b.updated_at)}` : "no brand";
  renderBoard(b); renderDims(b); renderSigma(b); renderExemplars(b); await renderLogos();
}
function renderBoard(b) {
  if (!b) {
    $("#board").innerHTML = `<div class="ch"><h2>Set the basics</h2></div><form id="f-put">${CORE.map(([k, l]) => `<label>${l}${["story", "target_customers", "values"].includes(k) ? `<textarea name="${k}" rows="2"></textarea>` : `<input name="${k}" ${["name", "font", "primary_color", "secondary_color"].includes(k) ? "required" : ""} placeholder="${k.endsWith("color") ? "#0F172A" : ""}" />`}</label>`).join("")}<button class="btn">Create brand</button></form>`;
    $("#f-put").onsubmit = (e) => { e.preventDefault(); busy(e.submitter, async () => { try { ST.brand = await central("PUT", "/api/v1/admin/brand", { body: Object.fromEntries(new FormData(e.target)) }); toast("Brand created", "ok"); renderBrand(); } catch (err) { toast(err.message, "error"); } }); };
    return;
  }
  const font = b.font; loadFont(font);
  $("#board").innerHTML = `
    <div class="hero-prev" style="--p:${HEX.test(b.primary_color) ? b.primary_color : "#111"};--s:${HEX.test(b.secondary_color) ? b.secondary_color : "#eee"};font-family:'${esc(font)}',system-ui">
      <div class="hp-name">${esc(b.name)}</div><div class="hp-story">${esc((b.story || "").slice(0, 160))}</div>
      <div class="hp-sw"><span style="background:var(--p)"></span><span style="background:var(--s)"></span></div>
    </div>
    ${CORE.map(([k, l]) => `<div class="field" data-k="${k}"><div class="fl">${l}</div><div class="fv">${k.endsWith("color") && HEX.test(b[k]) ? `<span class="sw" style="background:${esc(b[k])}"></span>` : ""}${esc(b[k]) || '<span class="muted">empty</span>'}</div><button class="btn ghost sm" data-edit="${k}">Edit</button></div>`).join("")}`;
  $$("[data-edit]", $("#board")).forEach((btn) => (btn.onclick = () => {
    const k = btn.dataset.edit, f = btn.closest(".field"), long = ["story", "target_customers", "values"].includes(k);
    f.querySelector(".fv").innerHTML = long ? `<textarea rows="3">${esc(b[k])}</textarea>` : `<input value="${esc(b[k])}" />`;
    btn.textContent = "Save";
    btn.onclick = () => busy(btn, async () => {
      const v = f.querySelector("input,textarea").value;
      try { ST.brand = await central("PATCH", "/api/v1/admin/brand", { body: { [k]: v } }); toast("Saved", "ok"); renderBrand(); } catch (err) { toast(err.message, "error"); }
    });
  }));
}
function loadFont(font) {
  if (!font || $(`link[data-font="${CSS.escape(font)}"]`)) return;
  const l = document.createElement("link"); l.rel = "stylesheet"; l.dataset.font = font;
  l.href = `https://fonts.googleapis.com/css2?family=${encodeURIComponent(font).replace(/%20/g, "+")}:wght@400;700&display=swap`;
  document.head.appendChild(l);
}
function renderDims(b) {
  const d = b?.dimensions || {};
  if (!b) return ($("#dims").innerHTML = `<p class="muted">Create the brand first.</p>`);
  if (!brandHas("dimensions")) return ($("#dims").innerHTML = na("dimensions"));
  $("#dims").innerHTML = Object.entries(DIMS).map(([k, l]) => `
    <div class="dim" data-k="${k}"><div class="dh"><b>${l}</b><button class="btn ghost sm" data-dim="${k}">${d[k] ? "Edit" : "Add"}</button></div>
    <div class="dv">${d[k] ? esc(d[k]) : '<span class="muted">not set</span>'}</div></div>`).join("");
  $$("[data-dim]").forEach((btn) => (btn.onclick = () => {
    const k = btn.dataset.dim, box = btn.closest(".dim"), before = d[k] || "", ver = b.version;
    box.querySelector(".dv").innerHTML = `<textarea rows="3">${esc(before)}</textarea>`;
    btn.textContent = "Save";
    btn.onclick = () => busy(btn, async () => {
      const v = box.querySelector("textarea").value.trim(); if (!v) return toast("Value cannot be empty.", "error");
      try {
        const r = await central("PUT", `/api/v1/admin/brand/dimensions/${k}`, { body: { new_value: v, expected_version: ver, expected_before_value: before } });
        if (r.conflict) toast(`Not saved: someone changed the brand meanwhile (now v${r.version}). Reloaded, check and retry.`, "error");
        else toast(`Saved · v${r.version}`, "ok");
        renderBrand();
      } catch (err) { toast(err.message, "error"); }
    });
  }));
}
function renderSigma(b) {
  const dna = b?.brand_dna;
  $("#dna-pill").className = "pill " + (brandHas("brand_dna") ? "up" : "dn");
  const slider = $("#sigma");
  if (!brandHas("brand_dna") || !dna) {
    slider.disabled = true; $("#sigma-out").textContent = "—";
    $("#sigma-view").innerHTML = brandHas("brand_dna") ? `<p class="muted small">No Brand DNA computed yet. Run Onboarding.</p>` : na("brand_dna (1.0σ–2.0σ green zone)");
    return;
  }
  slider.disabled = false;
  const cur = Number(dna.sigma ?? dna.green_zone?.sigma ?? 1.5);
  slider.value = String(cur); $("#sigma-out").textContent = cur.toFixed(1) + "σ";
  const view = () => {
    $("#sigma-out").textContent = Number(slider.value).toFixed(1) + "σ";
    $("#sigma-view").innerHTML = `<pre class="out">${esc(JSON.stringify(dna, null, 2))}</pre>`;
  };
  slider.oninput = view;
  slider.onchange = async () => {
    try { ST.brand = await central("PATCH", "/api/v1/admin/brand", { body: { brand_dna: { ...dna, sigma: Number(slider.value) } } }); toast("Tolerance saved", "ok"); }
    catch (err) { toast(err.message, "error"); slider.value = String(cur); view(); }
  };
  view();
}
function renderExemplars(b) {
  $("#ex-pill").className = "pill " + (brandHas("exemplars") ? "up" : "dn");
  if (!brandHas("exemplars")) return ($("#exemplars").innerHTML = na("exemplars (good vs. anti example, max 2)"));
  const ex = Array.isArray(b?.exemplars) ? b.exemplars : [];
  $("#exemplars").innerHTML = ex.length ? ex.map((x) => `<div class="ex"><div><span class="tag ok">good</span> ${esc(x.good_example)}</div><div><span class="tag bad">anti</span> ${esc(x.anti_example)}</div><div class="muted small">${esc(x.why_it_works)}</div></div>`).join("") : `<p class="muted">No exemplars yet.</p>`;
}
async function renderLogos() {
  const logos = await central("GET", "/api/v1/admin/logos").catch(() => []);
  $("#logos").innerHTML = logos.length ? `<div class="logos">${logos.map((l) => `<figure><img src="${safeHref(l.url)}" alt="${esc(l.description)}" loading="lazy" referrerpolicy="no-referrer" /><figcaption>${esc(l.description)} <button class="link" data-del-logo="${esc(l.id)}">Remove</button></figcaption></figure>`).join("")}</div>` : `<p class="muted">No logos yet.</p>`;
  $$("[data-del-logo]").forEach((b) => (b.onclick = () => busy(b, async () => { await central("DELETE", `/api/v1/admin/logos/${b.dataset.delLogo}`); renderLogos(); })));
}
$("#f-logo").onsubmit = (e) => { e.preventDefault(); busy(e.submitter, async () => { try { await central("POST", "/api/v1/admin/logos", { body: Object.fromEntries(new FormData(e.target)) }); e.target.reset(); renderLogos(); } catch (err) { toast(err.message, "error"); } }); };

// ================= LIVE UPDATES (:8002) =================
async function renderUpdates() {
  $("#upd-pill").className = "pill " + (ST.svc.updating?.ok ? "up" : "dn");
  if (!ST.svc.updating?.ok) { $("#cycle").innerHTML = ""; $("#updates").innerHTML = down("Brand Updating (:8002)"); $("#audit").innerHTML = ""; return; }
  const [ctx, cyc, ups, audit] = await Promise.all([updating("GET", "/brand-context").catch(() => null), updating("GET", "/cycle/status"), updating("GET", `/updates?status=${ST.updFilter}`), updating("GET", "/audit")]);
  const lr = cyc.last_run;
  $("#cycle").innerHTML = `
    <span><span class="muted">Brand</span> <b>${esc(ctx?.brand_name || "—")}</b> v${esc(ctx?.version ?? "—")}</span>
    <span><span class="muted">Scheduler</span> ${cyc.scheduler_enabled ? `every ${cyc.interval_minutes} min` : "off"}</span>
    <span><span class="muted">Last run</span> ${lr ? `${fmt(lr.started_at)} · ${lr.signals_fetched} signals · ${lr.auto_applied_count} auto-applied · ${lr.pending_review_count} queued · ${lr.filtered_count} filtered` : "never"}</span>
    ${lr?.error_message ? `<span class="err">${esc(lr.error_message)}</span>` : ""}`;
  $$("#upd-filter button").forEach((b) => b.classList.toggle("on", b.dataset.f === ST.updFilter));
  $("#updates").innerHTML = ups.length ? ups.map((u) => diffCard(u, ctx)).join("") : `<div class="empty">Nothing here.</div>`;
  $$("[data-upd]").forEach((b) => (b.onclick = () => busy(b, () => updAction(b.dataset.upd, b.dataset.id, b.closest(".diff")))));
  $("#audit").innerHTML = audit.length ? `<ol class="timeline">${audit.slice(0, 30).map((a) => `<li><span class="tag">${esc(a.action.replace(/_/g, " "))}</span> ${esc(a.update_title)} <span class="muted small">· ${esc(DIMS[a.dimension] || a.dimension)} · ${esc(a.actor)} · ${fmt(a.created_at)}</span>${a.can_undo ? ` <button class="link" data-undo="${esc(a.update_id)}">Undo</button>` : ""}</li>`).join("")}</ol>` : `<p class="muted">No activity yet.</p>`;
  $$("[data-undo]").forEach((b) => (b.onclick = () => busy(b, () => updAction("undo", b.dataset.undo))));
  refreshCounts();
}
function diffCard(u, ctx) {
  const pending = u.status === "pending_review";
  // Only pending items can be stale: the brand moved past the version/value this proposal was based on.
  const live = ctx?.dimensions?.[u.dimension] ?? "";
  const drift = pending && !!ctx && (live !== u.before_value || ctx.version !== u.base_version || ST.conflicts.has(u.id));
  return `<article class="diff" data-id="${esc(u.id)}">
    <div class="badges"><span class="tag">${esc(DIMS[u.dimension] || u.dimension)}</span><span class="tag risk-${esc(u.risk_level)}">risk ${esc(u.risk_level)}</span><span class="tag ${u.is_trusted_source ? "ok" : ""}">${u.is_trusted_source ? "trusted source" : "untrusted source"}</span><span class="tag">reliability ${Math.round(u.reliability_score * 100)}%</span><span class="tag st">${esc(u.status.replace(/_/g, " "))}</span>${drift ? `<span class="tag bad" title="Proposed against v${esc(u.base_version)}, brand is now v${esc(ctx.version)}">brand changed since</span>` : ""}</div>
    <h3>${esc(u.title)}</h3><p class="muted">${esc(u.summary)}</p>
    <div class="panes"><div><div class="pl">Before</div><div class="pt">${esc(u.before_value) || '<span class="muted">empty</span>'}</div></div><div><div class="pl">After</div><div class="pt after">${esc(u.after_value)}</div></div></div>
    <details><summary class="small">Why</summary><p class="small">${esc(u.rationale)}</p><p class="small muted">${esc(u.reliability_reason)} · ${esc(u.risk_reason)}</p><p class="small">Source: ${esc(u.source_label)} · ${esc(u.author)} ${u.source_url ? `· <a href="${safeHref(u.source_url)}" target="_blank" rel="noopener noreferrer">link</a>` : ""}</p></details>
    ${pending ? `<div class="row"><button class="btn success sm" data-upd="approve" data-id="${esc(u.id)}">Approve</button><button class="btn ghost sm" data-upd="reject" data-id="${esc(u.id)}">Reject</button>${drift ? `<label class="small chk"><input type="checkbox" class="force" /> overwrite current value</label>` : ""}</div>` : ""}
  </article>`;
}
async function updAction(kind, id, card) {
  const body = {};
  if (kind === "approve" && card?.querySelector(".force")?.checked) body.force_overwrite = true;
  try { await updating("POST", `/updates/${encodeURIComponent(id)}/${kind}`, { body }); toast(kind === "undo" ? "Undone" : kind === "approve" ? "Approved" : "Rejected", "ok"); }
  catch (err) { if (err.status === 409) ST.conflicts.add(id); toast(err.status === 409 ? "Brand changed since this was proposed. Tick 'overwrite' or reject." : err.message, "error"); }
  renderUpdates();
}
$$("#upd-filter button").forEach((b) => (b.onclick = () => { ST.updFilter = b.dataset.f; renderUpdates().catch((e) => toast(e.message, "error")); }));
$("#simulate").onclick = (e) => busy(e.target, async () => {
  const preset = $("#sim-preset").value;
  try { const r = await updating("POST", "/simulator/inject", { body: { preset } }); toast(r.deduplicated ? "Signal already seen (deduplicated)." : `Signal ingested: ${r.updates.length} update(s)`, "ok"); }
  catch (err) { toast(err.status === 403 || err.status === 404 ? "Simulator is disabled on this Updating server." : err.message, "error"); }
  renderUpdates();
});
$("#run-cycle").onclick = (e) => busy(e.target, async () => { try { const r = await updating("POST", "/cycle/run", { body: {} }); toast(`Cycle ${r.status}: ${r.updates_created} updates`, "ok"); } catch (err) { toast(err.message, "error"); } renderUpdates(); });

// ================= CHANGE REQUESTS =================
async function renderRequests() {
  const rs = await central("GET", "/api/v1/admin/requests");
  const b = ST.brand; refreshCounts();
  $("#requests").innerHTML = rs.length ? rs.map((r) => `<article class="diff"><div class="badges"><span class="tag">${esc(r.label)}</span><span class="muted small">${esc(r.employee_name)} · ${fmt(r.created_at)}</span></div>
    <div class="panes"><div><div class="pl">Current</div><div class="pt">${esc(b?.[r.label] ?? b?.dimensions?.[r.label] ?? "") || '<span class="muted">empty</span>'}</div></div><div><div class="pl">Proposed</div><div class="pt after">${esc(r.new_value)}</div></div></div>
    <div class="row"><button class="btn success sm" data-req="approve" data-id="${esc(r.id)}">Approve</button><button class="btn ghost sm" data-req="reject" data-id="${esc(r.id)}">Reject</button></div></article>`).join("") : `<div class="empty">No open requests.</div>`;
  $$("[data-req]").forEach((btn) => (btn.onclick = () => busy(btn, async () => {
    try { await central("POST", `/api/v1/admin/requests/${btn.dataset.id}/${btn.dataset.req}`); toast(btn.dataset.req === "approve" ? "Approved and applied" : "Rejected", "ok"); await loadBrand(); renderRequests(); refreshCounts(); }
    catch (err) { toast(err.message, "error"); }
  })));
}

// ================= TEAM =================
async function renderTeam() {
  const es = await central("GET", "/api/v1/admin/employees");
  $("#emps").innerHTML = es.length ? `<table><thead><tr><th>Name</th><th>Token</th><th>Created</th><th>Last used</th><th></th></tr></thead><tbody>${es.map((e) => `<tr class="${e.revoked_at ? "rev" : ""}"><td>${esc(e.name)}</td><td><code>${esc(e.token_prefix)}…</code></td><td>${fmt(e.created_at)}</td><td>${fmt(e.last_used_at)}</td><td>${e.revoked_at ? "revoked" : `<button class="link" data-revoke="${esc(e.id)}">Revoke</button>`}</td></tr>`).join("")}</tbody></table>` : `<p class="muted">No tokens yet.</p>`;
  $$("[data-revoke]").forEach((b) => (b.onclick = () => busy(b, async () => { if (!confirm("Revoke this token? Their agents lose access immediately.")) return; await central("DELETE", `/api/v1/admin/employees/${b.dataset.revoke}`); renderTeam(); })));
}
$("#f-emp").onsubmit = (e) => { e.preventDefault(); busy(e.submitter, async () => {
  try {
    const r = await central("POST", "/api/v1/admin/employees", { body: Object.fromEntries(new FormData(e.target)) });
    e.target.reset();
    $("#emp-new").innerHTML = `<div class="callout"><b>Token for ${esc(r.name)}, shown once.</b> Send them the message below; it sets up their AI agent with MCP.
      <pre class="out">${esc(r.onboarding_message)}</pre><div class="row"><button class="btn sm" id="cp-msg">Copy message</button><button class="btn ghost sm" id="use-tok">Use in Verifier</button></div></div>`;
    $("#cp-msg").onclick = () => copy(r.onboarding_message);
    $("#use-tok").onclick = () => { $("#v-token").value = r.employee_token; location.hash = "verify"; };
    renderTeam();
  } catch (err) { toast(err.message, "error"); }
}); };

// ================= VERIFIER =================
async function renderVerify() {
  const hasTask = CONTRACT[11][1]();
  $("#ctx-pill").className = "pill " + (has("/api/v1/employee/context") ? "up" : "dn");
  $("#ctx-pill").textContent = hasTask ? "/employee/context?task_type&mode" : "/employee/context";
  $("#v-task").disabled = $("#v-mode").disabled = !hasTask;
  $("#v-task").title = $("#v-mode").title = hasTask ? "" : "task_type/mode not supported by the backend yet";
  const hv = has("/api/v1/employee/verify");
  $("#verify-pill").className = "pill " + (hv ? "up" : "dn");
  $("#v-run").disabled = !hv;
  if (!hv) $("#verify-out").innerHTML = na("verify_brand_output (/api/v1/employee/verify)");
}
const empToken = () => { const t = $("#v-token").value.trim(); if (!t) toast("Paste an employee token (Team → Create token).", "error"); return t; };
$("#v-ctx").onclick = (e) => busy(e.target, async () => {
  const t = empToken(); if (!t) return;
  const q = new URLSearchParams(); if (!$("#v-task").disabled) { if ($("#v-task").value) q.set("task_type", $("#v-task").value); q.set("mode", $("#v-mode").value); }
  try { const r = await http("GET", "/api/v1/employee/context" + (q.toString() ? "?" + q : ""), { token: t }); $("#ctx-out").textContent = JSON.stringify(r, null, 2); }
  catch (err) { $("#ctx-out").textContent = err.message; }
});
$("#v-run").onclick = (e) => busy(e.target, async () => {
  const t = empToken(); if (!t) return;
  const body = { output: $("#v-text").value, mode: $("#v-mode").value }; if ($("#v-task").value) body.task_type = $("#v-task").value;
  try {
    const r = await http("POST", "/api/v1/employee/verify", { token: t, body });
    const pass = r.passed ?? r.ok ?? r.pass;
    $("#verify-out").innerHTML = `${pass !== undefined ? `<div class="verdict ${pass ? "ok" : "bad"}">${pass ? "On brand" : "Needs changes"}</div>` : ""}${r.human_review_needed ? `<div class="verdict warn">Human review needed</div>` : ""}<pre class="out">${esc(JSON.stringify(r, null, 2))}</pre>`;
  } catch (err) { $("#verify-out").innerHTML = `<p class="err">${esc(err.message)}</p>`; }
});

// ================= SYSTEM =================
async function renderSystem() {
  $("#sys-svc").innerHTML = `<div class="ch"><h2>Services</h2></div><table><tbody>${SERVICES.map(([k, n, p]) => `<tr><td><span class="svc ${ST.svc[k]?.ok ? "up" : "dn"}"><i></i></span> ${esc(n)}</td><td><code>${esc(p)}</code></td><td class="muted small">${esc(ST.svc[k]?.note || "")}</td></tr>`).join("")}</tbody></table>
    <p class="muted small">MCP agent bootstrap: <a href="/skills/BRAND.md" target="_blank">/skills/BRAND.md</a> · API docs: <a href="http://localhost:8000/docs" target="_blank" rel="noopener">:8000/docs</a></p>`;
  $("#sys-contract").innerHTML = `<div class="ch"><h2>Central API contract</h2><span class="muted small">from /openapi.json</span></div>${ST.paths ? `<ul class="contract">${CONTRACT.map(([l, f]) => `<li class="${f() ? "y" : "n"}">${esc(l)}</li>`).join("")}</ul>` : down("Central API (:8000)")}`;
  const tfa = hasPrefix("/api/v1/auth/2fa");
  $("#sys-2fa").innerHTML = `<div class="ch"><h2>Two-factor authentication</h2></div>${tfa ? `<p class="small">Endpoints: ${Object.keys(ST.paths).filter((p) => p.startsWith("/api/v1/auth/2fa")).map((p) => `<code>${esc(p)}</code>`).join(" ")}</p><button class="btn ghost" id="tfa-setup">Set up 2FA</button><div id="tfa-out"></div>` : na("2FA (TOTP)", "Login already shows a code field when the backend asks for one.")}`;
  if (tfa) $("#tfa-setup").onclick = (e) => busy(e.target, async () => {
    const path = Object.keys(ST.paths).find((p) => /2fa\/(setup|enable|enroll)/.test(p) && ST.paths[p].post);
    if (!path) return toast("No 2FA setup endpoint found.", "error");
    try { const r = await central("POST", path); $("#tfa-out").innerHTML = `${r.qr_svg ? `<img alt="2FA QR code" src="data:image/svg+xml;base64,${btoa(r.qr_svg)}" width="180" />` : ""}${r.otpauth_url ? `<p class="small">Or enter in your authenticator: <code>${esc(r.secret || "")}</code></p>` : ""}<pre class="out">${esc(JSON.stringify({ ...r, secret: r.secret ? "(shown above)" : undefined }, null, 2))}</pre>`; }
    catch (err) { toast(err.message, "error"); }
  });
}
$("#sys-refresh").onclick = (e) => busy(e.target, async () => { await Promise.all([checkServices(), loadContract()]); renderSystem(); });

// ---------- boot ----------
async function boot() {
  await Promise.all([checkServices(), loadContract()]);
  ST.me = null;
  if (ST.jwt) {
    try { ST.me = await central("GET", "/api/v1/auth/me"); } catch (e) { if (e.status === 401) setJwt(null); else toast(e.message, "error"); }
  }
  $("#auth").classList.toggle("hidden", !!ST.me);
  $("#app").classList.toggle("hidden", !ST.me);
  if (!ST.me) return;
  $("#me-name").textContent = ST.me.username; $("#me-email").textContent = ST.me.email; $("#avatar").textContent = ST.me.username[0].toUpperCase();
  await loadBrand().catch(() => {});
  refreshCounts();
  route();
}
boot();
setInterval(() => { if (ST.me) { checkServices(); refreshCounts(); } }, 30000);
})();
