"use strict";

const $ = (id) => document.getElementById(id);
const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "medium" });
const number = new Intl.NumberFormat();
const labels = {
  baseline_reproduces_fault: "Baseline reproduces HTTP 500",
  candidate_handles_empty_quote: "Candidate returns HTTP 422 for zero quantity",
  positive_quotes_unchanged: "Valid quotes retain the same output",
};
const ui = { data: null, selected: null, busy: false, key: "", noticeTimer: null, updating: false };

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
    throw new Error(typeof payload.detail === "string" ? payload.detail : `HTTP ${response.status}`);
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
    context.fillText(`${Number(value.toPrecision(3))} ms`, 12, py + 3);
  }
  context.fillText("Oldest", left, height - 10);
  context.textAlign = "right";
  context.fillText("Latest", right, height - 10);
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
  canvas.setAttribute("aria-label", `${samples.length} requests, up to ${measuredMax} milliseconds, ${samples.filter(anomaly).length} anomalies.`);
}

function overview(data) {
  const samples = data.observations;
  $("metric-routes").textContent = number.format(data.routes.length);
  $("metric-requests").textContent = number.format(data.routes.reduce((total, route) => total + route.count, 0));
  $("metric-incidents").textContent = number.format(data.active_incidents);
  const failures = samples.filter((sample) => sample.status_code >= 500).length;
  $("metric-error").textContent = samples.length ? `${(100 * failures / samples.length).toFixed(1)}%` : "—";
  $("metric-error-desc").textContent = samples.length ? `${failures} of ${samples.length} recent requests` : "Latest requests";
  drawChart();
}

function incidentList(incidents) {
  const box = $("incident-list");
  const focusedId = document.activeElement?.dataset.incident;
  $("incident-count").textContent = incidents.length;
  box.replaceChildren();
  if (!incidents.length) box.append(element("p", "No anomalies have opened an incident.", "empty"));
  incidents.forEach((record) => {
    const button = element("button", undefined, "incident-row");
    button.type = "button";
    button.dataset.incident = record.id;
    button.setAttribute("aria-pressed", String(record.id === ui.selected));
    const title = element("span", undefined, "row-title");
    title.append(element("span", record.service), element("span", record.state, `chip ${record.state}`));
    button.append(title, element("span", `${record.route} · ${record.signal_types.join(", ")} · ${record.anomaly_count} abnormal`, "row-meta"));
    button.addEventListener("click", () => { ui.selected = record.id; refresh(); });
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
  const section = detailsSection(`Evidence · ${record.anomaly_count} anomalous requests`);
  for (const evidence of record.evidence.slice().reverse()) {
    const details = element("details");
    const received = dateTime.format(new Date(evidence.received_at));
    details.append(element("summary", `HTTP ${evidence.status_code} · ${evidence.duration_ms} ms · ${received}`),
      element("p", `Trace ${evidence.trace_id}`));
    const signals = element("ul");
    for (const [signal, value] of Object.entries(evidence.signals)) {
      signals.append(element("li", `${signal}: observed ${value.observed}, baseline ${value.expected}, z = ${value.z}`));
    }
    details.append(signals);
    for (const log of evidence.logs) details.append(element("p", `${log.code} · ${log.message}`));
    section.append(details);
  }
  return section;
}

async function act(incidentId, operation, payload) {
  if (!ui.key) { showNotice("Enter the reviewer key to continue."); $("review-key")?.focus(); return; }
  ui.busy = true;
  const buttons = $("incident-detail").querySelectorAll("button");
  buttons.forEach((button) => { button.disabled = true; });
  try {
    await request(`/api/incidents/${incidentId}/${operation}`, {
      method: "POST", headers: { "X-Review-Key": ui.key, "Content-Type": "application/json" },
      body: payload ? JSON.stringify(payload) : undefined,
    });
    showNotice(operation === "proposal" ? "Validation queued." :
      operation === "decision" ? "Review decision recorded." : "Draft pull request opened.");
  } catch (error) {
    showNotice(error.message);
  } finally {
    ui.busy = false;
    await refresh();
    buttons.forEach((button) => { button.disabled = false; });
  }
}

function repairSection(record) {
  const proposal = record.proposal;
  const section = detailsSection("Repair proposal");
  if (!record.root_cause) {
    section.append(element("p", "No registered repair matches the observed evidence."));
    return section;
  }
  const controls = element("div", undefined, "controls");
  const key = element("input");
  key.type = "password";
  key.id = "review-key";
  key.autocomplete = "off";
  key.value = ui.key;
  key.addEventListener("input", () => { ui.key = key.value; });
  const keyLabel = element("label", "Reviewer key");
  keyLabel.append(key);
  const button = (label, operation, payload, primary = false) => {
    if (!controls.childElementCount) controls.append(keyLabel);
    const action = element("button", label, primary ? "primary" : undefined);
    action.type = "button";
    action.addEventListener("click", () => act(record.id, operation, payload));
    controls.append(action);
  };
  if (!proposal) {
    section.append(element("p", "Validate the registered change before review."));
    button("Run isolated validation", "proposal", undefined, true);
  } else {
    const validation = proposal.validation;
    const suffix = validation.elapsed_ms === undefined ? "" : ` · ${validation.elapsed_ms} ms`;
    section.append(element("p", `Validation ${validation.state}${suffix}`));
    if (validation.checks) {
      const list = element("ul");
      Object.entries(validation.checks).forEach(([name, passed]) => {
        list.append(element("li", `${passed ? "Passed" : "Failed"} · ${labels[name] || name}`));
      });
      section.append(list);
    }
    const diff = element("details");
    diff.append(element("summary", "View patch · demo_service/pricing.py"), element("pre", proposal.diff));
    section.append(diff);
    if (["failed", "expired", "obsolete"].includes(validation.state)) {
      button("Retry isolated validation", "proposal", undefined, true);
    }
    if (validation.state === "passed" && !proposal.decision) {
      if (ui.data.publish_target) section.append(element("p", `Draft PR target · ${ui.data.publish_target}`));
      button("Approve", "decision", { action: "approve" }, true);
      button("Reject", "decision", { action: "reject" });
    }
    if (proposal.decision) {
      section.append(element("p", `Review ${proposal.decision.action === "approve" ? "approved" : "rejected"} · ${dateTime.format(new Date(proposal.decision.at))}`));
      if (proposal.publication) {
        const link = element("a", `Draft pull request #${proposal.publication.number}`, "publication");
        const url = new URL(proposal.publication.url);
        if (url.origin === "https://github.com") {
          link.href = url.href;
          link.target = "_blank";
          link.rel = "noopener";
          section.append(link);
        }
      } else if (proposal.decision.action === "approve" && validation.state === "passed") {
        if (ui.data.publish_target && proposal.decision.repository === ui.data.publish_target) {
          button("Open draft PR", "publish", undefined, true);
        } else {
          section.append(element("p", "This approval is recorded locally. No GitHub target was approved for this instance."));
        }
      }
    }
  }
  if (controls.childElementCount) section.append(controls);
  return section;
}

function incidentDetail(record) {
  const container = $("incident-detail");
  const signature = JSON.stringify([record, ui.data.publish_target]);
  if (container.dataset.signature === signature) return;
  container.dataset.signature = signature;
  const state = $("detail-state");
  state.hidden = !record;
  $("detail-subtitle").textContent = record ? `${record.service} · ${record.route} · ${record.release}` :
    "Select an incident to inspect its evidence.";
  if (!record) { container.replaceChildren(element("p", "Incident evidence will appear here.", "empty")); return; }
  state.textContent = record.state;
  state.className = `chip ${record.state}`;
  const body = element("div", undefined, "detail-body");
  const cause = detailsSection("Root cause hypothesis");
  cause.append(element("p", record.root_cause?.summary || "The anomaly has no matching error signature."));
  if (record.root_cause) {
    cause.append(element("p", record.root_cause.basis),
      element("p", `${record.root_cause.log_code} · trace ${record.root_cause.trace_id}`));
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
    if (selected === ui.selected && !ui.busy) incidentDetail(record);
    $("connection").textContent = "API connected";
    $("connection-dot").classList.add("connected");
  } catch (error) {
    $("connection").textContent = "API unavailable";
    $("connection-dot").classList.remove("connected");
    showNotice(error.message);
  } finally {
    ui.updating = false;
    if (ui.refreshQueued) {
      ui.refreshQueued = false;
      refresh();
    }
  }
}

$("refresh").addEventListener("click", refresh);
new ResizeObserver(drawChart).observe($("activity"));
setInterval(refresh, 4000);
refresh();
