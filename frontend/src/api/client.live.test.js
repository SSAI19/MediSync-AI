// Opt-in contract test: runs the REAL client against a REAL running backend.
// Skipped unless these variables are set (so `npm test` never needs a server):
//   MEDISYNC_E2E_URL, MEDISYNC_E2E_EMAIL, MEDISYNC_E2E_PASSWORD
//   (optional) MEDISYNC_E2E_FM_EMAIL = a Facility Manager that shares the same password
import { beforeAll, describe, expect, it, vi } from "vitest";

const { MEDISYNC_E2E_URL: url, MEDISYNC_E2E_EMAIL: email, MEDISYNC_E2E_PASSWORD: password } = process.env;
const fmEmail = process.env.MEDISYNC_E2E_FM_EMAIL;

describe.skipIf(!url || !email || !password)("live backend contract", () => {
  let api;
  let storage;
  let ApiError;

  beforeAll(async () => {
    vi.stubEnv("VITE_API_BASE_URL", url);
    vi.resetModules();
    ({ api, ApiError } = await import("./client"));
    storage = await import("../auth/tokenStorage");
  });

  it("rejects protected calls without a token", async () => {
    storage.clearToken();
    await expect(api.getFacilities()).rejects.toMatchObject({ status: 401 });
  });

  it("rejects bad credentials with the generic message", async () => {
    await expect(api.login({ email, password: "definitely-wrong" })).rejects.toMatchObject({
      status: 401,
      message: "Invalid email or password.",
    });
  });

  it("logs in and calls every endpoint the dashboard uses", async () => {
    const login = await api.login({ email, password });
    expect(Object.keys(login).sort()).toEqual(["access_token", "expires_in", "token_type", "user"]);
    expect(login.token_type).toBe("bearer");
    storage.setToken(login.access_token);

    expect((await api.getMe()).email).toBe(login.user.email);
    expect((await api.getHealth()).status).toBe("ok");
    expect((await api.getFacilities({ limit: 100 })).total).toBeGreaterThan(0);
    expect((await api.getMedicines({ limit: 100 })).total).toBeGreaterThan(0);
    expect(await api.getInventorySummary({ facility_id: "" })).toHaveProperty("total_facilities");
    expect((await api.getInventoryBatches({ limit: 8 })).items.length).toBeGreaterThan(0);
    expect((await api.getConsumptionAnalytics({ days: 90 })).daily_totals.length).toBeGreaterThan(0);
    expect(await api.getIncomingShipments({ limit: 20 })).toHaveProperty("items");
    expect((await api.getColdChainReadings()).items.length).toBeGreaterThan(0);
    expect(await api.getNotifications()).toHaveProperty("items");
  });

  it("treats a tampered token as 401", async () => {
    storage.setToken("tampered.token.value");
    await expect(api.getFacilities()).rejects.toBeInstanceOf(ApiError);
    await expect(api.getFacilities()).rejects.toMatchObject({ status: 401 });
  });

  it.skipIf(!fmEmail)("returns 403 (not 401) when a Facility Manager tries to modify stock", async () => {
    storage.clearToken();
    const login = await api.login({ email: fmEmail, password });
    storage.setToken(login.access_token);
    const error = await api.createInventoryBatch({ facility_id: 1 }).catch((e) => e);
    expect(error.status).toBe(403);
    expect(await api.getFacilities()).toHaveProperty("items"); // session still valid
  });
});
