export async function fetchJson(url) {
  const res = await fetch(url);
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`${res.status} ${res.statusText}: ${text}`);
  }
  return res.json();
}

export function getApiBase(inputEl) {
  return inputEl.value.trim().replace(/\/$/, "");
}

export function setStatus(el, text, isError = false) {
  el.textContent = text;
  el.className = isError ? "status error" : "status";
}
