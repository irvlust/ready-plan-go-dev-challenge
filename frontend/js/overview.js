import { fetchJson, getApiBase, setStatus } from "./shared.js";

const apiBaseInput = document.getElementById("apiBase");
const statusEl = document.getElementById("status");
const tableWrapEl = document.getElementById("summaryTableWrap");
const notesEl = document.getElementById("summaryNotes");
const titleEl = document.getElementById("summaryTitle");
const metaEl = document.getElementById("summaryMeta");
const loadBtn = document.getElementById("loadOverview");
const drilldownPanelEl = document.getElementById("drilldownPanel");
const drilldownTitleEl = document.getElementById("drilldownTitle");
const drilldownMetaEl = document.getElementById("drilldownMeta");
const drilldownContentEl = document.getElementById("drilldownContent");
const configuredApiBase = window.APP_CONFIG?.apiBaseUrl || "http://127.0.0.1:8000";

if (!apiBaseInput.value.trim()) {
  apiBaseInput.value = configuredApiBase;
}

function statusClass(value) {
  return value === "ok" ? "pill ok" : "pill review";
}

async function loadDrilldown(drilldownId) {
  setStatus(statusEl, `Loading drilldown: ${drilldownId}...`);
  try {
    const base = getApiBase(apiBaseInput);
    const payload = await fetchJson(`${base}/api/final-summary/drilldown/${encodeURIComponent(drilldownId)}`);
    drilldownTitleEl.textContent = payload.metric || "Review Details";

    const metaParts = [`Count: ${payload.count ?? 0}`];
    if (payload.total !== undefined) {
      metaParts.push(`Total: ${payload.total}`);
    }
    drilldownMetaEl.textContent = metaParts.join(" | ");
    drilldownContentEl.textContent = JSON.stringify(payload.records || [], null, 2);
    drilldownPanelEl.hidden = false;
    setStatus(statusEl, "Loaded.");
  } catch (err) {
    setStatus(statusEl, `Failed to load drilldown: ${err.message}`, true);
  }
}

function renderTable(rows) {
  const table = document.createElement("table");
  table.className = "summary-table";

  const thead = document.createElement("thead");
  thead.innerHTML = "<tr><th>Metric</th><th>Value</th><th>Status</th></tr>";

  const tbody = document.createElement("tbody");
  for (const row of rows) {
    const tr = document.createElement("tr");

    const metricTd = document.createElement("td");
    metricTd.textContent = row.metric;

    const valueTd = document.createElement("td");
    valueTd.textContent = String(row.value);

    const statusTd = document.createElement("td");
    if (row.status === "review" && row.drilldown_id) {
      const btn = document.createElement("button");
      btn.className = `${statusClass(row.status)} pill-button`;
      const countSuffix = Number.isFinite(row.review_count) ? ` (${row.review_count})` : "";
      btn.textContent = `${row.status}${countSuffix}`;
      btn.addEventListener("click", () => loadDrilldown(row.drilldown_id));
      statusTd.appendChild(btn);
    } else {
      const span = document.createElement("span");
      span.className = statusClass(row.status);
      span.textContent = row.status;
      statusTd.appendChild(span);
    }

    tr.append(metricTd, valueTd, statusTd);
    tbody.appendChild(tr);
  }

  table.append(thead, tbody);
  return table;
}

async function loadOverview() {
  setStatus(statusEl, "Loading final summary...");
  tableWrapEl.innerHTML = "";
  notesEl.innerHTML = "";
  drilldownPanelEl.hidden = true;
  drilldownContentEl.textContent = "";

  try {
    const base = getApiBase(apiBaseInput);
    const payload = await fetchJson(`${base}/api/final-summary`);

    titleEl.textContent = payload.title;
    metaEl.textContent = `Generated: ${payload.generated_at}`;
    tableWrapEl.appendChild(renderTable(payload.rows || []));

    for (const note of payload.notes || []) {
      const li = document.createElement("li");
      li.textContent = note;
      notesEl.appendChild(li);
    }

    setStatus(statusEl, "Loaded.");
  } catch (err) {
    setStatus(statusEl, `Failed to load final summary: ${err.message}`, true);
  }
}

loadBtn.addEventListener("click", loadOverview);
loadOverview();
