const BASE = "/api";
const TOKEN_KEY = "qi_token";
const USER_KEY = "qi_user";

let token = localStorage.getItem(TOKEN_KEY) || null;

export class ApiError extends Error {
  constructor(status, message, payload) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.payload = payload;
  }
}

export function loadSession() {
  try {
    const storedToken = localStorage.getItem(TOKEN_KEY);
    const user = JSON.parse(localStorage.getItem(USER_KEY) || "null");
    if (storedToken && user) return { token: storedToken, user };
  } catch {
    /* corrupted storage - treat as logged out */
  }
  return null;
}

export function persistSession(session) {
  token = session?.token || null;
  if (session) {
    localStorage.setItem(TOKEN_KEY, session.token);
    localStorage.setItem(USER_KEY, JSON.stringify(session.user));
  } else {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  }
}

function formatDetail(detail) {
  if (!detail) return "Request failed";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => `${(d.loc || []).slice(1).join(".") || "input"}: ${d.msg}`)
      .join("; ");
  }
  return JSON.stringify(detail);
}

async function request(path, { method = "GET", body, headers = {}, auth = true } = {}) {
  const finalHeaders = { ...headers };
  if (body !== undefined) finalHeaders["Content-Type"] = "application/json";
  if (auth && token) finalHeaders.Authorization = `Bearer ${token}`;

  let response;
  try {
    response = await fetch(`${BASE}${path}`, {
      method,
      headers: finalHeaders,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Is the backend running on :8080?");
  }

  const text = await response.text();
  let payload = null;
  try {
    payload = text ? JSON.parse(text) : null;
  } catch {
    payload = { detail: text };
  }
  if (!response.ok) {
    throw new ApiError(response.status, formatDetail(payload?.detail), payload);
  }
  return payload;
}

const qs = (params) => {
  const clean = new URLSearchParams();
  Object.entries(params || {}).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") clean.set(key, value);
  });
  const str = clean.toString();
  return str ? `?${str}` : "";
};

const enc = encodeURIComponent;

export const api = {
  users: () => request("/users", { auth: false }),
  specs: () => request("/specs"),
  login: (name, pin) => request("/auth/login", { method: "POST", body: { name, pin }, auth: false }),
  me: () => request("/auth/me"),
  logout: () => request("/auth/logout", { method: "POST" }),

  lots: (params) => request(`/lots${qs(params)}`),
  lot: (id) => request(`/lots/${enc(id)}`),
  genealogy: (id) => request(`/lots/${enc(id)}/genealogy`),
  createLot: (body) => request("/lots", { method: "POST", body }),

  inspect: (id, body) => request(`/lots/${enc(id)}/inspections`, { method: "POST", body }),
  inspections: (id) => request(`/inspections${qs({ lot_id: id })}`),
  voidInspection: (inspId, reason) =>
    request(`/inspections/${enc(inspId)}/void`, { method: "POST", body: { reason } }),
  split: (id, body) => request(`/lots/${enc(id)}/split`, { method: "POST", body }),
  quarantine: (id, reason) =>
    request(`/lots/${enc(id)}/quarantine`, { method: "POST", body: { reason } }),
  containment: (id, decision, note) =>
    request(`/lots/${enc(id)}/containment`, { method: "POST", body: { decision, note } }),
  finalize: (id, result, note) =>
    request(`/lots/${enc(id)}/finalize`, { method: "POST", body: { result, note } }),
  dispatch: (id, note) =>
    request(`/lots/${enc(id)}/dispatch`, { method: "POST", body: { note } }),
  dispatchCheck: (id, apiKey) =>
    request(
      `/dispatch/check/${enc(id)}`,
      apiKey ? { headers: { "X-API-Key": apiKey }, auth: false } : {}
    ),

  dashboard: () => request("/dashboard/summary"),
  audit: (limit = 200) => request(`/audit${qs({ limit })}`),
  conservation: () => request("/admin/conservation"),
  verifyAudit: () => request("/admin/audit/verify"),
};
