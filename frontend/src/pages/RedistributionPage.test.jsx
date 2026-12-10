import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../auth/AuthContext";
import { setToken } from "../auth/tokenStorage";
import { VALID_TOKEN, fixtures, installBackend } from "../test/mockBackend";
import { RedistributionPage } from "./RedistributionPage";

const SAMPLE_PROPOSAL = {
  id: 12,
  donor_facility_id: 2,
  donor_facility_code: "TN-CBE-002",
  donor_facility_name: "Kovai Apex General Hospital",
  receiver_facility_id: 1,
  receiver_facility_code: "TN-CHE-001",
  receiver_facility_name: "Cauvery Metro Medical Centre",
  medicine_id: 1,
  medicine_code: "MED-AMX-001",
  medicine_name: "Amoxicillin 500mg",
  unit_of_measure: "capsules",
  batch_id: 2,
  batch_number: "BN-CBE-AMX-01",
  batch_expiry_date: "2027-08-05",
  recommended_quantity: 450,
  donor_stock_before: 4200,
  donor_stock_after: 3750,
  donor_safety_stock: 500,
  receiver_stock_before: 90,
  receiver_stock_after: 540,
  receiver_forecast_daily_demand: 42.5,
  expected_shortage_date: "2026-12-10",
  transport_duration_days: 2,
  estimated_arrival_date: "2026-12-10",
  expiry_suitability: "Suitable (238 days remaining after 2-day arrival)",
  priority: "CRITICAL",
  risk_level: "CRITICAL",
  eligibility_status: "ELIGIBLE",
  approval_status: "PENDING_APPROVAL",
  reason: "Kovai Apex holds 4,200 usable units above safety stock; 2d transit covers Chennai shortage.",
  rejected_alternatives: [],
  created_at: "2026-12-08T10:00:00Z",
  approved_at: null,
  dispatch_date: null,
  received_date: null,
  dispatched_quantity: null,
  received_quantity: null,
};

function renderWithAuth(ui) {
  return render(<AuthProvider>{ui}</AuthProvider>);
}

describe("RedistributionPage", () => {
  it("loads shortage facilities, donor surplus pools, and recommendations, and confirms before approving", async () => {
    const approveMock = vi.fn(() => ({ ...SAMPLE_PROPOSAL, approval_status: "APPROVED" }));
    const { state } = installBackend({
      routes: {
        "/redistribution/recommendations": {
          items: [SAMPLE_PROPOSAL],
          total: 1,
          limit: 50,
          offset: 0,
          shortage_facilities: [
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
              safety_stock_level: 500,
              forecast_daily_demand: 42.5,
              days_of_stock: 2.1,
              expected_stockout_date: "2026-12-10",
              incoming_quantity: 0,
              projected_shortage_quantity: 1185,
              risk_level: "CRITICAL",
            },
          ],
          surplus_donors: [
            {
              facility_id: 2,
              facility_code: "TN-CBE-002",
              facility_name: "Kovai Apex General Hospital",
              medicine_id: 1,
              medicine_code: "MED-AMX-001",
              medicine_name: "Amoxicillin 500mg",
              unit_of_measure: "capsules",
              usable_stock: 4200,
              reserved_stock: 0,
              safety_stock_level: 500,
              transferable_quantity: 3700,
              eligible_batch_count: 2,
            },
          ],
          rejected_recommendations: [],
        },
        "/transfers": { items: [SAMPLE_PROPOSAL], total: 1, limit: 50, offset: 0 },
        "/transfers/12/approve": approveMock,
      },
    });
    setToken(VALID_TOKEN);
    const user = userEvent.setup();

    renderWithAuth(
      <RedistributionPage selectedFacilityId="" medicines={fixtures.medicines.items} />
    );

    expect(await screen.findByText("BN-CBE-AMX-01")).toBeTruthy();
    expect(screen.getByText("+3,700 capsules")).toBeTruthy();
    expect(screen.getByText("1,185 capsules")).toBeTruthy();

    await user.click(screen.getByRole("button", { name: /Approve/i }));
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(approveMock).not.toHaveBeenCalled();

    await user.type(screen.getByLabelText("Audit Notes (optional)"), "Approved by Admin");
    await user.click(screen.getByRole("button", { name: /Confirm Approval/i }));

    await waitFor(() => expect(approveMock).toHaveBeenCalledTimes(1));
    expect(state.calls.some((c) => c.path === "/transfers/12/approve" && c.method === "POST")).toBe(
      true
    );
  });

  it("hides mutation controls for Facility Manager and shows read-only notice", async () => {
    installBackend({
      user: { ...fixtures.user, role: "Facility Manager", facility_id: 1 },
      routes: {
        "/redistribution/recommendations": {
          items: [SAMPLE_PROPOSAL],
          total: 1,
          limit: 50,
          offset: 0,
          shortage_facilities: [],
          surplus_donors: [],
          rejected_recommendations: [],
        },
        "/transfers": { items: [SAMPLE_PROPOSAL], total: 1, limit: 50, offset: 0 },
      },
    });
    setToken(VALID_TOKEN);

    renderWithAuth(
      <RedistributionPage selectedFacilityId="" medicines={fixtures.medicines.items} />
    );

    expect(await screen.findByText(/read-only visibility/i)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Generate Recommendations/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /Approve/i })).toBeNull();
  });

  it("renders error banner on API failure and empty states when no proposals exist", async () => {
    const { state } = installBackend({ forbidden: ["/redistribution/recommendations"] });
    setToken(VALID_TOKEN);
    const user = userEvent.setup();

    renderWithAuth(
      <RedistributionPage selectedFacilityId="" medicines={fixtures.medicines.items} />
    );

    expect(await screen.findByText(/do not have permission/i)).toBeTruthy();
    state.forbidden.clear();
    await user.click(screen.getByRole("button", { name: /Retry/i }));

    expect(
      await screen.findByText(/No redistribution proposals match the current filters/i)
    ).toBeTruthy();
  });
});
