/* Code Factory Web UI — Client Controller & Views */

const AGENT_META = [
  { id: "A1", name: "BRD Reader", role: "Parse & Guardrail Scan" },
  { id: "A2", name: "Classifier", role: "Layer Routing & Confidence" },
  { id: "A3", name: "Knowledge Retriever", role: "Hybrid Chroma + BM25 + RRF" },
  { id: "A4", name: "Code Generator", role: "Grounded Generation" },
  { id: "A5", name: "Judge", role: "Deterministic + LLM Rubric" },
  { id: "A6", name: "Delivery", role: "Idempotent Files & Memory" },
];

const LS_TOKEN = "cf_jwt_token";
const LS_USER = "cf_auth_user";
const LS_ACCOUNTS = "cf_hashed_accounts";

const state = {
  view: "overview",
  statusData: null,
  activeRun: null,
  eventSource: null,
  selectedReqId: null,
  selectedArtifactPath: null,
  selectedKbName: null,
  selectedFile: null,
  inputTab: "sample",
  logFilter: "all",
  dismissedError: false,
  dismissedNotifyRunId: null,
  showNotifyBody: false,
  authMode: "login",
  authUser: null,
  authToken: null,
};

async function hashLocalPassword(password, saltHex) {
  if (window.crypto?.subtle) {
    const enc = new TextEncoder();
    const buf = await window.crypto.subtle.digest("SHA-256", enc.encode(`${saltHex}:${password}`));
    return Array.from(new Uint8Array(buf))
      .map((b) => b.toString(16).padStart(2, "0"))
      .join("");
  }
  return `len:${password.length}:${saltHex}`;
}

async function saveLocalAccountMetadata(email, password) {
  try {
    const accounts = JSON.parse(localStorage.getItem(LS_ACCOUNTS) || "{}");
    const salt = Array.from(window.crypto?.getRandomValues(new Uint8Array(8)) || [1, 2, 3, 4])
      .map((b) => b.toString(16).padStart(2, "0"))
      .join("");
    const passwordHash = await hashLocalPassword(password, salt);
    accounts[email] = {
      email,
      passwordHash: `sha256$${salt}$${passwordHash}`,
      updatedAt: new Date().toISOString(),
    };
    localStorage.setItem(LS_ACCOUNTS, JSON.stringify(accounts));
  } catch (_) {
    // ignore storage quota errors
  }
}

function getAuthHeaders() {
  return state.authToken ? { Authorization: `Bearer ${state.authToken}` } : {};
}

function setAuthMode(mode) {
  state.authMode = mode;
  document.getElementById("authTabLogin").classList.toggle("active", mode === "login");
  document.getElementById("authTabSignup").classList.toggle("active", mode === "signup");
  document.getElementById("authConfirmWrap").classList.toggle("hidden", mode !== "signup");
  document.getElementById("authSubmitBtn").textContent =
    mode === "signup" ? "Create Account & Issue JWT" : "Login with JWT";
  document.getElementById("authPassword").setAttribute(
    "autocomplete",
    mode === "signup" ? "new-password" : "current-password"
  );
  showAuthError("");
}

function showAuthError(msg) {
  const box = document.getElementById("authErrorBox");
  if (!box) return;
  if (!msg) {
    box.textContent = "";
    box.classList.add("hidden");
  } else {
    box.textContent = msg;
    box.classList.remove("hidden");
  }
}

function applyAuthenticatedSession(token, user) {
  state.authToken = token;
  state.authUser = user;
  localStorage.setItem(LS_TOKEN, token);
  localStorage.setItem(LS_USER, JSON.stringify(user));

  document.getElementById("authView").classList.add("hidden");
  document.getElementById("appShell").classList.remove("hidden");

  const chip = document.getElementById("authUserBadge");
  chip.textContent = user.email;
  chip.classList.remove("hidden");
  document.getElementById("logoutBtn").classList.remove("hidden");
}

function clearAuthSession(message = "") {
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
  state.authToken = null;
  state.authUser = null;
  localStorage.removeItem(LS_TOKEN);
  localStorage.removeItem(LS_USER);

  document.getElementById("authUserBadge").classList.add("hidden");
  document.getElementById("logoutBtn").classList.add("hidden");
  document.getElementById("appShell").classList.add("hidden");
  document.getElementById("authView").classList.remove("hidden");
  showAuthError(message);
}

async function handleAuthSubmit(e) {
  e.preventDefault();
  const email = document.getElementById("authEmail").value.trim().toLowerCase();
  const password = document.getElementById("authPassword").value;
  const confirm = document.getElementById("authConfirmPassword").value;
  showAuthError("");

  if (!email || !email.includes("@")) {
    showAuthError("Please enter a valid email address.");
    return;
  }
  if (!password || password.length < 6) {
    showAuthError("Password must be at least 6 characters long.");
    return;
  }
  if (state.authMode === "signup" && password !== confirm) {
    showAuthError("Passwords do not match.");
    return;
  }

  const btn = document.getElementById("authSubmitBtn");
  btn.disabled = true;
  btn.textContent = state.authMode === "signup" ? "Creating Account..." : "Signing In...";

  try {
    const endpoint = state.authMode === "signup" ? "/api/auth/signup" : "/api/auth/login";
    const res = await fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showAuthError(data.error || `Authentication failed (HTTP ${res.status}).`);
      return;
    }

    await saveLocalAccountMetadata(email, password);
    applyAuthenticatedSession(data.token, data.user);
    document.getElementById("authForm").reset();
    await fetchStatus();
  } catch (err) {
    showAuthError(`Connection error: ${err?.message || err}`);
  } finally {
    btn.disabled = false;
    btn.textContent =
      state.authMode === "signup" ? "Create Account & Issue JWT" : "Login with JWT";
  }
}

async function bootstrapSession() {
  const token = localStorage.getItem(LS_TOKEN);
  if (!token) {
    clearAuthSession();
    return;
  }
  try {
    const res = await fetch("/api/auth/me", {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!res.ok) {
      clearAuthSession("Your session expired. Please log in again.");
      return;
    }
    const data = await res.json();
    applyAuthenticatedSession(token, data.user);
    await fetchStatus();
  } catch (_) {
    clearAuthSession("Could not verify saved session. Please log in again.");
  }
}

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function highlightCode(code, language = "python") {
  const src = String(code ?? "");
  const isReact = language === "react" || language === "jsx" || language === "js";
  const tokenRe = isReact
    ? /(\/\/[^\n]*|\/\*[\s\S]*?\*\/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|\b(?:import|from|export|default|function|const|let|var|return|if|else|for|while|switch|case|break|async|await|try|catch|throw|new|true|false|null|undefined)\b|\b\d+(?:\.\d+)?\b|<\/?[A-Za-z][A-Za-z0-9.]*)/g
    : /(#[^\n]*|"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\b(?:import|from|as|def|class|return|if|elif|else|for|while|in|not|and|or|is|try|except|finally|raise|with|yield|lambda|pass|break|continue|True|False|None|async|await)\b|\b\d+(?:\.\d+)?\b)/g;

  let out = "";
  let lastIdx = 0;
  let match;
  while ((match = tokenRe.exec(src)) !== null) {
    out += esc(src.slice(lastIdx, match.index));
    const tok = match[0];
    let cls = "tok-kw";
    if (tok.startsWith("#") || tok.startsWith("//") || tok.startsWith("/*")) {
      cls = "tok-com";
    } else if (tok.startsWith('"') || tok.startsWith("'") || tok.startsWith("`")) {
      cls = "tok-str";
    } else if (tok.startsWith("<")) {
      cls = "tok-tag";
    } else if (/^\d/.test(tok)) {
      cls = "tok-num";
    }
    out += `<span class="${cls}">${esc(tok)}</span>`;
    lastIdx = tokenRe.lastIndex;
  }
  out += esc(src.slice(lastIdx));
  return out;
}

function setStatusPill(el, status) {
  if (!el) return;
  const st = status || "idle";
  el.className = `status-pill ${el.classList.contains("mini") ? "mini " : ""}${st}`;
  el.textContent = st.replace(/_/g, " ");
}

function formatMs(ms) {
  if (!ms) return "—";
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

function getAgentsMap() {
  if (state.activeRun?.agents) return state.activeRun.agents;
  const fallback = {};
  AGENT_META.forEach((m) => {
    fallback[m.id] = {
      ...m,
      status: "idle",
      input_summary: "Waiting for a pipeline run",
      output_summary: "No execution output yet",
      duration_ms: 0,
      details: {},
    };
  });
  return fallback;
}

function getSelectedRequirement() {
  const reqs = state.activeRun?.requirements || [];
  if (!reqs.length) return null;
  return reqs.find((r) => r.id === state.selectedReqId) || reqs[0];
}

async function fetchStatus({ syncActive = true, loadRecent = true } = {}) {
  const res = await fetch("/api/status", { cache: "no-store" });
  if (!res.ok) return;
  state.statusData = await res.json();
  renderSidebarEnv();
  renderSampleSelect();
  const recent = state.statusData.recent_runs || [];
  if (state.activeRun && syncActive) {
    const exists = recent.some((r) => r.run_id === state.activeRun.run_id);
    if (exists) {
      await loadRun(state.activeRun.run_id);
      return;
    }
    state.activeRun = null;
  }
  if (!state.activeRun && loadRecent && recent.length) {
    await loadRun(recent[0].run_id);
    return;
  }
  renderAll();
}

async function refreshEntireState() {
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
  state.activeRun = null;
  state.selectedReqId = null;
  state.selectedArtifactPath = null;
  state.selectedKbName = null;
  state.selectedFile = null;
  state.logFilter = "all";
  state.dismissedError = false;
  state.dismissedNotifyRunId = null;
  state.showNotifyBody = false;

  const logFilterEl = document.getElementById("logLevelFilter");
  if (logFilterEl) logFilterEl.value = "all";
  const fileInput = document.getElementById("brdFileInput");
  if (fileInput) fileInput.value = "";
  const fileBadge = document.getElementById("selectedFileBadge");
  if (fileBadge) {
    fileBadge.textContent = "";
    fileBadge.classList.add("hidden");
  }
  const pasteEl = document.getElementById("pasteContent");
  if (pasteEl) pasteEl.value = "";
  const autoCheck = document.getElementById("autoApproveCheck");
  if (autoCheck) autoCheck.checked = false;

  switchView("overview");
  await fetchStatus({ syncActive: false, loadRecent: false });
  await refreshArtifacts();
}

async function loadRun(runId) {
  const res = await fetch(`/api/runs/${encodeURIComponent(runId)}`, { cache: "no-store" });
  if (!res.ok) return;
  state.activeRun = await res.json();
  if (state.activeRun.status === "running" || state.activeRun.status === "queued") {
    subscribeRunEvents(runId);
  }
  renderAll();
}

function subscribeRunEvents(runId) {
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
  const es = new EventSource(`/api/runs/${encodeURIComponent(runId)}/events`);
  state.eventSource = es;

  es.addEventListener("state", (ev) => {
    state.activeRun = JSON.parse(ev.data);
    state.dismissedError = false;
    renderAll();
    if (["completed", "failed", "cancelled"].includes(state.activeRun.status)) {
      es.close();
      state.eventSource = null;
      refreshArtifacts();
    }
  });

  es.addEventListener("log", (ev) => {
    const entry = JSON.parse(ev.data);
    if (state.activeRun) {
      state.activeRun.logs = state.activeRun.logs || [];
      state.activeRun.logs.push(entry);
      renderLogs();
    }
  });
}

async function refreshArtifacts() {
  const res = await fetch("/api/artifacts", { cache: "no-store" });
  if (!res.ok || !state.statusData) return;
  state.statusData.artifacts = await res.json();
  renderSidebarEnv();
  renderArtifactsView();
  renderKpis();
}

function renderSidebarEnv() {
  const d = state.statusData;
  if (!d) return;
  document.getElementById("envProvider").textContent = d.provider || "—";
  document.getElementById("envModel").textContent = d.model || "—";
  document.getElementById("envKb").textContent = `${d.kb_count ?? 0} functions`;
  document.getElementById("envTracing").textContent = d.langfuse_active ? "Langfuse ON" : "Local only";
  const artFiles = d.artifacts?.files || [];
  document.getElementById("navArtifactCount").textContent = String(artFiles.length);
}

function renderSampleSelect() {
  const sel = document.getElementById("sampleSelect");
  const samples = state.statusData?.sample_brds || [];
  const prevVal = sel.value;
  if (samples.length) {
    sel.innerHTML = "";
    samples.forEach((s) => {
      const opt = document.createElement("option");
      opt.value = s.name;
      opt.textContent = `${s.name} (${(s.size / 1024).toFixed(1)} KB)`;
      sel.appendChild(opt);
    });
    if (prevVal && samples.some((s) => s.name === prevVal)) {
      sel.value = prevVal;
    }
  }
  const current = samples.find((s) => s.name === sel.value) || samples[0];
  document.getElementById("samplePreview").textContent =
    current?.preview || "No sample BRDs found in data/.";
}

function renderAll() {
  const run = state.activeRun;
  const agents = getAgentsMap();

  // Topbar status & sidebar mini pills
  setStatusPill(document.getElementById("runStatusBadge"), run?.status || "idle");
  AGENT_META.forEach((m) => {
    const pill = document.querySelector(`[data-agent-pill="${m.id}"]`);
    setStatusPill(pill, agents[m.id]?.status || "idle");
  });

  // Banners
  const approvalBanner = document.getElementById("approvalBanner");
  if (run?.status === "awaiting_approval") {
    const passedCount = (run.requirements || []).filter((r) => r.status === "passed").length;
    document.getElementById("approvalText").textContent =
      `${passedCount} validated artifact(s) from ${run.brd_name} passed A5 Judge and are waiting for your approval.`;
    approvalBanner.classList.remove("hidden");
  } else {
    approvalBanner.classList.add("hidden");
  }

  const errorBanner = document.getElementById("errorBanner");
  if (run?.status === "failed" && run.error && !state.dismissedError) {
    document.getElementById("errorText").textContent = run.error;
    errorBanner.classList.remove("hidden");
  } else {
    errorBanner.classList.add("hidden");
  }

  const notifyBanner = document.getElementById("notificationBanner");
  const notif = run?.email_notification;
  if (notif && state.dismissedNotifyRunId !== run.run_id) {
    const isSmtp = notif.status === "sent_smtp";
    document.getElementById("notifyTitle").textContent = isSmtp
      ? `Completion Email Sent to ${notif.to}`
      : `Completion Message Dispatched to ${notif.to}`;
    document.getElementById("notifyMeta").textContent = isSmtp
      ? `${notif.subject} · Delivered via SMTP at ${notif.ts}`
      : `${notif.subject} · Saved to local outbox (${notif.outbox_file})`;
    const bodyEl = document.getElementById("notifyBodyPreview");
    bodyEl.textContent = notif.body || "";
    bodyEl.classList.toggle("hidden", !state.showNotifyBody);
    document.getElementById("toggleNotifyBodyBtn").textContent = state.showNotifyBody
      ? "Hide Message"
      : "View Message";
    notifyBanner.classList.remove("hidden");
  } else {
    notifyBanner.classList.add("hidden");
  }

  renderKpis();
  renderPipelineDiagram();
  renderAgentCards();
  renderLogs();
  renderReqMatrix();
  if (state.view.startsWith("agent-")) {
    renderAgentDetail(state.view.replace("agent-", ""));
  }
  if (state.view === "artifacts") {
    renderArtifactsView();
  }
}

function renderKpis() {
  const run = state.activeRun;
  const artCount = state.statusData?.artifacts?.files?.length ?? 0;
  document.getElementById("kpiArtifacts").textContent = `${artCount} file${artCount === 1 ? "" : "s"}`;

  if (!run) {
    document.getElementById("kpiBrd").textContent = "None selected";
    document.getElementById("kpiProgressText").textContent = "Upload a BRD or pick a sample to run";
    document.getElementById("kpiReqs").textContent = "0 / 0";
    document.getElementById("kpiProgressBar").style.width = "0%";
    document.getElementById("kpiJudge").textContent = "0 passed";
    document.getElementById("kpiRetries").textContent = "0 retries triggered";
    return;
  }

  document.getElementById("kpiBrd").textContent = run.brd_name;
  document.getElementById("kpiProgressText").textContent =
    run.status === "running"
      ? `Active: ${run.current_agent || "Pipeline"} (req ${run.current_req_index}/${run.total_requirements || "?"})`
      : `Status: ${run.status.replace(/_/g, " ")}`;

  const total = run.total_requirements || 0;
  const done = (run.requirements || []).filter((r) => r.status === "passed" || r.status === "failed").length;
  const passed = (run.requirements || []).filter((r) => r.status === "passed").length;
  const retries = (run.requirements || []).reduce((acc, r) => acc + Math.max(0, (r.attempts?.length || 0) - 1), 0);

  document.getElementById("kpiReqs").textContent = `${done} / ${total}`;
  const pct = total > 0 ? Math.round((done / total) * 100) : 0;
  document.getElementById("kpiProgressBar").style.width = `${pct}%`;
  document.getElementById("kpiJudge").textContent = `${passed} passed`;
  document.getElementById("kpiRetries").textContent = `${retries} retr${retries === 1 ? "y" : "ies"} triggered`;
}

function renderPipelineDiagram() {
  const agents = getAgentsMap();
  const root = document.getElementById("pipelineDiagram");
  root.innerHTML = AGENT_META.map((m, idx) => {
    const a = agents[m.id] || {};
    const st = a.status || "idle";
    const arrow = idx < AGENT_META.length - 1 ? `<div class="pipe-arrow">→</div>` : "";
    return `
      <button class="pipe-node ${esc(st)}" data-jump-agent="${m.id}">
        <div class="pipe-top">
          <span class="agent-code">${m.id}</span>
          <span class="status-pill mini ${esc(st)}">${esc(st.replace(/_/g, " "))}</span>
        </div>
        <div class="pipe-name">${esc(m.name)}</div>
        <div class="pipe-role">${esc(m.role)}</div>
      </button>
      ${arrow}
    `;
  }).join("");

  root.querySelectorAll("[data-jump-agent]").forEach((btn) => {
    btn.addEventListener("click", () => switchView(`agent-${btn.dataset.jumpAgent}`));
  });
}

function renderAgentCards() {
  const agents = getAgentsMap();
  const root = document.getElementById("agentCardsGrid");
  root.innerHTML = AGENT_META.map((m) => {
    const a = agents[m.id] || {};
    const st = a.status || "idle";
    return `
      <div class="agent-card">
        <div class="agent-card-head">
          <div>
            <span class="agent-code">${m.id}</span>
            <strong style="margin-left:6px">${esc(m.name)}</strong>
          </div>
          <span class="status-pill mini ${esc(st)}">${esc(st.replace(/_/g, " "))}</span>
        </div>
        <div class="agent-io">
          <div class="io-box">
            <div class="io-k">INPUT</div>
            <div class="io-v">${esc(a.input_summary || "—")}</div>
          </div>
          <div class="io-box">
            <div class="io-k">OUTPUT</div>
            <div class="io-v">${esc(a.output_summary || "—")}</div>
          </div>
        </div>
        <div class="agent-card-foot">
          <span>Duration: ${formatMs(a.duration_ms)}</span>
          <button class="btn btn-ghost" data-inspect-agent="${m.id}">Inspect ${m.id} →</button>
        </div>
      </div>
    `;
  }).join("");

  root.querySelectorAll("[data-inspect-agent]").forEach((btn) => {
    btn.addEventListener("click", () => switchView(`agent-${btn.dataset.inspectAgent}`));
  });
}

function renderLogs() {
  const logs = state.activeRun?.logs || [];
  const filter = state.logFilter;
  const filtered = filter === "all" ? logs : logs.filter((l) => l.level === filter);
  const el = document.getElementById("liveLogs");

  if (!filtered.length) {
    el.innerHTML = `<div class="empty-state small">${logs.length ? "No logs match the selected level filter." : "No active run logs yet. Launch a BRD run to stream agent events."}</div>`;
    return;
  }

  el.innerHTML = filtered
    .map(
      (l) => `
      <div class="log-line">
        <span class="log-ts">${esc(l.ts)}</span>
        <span class="log-agent">[${esc(l.agent)}]</span>
        <span class="log-msg ${esc(l.level)}">${esc(l.message)}</span>
      </div>`
    )
    .join("");
  el.scrollTop = el.scrollHeight;
}

function renderReqMatrix() {
  const reqs = state.activeRun?.requirements || [];
  const root = document.getElementById("reqMatrixContainer");
  if (!reqs.length) {
    root.innerHTML = `<div class="empty-state">No requirements processed in this session yet. Start a run above to trace every requirement through A1–A6.</div>`;
    return;
  }

  root.innerHTML = `
    <div class="table-wrap">
      <table class="data-table">
        <thead>
          <tr>
            <th>Requirement</th>
            <th>A2 Layer &amp; Confidence</th>
            <th>A3 Citations</th>
            <th>A4 Artifact</th>
            <th>A5 Judge &amp; Retries</th>
            <th>Inspect</th>
          </tr>
        </thead>
        <tbody>
          ${reqs
            .map((r) => {
              const cls = r.classification;
              const layerHtml = cls
                ? `<span class="layer-chip ${esc(cls.layer)}">${esc(cls.layer)}</span>
                   <span class="mono" style="margin-left:6px;font-size:12px">${Math.round((cls.confidence || 0) * 100)}%</span>`
                : `<span class="status-pill mini idle">pending</span>`;
              const cites = (r.retrieved || []).map((s) => s.name).slice(0, 3).join(", ") || "—";
              const fileHtml = r.final_artifact
                ? `<span class="mono">${esc(r.final_artifact.filename)}</span>`
                : "—";
              const attempts = r.attempts?.length || 0;
              const verdictStatus = r.final_verdict
                ? r.final_verdict.passed
                  ? "passed"
                  : "failed"
                : r.status;
              return `
                <tr>
                  <td><strong>${esc(r.id)}</strong> · ${esc(r.title)}</td>
                  <td>${layerHtml}</td>
                  <td class="mono" style="font-size:12px">${esc(cites)}</td>
                  <td>${fileHtml}</td>
                  <td>
                    <span class="status-pill mini ${esc(verdictStatus)}">${esc(verdictStatus)}</span>
                    <span class="mono" style="font-size:11.5px;margin-left:6px">attempts=${attempts}</span>
                  </td>
                  <td>
                    <button class="btn btn-ghost" data-inspect-req="${esc(r.id)}">Details</button>
                  </td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    </div>
  `;

  root.querySelectorAll("[data-inspect-req]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedReqId = btn.dataset.inspectReq;
      switchView("agent-A4");
    });
  });
}

function renderReqSelectorPills(reqs, targetView) {
  if (!reqs.length) return "";
  const activeId = (getSelectedRequirement() || {}).id;
  return `
    <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:14px">
      ${reqs
        .map(
          (r) => `
          <button class="tab-btn ${r.id === activeId ? "active" : ""}" data-select-req="${esc(r.id)}" data-stay-view="${targetView}">
            ${esc(r.id)} (${esc(r.status)})
          </button>`
        )
        .join("")}
    </div>
  `;
}

function renderAgentDetail(agentId) {
  const root = document.getElementById("agentDetailContainer");
  const agents = getAgentsMap();
  const agent = agents[agentId] || {};
  const run = state.activeRun;
  const reqs = run?.requirements || [];
  const selectedReq = getSelectedRequirement();

  const headerHtml = `
    <div class="panel">
      <div class="panel-head">
        <div>
          <div style="display:flex;align-items:center;gap:10px">
            <span class="agent-code">${esc(agentId)}</span>
            <h2>${esc(agent.name || agentId)}</h2>
            <span class="status-pill ${esc(agent.status || "idle")}">${esc((agent.status || "idle").replace(/_/g, " "))}</span>
          </div>
          <div class="panel-sub" style="margin-top:4px">${esc(agent.role || "")} · Duration: ${formatMs(agent.duration_ms)}</div>
        </div>
        <button class="btn btn-ghost" id="backOverviewBtn">← Back to Overview</button>
      </div>
      <div class="split-grid">
        <div class="io-box"><div class="io-k">INPUT SUMMARY</div><div class="io-v">${esc(agent.input_summary || "—")}</div></div>
        <div class="io-box"><div class="io-k">OUTPUT SUMMARY</div><div class="io-v">${esc(agent.output_summary || "—")}</div></div>
      </div>
    </div>
  `;

  let bodyHtml = "";

  if (agentId === "A1") {
    const details = agent.details || {};
    const extracted = details.requirements || [];
    bodyHtml = `
      <div class="panel">
        <div class="panel-head">
          <div>
            <h2>BRD Ingestion &amp; Prompt-Injection Guardrail</h2>
            <span class="panel-sub">Extracts TS items + TC test cases via Pydantic schema and deterministic TC↔TS join</span>
          </div>
        </div>
        ${
          !run
            ? `<div class="empty-state">No BRD parsed yet. Start a run from Workflow Overview to inspect extracted requirements.</div>`
            : `
          <div class="score-grid">
            <div class="score-box"><div class="k">Document</div><div class="v" style="font-size:13px">${esc(run.brd_name)}</div></div>
            <div class="score-box"><div class="k">Characters</div><div class="v">${details.characters ?? run.brd_preview.length}</div></div>
            <div class="score-box"><div class="k">Chunks</div><div class="v">${details.chunks ?? 1}</div></div>
            <div class="score-box"><div class="k">Input Guardrail</div><div class="v" style="font-size:13px">${esc(details.guardrail || "checked")}</div></div>
          </div>
          ${
            extracted.length
              ? `<div class="table-wrap"><table class="data-table"><thead><tr><th>ID</th><th>Title &amp; Description</th><th>Acceptance Criteria</th><th>Provenance</th></tr></thead><tbody>
                ${extracted
                  .map(
                    (r) => `<tr>
                    <td class="mono"><strong>${esc(r.id)}</strong></td>
                    <td><strong>${esc(r.title)}</strong><div style="color:var(--text-soft);margin-top:3px">${esc(r.description)}</div></td>
                    <td>${(r.acceptance_criteria || []).map((c) => `<div>• ${esc(c)}</div>`).join("") || "—"}</td>
                    <td class="mono" style="font-size:12px">${esc(r.source || "—")}</td>
                  </tr>`
                  )
                  .join("")}
                </tbody></table></div>`
              : `<div class="empty-state">Waiting for A1 extraction results...</div>`
          }
          ${
            run.brd_preview
              ? `<h3 style="margin:18px 0 6px;font-size:13.5px">Raw BRD Source Preview</h3><pre class="code-preview mini">${esc(run.brd_preview)}</pre>`
              : ""
          }
        `
        }
      </div>
    `;
  } else if (agentId === "A2") {
    const classified = reqs.filter((r) => r.classification);
    bodyHtml = `
      <div class="panel">
        <div class="panel-head">
          <div>
            <h2>Requirement Classification &amp; Confidence Routing</h2>
            <span class="panel-sub">Few-shot LLM routing to frontend / backend / shared (confidence &lt; 0.60 escalates to shared)</span>
          </div>
        </div>
        ${
          !classified.length
            ? `<div class="empty-state">No classification decisions yet. Start a pipeline run to inspect A2 routing scores.</div>`
            : `<div class="table-wrap"><table class="data-table">
                <thead><tr><th>ID</th><th>Requirement</th><th>Layer</th><th>Confidence</th><th>Threshold Check</th></tr></thead>
                <tbody>
                  ${classified
                    .map((r) => {
                      const c = r.classification;
                      const pct = Math.round((c.confidence || 0) * 100);
                      return `<tr>
                        <td class="mono"><strong>${esc(r.id)}</strong></td>
                        <td>${esc(r.title)}</td>
                        <td><span class="layer-chip ${esc(c.layer)}">${esc(c.layer)}</span></td>
                        <td>
                          <span class="meter"><span class="meter-fill ${pct < 60 ? "low" : ""}" style="width:${pct}%"></span></span>
                          <span class="mono">${pct}%</span>
                        </td>
                        <td>${c.escalated ? `<span class="status-pill mini warning">escalated → shared</span>` : `<span class="status-pill mini passed">confident (≥ 60%)</span>`}</td>
                      </tr>`;
                    })
                    .join("")}
                </tbody>
              </table></div>`
        }
      </div>
    `;
  } else if (agentId === "A3") {
    const kbAll = state.statusData?.kb_functions || [];
    bodyHtml = `
      <div class="panel">
        <div class="panel-head">
          <div>
            <h2>Retrieved Knowledge Assets &amp; Citations</h2>
            <span class="panel-sub">Hybrid search (Chroma semantic vectors + BM25 keyword rank) merged via Reciprocal Rank Fusion</span>
          </div>
        </div>
        ${renderReqSelectorPills(reqs, "agent-A3")}
        ${
          selectedReq && selectedReq.retrieved?.length
            ? selectedReq.retrieved
                .map(
                  (s, i) => `
                <div class="attempt-card">
                  <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
                    <div>
                      <span class="mono" style="color:var(--text-muted)">#${i + 1}</span>
                      <strong style="margin-left:6px">${esc(s.name)}</strong>
                      <span class="layer-chip ${esc(s.layer)}" style="margin-left:8px">${esc(s.layer)}</span>
                    </div>
                    <div class="mono" style="font-size:12px;color:var(--text-soft)">Citation: ${esc(s.path)}</div>
                  </div>
                  <div style="margin:6px 0;color:var(--text-soft);font-size:12.5px">${esc(s.description || s.signature)}</div>
                  ${
                    s.source_code
                      ? `<pre class="code-preview mini">${highlightCode(s.source_code, s.layer === "frontend" ? "react" : "python")}</pre>`
                      : ""
                  }
                </div>`
                )
                .join("")
            : `<div class="empty-state">No retrieved KB snippets for the active requirement yet.</div>`
        }
      </div>
      <div class="panel">
        <div class="panel-head">
          <div>
            <h2>Seeded Knowledge Base Library (${kbAll.length} reusable functions)</h2>
            <span class="panel-sub">Available functions indexed in local Chroma for A3 retrieval</span>
          </div>
        </div>
        <div class="table-wrap"><table class="data-table"><thead><tr><th>Function</th><th>Layer</th><th>Source Path</th></tr></thead><tbody>
          ${kbAll
            .map(
              (f) => `<tr>
              <td class="mono"><strong>${esc(f.name)}</strong></td>
              <td><span class="layer-chip ${esc(f.layer)}">${esc(f.layer)}</span></td>
              <td class="mono" style="font-size:12px">${esc(f.path)}</td>
            </tr>`
            )
            .join("")}
        </tbody></table></div>
      </div>
    `;
  } else if (agentId === "A4") {
    const art = selectedReq?.final_artifact;
    const tokenBudget = agent.details?.token_budget || 6000;
    bodyHtml = `
      <div class="panel">
        <div class="panel-head">
          <div>
            <h2>Code Generator &amp; Syntax-Highlighted Viewer</h2>
            <span class="panel-sub">Relevance-first snippet context within ${tokenBudget} token budget · deterministic language &amp; filename</span>
          </div>
        </div>
        ${renderReqSelectorPills(reqs, "agent-A4")}
        ${
          art
            ? `
          <div class="score-grid">
            <div class="score-box"><div class="k">Filename</div><div class="v" style="font-size:13px">${esc(art.filename)}</div></div>
            <div class="score-box"><div class="k">Language</div><div class="v" style="font-size:14px">${esc(art.language)}</div></div>
            <div class="score-box"><div class="k">Lines</div><div class="v">${art.line_count ?? art.body.split("\n").length}</div></div>
            <div class="score-box"><div class="k">Tokens</div><div class="v">${art.token_count ?? "—"}</div></div>
          </div>
          ${art.notes ? `<div class="io-box" style="margin-bottom:12px"><div class="io-k">GENERATOR NOTES</div><div class="io-v">${esc(art.notes)}</div></div>` : ""}
          <div class="code-toolbar">
            <span class="mono">${esc(art.filename)}</span>
            <div style="display:flex;gap:8px">
              <button class="btn btn-ghost" id="copyGenCodeBtn">Copy Code</button>
            </div>
          </div>
          <pre class="code-preview">${highlightCode(art.body, art.language)}</pre>
        `
            : `<div class="empty-state">No generated artifact for this requirement yet.</div>`
        }
      </div>
    `;
  } else if (agentId === "A5") {
    const attempts = selectedReq?.attempts || [];
    bodyHtml = `
      <div class="panel">
        <div class="panel-head">
          <div>
            <h2>Judge Scores, Validation Checks &amp; Retry History</h2>
            <span class="panel-sub">Deterministic gate (AST / esbuild, ruff, isolated subprocess, output guardrail) + LLM rubric review (max ${state.statusData?.max_retries ?? 2} retries)</span>
          </div>
        </div>
        ${renderReqSelectorPills(reqs, "agent-A5")}
        ${
          attempts.length
            ? attempts
                .map((att) => {
                  const v = att.verdict;
                  const s = v?.scores || {};
                  const pillSt = v ? (v.passed ? "passed" : "failed") : "running";
                  return `
                  <div class="attempt-card">
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
                      <div>
                        <strong>Attempt ${att.attempt}</strong>
                        <span class="mono" style="margin-left:8px;color:var(--text-muted)">${esc(att.artifact?.filename || "")} · ${esc(att.ts)}</span>
                      </div>
                      <span class="status-pill mini ${pillSt}">${v ? (v.passed ? "passed" : "failed → feedback") : "judging..."}</span>
                    </div>
                    ${
                      v
                        ? `
                      <div class="score-grid">
                        <div class="score-box"><div class="k">Deterministic Gate</div><div class="v">${s.deterministic === 1 ? "PASS" : "FAIL"}</div></div>
                        <div class="score-box"><div class="k">Meets Requirement</div><div class="v">${s.meets_requirement !== undefined ? (s.meets_requirement === 1 ? "PASS" : "FAIL") : "—"}</div></div>
                        <div class="score-box"><div class="k">Satisfies Criteria</div><div class="v">${s.satisfies_criteria !== undefined ? (s.satisfies_criteria === 1 ? "PASS" : "FAIL") : "—"}</div></div>
                        <div class="score-box"><div class="k">Safe &amp; Idiomatic</div><div class="v">${s.safe_and_idiomatic !== undefined ? (s.safe_and_idiomatic === 1 ? "PASS" : "FAIL") : "—"}</div></div>
                      </div>
                      <div class="io-box"><div class="io-k">JUDGE FEEDBACK</div><div class="io-v">${esc(v.feedback || "—")}</div></div>
                    `
                        : `<div class="io-box" style="margin-top:8px"><div class="io-v">Running deterministic checks &amp; rubric evaluation...</div></div>`
                    }
                  </div>`;
                })
                .join("")
            : `<div class="empty-state">No judge evaluations recorded yet. Run a BRD to view scores and retry loops.</div>`
        }
      </div>
    `;
  } else if (agentId === "A6") {
    const deliv = run?.delivery || agent.details;
    const dir = deliv?.directory;
    const email = deliv?.email;
    const notif = run?.email_notification || deliv?.email_notification;
    const mem = run?.memory_recall || deliv?.memory_records || [];
    bodyHtml = `
      <div class="panel">
        <div class="panel-head">
          <div>
            <h2>Delivery Channels, Idempotency &amp; Cross-Run Memory</h2>
            <span class="panel-sub">SHA-256 manifest prevents duplicate rewrites; per-BRD memory recalls prior deliveries</span>
          </div>
          <div class="panel-actions">
            <a href="/api/artifacts/bundle.zip" class="btn btn-primary">Download Artifacts (.zip)</a>
          </div>
        </div>
        ${
          dir
            ? `
          <div class="score-grid">
            <div class="score-box"><div class="k">Written Files</div><div class="v">${dir.written?.length ?? 0}</div></div>
            <div class="score-box"><div class="k">Skipped (Identical)</div><div class="v">${dir.skipped?.length ?? 0}</div></div>
            <div class="score-box"><div class="k">Directory Errors</div><div class="v">${dir.errors?.length ?? 0}</div></div>
            <div class="score-box"><div class="k">Email Channel</div><div class="v" style="font-size:13px">${email?.written?.length ? "Sent" : email?.errors?.length ? "Error" : notif ? "Local Outbox" : "Skipped"}</div></div>
          </div>
          ${deliv.report ? `<h3 style="margin:14px 0 6px;font-size:13.5px">Rendered Run Report (report.md)</h3><pre class="code-preview mini">${esc(deliv.report)}</pre>` : ""}
        `
            : `<div class="empty-state">Delivery has not run for the current session yet. Open <strong>Delivered Artifacts</strong> to browse previously delivered files.</div>`
        }
        ${
          notif
            ? `<h3 style="margin:18px 0 8px;font-size:13.5px">Registered Email Notification (${esc(notif.to)})</h3>
               <div class="io-box" style="margin-bottom:8px">
                 <div class="io-k">${esc(notif.subject)} · ${esc(notif.status)}</div>
                 <div class="io-v mono" style="font-size:11.5px">${esc(notif.outbox_file || "")}</div>
               </div>
               <pre class="code-preview mini">${esc(notif.body || "")}</pre>`
            : ""
        }
        <h3 style="margin:18px 0 8px;font-size:13.5px">Cross-Run Memory Records (${mem.length})</h3>
        ${
          mem.length
            ? `<div class="table-wrap"><table class="data-table"><thead><tr><th>Project</th><th>Record</th><th>Metadata</th></tr></thead><tbody>
              ${mem.map((m) => `<tr><td class="mono">${esc(m.project)}</td><td>${esc(m.text)}</td><td class="mono" style="font-size:12px">${esc(JSON.stringify(m.metadata || {}))}</td></tr>`).join("")}
            </tbody></table></div>`
            : `<div class="empty-state small">No prior memory records recalled for this BRD yet.</div>`
        }
      </div>
    `;
  }

  root.innerHTML = headerHtml + bodyHtml;

  document.getElementById("backOverviewBtn")?.addEventListener("click", () => switchView("overview"));
  root.querySelectorAll("[data-select-req]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedReqId = btn.dataset.selectReq;
      renderAgentDetail(agentId);
    });
  });
  document.getElementById("copyGenCodeBtn")?.addEventListener("click", async () => {
    if (selectedReq?.final_artifact?.body) {
      await navigator.clipboard.writeText(selectedReq.final_artifact.body);
      const b = document.getElementById("copyGenCodeBtn");
      b.textContent = "Copied!";
      setTimeout(() => (b.textContent = "Copy Code"), 1400);
    }
  });
}

function renderArtifactsView() {
  const root = document.getElementById("artifactsExplorer");
  const artData = state.statusData?.artifacts || { files: [], manifest: {}, report: "" };
  const files = artData.files || [];

  if (!files.length) {
    root.innerHTML = `<div class="empty-state">No delivered artifacts found in <code>out/</code> yet. Run a BRD pipeline to generate and deliver files.</div>`;
    return;
  }

  const activeFile = files.find((f) => f.rel_path === state.selectedArtifactPath) || files[0];
  state.selectedArtifactPath = activeFile.rel_path;

  root.innerHTML = `
    <div class="detail-grid">
      <div class="list-stack">
        ${files
          .map(
            (f) => `
          <button class="list-item-btn ${f.rel_path === activeFile.rel_path ? "active" : ""}" data-art-path="${esc(f.rel_path)}">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">
              <strong class="mono" style="font-size:12.5px">${esc(f.filename)}</strong>
              <span class="layer-chip ${esc(f.layer)}">${esc(f.layer)}</span>
            </div>
            <div class="mono" style="font-size:11px;color:var(--text-muted);margin-top:4px">${(f.size / 1024).toFixed(1)} KB · sha256:${esc((f.sha256 || "").slice(0, 10) || "—")}</div>
          </button>`
          )
          .join("")}
      </div>
      <div>
        <div class="code-toolbar">
          <span class="mono">${esc(activeFile.rel_path)}</span>
          <div style="display:flex;gap:8px">
            <button class="btn btn-ghost" id="copyArtifactBtn">Copy</button>
            <a class="btn btn-primary" href="/api/artifacts/download?path=${encodeURIComponent(activeFile.rel_path)}">Download File</a>
          </div>
        </div>
        <pre class="code-preview">${highlightCode(activeFile.code, activeFile.language)}</pre>
        ${
          artData.report
            ? `<h3 style="margin:18px 0 6px;font-size:13.5px">Latest Run Report (out/report.md)</h3><pre class="code-preview mini">${esc(artData.report)}</pre>`
            : ""
        }
      </div>
    </div>
  `;

  root.querySelectorAll("[data-art-path]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedArtifactPath = btn.dataset.artPath;
      renderArtifactsView();
    });
  });
  document.getElementById("copyArtifactBtn")?.addEventListener("click", async () => {
    await navigator.clipboard.writeText(activeFile.code);
    const b = document.getElementById("copyArtifactBtn");
    b.textContent = "Copied!";
    setTimeout(() => (b.textContent = "Copy"), 1400);
  });
}

function switchView(viewName) {
  state.view = viewName;
  document.querySelectorAll(".nav-item").forEach((el) => {
    el.classList.toggle("active", el.dataset.view === viewName);
  });
  document.querySelectorAll(".view").forEach((el) => el.classList.remove("active"));

  if (viewName.startsWith("agent-")) {
    const agentId = viewName.replace("agent-", "");
    document.getElementById("view-agent").classList.add("active");
    const m = AGENT_META.find((a) => a.id === agentId);
    document.getElementById("pageTitle").textContent = `${agentId} · ${m ? m.name : "Agent"}`;
    document.getElementById("pageSubtitle").textContent = m ? m.role : "Agent execution details";
    renderAgentDetail(agentId);
  } else if (viewName === "artifacts") {
    document.getElementById("view-artifacts").classList.add("active");
    document.getElementById("pageTitle").textContent = "Delivered Artifacts";
    document.getElementById("pageSubtitle").textContent = "Inspect generated files, SHA-256 manifest hashes, and download bundles";
    renderArtifactsView();
    refreshArtifacts();
  } else {
    document.getElementById("view-overview").classList.add("active");
    document.getElementById("pageTitle").textContent = "Workflow Overview";
    document.getElementById("pageSubtitle").textContent =
      "End-to-end BRD-to-Code pipeline with grounded retrieval, bounded judge retries, and idempotent delivery";
  }
  closeMobileSidebar();
}

function closeMobileSidebar() {
  document.getElementById("sidebar").classList.remove("open");
  document.getElementById("sidebarBackdrop").classList.remove("open");
}

async function startPipelineRun() {
  const btn = document.getElementById("startRunBtn");
  const autoApprove = document.getElementById("autoApproveCheck").checked;
  btn.disabled = true;
  btn.textContent = "Starting...";

  try {
    let res;
    if (state.inputTab === "upload") {
      if (!state.selectedFile) {
        alert("Please select a BRD file (.md, .txt, .pdf, .docx) first.");
        return;
      }
      const fd = new FormData();
      fd.append("file", state.selectedFile);
      fd.append("auto_approve", String(autoApprove));
      res = await fetch("/api/runs", {
        method: "POST",
        headers: getAuthHeaders(),
        body: fd,
      });
    } else if (state.inputTab === "paste") {
      const text = document.getElementById("pasteContent").value.trim();
      const filename = document.getElementById("pasteFilename").value.trim() || "custom_brd.md";
      if (!text) {
        alert("Please paste BRD markdown content first.");
        return;
      }
      res = await fetch("/api/runs", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...getAuthHeaders() },
        body: JSON.stringify({ brd_text: text, filename, auto_approve: autoApprove }),
      });
    } else {
      const sampleName = document.getElementById("sampleSelect").value;
      res = await fetch("/api/runs", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...getAuthHeaders() },
        body: JSON.stringify({ sample_name: sampleName, auto_approve: autoApprove }),
      });
    }

    if (res.status === 401) {
      clearAuthSession("Your JWT session expired. Please sign in again.");
      return;
    }
    const data = await res.json();
    if (!res.ok) {
      alert(data.error || "Failed to start pipeline run.");
      return;
    }
    state.activeRun = data;
    state.selectedReqId = null;
    state.dismissedError = false;
    state.dismissedNotifyRunId = null;
    state.showNotifyBody = false;
    subscribeRunEvents(data.run_id);
    renderAll();
  } finally {
    btn.disabled = false;
    btn.textContent = "Run Code Factory";
  }
}

function initEvents() {
  document.querySelectorAll(".nav-item[data-view]").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  document.getElementById("openSidebarBtn").addEventListener("click", () => {
    document.getElementById("sidebar").classList.add("open");
    document.getElementById("sidebarBackdrop").classList.add("open");
  });
  document.getElementById("closeSidebarBtn").addEventListener("click", closeMobileSidebar);
  document.getElementById("sidebarBackdrop").addEventListener("click", closeMobileSidebar);

  document.getElementById("refreshBtn").addEventListener("click", async () => {
    const btn = document.getElementById("refreshBtn");
    btn.disabled = true;
    btn.textContent = "Refreshing...";
    try {
      await refreshEntireState();
      btn.textContent = "Refreshed";
      setTimeout(() => {
        if (!btn.disabled) btn.textContent = "Refresh";
      }, 1200);
    } finally {
      btn.disabled = false;
      if (btn.textContent === "Refreshing...") btn.textContent = "Refresh";
    }
  });
  document.getElementById("jumpRunBtn").addEventListener("click", () => {
    switchView("overview");
    document.getElementById("launchpadPanel").scrollIntoView({ behavior: "smooth" });
  });

  document.querySelectorAll("#inputTabs .tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.inputTab = btn.dataset.tab;
      document.querySelectorAll("#inputTabs .tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
      document.querySelectorAll(".tab-pane").forEach((p) => p.classList.toggle("active", p.id === `tab-${state.inputTab}`));
    });
  });

  document.getElementById("sampleSelect").addEventListener("change", renderSampleSelect);

  const dropZone = document.getElementById("dropZone");
  const fileInput = document.getElementById("brdFileInput");
  const selectFile = (file) => {
    if (!file) return;
    state.selectedFile = file;
    const badge = document.getElementById("selectedFileBadge");
    badge.textContent = `Selected: ${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
    badge.classList.remove("hidden");
  };
  dropZone.addEventListener("click", () => fileInput.click());
  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("dragover");
  });
  dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("dragover");
    selectFile(e.dataTransfer.files[0]);
  });
  fileInput.addEventListener("change", (e) => selectFile(e.target.files[0]));

  document.getElementById("startRunBtn").addEventListener("click", startPipelineRun);
  document.getElementById("logLevelFilter").addEventListener("change", (e) => {
    state.logFilter = e.target.value;
    renderLogs();
  });

  document.getElementById("approveDeliveryBtn").addEventListener("click", async () => {
    if (!state.activeRun) return;
    const res = await fetch(`/api/runs/${encodeURIComponent(state.activeRun.run_id)}/approve`, { method: "POST" });
    if (res.ok) {
      state.activeRun = await res.json();
      await refreshArtifacts();
      renderAll();
    }
  });
  document.getElementById("rejectDeliveryBtn").addEventListener("click", async () => {
    if (!state.activeRun) return;
    const res = await fetch(`/api/runs/${encodeURIComponent(state.activeRun.run_id)}/reject`, { method: "POST" });
    if (res.ok) {
      state.activeRun = await res.json();
      renderAll();
    }
  });
  document.getElementById("dismissErrorBtn").addEventListener("click", () => {
    state.dismissedError = true;
    renderAll();
  });

  document.getElementById("toggleNotifyBodyBtn").addEventListener("click", () => {
    state.showNotifyBody = !state.showNotifyBody;
    renderAll();
  });
  document.getElementById("dismissNotifyBtn").addEventListener("click", () => {
    if (state.activeRun) state.dismissedNotifyRunId = state.activeRun.run_id;
    renderAll();
  });

  document.querySelectorAll("#authTabs .tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => setAuthMode(btn.dataset.authMode));
  });
  document.getElementById("authForm").addEventListener("submit", handleAuthSubmit);
  document.getElementById("logoutBtn").addEventListener("click", () => clearAuthSession());
}

initEvents();
bootstrapSession();
