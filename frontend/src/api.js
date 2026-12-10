const BASE = "/api";

async function req(path, opts = {}) {
  const res = await fetch(BASE + path, {
    headers: opts.body instanceof FormData ? {} : { "Content-Type": "application/json" },
    ...opts,
  });
  const text = await res.text();
  let data;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) {
    const msg = (data && (data.detail || data.message)) || `Request failed (${res.status})`;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

export const api = {
  plant: () => req("/plant"),
  overview: (days = 30) => req(`/overview?days=${days}`),
  assets: () => req("/assets"),
  asset: (code, days = 30) => req(`/assets/${code}?window_days=${days}`),
  shifts: (code, limit = 60) => req(`/assets/${code}/shifts?limit=${limit}`),
  risk: (code) => req(`/assets/${code}/risk`),
  maintenanceWindow: (code, days = 14, repair = 90) =>
    req(`/assets/${code}/maintenance-window?window_days=${days}&planned_repair_min=${repair}`),
  alerts: (state) => req(`/alerts${state ? `?state=${state}` : ""}`),
  refreshAlerts: () => req("/alerts/refresh", { method: "POST" }),
  ackAlert: (id, actor, note) =>
    req(`/alerts/${id}/acknowledge`, { method: "POST", body: JSON.stringify({ actor, note }) }),
  closeAlert: (id, actor, reason, outcome) =>
    req(`/alerts/${id}/close`, { method: "POST", body: JSON.stringify({ actor, reason, outcome }) }),
  workOrders: (status) => req(`/work-orders${status ? `?status=${status}` : ""}`),
  createWO: (body) => req("/work-orders", { method: "POST", body: JSON.stringify(body) }),
  closeWO: (id, body) => req(`/work-orders/${id}/close`, { method: "POST", body: JSON.stringify(body) }),
  decisions: () => req("/decisions"),
  addDecision: (body) => req("/decisions", { method: "POST", body: JSON.stringify(body) }),
  simulate: (body) => req("/scenarios/simulate", { method: "POST", body: JSON.stringify(body) }),
  scenarios: () => req("/scenarios"),
  imports: () => req("/imports"),
  upload: (file) => {
    const fd = new FormData();
    fd.append("file", file);
    return req("/imports/upload", { method: "POST", body: fd });
  },
  parseNote: (text) => req("/parse-note", { method: "POST", body: JSON.stringify({ text }) }),
  confirmNote: (body) => req("/confirm-note", { method: "POST", body: JSON.stringify(body) }),
  models: () => req("/models"),
  retrain: () => req("/models/retrain", { method: "POST" }),
  benchmarkPredict: (body) => req("/benchmark/predict", { method: "POST", body: JSON.stringify(body) }),
  trust: () => req("/trust"),
  policy: () => req("/policy"),
  brief: () => req("/brief"),
};
