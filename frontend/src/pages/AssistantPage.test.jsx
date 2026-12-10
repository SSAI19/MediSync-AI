import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../auth/AuthContext";
import { setToken } from "../auth/tokenStorage";
import { VALID_TOKEN, installBackend } from "../test/mockBackend";
import { AssistantPage } from "./AssistantPage";

function renderWithAuth(ui) {
  return render(<AuthProvider>{ui}</AuthProvider>);
}

describe("AssistantPage", () => {
  it("renders title, tagline, suggested chips, validates blank input, sends messages, displays sources, and clears conversation", async () => {
    const chatMock = vi.fn(() => ({
      reply: "Amoxicillin 500mg at Cauvery Metro has 90 usable capsules (~2.1 days remaining).",
      sources: [
        {
          source_type: "STOCKOUT_FORECAST",
          label: "Forecast & Risk: Amoxicillin 500mg @ TN-CHE-001",
          record_id: null,
          facility_id: 1,
          facility_code: "TN-CHE-001",
          medicine_id: 1,
          medicine_code: "MED-AMX-001",
          summary: "Forecast=42.5/day, DaysLeft=2.1, Risk=CRITICAL",
        },
      ],
      content_types: ["VERIFIED_DATA", "FORECAST"],
      warnings: ["Delayed incoming shipment detected."],
      provider_status: "READY",
      model: "gemini-2.5-flash",
      context_metadata: {
        intent: "LOW_STOCK",
        scoped_facility_id: 1,
        retrieval_tools_used: ["get_low_stock_medicines"],
        retrieved_record_count: 1,
        is_hypothetical_simulation: false,
        policy_blocked: false,
      },
    }));

    const { state } = installBackend({
      routes: {
        "/assistant/chat": chatMock,
      },
    });
    setToken(VALID_TOKEN);
    const user = userEvent.setup();

    renderWithAuth(<AssistantPage selectedFacilityId="1" />);

    expect(await screen.findByText("MediSync Intelligence Assistant")).toBeTruthy();
    expect(screen.getByText("Ask. Understand. Act with confidence.")).toBeTruthy();
    expect(screen.getByText(/Gemini Ready/i)).toBeTruthy();
    expect(screen.getByText(/Ready to inspect your supply chain/i)).toBeTruthy();

    // Empty input validation without calling backend
    await user.click(screen.getByRole("button", { name: /Send/i }));
    expect(screen.getByRole("alert").textContent).toMatch(/Enter a question/i);
    expect(chatMock).not.toHaveBeenCalled();

    // Select a suggested question chip
    await user.click(screen.getByRole("button", { name: /Show critical stock alerts\./i }));

    expect(
      await screen.findByText(/Amoxicillin 500mg at Cauvery Metro has 90 usable capsules/i)
    ).toBeTruthy();
    expect(screen.getByText("Verified Data")).toBeTruthy();
    expect(screen.getByText("Forecast")).toBeTruthy();
    expect(screen.getByText("Stockout Forecast")).toBeTruthy();
    expect(screen.getByText(/Delayed incoming shipment detected/i)).toBeTruthy();

    // Send a follow-up typed question (verifies conversation history is sent)
    await user.type(
      screen.getByLabelText("Ask a supply-chain question"),
      "Explain pending procurement recommendations."
    );
    await user.click(screen.getByRole("button", { name: /Send/i }));

    await waitFor(() => expect(chatMock).toHaveBeenCalledTimes(2));
    const secondCallBody = JSON.parse(
      state.calls.filter((c) => c.path === "/assistant/chat").at(-1).body
    );
    expect(secondCallBody.history.length).toBe(2);
    expect(secondCallBody.facility_id).toBe(1);

    // Clear conversation restores empty state
    await user.click(screen.getByRole("button", { name: /Clear Conversation/i }));
    expect(screen.getByText(/Ready to inspect your supply chain/i)).toBeTruthy();
  });

  it("shows loading state, blocks duplicate submissions while in flight, and handles errors with retry", async () => {
    let release;
    let shouldFail = true;
    const { state } = installBackend({
      routes: {
        "/assistant/status": {
          assistant_name: "MediSync Intelligence Assistant",
          tagline: "Ask. Understand. Act with confidence.",
          enabled: true,
          configured: false,
          provider: "google-gemini",
          model: "gemini-2.5-flash",
          status: "NOT_CONFIGURED",
          message: "Google Gemini API key is not configured.",
        },
        "/assistant/chat": () => ({
          reply: "Recovered grounded answer.",
          sources: [],
          content_types: ["VERIFIED_DATA"],
          warnings: [],
          provider_status: "READY",
          model: "gemini-2.5-flash",
          context_metadata: {
            intent: "GENERAL_OVERVIEW",
            scoped_facility_id: null,
            retrieval_tools_used: [],
            retrieved_record_count: 0,
            is_hypothetical_simulation: false,
            policy_blocked: false,
          },
        }),
      },
    });

    const baseFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url, init) => {
      if (String(url).includes("/assistant/chat")) {
        state.calls.push({
          method: init?.method || "POST",
          path: "/assistant/chat",
          search: "",
          auth: init?.headers?.Authorization || "",
          body: init?.body,
        });
        if (shouldFail) {
          await new Promise((resolve) => {
            release = resolve;
          });
          return new Response(
            JSON.stringify({
              error: {
                code: "AI_PROVIDER_UNAVAILABLE",
                message: "AI provider is temporarily unavailable.",
              },
            }),
            { status: 503, headers: { "Content-Type": "application/json" } }
          );
        }
      }
      return baseFetch(url, init);
    });

    setToken(VALID_TOKEN);
    const user = userEvent.setup();

    renderWithAuth(<AssistantPage />);

    // Provider unavailable banner is rendered when not configured
    expect(await screen.findByText(/AI Provider Unavailable/i)).toBeTruthy();
    expect(screen.getByText(/Google Gemini API key is not configured/i)).toBeTruthy();

    const input = screen.getByLabelText("Ask a supply-chain question");
    await user.type(input, "Show critical stock alerts");
    await user.click(screen.getByRole("button", { name: /Send/i }));

    // Loading state visible and duplicate click ignored while in flight
    expect(await screen.findByText(/Retrieving verified MediSync backend data/i)).toBeTruthy();
    const sendingBtn = screen.getByRole("button", { name: /Sending\.\.\./i });
    expect(sendingBtn.disabled).toBe(true);
    await user.click(sendingBtn);
    expect(state.calls.filter((c) => c.path === "/assistant/chat")).toHaveLength(1);

    // Resolve with 503 error -> error banner + Retry button
    await act(async () => release());
    expect(await screen.findByText(/AI provider is temporarily unavailable/i)).toBeTruthy();

    shouldFail = false;
    await user.click(screen.getByRole("button", { name: /Retry/i }));
    expect(await screen.findByText("Recovered grounded answer.")).toBeTruthy();
    // Retrying must NOT duplicate the user message bubble in the chat transcript
    expect(screen.getAllByText("Show critical stock alerts")).toHaveLength(1);
  });
});
