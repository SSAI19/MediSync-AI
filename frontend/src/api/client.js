import { getToken } from "../auth/tokenStorage";

// Base URL of the backend API. Defaults to "/api" (the Vite dev proxy in vite.config.js).
// Set VITE_API_BASE_URL for a deployed backend, e.g. https://your-backend.onrender.com/api
function resolveApiBase(rawBase) {
  const trimmed = (rawBase && rawBase.trim() ? rawBase.trim() : "/api").replace(/\/+$/, "");
  if (/^https?:\/\//i.test(trimmed)) {
    try {
      const parsed = new URL(trimmed);
      if (parsed.pathname === "" || parsed.pathname === "/") {
        return `${trimmed}/api`;
      }
    } catch {
      // Fall back to the trimmed value if URL parsing fails.
    }
  }
  return trimmed;
}

const configuredBase = import.meta.env?.VITE_API_BASE_URL;
export const API_BASE = resolveApiBase(configuredBase);

export class ApiError extends Error {
  constructor(message, { status = 0, code = null } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status; // 0 means the server could not be reached
    this.code = code;
  }
}

// Called with the token that was used whenever a request comes back 401, so the auth
// layer can end the session. It is registered by AuthProvider.
let unauthorizedHandler = null;
export function setUnauthorizedHandler(handler) {
  unauthorizedHandler = handler;
}

const FALLBACK_MESSAGES = {
  401: "Your session has expired. Please sign in again.",
  403: "You do not have permission to perform this action.",
};

async function request(path, { auth = true, headers, ...init } = {}) {
  const token = auth ? getToken() : null;

  let response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(headers || {}),
      },
    });
  } catch {
    throw new ApiError("Unable to reach the MediSync AI server. Check your connection and try again.", {
      code: "NETWORK_ERROR",
    });
  }

  if (!response.ok) {
    let message = FALLBACK_MESSAGES[response.status] || `Request failed (${response.status})`;
    let code = null;
    try {
      const data = await response.json();
      if (data?.error?.message) message = data.error.message;
      if (data?.error?.code) code = data.error.code;
    } catch {
      // Non-JSON error body: keep the fallback message.
    }
    // A 401 on a protected call means the session is over. 403 does NOT end it:
    // the user is signed in, just not allowed to do this one thing.
    if (response.status === 401 && auth && unauthorizedHandler) {
      unauthorizedHandler(token);
    }
    throw new ApiError(message, { status: response.status, code });
  }

  try {
    return await response.json();
  } catch {
    throw new ApiError("The server returned an unexpected response.", { status: response.status });
  }
}

function buildQuery(params = {}) {
  const searchParams = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") {
      searchParams.set(key, String(value));
    }
  });
  const qs = searchParams.toString();
  return qs ? `?${qs}` : "";
}

export const api = {
  // Authentication. login never sends a token and never triggers the 401 session handler:
  // a 401 there just means "wrong email or password".
  login: ({ email, password }) =>
    request("/auth/login", { method: "POST", auth: false, body: JSON.stringify({ email, password }) }),
  getMe: () => request("/auth/me"),

  getHealth: () => request("/health"),
  getFacilities: (params) => request(`/facilities${buildQuery(params)}`),
  getMedicines: (params) => request(`/medicines${buildQuery(params)}`),
  getInventorySummary: (params) => request(`/inventory/summary${buildQuery(params)}`),
  getInventoryBatches: (params) => request(`/inventory${buildQuery(params)}`),
  getConsumptionAnalytics: (params) => request(`/consumption${buildQuery(params)}`),
  getIncomingShipments: (params) => request(`/shipments${buildQuery(params)}`),
  getColdChainReadings: (params) => request(`/cold-chain/readings${buildQuery(params)}`),
  getNotifications: (params) => request(`/notifications${buildQuery(params)}`),
  getAnalyticsSummary: (params) => request(`/analytics/summary${buildQuery(params)}`),
  getAnalyticsForecast: (params) => request(`/analytics/forecast${buildQuery(params)}`),
  getStockoutRisks: (params) => request(`/analytics/stockout-risks${buildQuery(params)}`),
  getExpiryRisks: (params) => request(`/analytics/expiry-risks${buildQuery(params)}`),
  getRedistributionRecommendations: (params) =>
    request(`/redistribution/recommendations${buildQuery(params)}`),
  getRedistributionRecommendation: (id) => request(`/redistribution/recommendations/${id}`),
  generateRedistributionRecommendations: (payload = {}) =>
    request("/redistribution/recommendations/generate", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getTransfers: (params) => request(`/transfers${buildQuery(params)}`),
  approveTransfer: (id, payload = {}) =>
    request(`/transfers/${id}/approve`, { method: "POST", body: JSON.stringify(payload) }),
  rejectTransfer: (id, payload = {}) =>
    request(`/transfers/${id}/reject`, { method: "POST", body: JSON.stringify(payload) }),
  dispatchTransfer: (id, payload = {}) =>
    request(`/transfers/${id}/dispatch`, { method: "POST", body: JSON.stringify(payload) }),
  receiveTransfer: (id, payload = {}) =>
    request(`/transfers/${id}/receive`, { method: "POST", body: JSON.stringify(payload) }),
  cancelTransfer: (id, payload = {}) =>
    request(`/transfers/${id}/cancel`, { method: "POST", body: JSON.stringify(payload) }),
  getProcurementRecommendations: (params) =>
    request(`/procurement/recommendations${buildQuery(params)}`),
  getProcurementSummary: (params) => request(`/procurement/summary${buildQuery(params)}`),
  getProcurementRecommendation: (id) => request(`/procurement/recommendations/${id}`),
  generateProcurementRecommendations: (payload = {}) =>
    request("/procurement/recommendations/generate", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  approveProcurementRecommendation: (id, payload = {}) =>
    request(`/procurement/recommendations/${id}/approve`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  rejectProcurementRecommendation: (id, payload = {}) =>
    request(`/procurement/recommendations/${id}/reject`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getAssistantStatus: () => request("/assistant/status"),
  sendAssistantMessage: (payload) =>
    request("/assistant/chat", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  createInventoryBatch: (payload) =>
    request("/inventory", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
