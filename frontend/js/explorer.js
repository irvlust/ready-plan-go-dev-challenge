import { fetchJson, getApiBase, setStatus } from "./shared.js";

const apiBaseInput = document.getElementById("apiBase");
const sectionEl = document.getElementById("section");
const filenameEl = document.getElementById("filename");
const contentEl = document.getElementById("artifactContent");
const statusEl = document.getElementById("status");
const loadBtn = document.getElementById("loadArtifact");
const configuredApiBase = window.APP_CONFIG?.apiBaseUrl || "http://127.0.0.1:8000";

if (!apiBaseInput.value.trim()) {
  apiBaseInput.value = configuredApiBase;
}

let manifest = null;

function refreshFilenameOptions() {
  const section = sectionEl.value;
  const files = manifest?.files?.[section] || [];
  filenameEl.innerHTML = "";
  for (const name of files) {
    const opt = document.createElement("option");
    opt.value = name;
    opt.textContent = name;
    filenameEl.appendChild(opt);
  }
}

async function loadManifest() {
  const base = getApiBase(apiBaseInput);
  manifest = await fetchJson(`${base}/api/manifest`);

  sectionEl.innerHTML = "";
  for (const section of Object.keys(manifest.files)) {
    const opt = document.createElement("option");
    opt.value = section;
    opt.textContent = section;
    sectionEl.appendChild(opt);
  }
  refreshFilenameOptions();
}

async function loadArtifact() {
  setStatus(statusEl, "Loading artifact...");
  try {
    const base = getApiBase(apiBaseInput);
    const section = sectionEl.value;
    const filename = filenameEl.value;
    const payload = await fetchJson(`${base}/api/artifacts/${section}/${filename}`);
    contentEl.textContent = JSON.stringify(payload, null, 2);
    setStatus(statusEl, "Loaded.");
  } catch (err) {
    setStatus(statusEl, `Failed to load artifact: ${err.message}`, true);
  }
}

sectionEl.addEventListener("change", refreshFilenameOptions);
loadBtn.addEventListener("click", loadArtifact);

(async function init() {
  try {
    await loadManifest();
    await loadArtifact();
  } catch (err) {
    setStatus(statusEl, `Init failed: ${err.message}`, true);
  }
})();
