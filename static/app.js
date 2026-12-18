// ============================================================
// DéjàVu — frontend logic. No frameworks, no build step.
// ============================================================

const state = {
  memoryOn: true,
  scenarios: [],
};

// -------------------------- small helpers -------------------------- //

function $(id) { return document.getElementById(id); }

function escapeHtml(str) {
  return String(str ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

function showToast(message, kind = "info") {
  const container = $("toasts");
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => {
    el.classList.add("leaving");
    setTimeout(() => el.remove(), 220);
  }, 4200);
}

async function callApi(path, options = {}) {
  let res;
  try {
    res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
  } catch (err) {
    throw new Error(`Could not reach the server (${err.message}). Is it running?`);
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail || JSON.stringify(body);
    } catch { /* ignore */ }
    throw new Error(`${path} failed (${res.status}): ${detail}`);
  }
  return res.json();
}

function setBusy(btn, busy) {
  btn.disabled = busy;
  btn.classList.toggle("loading", busy);
}

function confidenceColor(c) {
  if (c >= 0.7) return "var(--green)";
  if (c >= 0.45) return "var(--amber)";
  return "var(--red)";
}

function fmtDate(iso) {
  if (!iso) return "never";
  try {
    const d = new Date(iso);
    return d.toLocaleString(undefined, {
      year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

// -------------------------- tabs -------------------------- //

function initTabs() {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => {
        b.classList.remove("active");
        b.setAttribute("aria-selected", "false");
      });
      btn.classList.add("active");
      btn.setAttribute("aria-selected", "true");

      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      $(`tab-${btn.dataset.tab}`).classList.add("active");

      if (btn.dataset.tab === "patterns" && !$("patterns-grid").children.length) {
        loadPatterns();
      }
      if (btn.dataset.tab === "timeline") {
        refreshStats();
      }
    });
  });
}

// -------------------------- header: memory toggle + counter -------------------------- //

function initMemoryToggle() {
  const toggle = $("memory-toggle");
  const stateLabel = $("memory-toggle-state");
  toggle.addEventListener("click", () => {
    state.memoryOn = !state.memoryOn;
    toggle.classList.toggle("off", !state.memoryOn);
    toggle.setAttribute("aria-checked", String(state.memoryOn));
    stateLabel.textContent = state.memoryOn ? "ON" : "OFF";
  });
}

async function refreshMemoryCounter() {
  try {
    const stats = await callApi("/api/memory/stats");
    const n = stats.incidents_remembered ?? stats.local_counts?.incident ?? "—";
    $("memory-counter-value").textContent = n;
    return stats;
  } catch (err) {
    $("memory-counter-value").textContent = "?";
    return null;
  }
}

// -------------------------- demo scenarios -------------------------- //

async function loadDemoScenarios() {
  try {
    const data = await callApi("/api/demo-scenarios");
    state.scenarios = data.scenarios || [];
  } catch (err) {
    showToast(`Couldn't load demo scenarios: ${err.message}`, "error");
    return;
  }

  const ffSelect = $("ff-scenario");
  const pmSelect = $("pm-scenario");

  state.scenarios
    .filter((s) => s.kind === "firefighter_alert")
    .forEach((s) => {
      const opt = document.createElement("option");
      opt.value = s.name;
      opt.textContent = `${s.service} — ${s.name.replace(/_/g, " ")}`;
      ffSelect.appendChild(opt);
    });

  state.scenarios
    .filter((s) => s.kind === "premortem_pr")
    .forEach((s) => {
      const opt = document.createElement("option");
      opt.value = s.name;
      opt.textContent = `${s.service} — ${s.pr_title}`;
      pmSelect.appendChild(opt);
    });

  ffSelect.addEventListener("change", () => {
    const sc = state.scenarios.find((s) => s.name === ffSelect.value);
    if (!sc) return;
    $("ff-alert").value = sc.alert_text || "";
    $("ff-logs").value = (sc.logs || []).join("\n");
  });

  pmSelect.addEventListener("change", () => {
    const sc = state.scenarios.find((s) => s.name === pmSelect.value);
    if (!sc) return;
    $("pm-title").value = sc.pr_title || "";
    $("pm-description").value = sc.pr_description || "";
    if (sc.service) $("pm-service").value = sc.service;
    if (sc.timestamp) {
      $("pm-time").value = sc.timestamp.slice(0, 16);
    }
  });
}

// -------------------------- Firefighter tab -------------------------- //

function renderDiagnosis(diag, mountEl) {
  const confPct = Math.round((diag.confidence ?? 0) * 100);
  const color = confidenceColor(diag.confidence ?? 0);

  const matchedChips = (diag.matched_incidents || [])
    .map((m, i) => `<span class="chip" data-match-idx="${i}">${escapeHtml(m.id)}</span>`)
    .join("");

  const stepsHtml = (diag.recommended_steps || [])
    .map((s) => `<li>${escapeHtml(s)}</li>`)
    .join("") || "<li>No specific steps generated.</li>";

  const timeSaved = diag.estimated_time_saved_minutes || 0;

  mountEl.innerHTML = `
    <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
      <span class="memory-used-badge ${diag.memory_used ? "on" : "off"}">
        ${diag.memory_used ? "● memory used" : "○ no memory used"}
      </span>
      ${diag.cached ? `<span class="cached-badge" title="Live call failed or was too slow; showing the last known-good response">⚡ cached</span>` : ""}
    </div>

    <div>
      <div class="result-block-label">Likely root cause</div>
      <p class="root-cause-text">${escapeHtml(diag.likely_root_cause || "Unknown.")}</p>
    </div>

    <div>
      <div class="result-block-label">Confidence</div>
      <div class="confidence-row">
        <div class="confidence-bar"><div class="confidence-fill" style="width:${confPct}%;background:${color}"></div></div>
        <div class="confidence-pct" style="color:${color}">${confPct}%</div>
      </div>
    </div>

    ${matchedChips ? `
    <div>
      <div class="result-block-label">Matched past incidents <span style="color:var(--text-faint);text-transform:none">(click for evidence)</span></div>
      <div class="chips" id="matched-chips">${matchedChips}</div>
      <div class="evidence-detail" id="matched-evidence"></div>
    </div>` : ""}

    <div>
      <div class="result-block-label">Recommended steps</div>
      <ol class="steps-list">${stepsHtml}</ol>
    </div>

    <div class="time-saved ${timeSaved ? "" : "zero"}">
      <div class="time-saved-value">${timeSaved}</div>
      <div class="time-saved-label">minutes of investigation time saved by memory</div>
    </div>
  `;

  if (matchedChips) {
    const chipsEl = mountEl.querySelector("#matched-chips");
    const detailEl = mountEl.querySelector("#matched-evidence");
    chipsEl.querySelectorAll(".chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        const idx = Number(chip.dataset.matchIdx);
        const match = diag.matched_incidents[idx];
        const wasActive = chip.classList.contains("active");
        chipsEl.querySelectorAll(".chip").forEach((c) => c.classList.remove("active"));
        if (wasActive) {
          detailEl.classList.remove("open");
          return;
        }
        chip.classList.add("active");
        const snippets = (diag.evidence || [])
          .filter((e) => e.text.includes(match.id))
          .map((e) => `<p>[${escapeHtml(e.type)}] ${escapeHtml(e.text)}</p>`)
          .join("");
        detailEl.innerHTML = `
          <p><strong>${escapeHtml(match.id)}</strong> — ${escapeHtml(match.similarity_reason || "")}</p>
          <p>Past fix: ${escapeHtml(match.past_fix || "not reported")} (resolved in ${escapeHtml(match.time_to_resolve || "unknown time")})</p>
          ${snippets || "<p>No raw evidence snippet retained for this incident.</p>"}
        `;
        detailEl.classList.add("open");
      });
    });
  }
}

function getFirefighterInput() {
  const alertText = $("ff-alert").value.trim();
  const logs = $("ff-logs").value.split("\n").map((l) => l.trim()).filter(Boolean);
  return { alertText, logs };
}

function renderCompareSummary(diagOff, diagOn, cached, mountEl) {
  const matched = (diagOn.matched_incidents || []).length;
  const offPct = Math.round((diagOff.confidence ?? 0) * 100);
  const onPct = Math.round((diagOn.confidence ?? 0) * 100);
  const timeSaved = diagOn.estimated_time_saved_minutes || 0;

  const parts = [
    matched
      ? `Memory found <strong>${matched}</strong> past incident${matched === 1 ? "" : "s"}`
      : "Memory found no matching past incidents",
    `confidence <strong>${offPct}% → ${onPct}%</strong>`,
    `<strong>~${timeSaved} min</strong> saved`,
  ];
  if (cached) {
    parts.push(`<span class="cached-badge" title="Live call failed or was too slow; showing the last known-good response">⚡ cached</span>`);
  }
  mountEl.innerHTML = parts.join(' <span class="compare-summary-sep">·</span> ');
}

async function diagnoseHandler() {
  const { alertText, logs } = getFirefighterInput();
  if (!alertText) {
    showToast("Enter an alert (or load a demo scenario) first.", "error");
    return;
  }
  const btn = $("ff-diagnose-btn");
  setBusy(btn, true);
  $("ff-compare-card").classList.add("hidden");
  try {
    const diag = await callApi("/api/diagnose", {
      method: "POST",
      body: JSON.stringify({ alert_text: alertText, logs, memory_on: state.memoryOn }),
    });
    $("ff-empty-state").classList.add("hidden");
    const resultEl = $("ff-result");
    resultEl.classList.remove("hidden");
    renderDiagnosis(diag, resultEl);
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    setBusy(btn, false);
  }
}

async function compareHandler() {
  const { alertText, logs } = getFirefighterInput();
  if (!alertText) {
    showToast("Enter an alert (or load a demo scenario) first.", "error");
    return;
  }
  const btn = $("ff-compare-btn");
  setBusy(btn, true);
  try {
    const result = await callApi("/api/compare", {
      method: "POST",
      body: JSON.stringify({ alert_text: alertText, logs, memory_on: true }),
    });
    const grid = $("ff-compare-grid");
    grid.innerHTML = `
      <div class="compare-col off"><div class="compare-col-title">WITHOUT MEMORY</div><div class="result-body" id="compare-off"></div></div>
      <div class="compare-col on"><div class="compare-col-title">WITH MEMORY</div><div class="result-body" id="compare-on"></div></div>
    `;
    renderDiagnosis(result.memory_off, $("compare-off"));
    renderDiagnosis(result.memory_on, $("compare-on"));
    renderCompareSummary(result.memory_off, result.memory_on, result.cached, $("ff-compare-summary"));
    $("ff-compare-card").classList.remove("hidden");
    $("ff-compare-card").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    setBusy(btn, false);
  }
}

// -------------------------- Pre-mortem tab -------------------------- //

function renderRiskAssessment(risk, mountEl) {
  const confPct = Math.round((risk.confidence ?? 0) * 100);
  const color = confidenceColor(risk.confidence ?? 0);

  const reasonsHtml = (risk.reasons || []).map((r) => `<li>${escapeHtml(r)}</li>`).join("")
    || "<li>No reasons generated.</li>";

  const similarHtml = (risk.similar_past_changes || [])
    .map((s) => `<li><strong>${escapeHtml(s.incident_id || s.deploy_id || "—")}</strong> — ${escapeHtml(s.what_happened || "")}</li>`)
    .join("");

  const recLabel = { ship: "SHIP", ship_with_guardrails: "SHIP WITH GUARDRAILS", delay: "DELAY" }[risk.recommendation] || risk.recommendation;

  mountEl.innerHTML = `
    <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">
      <span class="risk-badge ${risk.risk_level}">${escapeHtml(risk.risk_level)} risk</span>
      <span class="recommendation-badge ${risk.recommendation}">${escapeHtml(recLabel)}</span>
      <span class="memory-used-badge ${risk.memory_used ? "on" : "off"}">
        ${risk.memory_used ? "● memory used" : "○ no memory used"}
      </span>
      ${risk.cached ? `<span class="cached-badge" title="Live call failed or was too slow; showing the last known-good response">⚡ cached</span>` : ""}
    </div>

    <div>
      <div class="result-block-label">Confidence</div>
      <div class="confidence-row">
        <div class="confidence-bar"><div class="confidence-fill" style="width:${confPct}%;background:${color}"></div></div>
        <div class="confidence-pct" style="color:${color}">${confPct}%</div>
      </div>
    </div>

    <div>
      <div class="result-block-label">Reasons</div>
      <ul class="reasons-list">${reasonsHtml}</ul>
    </div>

    ${similarHtml ? `
    <div>
      <div class="result-block-label">Similar past changes</div>
      <ul class="similar-changes-list">${similarHtml}</ul>
    </div>` : ""}

    <div>
      <div class="result-block-label">Rollback plan</div>
      <div class="rollback-box">${escapeHtml(risk.rollback_plan || "None generated.")}</div>
    </div>
  `;
}

async function assessHandler() {
  const prTitle = $("pm-title").value.trim();
  const prDescription = $("pm-description").value.trim();
  const service = $("pm-service").value;
  const plannedTimeRaw = $("pm-time").value;

  if (!prTitle || !prDescription) {
    showToast("Enter a PR title and description (or load a demo scenario) first.", "error");
    return;
  }
  const plannedTime = plannedTimeRaw ? new Date(plannedTimeRaw).toISOString() : new Date().toISOString();

  const btn = $("pm-assess-btn");
  setBusy(btn, true);
  try {
    const risk = await callApi("/api/premortem", {
      method: "POST",
      body: JSON.stringify({
        pr_title: prTitle,
        pr_description: prDescription,
        service,
        planned_time: plannedTime,
        memory_on: state.memoryOn,
      }),
    });
    $("pm-empty-state").classList.add("hidden");
    const resultEl = $("pm-result");
    resultEl.classList.remove("hidden");
    renderRiskAssessment(risk, resultEl);
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    setBusy(btn, false);
  }
}

// -------------------------- Learned patterns tab -------------------------- //

async function loadPatterns(forceRefresh = false) {
  const btn = $("patterns-refresh-btn");
  setBusy(btn, true);
  try {
    const data = await callApi(`/api/memory/patterns${forceRefresh ? "?refresh=true" : ""}`);
    const grid = $("patterns-grid");
    const emptyState = $("patterns-empty-state");
    grid.innerHTML = "";

    if (!data.patterns || data.patterns.length === 0) {
      emptyState.classList.remove("hidden");
      return;
    }
    emptyState.classList.add("hidden");

    data.patterns.forEach((p) => {
      const ids = p.incident_ids || [];
      const count = p.incident_count ?? ids.length;
      const idsHtml = ids.map((id) => `<span class="chip plain">${escapeHtml(id)}</span>`).join("")
        || `<span class="chip plain">no incident IDs cited</span>`;
      const card = document.createElement("div");
      card.className = "pattern-card";
      card.innerHTML = `
        <div class="pattern-card-head">
          <span class="pattern-type">${escapeHtml(p.type)}</span>
          <span class="pattern-support">seen in ${count} incident${count === 1 ? "" : "s"}</span>
        </div>
        <p class="pattern-text">${escapeHtml(p.text)}</p>
        <div class="pattern-ids">${idsHtml}</div>
      `;
      grid.appendChild(card);
    });
  } catch (err) {
    showToast(`Couldn't load patterns: ${err.message}`, "error");
  } finally {
    setBusy(btn, false);
  }
}

// -------------------------- Memory timeline tab -------------------------- //

const STAT_IDS = ["stat-bank", "stat-incidents", "stat-units", "stat-last-seeded"];

async function refreshStats() {
  // list_documents/list_memories are cold, uncached network calls (each can take
  // several seconds on a fresh server) - show "…" instead of leaving the stale "—"
  // placeholder sitting there with no sign anything is happening.
  STAT_IDS.forEach((id) => { $(id).textContent = "…"; });

  const stats = await refreshMemoryCounter();
  if (!stats) {
    showToast("Couldn't load memory stats.", "error");
    STAT_IDS.forEach((id) => { $(id).textContent = "—"; });
    return;
  }
  $("stat-bank").textContent = stats.bank_id || "—";
  $("stat-incidents").textContent = stats.incidents_remembered ?? "—";
  $("stat-units").textContent = stats.hindsight_total_memory_units ?? "—";
  $("stat-last-seeded").textContent = fmtDate(stats.last_seeded_at);
}

async function seedHandler(limitAttr) {
  const limit = limitAttr === "all" ? null : Number(limitAttr);
  const buttons = document.querySelectorAll("[data-seed-limit], #timeline-reset-btn");
  buttons.forEach((b) => (b.disabled = true));

  const wrap = $("seed-progress-wrap");
  const fill = $("seed-progress-fill");
  const label = $("seed-progress-label");
  wrap.classList.remove("hidden");
  fill.classList.remove("done");
  label.textContent = limit
    ? `Seeding first ${limit} incident(s) into memory — this can take a minute…`
    : "Seeding all 25 incidents into memory — this can take a few minutes…";

  try {
    const qs = limit ? `?limit=${limit}` : "";
    const result = await callApi(`/api/memory/seed${qs}`, { method: "POST" });
    fill.classList.add("done");
    label.textContent = "Done.";
    const counts = result.counts || {};
    showToast(
      `Replayed ${counts.incident ?? "?"} incident(s) and ${counts.deploy ?? "?"} deploy(s) into memory.`,
      "success",
    );
    await refreshStats();
  } catch (err) {
    label.textContent = "Seeding failed.";
    showToast(err.message, "error");
  } finally {
    buttons.forEach((b) => (b.disabled = false));
    setTimeout(() => wrap.classList.add("hidden"), 2500);
  }
}

async function resetHandler() {
  if (!confirm("This deletes the entire memory bank and recreates it empty. Continue?")) {
    return;
  }
  const btn = $("timeline-reset-btn");
  setBusy(btn, true);
  try {
    await callApi("/api/memory/reset", { method: "POST" });
    showToast("Memory bank reset.", "success");
    await refreshStats();
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    setBusy(btn, false);
  }
}

// -------------------------- wire-up -------------------------- //

function updateHeaderOffset() {
  const header = document.querySelector(".app-header");
  if (!header) return;
  document.documentElement.style.setProperty("--header-offset", `${header.offsetHeight + 16}px`);
}

function init() {
  initTabs();
  initMemoryToggle();
  loadDemoScenarios();
  refreshMemoryCounter();
  updateHeaderOffset();
  window.addEventListener("resize", updateHeaderOffset);

  $("ff-diagnose-btn").addEventListener("click", diagnoseHandler);
  $("ff-compare-btn").addEventListener("click", compareHandler);
  $("pm-assess-btn").addEventListener("click", assessHandler);
  $("patterns-refresh-btn").addEventListener("click", () => loadPatterns(true));

  document.querySelectorAll("[data-seed-limit]").forEach((btn) => {
    btn.addEventListener("click", () => seedHandler(btn.dataset.seedLimit));
  });
  $("timeline-reset-btn").addEventListener("click", resetHandler);
}

document.addEventListener("DOMContentLoaded", init);
