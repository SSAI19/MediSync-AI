import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { setToken } from "../../auth/tokenStorage";
import { VALID_TOKEN, fixtures, installBackend } from "../../test/mockBackend";
import { PredictiveIntelligencePanel } from "./PredictiveIntelligencePanel";

describe("PredictiveIntelligencePanel", () => {
  it("renders loading state, then backend analytics KPIs, prediction labels, stockout risks, and FEFO expiry rows", async () => {
    installBackend();
    setToken(VALID_TOKEN);

    render(<PredictiveIntelligencePanel selectedFacilityId="" medicines={fixtures.medicines.items} />);

    expect(
      screen.getByText(/Computing predictive demand, stockout risk, and FEFO expiry intelligence/i)
    ).toBeTruthy();

    expect(await screen.findByText("Pairs Analyzed")).toBeTruthy();
    expect(screen.getByText(/Prediction · Not Actual Consumption/i)).toBeTruthy();
    expect(screen.getByText(/Baseline history: 2026-11-08 to 2026-12-07/i)).toBeTruthy();
    expect(screen.getByText(/BN-MDU-CEF-EXP/)).toBeTruthy();
    expect(screen.getByText("1,185")).toBeTruthy();
  });

  it("renders error banner on API failure and retries cleanly", async () => {
    const { state } = installBackend({ forbidden: ["/analytics/summary"] });
    setToken(VALID_TOKEN);
    const user = userEvent.setup();

    render(<PredictiveIntelligencePanel selectedFacilityId="" medicines={fixtures.medicines.items} />);

    expect(await screen.findByText(/do not have permission/i)).toBeTruthy();
    state.forbidden.clear();
    await user.click(screen.getByRole("button", { name: /Retry/i }));
    expect(await screen.findByText("Pairs Analyzed")).toBeTruthy();
  });

  it("renders empty states when no forecasts, stockout risks, or expiry batches match", async () => {
    installBackend({
      routes: {
        "/analytics/forecast": {
          horizon_days: 30,
          history_start_date: "2026-11-08",
          history_end_date: "2026-12-07",
          forecast_start_date: "2026-12-08",
          forecast_end_date: "2027-01-06",
          prediction_notice: "Predicted demand derived from historical consumption records.",
          items: [],
          total: 0,
          limit: 25,
          offset: 0,
        },
        "/analytics/stockout-risks": {
          analysis_date: "2026-12-08",
          items: [],
          total: 0,
          critical_count: 0,
          high_count: 0,
          medium_count: 0,
          low_count: 0,
          limit: 25,
          offset: 0,
        },
        "/analytics/expiry-risks": {
          analysis_date: "2026-12-08",
          window_days: 30,
          expired_count: 0,
          within_7_days_count: 0,
          within_30_days_count: 0,
          within_60_days_count: 0,
          total_quantity_at_risk: 0,
          total_potential_wastage_units: 0,
          items: [],
          total: 0,
          limit: 25,
          offset: 0,
        },
      },
    });
    setToken(VALID_TOKEN);

    render(<PredictiveIntelligencePanel selectedFacilityId="" medicines={fixtures.medicines.items} />);

    expect(await screen.findByText(/No forecast records match the selected filters/i)).toBeTruthy();
    expect(screen.getByText(/No stockout risk records match the selected filters/i)).toBeTruthy();
    expect(screen.getByText(/No batches expiring within 30 days/i)).toBeTruthy();
  });

  it("passes medicine, horizon, risk level, and expiry window filters to the API", async () => {
    const { state } = installBackend();
    setToken(VALID_TOKEN);
    const user = userEvent.setup();

    render(<PredictiveIntelligencePanel selectedFacilityId="1" medicines={fixtures.medicines.items} />);
    await screen.findByText("Pairs Analyzed");

    await user.selectOptions(screen.getByLabelText("Forecast horizon"), "14");
    await user.selectOptions(screen.getByLabelText("Expiry risk window"), "60");
    await user.selectOptions(screen.getByLabelText("Filter by stockout risk level"), "CRITICAL");
    const firstMedId = String(fixtures.medicines.items[0].id);
    await user.selectOptions(screen.getByLabelText("Filter analytics by medicine"), firstMedId);

    await waitFor(() => {
      const forecastCall = [...state.calls].reverse().find((c) => c.path === "/analytics/forecast");
      expect(forecastCall.search).toContain("horizon_days=14");
      expect(forecastCall.search).toContain(`medicine_id=${firstMedId}`);
      expect(forecastCall.search).toContain("facility_id=1");
    });

    const expiryCall = [...state.calls].reverse().find((c) => c.path === "/analytics/expiry-risks");
    expect(expiryCall.search).toContain("days=60");
    const riskCall = [...state.calls].reverse().find((c) => c.path === "/analytics/stockout-risks");
    expect(riskCall.search).toContain("risk_level=CRITICAL");
  });
});
