import { describe, expect, it, vi } from "vitest";
import { setToken } from "../auth/tokenStorage";
import { ApiError, api, setUnauthorizedHandler } from "./client";
import { TEST_EMAIL, TEST_PASSWORD, VALID_TOKEN, installBackend } from "../test/mockBackend";

describe("API client", () => {
  it("attaches the Bearer token to protected requests and keeps Content-Type", async () => {
    const { state } = installBackend();
    setToken(VALID_TOKEN);
    await api.getFacilities({ limit: 5 });
    const call = state.calls.at(-1);
    expect(call.path).toBe("/facilities");
    expect(call.auth).toBe(`Bearer ${VALID_TOKEN}`);
  });

  it("does not drop default headers when a caller passes its own", async () => {
    const { fetchMock } = installBackend();
    setToken(VALID_TOKEN);
    await api.createInventoryBatch({}).catch(() => {});
    const headers = fetchMock.mock.calls.at(-1)[1].headers;
    expect(headers["Content-Type"]).toBe("application/json");
    expect(headers.Authorization).toBe(`Bearer ${VALID_TOKEN}`);
  });

  it("sends no Authorization header when there is no token", async () => {
    const { state } = installBackend();
    await api.getFacilities().catch(() => {});
    expect(state.calls.at(-1).auth).toBe("");
  });

  it("never sends a stored token to the login endpoint and ignores its 401 for session purposes", async () => {
    const { state } = installBackend();
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    setToken(VALID_TOKEN);
    await expect(api.login({ email: TEST_EMAIL, password: "wrong" })).rejects.toMatchObject({
      status: 401,
      message: "Invalid email or password.",
    });
    expect(state.calls.at(-1).auth).toBe("");
    expect(handler).not.toHaveBeenCalled();
    setUnauthorizedHandler(null);
  });

  it("reports the token that was rejected when a protected call returns 401", async () => {
    installBackend();
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    setToken("not-a-valid-token");
    await expect(api.getMe()).rejects.toMatchObject({ status: 401 });
    expect(handler).toHaveBeenCalledWith("not-a-valid-token");
    setUnauthorizedHandler(null);
  });

  it("raises a permission error on 403 without ending the session", async () => {
    installBackend({ forbidden: ["/inventory"] });
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    setToken(VALID_TOKEN);
    const error = await api.getInventoryBatches().catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(403);
    expect(error.message).toMatch(/permission/i);
    expect(handler).not.toHaveBeenCalled();
    setUnauthorizedHandler(null);
  });

  it("turns a network failure into a friendly ApiError", async () => {
    const { state } = installBackend();
    state.networkDown = true;
    setToken(VALID_TOKEN);
    const error = await api.getFacilities().catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(0);
    expect(error.message).toMatch(/unable to reach/i);
  });

  it("uses /api by default and VITE_API_BASE_URL when set (trailing slash trimmed)", async () => {
    expect((await import("./client")).API_BASE).toBe("/api");
    vi.stubEnv("VITE_API_BASE_URL", "https://backend.example.org/api/");
    vi.resetModules();
    expect((await import("./client")).API_BASE).toBe("https://backend.example.org/api");
    vi.stubEnv("VITE_API_BASE_URL", "https://medisync-backend.onrender.com/");
    vi.resetModules();
    expect((await import("./client")).API_BASE).toBe("https://medisync-backend.onrender.com/api");
  });

  it("exposes the login credentials only in the request body", async () => {
    const { state } = installBackend();
    await api.login({ email: TEST_EMAIL, password: TEST_PASSWORD });
    const call = state.calls.at(-1);
    expect(call.path).toBe("/auth/login");
    expect(JSON.parse(call.body)).toEqual({ email: TEST_EMAIL, password: TEST_PASSWORD });
    expect(call.auth).toBe("");
  });

  it("calls predictive analytics endpoints with Bearer token and query parameters", async () => {
    const { state } = installBackend();
    setToken(VALID_TOKEN);
    await api.getAnalyticsSummary({ facility_id: 1, medicine_id: 2 });
    expect(state.calls.at(-1)).toMatchObject({
      path: "/analytics/summary",
      search: "?facility_id=1&medicine_id=2",
      auth: `Bearer ${VALID_TOKEN}`,
    });
    await api.getAnalyticsForecast({ horizon_days: 14, facility_id: 1 });
    expect(state.calls.at(-1)).toMatchObject({
      path: "/analytics/forecast",
      search: "?horizon_days=14&facility_id=1",
    });
    await api.getStockoutRisks({ risk_level: "CRITICAL" });
    expect(state.calls.at(-1)).toMatchObject({
      path: "/analytics/stockout-risks",
      search: "?risk_level=CRITICAL",
    });
    await api.getExpiryRisks({ days: 60 });
    expect(state.calls.at(-1)).toMatchObject({
      path: "/analytics/expiry-risks",
      search: "?days=60",
    });
  });

  it("calls redistribution and transfer endpoints with Bearer token", async () => {
    const { state } = installBackend();
    setToken(VALID_TOKEN);
    await api.getRedistributionRecommendations({ status: "PENDING_APPROVAL" });
    expect(state.calls.at(-1)).toMatchObject({
      path: "/redistribution/recommendations",
      search: "?status=PENDING_APPROVAL",
      auth: `Bearer ${VALID_TOKEN}`,
    });
    await api.generateRedistributionRecommendations({ facility_id: 1 });
    expect(state.calls.at(-1)).toMatchObject({
      method: "POST",
      path: "/redistribution/recommendations/generate",
      auth: `Bearer ${VALID_TOKEN}`,
    });
    await api.getTransfers({ facility_id: 1 });
    expect(state.calls.at(-1)).toMatchObject({
      path: "/transfers",
      search: "?facility_id=1",
    });
  });

  it("calls procurement endpoints with Bearer token and query parameters", async () => {
    const { state } = installBackend();
    setToken(VALID_TOKEN);
    await api.getProcurementRecommendations({ urgency: "CRITICAL", status: "PENDING_APPROVAL" });
    expect(state.calls.at(-1)).toMatchObject({
      path: "/procurement/recommendations",
      search: "?urgency=CRITICAL&status=PENDING_APPROVAL",
      auth: `Bearer ${VALID_TOKEN}`,
    });
    await api.getProcurementSummary({ facility_id: 1 });
    expect(state.calls.at(-1)).toMatchObject({
      path: "/procurement/summary",
      search: "?facility_id=1",
    });
    await api.generateProcurementRecommendations({ facility_id: 1 });
    expect(state.calls.at(-1)).toMatchObject({
      method: "POST",
      path: "/procurement/recommendations/generate",
      auth: `Bearer ${VALID_TOKEN}`,
    });
  });

  it("calls AI assistant status and chat endpoints with Bearer token", async () => {
    const { state } = installBackend();
    setToken(VALID_TOKEN);
    await api.getAssistantStatus();
    expect(state.calls.at(-1)).toMatchObject({
      method: "GET",
      path: "/assistant/status",
      auth: `Bearer ${VALID_TOKEN}`,
    });
    await api.sendAssistantMessage({ message: "Show critical stock alerts." });
    expect(state.calls.at(-1)).toMatchObject({
      method: "POST",
      path: "/assistant/chat",
      auth: `Bearer ${VALID_TOKEN}`,
    });
  });
});
