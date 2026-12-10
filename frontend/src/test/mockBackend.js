import { vi } from "vitest";
import fixtures from "./fixtures.json";

// Fake credentials that exist only inside tests. They are not used anywhere in app code.
export const TEST_EMAIL = "tester@example.org";
export const TEST_PASSWORD = "test-only-password-123";
export const VALID_TOKEN = "test-token-valid";
export const TOKEN_STORAGE_KEY = "medisync.access_token";
export { fixtures };

const json = (status, body) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

/**
 * Installs a fake `fetch` that behaves like the real backend's auth rules:
 * protected routes need `Authorization: Bearer <valid token>` (otherwise 401),
 * paths listed in `forbidden` answer 403, login checks the fake credentials above.
 * Response bodies are real payloads captured from the running backend (fixtures.json).
 */
const DEFAULT_ANALYTICS = {
  summary: {
    analysis_date: "2026-12-08",
    history_window_days: 30,
    total_combinations_analyzed: 2,
    critical_stockout_risks: 1,
    high_stockout_risks: 0,
    medium_stockout_risks: 0,
    low_stockout_risks: 1,
    medicines_approaching_stockout: 1,
    expired_batches: 0,
    expiring_within_7_days: 0,
    expiring_within_30_days: 1,
    expiring_within_60_days: 1,
    total_expiring_batches: 1,
    total_quantity_at_expiry_risk: 720,
    total_potential_wastage_units: 480,
    medicines_requiring_attention: [],
  },
  forecast: {
    horizon_days: 30,
    history_start_date: "2026-11-08",
    history_end_date: "2026-12-07",
    forecast_start_date: "2026-12-08",
    forecast_end_date: "2027-01-06",
    prediction_notice: "Predicted demand derived from historical consumption records (not actual dispensing).",
    items: [
      {
        facility_id: 1,
        facility_code: "TN-CHE-001",
        facility_name: "Cauvery Metro Medical Centre",
        medicine_id: 1,
        medicine_code: "MED-AMX-001",
        medicine_name: "Amoxicillin 500mg",
        unit_of_measure: "capsules",
        usable_stock: 90,
        reserved_stock: 10,
        lookback_days: 30,
        recorded_days: 30,
        missing_days: 0,
        zero_consumption_days: 0,
        historical_total_consumed: 1260,
        average_daily_consumption: 42.0,
        weighted_moving_average_daily: 42.5,
        forecast_daily_demand: 42.5,
        horizon_days: 30,
        projected_demand: 1275.0,
        forecast_7d: 297.5,
        forecast_14d: 595.0,
        forecast_30d: 1275.0,
        days_of_stock_remaining: 2.1,
        estimated_stockout_date: "2026-12-10",
        spike_days_detected: 0,
        confidence_level: "HIGH",
        reliability_score: 0.91,
        data_status: "SUFFICIENT",
        trend_direction: "STABLE",
        is_prediction: true,
        history_start_date: "2026-11-08",
        history_end_date: "2026-12-07",
        forecast_start_date: "2026-12-08",
        forecast_end_date: "2027-01-06",
        forecast_method: "Weighted Moving Average",
        explanation: "Baseline WMA=42.50/day",
      },
    ],
    total: 1,
    limit: 25,
    offset: 0,
  },
  stockoutRisks: {
    analysis_date: "2026-12-08",
    items: [
      {
        facility_id: 1,
        facility_code: "TN-CHE-001",
        facility_name: "Cauvery Metro Medical Centre",
        medicine_id: 1,
        medicine_code: "MED-AMX-001",
        medicine_name: "Amoxicillin 500mg",
        unit_of_measure: "capsules",
        current_usable_quantity: 90,
        reserved_quantity: 10,
        only_expired_stock: false,
        safety_stock_level: 500,
        standard_supplier_lead_time: 7,
        average_daily_consumption: 42.0,
        forecast_daily_demand: 42.5,
        days_of_stock: 2.1,
        expected_stockout_date: "2026-12-10",
        projected_shortage_quantity: 1185,
        incoming_quantity: 600,
        earliest_incoming_arrival: "2026-12-13",
        incoming_arrives_before_stockout: false,
        has_delayed_shipment: true,
        data_status: "SUFFICIENT",
        risk_level: "CRITICAL",
        explanation: "Usable=90 -> 2.1d supply. Delayed shipment arrives after stockout.",
      },
    ],
    total: 1,
    critical_count: 1,
    high_count: 0,
    medium_count: 0,
    low_count: 0,
    limit: 25,
    offset: 0,
  },
  expiryRisks: {
    analysis_date: "2026-12-08",
    window_days: 30,
    expired_count: 0,
    within_7_days_count: 0,
    within_30_days_count: 1,
    within_60_days_count: 1,
    total_quantity_at_risk: 720,
    total_potential_wastage_units: 592,
    items: [
      {
        batch_id: 4,
        batch_number: "BN-MDU-CEF-EXP",
        facility_id: 3,
        facility_code: "TN-MDU-003",
        facility_name: "Vaigai District Specialty Clinic",
        medicine_id: 4,
        medicine_code: "MED-CEF-004",
        medicine_name: "Ceftriaxone 1g IV",
        unit_of_measure: "vials",
        batch_status: "EXPIRING_SOON",
        available_quantity: 720,
        reserved_quantity: 0,
        expiry_date: "2026-12-24",
        days_until_expiry: 16,
        expiry_window: "WITHIN_30_DAYS",
        fefo_rank: 1,
        facility_daily_demand: 8.0,
        expected_consumption_before_expiry: 128,
        estimated_excess_quantity: 592,
        potential_wastage_quantity: 592,
        expiry_risk_level: "CRITICAL",
        is_transfer_eligible: true,
        restriction_reason: null,
      },
    ],
    total: 1,
    limit: 25,
    offset: 0,
  },
};

export function installBackend({ forbidden = [], user = fixtures.user, routes: customRoutes = {} } = {}) {
  const state = {
    calls: [],
    validTokens: new Set([VALID_TOKEN]),
    forbidden: new Set(forbidden),
    networkDown: false,
    loginGate: null, // set to a Promise to hold the login response
    meGate: null, // set to a Promise to hold the /auth/me response
    user,
    routes: customRoutes,
  };

  const fetchMock = vi.fn(async (url, init = {}) => {
    const parsedUrl = new URL(url, "http://localhost");
    const path = parsedUrl.pathname.replace(/^\/api/, "");
    const search = parsedUrl.search;
    const method = (init.method || "GET").toUpperCase();
    const headers = init.headers || {};
    const auth = headers.Authorization || "";
    state.calls.push({ method, path, search, auth, body: init.body });

    if (state.networkDown) throw new TypeError("Failed to fetch");

    if (path === "/auth/login" && method === "POST") {
      if (state.loginGate) await state.loginGate;
      const { email, password } = JSON.parse(init.body);
      if (email === TEST_EMAIL && password === TEST_PASSWORD) {
        return json(200, {
          access_token: VALID_TOKEN,
          token_type: "bearer",
          expires_in: 3600,
          user: state.user,
        });
      }
      return json(401, { error: { code: "UNAUTHORIZED", message: "Invalid email or password." } });
    }

    if (path === "/health") return json(200, fixtures.health);

    const token = auth.startsWith("Bearer ") ? auth.slice(7) : "";
    if (!state.validTokens.has(token)) {
      return json(401, {
        error: { code: "UNAUTHORIZED", message: "Invalid or expired authentication token." },
      });
    }
    if (path === "/auth/me") {
      if (state.meGate) await state.meGate;
      return json(200, state.user);
    }
    if (state.forbidden.has(path)) {
      return json(403, {
        error: { code: "FORBIDDEN", message: "You do not have permission to perform this operation." },
      });
    }

    const routes = {
      "/facilities": fixtures.facilities,
      "/medicines": fixtures.medicines,
      "/inventory": fixtures.batches,
      "/inventory/summary": fixtures.summary,
      "/consumption": fixtures.consumption,
      "/shipments": fixtures.shipments,
      "/analytics/summary": DEFAULT_ANALYTICS.summary,
      "/analytics/forecast": DEFAULT_ANALYTICS.forecast,
      "/analytics/stockout-risks": DEFAULT_ANALYTICS.stockoutRisks,
      "/analytics/expiry-risks": DEFAULT_ANALYTICS.expiryRisks,
      "/redistribution/recommendations": {
        items: [],
        total: 0,
        limit: 50,
        offset: 0,
        shortage_facilities: [],
        surplus_donors: [],
        rejected_recommendations: [],
      },
      "/redistribution/recommendations/generate": {
        generated_count: 0,
        skipped_duplicate_count: 0,
        rejected_count: 0,
        items: [],
        shortage_facilities: [],
        surplus_donors: [],
        rejected_recommendations: [],
      },
      "/transfers": {
        items: [],
        total: 0,
        limit: 50,
        offset: 0,
      },
      "/procurement/recommendations": {
        items: [],
        total: 0,
        limit: 100,
        offset: 0,
      },
      "/procurement/summary": {
        total_recommendations: 0,
        pending_count: 0,
        approved_count: 0,
        rejected_count: 0,
        superseded_count: 0,
        critical_pending_count: 0,
        high_pending_count: 0,
        medium_pending_count: 0,
        low_pending_count: 0,
        total_suggested_quantity: 0,
        total_approved_quantity: 0,
        facilities_impacted: 0,
      },
      "/procurement/recommendations/generate": {
        generated_count: 0,
        superseded_count: 0,
        skipped_duplicate_count: 0,
        insufficient_data_count: 0,
        items: [],
        notices: [],
      },
      "/assistant/status": {
        assistant_name: "MediSync Intelligence Assistant",
        tagline: "Ask. Understand. Act with confidence.",
        enabled: true,
        configured: true,
        provider: "google-gemini",
        model: "gemini-2.5-flash",
        status: "READY",
        message: "MediSync Intelligence Assistant is ready.",
      },
      "/assistant/chat": {
        reply: "Verified inventory response.",
        sources: [],
        content_types: ["VERIFIED_DATA"],
        warnings: [],
        provider_status: "READY",
        model: "gemini-2.5-flash",
        context_metadata: {
          intent: "GENERAL_OVERVIEW",
          scoped_facility_id: null,
          retrieval_tools_used: ["get_facility_summary"],
          retrieved_record_count: 1,
          is_hypothetical_simulation: false,
          policy_blocked: false,
        },
      },
      ...state.routes,
    };
    const handler = routes[path];
    if (typeof handler === "function") {
      return json(200, handler(parsedUrl.searchParams, { method, body: init.body }));
    }
    if (handler) return json(200, handler);
    return json(404, { error: { code: "NOT_FOUND", message: "Not found." } });
  });

  vi.stubGlobal("fetch", fetchMock);
  return { state, fetchMock };
}
