import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../auth/AuthContext";
import { setToken } from "../auth/tokenStorage";
import { VALID_TOKEN, fixtures, installBackend } from "../test/mockBackend";
import { ProcurementPage } from "./ProcurementPage";

const SAMPLE_REC = {
  id: 42,
  facility_id: 1,
  facility_code: "TN-CHE-001",
  facility_name: "Cauvery Metro Medical Centre",
  medicine_id: 1,
  medicine_code: "MED-AMX-001",
  medicine_name: "Amoxicillin 500mg",
  unit_of_measure: "capsules",
  current_usable_stock: 90,
  reserved_stock: 10,
  incoming_shipments_stock: 600,
  approved_incoming_transfers: 0,
  effective_inventory_position: 690,
  average_daily_consumption: 42.0,
  forecasted_daily_demand: 42.5,
  forecasted_lead_time_demand: 297.5,
  review_period_days: 14,
  review_period_demand: 595.0,
  minimum_stock_level: 350,
  safety_stock_level: 500,
  reorder_point: 798,
  target_stock_level: 1393,
  suggested_quantity: 703,
  supplier_lead_time: 7,
  stockout_risk: "CRITICAL",
  urgency: "CRITICAL",
  recommendation_reason:
    "Net inventory position=690 capsules is below reorder point=798; suggested purchase=703 capsules.",
  status: "PENDING_APPROVAL",
  decision_notes: null,
  reviewed_by_user_id: null,
  reviewed_at: null,
  created_at: "2026-12-08T12:00:00Z",
};

const SAMPLE_SUMMARY = {
  total_recommendations: 1,
  pending_count: 1,
  approved_count: 0,
  rejected_count: 0,
  superseded_count: 0,
  critical_pending_count: 1,
  high_pending_count: 0,
  medium_pending_count: 0,
  low_pending_count: 0,
  total_suggested_quantity: 703,
  total_approved_quantity: 0,
  facilities_impacted: 1,
};

function renderWithAuth(ui) {
  return render(<AuthProvider>{ui}</AuthProvider>);
}

describe("ProcurementPage", () => {
  it("renders summary KPIs, recommendations table, details modal, and confirms before approving", async () => {
    const approveMock = vi.fn(() => ({ ...SAMPLE_REC, status: "APPROVED", decision_notes: "LGTM" }));
    const { state } = installBackend({
      routes: {
        "/procurement/recommendations": { items: [SAMPLE_REC], total: 1, limit: 100, offset: 0 },
        "/procurement/recommendations/42": SAMPLE_REC,
        "/procurement/summary": SAMPLE_SUMMARY,
        "/procurement/recommendations/42/approve": approveMock,
      },
    });
    setToken(VALID_TOKEN);
    const user = userEvent.setup();

    renderWithAuth(
      <ProcurementPage
        selectedFacilityId=""
        facilities={fixtures.facilities.items}
        medicines={fixtures.medicines.items}
      />
    );

    expect(await screen.findByText(/#42 · Amoxicillin 500mg/i)).toBeTruthy();
    expect(screen.getByText("703")).toBeTruthy();
    expect(screen.getByText("703 capsules")).toBeTruthy();
    expect(screen.getByText(/Lead Time: 7d/i)).toBeTruthy();

    // Open Details view
    await user.click(screen.getByRole("button", { name: /View details for recommendation #42/i }));
    expect(await screen.findByText(/Procurement Recommendation #42/i)).toBeTruthy();
    expect(screen.getByText(/Net inventory position=690/i)).toBeTruthy();
    await user.click(screen.getByRole("button", { name: /Close details dialog/i }));

    // Trigger Approve -> confirmation modal must appear before API call
    await user.click(screen.getByRole("button", { name: /Approve recommendation #42/i }));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toBeTruthy();
    expect(approveMock).not.toHaveBeenCalled();

    const notes = screen.getByLabelText("Audit Notes (optional)");
    const confirmButton = screen.getByRole("button", { name: /Confirm Approval/i });
    confirmButton.focus();
    await user.keyboard("{Tab}");
    expect(document.activeElement).toBe(notes);

    await user.type(notes, "LGTM");
    await user.click(confirmButton);

    await waitFor(() => expect(approveMock).toHaveBeenCalledTimes(1));
    await waitFor(() =>
      expect(document.activeElement).toBe(
        screen.getByRole("region", { name: "Intelligent Procurement Recommendations" })
      )
    );
    expect(
      state.calls.some(
        (c) => c.path === "/procurement/recommendations/42/approve" && c.method === "POST"
      )
    ).toBe(true);
  });

  it("supports rejection confirmation and facility, medicine, urgency, and status filters", async () => {
    const rejectMock = vi.fn(() => ({ ...SAMPLE_REC, status: "REJECTED" }));
    const { state } = installBackend({
      routes: {
        "/procurement/recommendations": { items: [SAMPLE_REC], total: 1, limit: 100, offset: 0 },
        "/procurement/summary": SAMPLE_SUMMARY,
        "/procurement/recommendations/42/reject": rejectMock,
      },
    });
    setToken(VALID_TOKEN);
    const user = userEvent.setup();

    renderWithAuth(
      <ProcurementPage
        selectedFacilityId=""
        facilities={fixtures.facilities.items}
        medicines={fixtures.medicines.items}
      />
    );

    expect(await screen.findByText(/#42 · Amoxicillin 500mg/i)).toBeTruthy();

    await user.selectOptions(screen.getByLabelText("Filter procurement by facility"), "1");
    await user.selectOptions(screen.getByLabelText("Filter procurement by medicine"), "1");
    await user.selectOptions(screen.getByLabelText("Filter procurement by urgency"), "CRITICAL");
    await user.selectOptions(
      screen.getByLabelText("Filter procurement by status"),
      "PENDING_APPROVAL"
    );

    await waitFor(() =>
      expect(
        state.calls.some(
          (c) =>
            c.path === "/procurement/recommendations" &&
            c.search.includes("facility_id=1") &&
            c.search.includes("medicine_id=1") &&
            c.search.includes("urgency=CRITICAL") &&
            c.search.includes("status=PENDING_APPROVAL")
        )
      ).toBe(true)
    );

    await user.click(screen.getByRole("button", { name: /Reject recommendation #42/i }));
    await user.click(screen.getByRole("button", { name: /Confirm Rejection/i }));
    await waitFor(() => expect(rejectMock).toHaveBeenCalledTimes(1));
  });

  it("enforces read-only UI for Facility Manager and handles API errors with retry and empty state", async () => {
    const { state } = installBackend({
      user: { ...fixtures.user, role: "Facility Manager", facility_id: 1 },
      forbidden: ["/procurement/recommendations"],
    });
    setToken(VALID_TOKEN);
    const user = userEvent.setup();

    renderWithAuth(
      <ProcurementPage
        selectedFacilityId=""
        facilities={fixtures.facilities.items}
        medicines={fixtures.medicines.items}
      />
    );

    expect(await screen.findByText(/read-only access/i)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Generate Recommendations/i })).toBeNull();
    expect(await screen.findByText(/do not have permission/i)).toBeTruthy();

    state.forbidden.clear();
    await user.click(screen.getByRole("button", { name: /Retry/i }));

    expect(
      await screen.findByText(/No procurement recommendations match the current filters/i)
    ).toBeTruthy();
  });

  it("handles HTTP 409 stale recommendation on approve by showing error, clearing notice, and refreshing list", async () => {
    let superseded = false;
    const { state } = installBackend({
      routes: {
        "/procurement/recommendations": () => ({
          items: [superseded ? { ...SAMPLE_REC, status: "SUPERSEDED" } : SAMPLE_REC],
          total: 1,
          limit: 100,
          offset: 0,
        }),
        "/procurement/summary": () =>
          superseded
            ? { ...SAMPLE_SUMMARY, pending_count: 0, superseded_count: 1, critical_pending_count: 0, total_suggested_quantity: 0, facilities_impacted: 0 }
            : SAMPLE_SUMMARY,
      },
    });

    const baseFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url, init) => {
      if (String(url).includes("/procurement/recommendations/42/approve")) {
        superseded = true;
        return new Response(
          JSON.stringify({
            error: {
              code: "CONFLICT",
              message:
                "Procurement recommendation #42 is stale and was marked SUPERSEDED. Please generate a fresh recommendation.",
            },
          }),
          { status: 409, headers: { "Content-Type": "application/json" } }
        );
      }
      return baseFetch(url, init);
    });

    setToken(VALID_TOKEN);
    const user = userEvent.setup();

    renderWithAuth(
      <ProcurementPage
        selectedFacilityId=""
        facilities={fixtures.facilities.items}
        medicines={fixtures.medicines.items}
      />
    );

    await user.click(await screen.findByRole("button", { name: /Approve recommendation #42/i }));
    await user.click(screen.getByRole("button", { name: /Confirm Approval/i }));

    expect(await screen.findByText(/stale and was marked SUPERSEDED/i)).toBeTruthy();
    expect(screen.queryByRole("status")).toBeNull();
    await waitFor(() =>
      expect(within(screen.getByRole("table")).getByText("Superseded")).toBeTruthy()
    );
    expect(screen.queryByRole("button", { name: /Approve recommendation #42/i })).toBeNull();
    expect(state.calls.filter((c) => c.path === "/procurement/recommendations").length).toBeGreaterThanOrEqual(2);
  });
});
