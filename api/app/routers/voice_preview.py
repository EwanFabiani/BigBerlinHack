"""Self-contained interactive preview UI for the 5-Minute Gradium Voice Onboarding Agent."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter(tags=["Voice Preview"])

_PREVIEW_HTML = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Gradium Voice Onboarding Preview</title>
  <style>
    :root {
      --bg: #0b1020;
      --panel: #12192e;
      --panel-2: #18223d;
      --border: #263354;
      --text: #e5ecf8;
      --muted: #93a4c7;
      --accent: #38bdf8;
      --ok: #22c55e;
      --warn: #f59e0b;
      --danger: #ef4444;
      --mono: ui-monospace, "SF Mono", Menlo, Consolas, monospace;
      --sans: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", sans-serif;
    }
    * { box-sizing: border-box; }
    html, body { height: 100%; margin: 0; background: var(--bg); color: var(--text); font-family: var(--sans); }
    body { display: flex; flex-direction: column; }

    .topbar {
      display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between;
      padding: 12px 20px; background: var(--panel); border-bottom: 1px solid var(--border);
    }
    .title-group { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
    .title-group h1 { font-size: 16px; margin: 0; font-weight: 700; letter-spacing: -0.01em; }
    .pill {
      font: 12px/1.2 var(--mono); padding: 5px 10px; border-radius: 999px;
      border: 1px solid var(--border); background: var(--panel-2); color: var(--muted);
    }
    .pill.live { border-color: rgba(34, 197, 94, 0.5); color: #86efac; background: rgba(34, 197, 94, 0.12); }
    .pill.offline { border-color: rgba(245, 158, 11, 0.5); color: #fcd34d; background: rgba(245, 158, 11, 0.12); }
    .pill.timer { color: var(--text); font-weight: 700; }

    .actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    button {
      font: 600 13px/1 var(--sans); border-radius: 8px; padding: 9px 14px;
      border: 1px solid var(--border); background: var(--panel-2); color: var(--text);
      cursor: pointer; transition: opacity 0.15s, border-color 0.15s, background 0.15s;
    }
    button:hover:not(:disabled) { border-color: var(--accent); }
    button:disabled { opacity: 0.45; cursor: not-allowed; }
    button.primary { background: var(--accent); color: #08101e; border-color: var(--accent); }
    button.preend {
      background: rgba(245, 158, 11, 0.16); color: #fde68a; border-color: rgba(245, 158, 11, 0.6);
    }
    button.preend:hover:not(:disabled) {
      background: rgba(239, 68, 68, 0.22); color: #fecaca; border-color: var(--danger);
    }
    button.mic-recording {
      background: rgba(239, 68, 68, 0.22); color: #fecaca; border-color: var(--danger);
      animation: pulse 1.2s infinite;
    }
    @keyframes pulse { 0%,100% { opacity: 1; } 50% { opacity: 0.65; } }

    .shortcut-strip {
      display: flex; flex-wrap: wrap; gap: 14px; align-items: center;
      padding: 8px 20px; background: #0f162a; border-bottom: 1px solid var(--border);
      font-size: 12px; color: var(--muted);
    }
    kbd {
      font: 11px/1.2 var(--mono); background: var(--panel-2); border: 1px solid var(--border);
      border-radius: 4px; padding: 2px 6px; color: var(--text);
    }

    .layout {
      flex: 1; min-height: 0; display: grid; grid-template-columns: 1.05fr 0.95fr; gap: 14px;
      padding: 14px 20px;
    }
    @media (max-width: 1024px) { .layout { grid-template-columns: 1fr; height: auto; } }

    .col {
      display: flex; flex-direction: column; min-height: 0; gap: 12px;
      background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 14px;
    }
    .col-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
    .col-head h2 { margin: 0; font-size: 14px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); }

    .script-rail {
      max-height: 210px; overflow-y: auto; display: flex; flex-direction: column; gap: 6px;
      padding-right: 4px; border-bottom: 1px solid var(--border); padding-bottom: 10px;
    }
    .block-card {
      border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px;
      background: rgba(24, 34, 61, 0.55); font-size: 12px;
    }
    .block-card.asking { border-color: var(--accent); background: rgba(56, 189, 248, 0.1); }
    .block-card.done { border-color: rgba(34, 197, 94, 0.45); opacity: 0.88; }
    .block-card.skipped { border-color: rgba(245, 158, 11, 0.4); opacity: 0.72; }
    .block-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 4px; }
    .block-id { font: 700 11px var(--mono); color: var(--text); }
    .badge { font: 700 10px var(--mono); padding: 2px 6px; border-radius: 999px; border: 1px solid var(--border); }
    .badge.asking { color: var(--accent); border-color: var(--accent); }
    .badge.done { color: #86efac; border-color: rgba(34, 197, 94, 0.6); }
    .badge.skipped { color: #fcd34d; border-color: rgba(245, 158, 11, 0.6); }
    .badge.probe { color: #fda4af; border-color: rgba(244, 63, 94, 0.6); background: rgba(244, 63, 94, 0.12); }

    .chat-log {
      flex: 1; min-height: 180px; overflow-y: auto; display: flex; flex-direction: column; gap: 10px;
      padding: 6px 4px;
    }
    .msg {
      max-width: 92%; border-radius: 10px; padding: 10px 12px; font-size: 13px; line-height: 1.45;
      border: 1px solid var(--border);
    }
    .msg.agent { align-self: flex-start; background: var(--panel-2); }
    .msg.founder { align-self: flex-end; background: rgba(56, 189, 248, 0.12); border-color: rgba(56, 189, 248, 0.35); }
    .msg-meta {
      display: flex; gap: 8px; align-items: center; margin-bottom: 4px;
      font: 11px var(--mono); color: var(--muted);
    }
    .msg audio { margin-top: 6px; width: 100%; height: 32px; }

    .composer { display: flex; flex-direction: column; gap: 8px; border-top: 1px solid var(--border); padding-top: 10px; }
    textarea {
      width: 100%; min-height: 66px; resize: vertical; border-radius: 8px; padding: 10px;
      border: 1px solid var(--border); background: #0d1324; color: var(--text); font: 13px/1.4 var(--sans);
    }
    textarea:focus { outline: none; border-color: var(--accent); }
    .composer-row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; justify-content: space-between; }

    .banner {
      border-radius: 8px; padding: 10px 12px; font-size: 12px; line-height: 1.4;
      border: 1px solid var(--border); background: var(--panel-2); color: var(--muted);
    }
    .banner.preended {
      border-color: rgba(245, 158, 11, 0.7); background: rgba(245, 158, 11, 0.14); color: #fef3c7;
    }
    .banner.flash { box-shadow: 0 0 0 2px var(--accent); }
    .paths { font: 11px/1.4 var(--mono); color: var(--muted); word-break: break-all; }

    .tabs { display: flex; gap: 6px; border-bottom: 1px solid var(--border); padding-bottom: 8px; flex-wrap: wrap; }
    .tab.active { background: var(--accent); color: #08101e; border-color: var(--accent); }
    .tab-panel { flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 8px; }
    .tab-panel.hidden { display: none; }
    pre.doc {
      flex: 1; min-height: 240px; margin: 0; overflow: auto; padding: 12px; border-radius: 8px;
      background: #0a0f1d; border: 1px solid var(--border); font: 12px/1.5 var(--mono);
      color: #dbeafe; white-space: pre-wrap; word-break: break-word;
    }
    iframe.board {
      flex: 1; min-height: 320px; width: 100%; border: 1px solid var(--border); border-radius: 8px; background: #fff;
    }
    .dna-summary { font-size: 12px; line-height: 1.5; background: #0d1324; border: 1px solid var(--border); border-radius: 8px; padding: 10px; }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="title-group">
      <h1>Gradium Onboarding Interview Preview</h1>
      <span class="pill" id="script-pill">Script: loading…</span>
      <span class="pill" id="gradium-pill">Gradium: checking…</span>
      <span class="pill timer" id="timer-pill">⏱ 05:00</span>
    </div>
    <div class="actions">
      <button class="primary" id="btn-start">▶ Start Interview</button>
      <button class="preend" id="btn-preend" disabled title="Shortcut: Cmd+. / Ctrl+. or type /end">
        ⏹ Pre-End &amp; See Written Doc (⌘.)
      </button>
    </div>
  </header>

  <div class="shortcut-strip">
    <span><strong>Pre-End Shortcut:</strong> Press <kbd>⌘</kbd>+<kbd>.</kbd> (macOS) / <kbd>Ctrl</kbd>+<kbd>.</kbd> (Win/Linux), type <kbd>/end</kbd> + <kbd>Enter</kbd>, or click <strong>Pre-End</strong>.</span>
    <span><strong>Mid-Call Peek:</strong> Press <kbd>⌘</kbd>/<kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>S</kbd> or watch the right pane update live on every turn.</span>
  </div>

  <main class="layout">
    <!-- LEFT: SCRIPT + LIVE CONVERSATION -->
    <section class="col">
      <div class="col-head">
        <h2>1. Interview Script &amp; Conversation</h2>
        <span class="pill" id="block-pill">Not started</span>
      </div>

      <div class="script-rail" id="script-rail"></div>

      <div class="chat-log" id="chat-log">
        <div class="banner">Click <strong>▶ Start Interview</strong> to hear/read Block 1 from <code>voice_onboarding_protocol.md</code> and start writing <code>00_interview_raw.md</code> in parallel.</div>
      </div>

      <div class="composer">
        <textarea id="answer-input" placeholder="Speak via Mic or type founder answer… (Tip: type /end and press Enter to pre-end immediately)" disabled></textarea>
        <div class="composer-row">
          <div class="actions">
            <button id="btn-mic" disabled>🎙️ Record Mic Answer</button>
            <button id="btn-send" class="primary" disabled>Send Answer</button>
            <button id="btn-skip" disabled>Skip Block</button>
          </div>
          <div class="actions">
            <button id="btn-sample" disabled title="Fill concrete answer for current block">Fill Concrete Sample</button>
            <button id="btn-vague" disabled title="Trigger anti-buzzword probe">Fill Vague Buzzword</button>
          </div>
        </div>
      </div>
    </section>

    <!-- RIGHT: PARALLEL RAW INPUT DOC + BRAND BOARD -->
    <section class="col" id="inspector-col">
      <div class="col-head">
        <h2>2. Parallel Raw Input Document</h2>
        <div class="actions">
          <button id="btn-copy-doc" disabled>Copy</button>
          <button id="btn-dl-doc" disabled>Download</button>
        </div>
      </div>

      <div class="banner" id="doc-banner">
        Waiting for session start… Every turn writes <code>00_interview_raw.md</code> and <code>00_interview_raw.json</code> to disk in parallel.
      </div>
      <div class="paths" id="doc-paths"></div>

      <div class="tabs">
        <button class="tab active" data-tab="md">First Raw Doc (00_interview_raw.md)</button>
        <button class="tab" data-tab="json">JSON Artifact (00_interview_raw.json)</button>
        <button class="tab" data-tab="dna">Brand DNA &amp; Board Preview</button>
      </div>

      <div class="tab-panel" id="panel-md">
        <pre class="doc" id="doc-md">(Start an interview to watch the raw input document populate turn-by-turn.)</pre>
      </div>
      <div class="tab-panel hidden" id="panel-json">
        <pre class="doc" id="doc-json">{}</pre>
      </div>
      <div class="tab-panel hidden" id="panel-dna">
        <div class="dna-summary" id="dna-summary">Complete or Pre-End (<code>⌘.</code>) with at least 1 answer to synthesize <code>01_profile.json</code> → <code>BrandDNA</code>.</div>
        <iframe class="board" id="board-frame" sandbox="allow-same-origin" title="Brand Board Preview"></iframe>
      </div>
    </section>
  </main>

  <script>
  (() => {
    const $ = (s) => document.querySelector(s);
    const $$ = (s) => [...document.querySelectorAll(s)];
    const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

    const SAMPLES = {
      B1_VALUE_AND_MECHANIC: "ThermoSense builds industrial wireless probes and an API that alerts pharma warehouses within 200ms when cold-chain temperatures drift.",
      B2_TARGET_AND_TRIGGER: "Cold-chain QA directors at mid-size biologics distributors whose overnight freezer alarms fail silently before EU GDP audits.",
      B3_INTERNAL_PROCEDURE: "We calibrate every sensor unit for 48 hours in our Berlin thermal chamber and publish the raw drift curve with each serial number.",
      B4_DELIBERATE_REFUSALS: "We refuse to lock diagnostic export logs behind annual enterprise contracts or sell uncalibrated consumer hardware.",
      B5_REAL_PROOF_AND_TRADEOFF: "We sacrifice flashy mobile dashboard widgets so battery telemetry runs uninterrupted for 36 months with zero cloud lock-in.",
      B6_EMOTIONAL_AFTERSTATE: "Calm operational control before regulators arrive, replacing audit panic with verifiable proof.",
      B7_META_AND_WRAP: "ThermoSense, aiming around 65 so we look credible to regulators but unmistakably different from legacy hardware.",
    };

    const S = {
      token: sessionStorage.getItem("preview_admin_jwt") || "",
      protocol: null,
      sessionId: null,
      active: false,
      currentBlockId: null,
      totalBudget: 300,
      startedAtMs: 0,
      timerHandle: null,
      activeTab: "md",
      rawMd: "",
      rawJson: {},
      onboardResult: null,
      blockStatuses: {},
      activeAudio: null,
      rec: null,
    };

    function formatApiError(detail, status) {
      if (typeof detail === "string" && detail.trim()) return detail;
      if (Array.isArray(detail)) {
        const parts = detail.map((d) => {
          if (d && typeof d === "object") {
            const loc = (d.loc || []).filter((x) => x !== "body").join(".") || "error";
            return `${loc}: ${d.msg || JSON.stringify(d)}`;
          }
          return String(d);
        });
        if (parts.length) return parts.join(" · ");
      }
      if (detail && typeof detail === "object") {
        return detail.message || detail.error || JSON.stringify(detail);
      }
      return `HTTP ${status}`;
    }

    async function api(method, url, body) {
      const headers = {};
      if (body !== undefined) headers["Content-Type"] = "application/json";
      if (S.token) headers["Authorization"] = `Bearer ${S.token}`;
      const res = await fetch(url, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(formatApiError(data.detail, res.status));
      return data;
    }

    async function ensureAuth() {
      if (S.token) {
        try { await api("GET", "/api/v1/auth/me"); return; } catch { S.token = ""; }
      }
      const email = "preview_founder@brandhome.dev";
      const password = "PreviewPass123!";
      try {
        const reg = await api("POST", "/api/v1/auth/register", { username: "preview_founder", email, password });
        S.token = reg.access_token;
      } catch {
        try {
          const login = await api("POST", "/api/v1/auth/login", { email, password });
          S.token = login.access_token;
        } catch {
          const loginOtp = await api("POST", "/api/v1/auth/login", { email, password, otp: "123456" });
          S.token = loginOtp.access_token;
        }
      }
      sessionStorage.setItem("preview_admin_jwt", S.token);
    }

    function fmtSec(sec) {
      const s = Math.max(0, Math.floor(sec));
      return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
    }

    function stopAudioPlayback() {
      if (S.activeAudio) {
        try { S.activeAudio.pause(); } catch {}
        S.activeAudio = null;
      }
    }

    function playB64Wav(b64) {
      if (!b64) return null;
      stopAudioPlayback();
      const src = `data:audio/wav;base64,${b64}`;
      const audio = new Audio(src);
      S.activeAudio = audio;
      audio.play().catch(() => {});
      return src;
    }

    function renderScriptRail() {
      const blocks = S.protocol?.blocks || [];
      $("#script-rail").innerHTML = blocks.map((b, idx) => {
        const st = S.blockStatuses[b.id] || (b.id === S.currentBlockId ? "asking" : "queued");
        const cls = st === "asking" ? "asking" : st === "done" ? "done" : st === "skipped" ? "skipped" : "";
        return `<div class="block-card ${cls}">
          <div class="block-top">
            <span class="block-id">${idx + 1}. ${esc(b.id)} (${b.time_budget_sec}s)</span>
            <span class="badge ${cls}">${esc(st.toUpperCase())}</span>
          </div>
          <div>${esc(b.spoken_prompt)}</div>
          <div style="color:var(--muted);margin-top:4px">Slots: <code>${esc((b.target_slots || []).join(", "))}</code></div>
        </div>`;
      }).join("");
    }

    function appendMsg(role, text, { meta = "", audioSrc = "", isProbe = false } = {}) {
      const box = $("#chat-log");
      if (box.children.length === 1 && box.firstElementChild.classList.contains("banner")) {
        box.innerHTML = "";
      }
      const div = document.createElement("div");
      div.className = `msg ${role}`;
      div.innerHTML = `<div class="msg-meta"><strong>${role === "agent" ? "Gradium Agent" : "Founder"}</strong>${meta ? `<span>· ${esc(meta)}</span>` : ""}${isProbe ? '<span class="badge probe">ANTI-BUZZWORD PROBE</span>' : ""}</div><div>${esc(text)}</div>`;
      if (audioSrc) {
        const audio = document.createElement("audio");
        audio.controls = true;
        audio.src = audioSrc;
        div.appendChild(audio);
      }
      box.appendChild(div);
      box.scrollTop = box.scrollHeight;
    }

    function updateDocs(payload, { preEnded = false } = {}) {
      if (payload.raw_input_markdown !== undefined) S.rawMd = payload.raw_input_markdown;
      if (payload.interview_raw !== undefined && payload.interview_raw !== null) S.rawJson = payload.interview_raw;
      $("#doc-md").textContent = S.rawMd || "(No content written yet)";
      $("#doc-json").textContent = JSON.stringify(S.rawJson || {}, null, 2);

      const paths = payload.raw_doc_paths || {};
      $("#doc-paths").textContent = paths.markdown ? `Disk: ${paths.markdown} | ${paths.json}` : "";
      $("#btn-copy-doc").disabled = !S.rawMd;
      $("#btn-dl-doc").disabled = !S.rawMd;

      const turnsCount = (S.rawJson?.turns || []).length;
      const banner = $("#doc-banner");
      if (preEnded) {
        banner.className = "banner preended flash";
        banner.innerHTML = `<strong>⏹ Conversation pre-ended early</strong> — showing everything written so far (${turnsCount} turn(s) captured; unreached blocks tagged <code>low_confidence: true</code>).`;
        setTimeout(() => banner.classList.remove("flash"), 1400);
      } else if (payload.done) {
        banner.className = "banner";
        banner.innerHTML = `<strong>✓ Interview complete</strong> — ${turnsCount} turn(s) written to <code>00_interview_raw.md</code> &amp; <code>00_interview_raw.json</code>.`;
      } else {
        banner.className = "banner";
        banner.innerHTML = `<strong>● Writing in parallel</strong> — ${turnsCount} turn(s) saved so far. Press <kbd>⌘.</kbd> / <kbd>Ctrl+.</kbd> or type <code>/end</code> anytime to pre-end.`;
      }

      if (payload.onboard_result) {
        S.onboardResult = payload.onboard_result;
        const dna = payload.onboard_result.brand_dna || {};
        const scores = payload.onboard_result.scores || {};
        const beliefs = (dna.belief_pillars || []).map((b) => `<li><strong>${esc(b.claim)}</strong> — “${esc(b.verbatim_quote)}”</li>`).join("");
        $("#dna-summary").innerHTML = `<strong>${esc(dna.brand_name || "Draft Brand")}</strong> · Deviation: <code>${Number(scores.current_z_score || 0).toFixed(2)}σ (${esc(scores.zone_label || "")})</code><br/><em>${esc(dna.positioning_statement || "")}</em><ul>${beliefs}</ul>`;
        $("#board-frame").srcdoc = payload.onboard_result.board_html || "";
      }
    }

    function setControls(enabled) {
      ["#answer-input", "#btn-mic", "#btn-send", "#btn-skip", "#btn-sample", "#btn-vague", "#btn-preend"].forEach((s) => {
        $(s).disabled = !enabled;
      });
    }

    function switchTab(tab) {
      S.activeTab = tab;
      $$(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
      $("#panel-md").classList.toggle("hidden", tab !== "md");
      $("#panel-json").classList.toggle("hidden", tab !== "json");
      $("#panel-dna").classList.toggle("hidden", tab !== "dna");
    }
    $$(".tab").forEach((b) => (b.onclick = () => switchTab(b.dataset.tab)));

    async function loadProtocol() {
      const proto = await api("GET", "/api/v1/admin/brand/voice/protocol");
      S.protocol = proto;
      const srcName = (proto.script_source || "builtin").split("/").pop();
      $("#script-pill").textContent = `Script: ${srcName} (${proto.blocks.length} blocks)`;
      const gp = $("#gradium-pill");
      gp.textContent = proto.gradium_configured ? "Gradium Live TTS/STT" : "Offline WAV Chime Mode";
      gp.className = `pill ${proto.gradium_configured ? "live" : "offline"}`;
      renderScriptRail();
    }

    async function startSession() {
      await ensureAuth();
      if (S.timerHandle) clearInterval(S.timerHandle);
      stopAudioPlayback();
      $("#chat-log").innerHTML = "";
      S.blockStatuses = {};
      S.onboardResult = null;
      $("#board-frame").srcdoc = "";
      $("#dna-summary").innerHTML = "Complete or Pre-End (<code>⌘.</code>) with at least 1 answer to synthesize <code>01_profile.json</code> → <code>BrandDNA</code>.";

      const res = await api("POST", "/api/v1/admin/brand/voice/sessions", {});
      S.sessionId = res.session_id;
      S.active = true;
      S.currentBlockId = res.current_block_id;
      S.totalBudget = res.total_time_budget_sec;
      S.startedAtMs = Date.now();
      S.blockStatuses[res.current_block_id] = "asking";

      $("#btn-start").textContent = "↻ Restart Interview";
      $("#block-pill").textContent = `Block 1/${res.total_blocks}: ${res.current_block_id}`;
      setControls(true);
      switchTab("md");
      renderScriptRail();

      const audioSrc = playB64Wav(res.agent_audio_wav_b64);
      appendMsg("agent", res.agent_text, { meta: res.current_block_id, audioSrc });
      updateDocs(res);

      S.timerHandle = setInterval(() => {
        if (!S.active) return;
        const elapsed = Math.floor((Date.now() - S.startedAtMs) / 1000);
        $("#timer-pill").textContent = `⏱ ${fmtSec(S.totalBudget - elapsed)}`;
      }, 500);
    }

    function elapsedSec() {
      return Math.max(1, Math.floor((Date.now() - S.startedAtMs) / 1000));
    }

    function applyBlockTransition(prevBlockId, res) {
      if (res.action === "probe") {
        S.blockStatuses[prevBlockId] = "asking";
      } else if (prevBlockId) {
        const skipped = (res.interview_raw?.timeouts_or_skips || []).includes(prevBlockId);
        S.blockStatuses[prevBlockId] = skipped ? "skipped" : "done";
      }
      S.currentBlockId = res.current_block_id;
      if (res.current_block_id) {
        S.blockStatuses[res.current_block_id] = "asking";
        $("#block-pill").textContent = `Block ${res.block_index + 1}/${res.total_blocks}: ${res.current_block_id}`;
      } else {
        $("#block-pill").textContent = res.pre_ended ? "Pre-Ended Early" : "Completed";
      }
      if (res.done) {
        S.active = false;
        setControls(false);
        if (S.timerHandle) clearInterval(S.timerHandle);
        $("#timer-pill").textContent = "⏱ 00:00";
        for (const bid of (res.interview_raw?.timeouts_or_skips || [])) {
          if (S.blockStatuses[bid] !== "done") S.blockStatuses[bid] = "skipped";
        }
      }
      renderScriptRail();
    }

    async function sendTurn({ transcript = "", audioB64 = null, skip = false } = {}) {
      if (!S.active || !S.sessionId) return;
      const trimmed = transcript.trim();
      if (!skip && !audioB64 && ["/end", "/preend", "/finish"].includes(trimmed.toLowerCase())) {
        $("#answer-input").value = "";
        return preEndSession();
      }
      const prevBlockId = S.currentBlockId;
      const res = await api("POST", `/api/v1/admin/brand/voice/sessions/${S.sessionId}/turn`, {
        transcript: trimmed,
        audio_b64: audioB64,
        audio_format: "wav",
        skip,
        elapsed_sec: elapsedSec(),
        auto_publish: true,
      });

      if (skip) appendMsg("founder", "[Skipped block]", { meta: prevBlockId });
      else if (res.user_transcript) appendMsg("founder", res.user_transcript, { meta: audioB64 ? `${prevBlockId} · 🎤 STT` : prevBlockId });

      const audioSrc = playB64Wav(res.agent_audio_wav_b64);
      appendMsg("agent", res.agent_text, {
        meta: res.current_block_id || "COMPLETE",
        audioSrc,
        isProbe: res.action === "probe",
      });
      applyBlockTransition(prevBlockId, res);
      updateDocs(res, { preEnded: res.pre_ended });
    }

    async function preEndSession() {
      if (!S.sessionId) return;
      if (S.rec && S.rec.recording) await stopMicAndSend(false);
      stopAudioPlayback();
      const prevBlockId = S.currentBlockId;
      const res = await api("POST", `/api/v1/admin/brand/voice/sessions/${S.sessionId}/finish?auto_publish=true`, {});
      appendMsg("founder", "[Pre-Ended conversation via shortcut]", { meta: prevBlockId || "END" });
      const audioSrc = playB64Wav(res.agent_audio_wav_b64);
      appendMsg("agent", res.agent_text, { meta: "PRE-ENDED", audioSrc });
      applyBlockTransition(prevBlockId, res);
      updateDocs(res, { preEnded: true });
      switchTab("md");
      $("#inspector-col").scrollIntoView({ behavior: "smooth", block: "nearest" });
    }

    function encodeWav24k(chunks, inputRate) {
      let total = 0;
      for (const c of chunks) total += c.length;
      const merged = new Float32Array(total);
      let off = 0;
      for (const c of chunks) { merged.set(c, off); off += c.length; }

      const targetRate = 24000;
      const ratio = inputRate / targetRate;
      const outLen = Math.max(1, Math.floor(merged.length / ratio));
      const pcm = new Int16Array(outLen);
      for (let i = 0; i < outLen; i++) {
        const s = Math.max(-1, Math.min(1, merged[Math.floor(i * ratio)] || 0));
        pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
      }

      const buf = new ArrayBuffer(44 + pcm.length * 2);
      const v = new DataView(buf);
      const wr = (o, str) => { for (let i = 0; i < str.length; i++) v.setUint8(o + i, str.charCodeAt(i)); };
      wr(0, "RIFF"); v.setUint32(4, 36 + pcm.length * 2, true); wr(8, "WAVE");
      wr(12, "fmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
      v.setUint32(24, targetRate, true); v.setUint32(28, targetRate * 2, true);
      v.setUint16(32, 2, true); v.setUint16(34, 16, true);
      wr(36, "data"); v.setUint32(40, pcm.length * 2, true);
      new Int16Array(buf, 44).set(pcm);

      const bytes = new Uint8Array(buf);
      let bin = "";
      for (let i = 0; i < bytes.length; i += 0x8000) {
        bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
      }
      return btoa(bin);
    }

    async function startMic() {
      stopAudioPlayback();
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const src = ctx.createMediaStreamSource(stream);
      const proc = ctx.createScriptProcessor(4096, 1, 1);
      const chunks = [];
      proc.onaudioprocess = (e) => chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
      src.connect(proc);
      proc.connect(ctx.destination);
      S.rec = { recording: true, stream, ctx, src, proc, chunks };
      $("#btn-mic").className = "mic-recording";
      $("#btn-mic").textContent = "⏹ Stop & Transcribe";
    }

    async function stopMicAndSend(shouldSend = true) {
      if (!S.rec) return;
      const { stream, ctx, src, proc, chunks } = S.rec;
      S.rec = null;
      try { proc.disconnect(); src.disconnect(); stream.getTracks().forEach((t) => t.stop()); } catch {}
      const rate = ctx.sampleRate || 48000;
      try { await ctx.close(); } catch {}
      $("#btn-mic").className = "";
      $("#btn-mic").textContent = "🎙️ Record Mic Answer";
      if (!shouldSend || !chunks.length) return;
      const audioB64 = encodeWav24k(chunks, rate);
      await sendTurn({ audioB64 });
    }

    $("#btn-start").onclick = () => startSession().catch((e) => alert(e.message));
    $("#btn-preend").onclick = () => preEndSession().catch((e) => alert(e.message));
    $("#btn-send").onclick = () => {
      const val = $("#answer-input").value;
      if (!val.trim()) return;
      $("#answer-input").value = "";
      sendTurn({ transcript: val }).catch((e) => alert(e.message));
    };
    $("#btn-skip").onclick = () => sendTurn({ skip: true }).catch((e) => alert(e.message));
    $("#btn-sample").onclick = () => {
      $("#answer-input").value = SAMPLES[S.currentBlockId] || SAMPLES.B1_VALUE_AND_MECHANIC;
      $("#answer-input").focus();
    };
    $("#btn-vague").onclick = () => {
      $("#answer-input").value = "We are fast, seamless, and AI-powered.";
      $("#answer-input").focus();
    };
    $("#btn-mic").onclick = () => {
      if (S.rec && S.rec.recording) stopMicAndSend(true).catch((e) => alert(e.message));
      else startMic().catch((e) => alert("Mic unavailable: " + e.message));
    };
    $("#answer-input").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        $("#btn-send").click();
      }
    });

    $("#btn-copy-doc").onclick = async () => {
      const content = S.activeTab === "json" ? JSON.stringify(S.rawJson, null, 2) : S.rawMd;
      await navigator.clipboard.writeText(content);
      $("#btn-copy-doc").textContent = "Copied ✓";
      setTimeout(() => ($("#btn-copy-doc").textContent = "Copy"), 1200);
    };
    $("#btn-dl-doc").onclick = () => {
      const isJson = S.activeTab === "json";
      const content = isJson ? JSON.stringify(S.rawJson, null, 2) : S.rawMd;
      const blob = new Blob([content], { type: isJson ? "application/json" : "text/markdown" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = isJson ? "00_interview_raw.json" : "00_interview_raw.md";
      a.click();
    };

    document.addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && !e.shiftKey && e.key === ".") {
        e.preventDefault();
        if (S.active) preEndSession().catch((err) => alert(err.message));
      } else if ((e.metaKey || e.ctrlKey) && e.shiftKey && e.key.toLowerCase() === "s") {
        e.preventDefault();
        switchTab("md");
        const banner = $("#doc-banner");
        banner.classList.add("flash");
        setTimeout(() => banner.classList.remove("flash"), 1000);
        $("#inspector-col").scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    });

    loadProtocol().catch((e) => { $("#script-pill").textContent = "Script error: " + e.message; });
  })();
  </script>
</body>
</html>
"""


@router.get("/preview/voice", response_class=HTMLResponse)
@router.get("/preview/voice-onboarding", response_class=HTMLResponse)
def voice_onboarding_preview_page() -> HTMLResponse:
    """Serve the standalone Gradium Voice Onboarding Preview studio."""
    return HTMLResponse(content=_PREVIEW_HTML)
