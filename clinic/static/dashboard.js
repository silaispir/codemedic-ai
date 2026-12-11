"use strict";

const $ = (id) => document.getElementById(id);
const checkLabels = {
  baseline_reproduces_fault: "originalFault",
  candidate_handles_empty_quote: "candidateFault",
  positive_quotes_unchanged: "preservesQuotes",
};
const signalLabels = { error: "signalError", latency: "signalLatency" };
const apiMessages = {
  "A passing validation is required before review.": "requiresPass",
  "A passing validation is required before publication.": "requiresPass",
  "This proposal already has a recorded decision.": "alreadyDecided",
  "Approval for the configured repository must be recorded first.": "requiresApproval",
  "GitHub publication is disabled in this instance.": "publicationDisabled",
  "No registered repair matches the observed evidence.": "noRepair",
  "Incident not found.": "incidentMissing",
};
const ui = { data: null, detail: null, selected: null, busy: false, key: "", noticeTimer: null,
  updating: false, connection: "connecting" };
let language = "tr";
let dateTime, number, decimal, percent;

function t(key, values = {}) {
  return translations[key][language === "tr" ? 0 : 1].replace(
    /\{(\w+)\}/g, (_, field) => String(values[field]),
  );
}

function setLanguage(value) {
  language = value === "en" ? "en" : "tr";
  const locale = language === "en" ? "en-US" : "tr-TR";
  dateTime = new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "medium" });
  number = new Intl.NumberFormat(locale);
  decimal = new Intl.NumberFormat(locale, { maximumFractionDigits: 5 });
  percent = new Intl.NumberFormat(locale, { style: "percent", maximumFractionDigits: 1 });
  document.documentElement.lang = language;
  document.title = t("title");
  $("language").value = language;
  document.querySelectorAll("[data-text]").forEach((node) => { node.textContent = t(node.dataset.text); });
  document.querySelectorAll("[data-label]").forEach((node) => node.setAttribute("aria-label", t(node.dataset.label)));
  $("connection").textContent = t(ui.connection);
  $("metric-error-desc").textContent = t("recent");
  $("detail-subtitle").textContent = t("detailSelect");
  $("activity").setAttribute("aria-label", t("chartLabel"));
  if (ui.data) {
    overview(ui.data);
    incidentList(ui.data.incidents);
    incidentDetail(ui.detail?.id === ui.selected ? ui.detail : null);
  } else {
    drawChart();
  }
}

class ConsoleRequestError extends Error {
  constructor(status, detail) {
    super(detail);
    this.status = status;
  }
}

function errorMessage(error) {
  if (!(error instanceof ConsoleRequestError)) return t("networkFailed");
  if (error.status === 401) return t("invalidKey");
  const key = apiMessages[error.message];
  if (key) return t(key);
  return language === "en" && error.message ? error.message : t("requestFailed", { status: error.status });
}

function element(tag, value, className) {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value;
  if (className) node.className = className;
  return node;
}

async function request(path, options) {
  const response = await fetch(path, { cache: "no-store", ...options });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    throw new ConsoleRequestError(response.status, typeof payload.detail === "string" ? payload.detail : "");
  }
  return response.json();
}

function showNotice(message) {
  $("notice").textContent = message;
  clearTimeout(ui.noticeTimer);
  ui.noticeTimer = setTimeout(() => { $("notice").textContent = ""; }, 7000);
}

function drawChart() {
  const canvas = $("activity");
  const samples = ui.data?.observations ?? [];
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const context = canvas.getContext("2d");
  context.scale(ratio, ratio);
  $("chart-empty").hidden = samples.length > 0;
  if (!samples.length) canvas.setAttribute("aria-label", t("chartLabel"));
  if (!samples.length || width < 100) return;
  const measuredMax = Math.max(...samples.map((sample) => sample.duration_ms));
  const maximum = Math.max(measuredMax, 0.01);
  const step = 10 ** Math.floor(Math.log10(maximum));
  const ceiling = Math.ceil(maximum / step) * step;
  const left = 66, right = width - 24, top = 14, bottom = height - 31;
  const y = (duration) => bottom - (bottom - top) * duration / ceiling;
  const x = (index) => samples.length === 1 ? (left + right) / 2 :
    left + (right - left) * index / (samples.length - 1);
  context.font = "11px system-ui";
  context.fillStyle = "#a5b0bb";
  context.strokeStyle = "#2a343d";
  for (let tick = 0; tick <= 4; tick += 1) {
    const value = ceiling * tick / 4;
    const py = y(value);
    context.beginPath();
    context.moveTo(left, py);
    context.lineTo(right, py);
    context.stroke();
    context.fillText(`${decimal.format(Number(value.toPrecision(3)))} ms`, 12, py + 3);
  }
  context.fillText(t("oldest"), left, height - 10);
  context.textAlign = "right";
  context.fillText(t("newest"), right, height - 10);
  context.strokeStyle = "#8fe8be";
  context.lineWidth = 1.4;
  context.beginPath();
  samples.forEach((sample, index) => {
    if (index === 0) context.moveTo(x(index), y(sample.duration_ms));
    else context.lineTo(x(index), y(sample.duration_ms));
  });
  context.stroke();
  const anomaly = (sample) => Object.keys(sample.signals).length > 0;
  samples.forEach((sample, index) => {
    const anomalous = anomaly(sample);
    context.fillStyle = anomalous ? "#ffae88" : "#8fe8be";
    context.beginPath();
    context.arc(x(index), y(sample.duration_ms), anomalous ? 4 : 2, 0, Math.PI * 2);
    context.fill();
  });
  canvas.setAttribute("aria-label", t("chartSummary", { count: number.format(samples.length),
    max: decimal.format(measuredMax), anomalies: number.format(samples.filter(anomaly).length) }));
}

function overview(data) {
  const samples = data.observations;
  $("metric-routes").textContent = number.format(data.routes.length);
  $("metric-requests").textContent = number.format(data.routes.reduce((total, route) => total + route.count, 0));
  $("metric-incidents").textContent = number.format(data.active_incidents);
  const failures = samples.filter((sample) => sample.status_code >= 500).length;
  $("metric-error").textContent = samples.length ? percent.format(failures / samples.length) : "—";
  $("metric-error-desc").textContent = samples.length
    ? t("recentCount", { failures: number.format(failures), total: number.format(samples.length) }) : t("recent");
  drawChart();
}

function incidentList(incidents) {
  const box = $("incident-list");
  const focusedId = document.activeElement?.dataset.incident;
  $("incident-count").textContent = number.format(incidents.length);
  box.replaceChildren();
  if (!incidents.length) box.append(element("p", t("noIncidents"), "empty"));
  incidents.forEach((record) => {
    const button = element("button", undefined, "incident-row");
    button.type = "button";
    button.dataset.incident = record.id;
    button.setAttribute("aria-pressed", String(record.id === ui.selected));
    button.setAttribute("aria-controls", "incident-detail");
    const title = element("span", undefined, "row-title");
    title.append(element("span", record.service), element("span", t(record.state), `chip ${record.state}`));
    const signals = record.signal_types.map((signal) => t(signalLabels[signal])).join(", ");
    const count = t("countAnomalies", { count: number.format(record.anomaly_count) });
    const timestamp = element("time", dateTime.format(new Date(record.opened_at)), "row-meta");
    timestamp.dateTime = record.opened_at;
    button.append(title, element("span", `${record.route} · ${signals} · ${count}`, "row-meta"), timestamp);
    button.addEventListener("click", () => {
      ui.selected = record.id;
      refresh();
      if (window.matchMedia("(max-width: 780px)").matches) $("detail-panel").scrollIntoView();
    });
    box.append(button);
    if (focusedId === record.id) button.focus({ preventScroll: true });
  });
}

function detailsSection(title) {
  const section = element("section");
  section.append(element("h3", title));
  return section;
}

function evidenceSection(record) {
  const section = detailsSection(t("evidence", { count: number.format(record.anomaly_count) }));
  for (const evidence of record.evidence.slice().reverse()) {
    const details = element("details");
    const received = dateTime.format(new Date(evidence.received_at));
    details.append(element("summary", `HTTP ${evidence.status_code} · ${decimal.format(evidence.duration_ms)} ms · ${received}`),
      element("p", t("trace", { id: evidence.trace_id })));
    const signals = element("ul");
    for (const [signal, value] of Object.entries(evidence.signals)) {
      signals.append(element("li", t("signalEvidence", { signal: t(signalLabels[signal]),
        observed: decimal.format(value.observed), expected: decimal.format(value.expected), score: decimal.format(value.z) })));
    }
    details.append(signals);
    for (const log of evidence.logs) {
      const root = record.root_cause;
      const known = root && log.code === root.log_code ? ruleText(root, "log_message") : undefined;
      const message = known ?? log.message;
      details.append(element("p", `${log.code} · ${message}`));
    }
    section.append(details);
  }
  return section;
}

async function act(incidentId, operation, payload) {
  if (!ui.key) { showNotice(t("enterKey")); $("review-key")?.focus(); return; }
  if (ui.busy) return;
  ui.busy = true;
  const buttons = $("incident-detail").querySelectorAll("button");
  buttons.forEach((button) => { button.disabled = true; });
  try {
    await request(`/api/incidents/${incidentId}/${operation}`, {
      method: "POST", headers: { "X-Review-Key": ui.key, "Content-Type": "application/json" },
      body: payload ? JSON.stringify(payload) : undefined,
    });
    const notices = { proposal: "queued", decision: "decisionRecorded", publish: "draftOpened" };
    showNotice(t(notices[operation]));
  } catch (error) {
    showNotice(errorMessage(error));
  } finally {
    ui.busy = false;
    await refresh();
    $("incident-detail").querySelectorAll("button").forEach((button) => { button.disabled = false; });
  }
}

// Rule texts arrive as {tr, en}. Records written before the rule registry hold
// plain English strings; the original quote rule keeps its translated copy.
const legacyQuote = { summary: "quoteCause", basis: "quoteBasis", log_message: "quoteLog" };

function ruleText(root, field) {
  const value = root?.[field];
  if (value && typeof value === "object") return value[language] ?? value.en;
  if (root?.rule === "quote-empty-v1" && legacyQuote[field]) return t(legacyQuote[field]);
  return value || undefined;
}

function checkLabel(proposal, name) {
  const label = proposal.check_labels?.[name];
  if (label) return label[language] ?? label.en;
  return checkLabels[name] ? t(checkLabels[name]) : name;
}

function repairSection(record) {
  const proposal = record.proposal;
  const section = detailsSection(t("repair"));
  if (!record.root_cause || record.root_cause.has_repair === false) {
    section.append(element("p", t("noRepair")));
    return section;
  }
  const controls = element("div", undefined, "controls");
  const key = element("input");
  key.type = "password";
  key.id = "review-key";
  key.autocomplete = "off";
  key.value = ui.key;
  key.addEventListener("input", () => { ui.key = key.value; });
  const keyLabel = element("label", t("reviewerKey"));
  keyLabel.append(key);
  const button = (label, operation, payload, primary = false) => {
    if (!controls.childElementCount) controls.append(keyLabel);
    const action = element("button", label, primary ? "primary" : undefined);
    action.type = "button";
    action.disabled = ui.busy;
    action.addEventListener("click", () => act(record.id, operation, payload));
    controls.append(action);
  };
  if (!proposal) {
    section.append(element("p", t("validatePrompt")));
    button(t("validate"), "proposal", undefined, true);
  } else {
    const validation = proposal.validation;
    const suffix = validation.elapsed_ms === undefined ? "" : ` · ${number.format(validation.elapsed_ms)} ms`;
    section.append(element("p", `${t(validation.state)}${suffix}`));
    if (validation.checks) {
      const list = element("ul");
      Object.entries(validation.checks).forEach(([name, passed]) => {
        list.append(element("li", `${t(passed ? "checkPassed" : "checkFailed")} · ${checkLabel(proposal, name)}`));
      });
      section.append(list);
    }
    const diff = element("details");
    diff.append(element("summary", t("patch", { file: proposal.target ?? "demo_service/pricing.py" })), element("pre", proposal.diff));
    section.append(diff);
    if (["failed", "expired", "obsolete"].includes(validation.state)) {
      button(t("retry"), "proposal", undefined, true);
    }
    if (validation.state === "passed" && !proposal.decision) {
      if (ui.data.publish_target) section.append(element("p", t("pullTarget", { repo: ui.data.publish_target })));
      button(t("approve"), "decision", { action: "approve" }, true);
      button(t("reject"), "decision", { action: "reject" });
    }
    if (proposal.decision) {
      const decision = t(proposal.decision.action === "approve" ? "approved" : "rejected");
      section.append(element("p", `${decision} · ${dateTime.format(new Date(proposal.decision.at))}`));
      if (proposal.publication) {
        const link = element("a", t("pullLink", { number: proposal.publication.number }), "publication");
        const url = new URL(proposal.publication.url);
        if (url.origin === "https://github.com") {
          link.href = url.href;
          link.target = "_blank";
          link.rel = "noopener";
          section.append(link);
        }
      } else if (proposal.decision.action === "approve" && validation.state === "passed") {
        if (ui.data.publish_target && proposal.decision.repository === ui.data.publish_target) {
          button(t("openDraft"), "publish", undefined, true);
        } else {
          section.append(element("p", t("localDecision")));
        }
      }
    }
  }
  if (controls.childElementCount) {
    section.append(controls);
    if (ui.data.demo_review_key) {
      const hint = element("p", `${t("demoKey")} · `, "key-hint");
      hint.id = "review-key-hint";
      hint.append(element("code", "local-demo-review"));
      key.setAttribute("aria-describedby", hint.id);
      section.append(hint);
    }
  }
  return section;
}

function incidentDetail(record) {
  const container = $("incident-detail");
  const signature = JSON.stringify([language, record, ui.data.publish_target, ui.data.demo_review_key]);
  if (container.dataset.signature === signature) return;
  container.dataset.signature = signature;
  const state = $("detail-state");
  state.hidden = !record;
  $("detail-subtitle").textContent = record ? `${record.service} · ${record.route} · ${record.release}` :
    t("detailSelect");
  if (!record) { container.replaceChildren(element("p", t("detailEmpty"), "empty")); return; }
  state.textContent = t(record.state);
  state.className = `chip ${record.state}`;
  const body = element("div", undefined, "detail-body");
  const cause = detailsSection(t("cause"));
  const root = record.root_cause;
  cause.append(element("p", ruleText(root, "summary") ?? t("noCause")));
  if (root) {
    cause.append(element("p", ruleText(root, "basis") ?? ""),
      element("p", `${root.log_code} · ${t("trace", { id: root.trace_id })}`));
  }
  body.append(cause, evidenceSection(record), repairSection(record));
  const refocusKey = document.activeElement?.id === "review-key";
  container.replaceChildren(body);
  if (refocusKey) $("review-key")?.focus({ preventScroll: true });
}

async function refresh() {
  if (ui.updating) { ui.refreshQueued = true; return; }
  if (ui.busy) return;
  ui.updating = true;
  try {
    const data = await request("/api/dashboard");
    ui.data = data;
    if (!data.incidents.some((record) => record.id === ui.selected)) ui.selected = data.incidents[0]?.id ?? null;
    overview(data);
    incidentList(data.incidents);
    const selected = ui.selected;
    const record = selected ? await request(`/api/incidents/${selected}`) : null;
    if (selected === ui.selected && !ui.busy) {
      ui.detail = record;
      incidentDetail(record);
    }
    ui.connection = "connected";
    $("connection").textContent = t(ui.connection);
    $("connection-dot").classList.add("connected");
  } catch (error) {
    ui.connection = "disconnected";
    $("connection").textContent = t(ui.connection);
    $("connection-dot").classList.remove("connected");
    showNotice(errorMessage(error));
  } finally {
    ui.updating = false;
    if (ui.refreshQueued) {
      ui.refreshQueued = false;
      refresh();
    }
  }
}

$("refresh").addEventListener("click", refresh);
$("language").addEventListener("change", (event) => {
  setLanguage(event.target.value);
  try { localStorage.setItem("codemedic.language", language); } catch {}
});
let preference;
try { preference = localStorage.getItem("codemedic.language"); } catch {}
setLanguage(preference);
new ResizeObserver(drawChart).observe($("activity"));
setInterval(refresh, 4000);
refresh();
