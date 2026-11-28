// Tiny API client + UI helpers shared by the landing page and dashboard.
const API_BASE = location.protocol.startsWith("http") ? "" : "http://localhost:8000";

function getToken() { try { return localStorage.getItem("admin_jwt"); } catch { return null; } }
function setToken(t) { try { t ? localStorage.setItem("admin_jwt", t) : localStorage.removeItem("admin_jwt"); } catch {} }

function formatDetail(detail) {
  if (typeof detail === "string") return detail;
  // FastAPI/Pydantic validation errors: [{loc: [...], msg: "..."}]
  if (Array.isArray(detail)) {
    return detail.map((d) => {
      const field = (d.loc || []).filter((x) => x !== "body").join(".");
      const msg = String(d.msg || "").replace(/^Value error, /, "");
      return field ? `${field}: ${msg}` : msg;
    }).join(" · ");
  }
  return JSON.stringify(detail);
}

async function api(method, path, { body, token } = {}) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (token) headers.Authorization = `Bearer ${token}`;
  let res;
  try {
    res = await fetch(API_BASE + path, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined });
  } catch {
    const err = new Error("Can't reach the server. Is the API running?");
    err.status = 0;
    throw err;
  }
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) {
    const err = new Error(data && data.detail ? formatDetail(data.detail) : `${res.status} ${res.statusText}`);
    err.status = res.status;
    throw err;
  }
  return data;
}

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function fmt(d) {
  if (!d) return "—";
  const date = new Date(d), diff = (Date.now() - date) / 1000;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
  return date.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

function toast(message, kind = "") {
  let box = document.getElementById("toasts");
  if (!box) { box = document.createElement("div"); box.id = "toasts"; document.body.appendChild(box); }
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.setAttribute("role", kind === "error" ? "alert" : "status");
  el.textContent = message;
  box.appendChild(el);
  while (box.children.length > 3) box.firstElementChild.remove();
  setTimeout(() => el.remove(), kind === "error" ? 6000 : 3200);
}

// Promise-based confirm dialog (replaces window.confirm).
function confirmDialog({ title, message, confirmText = "Confirm", danger = false }) {
  return new Promise((resolve) => {
    const bg = document.createElement("div");
    bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal" role="dialog" aria-modal="true">
      <h2>${esc(title)}</h2><p>${esc(message)}</p>
      <div class="actions">
        <button class="btn ghost" data-act="cancel">Cancel</button>
        <button class="btn ${danger ? "danger" : ""}" data-act="ok">${esc(confirmText)}</button>
      </div></div>`;
    const close = (v) => { bg.remove(); document.removeEventListener("keydown", onKey); resolve(v); };
    const onKey = (e) => { if (e.key === "Escape") close(false); };
    bg.addEventListener("click", (e) => {
      if (e.target === bg) close(false);
      const act = e.target.closest("[data-act]")?.dataset.act;
      if (act) close(act === "ok");
    });
    document.addEventListener("keydown", onKey);
    document.body.appendChild(bg);
    bg.querySelector('[data-act="ok"]').focus();
  });
}

// Disable a button while an async action runs.
async function busy(btn, fn) {
  if (!btn) return fn();
  const label = btn.innerHTML;
  btn.disabled = true;
  try { return await fn(); } finally { btn.disabled = false; btn.innerHTML = label; }
}

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); toast("Copied to clipboard", "success"); }
  catch { toast("Couldn't copy automatically. Select the text and copy it manually.", "error"); }
}
