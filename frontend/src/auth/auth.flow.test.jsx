import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import App from "../App";
import {
  TEST_EMAIL,
  TEST_PASSWORD,
  TOKEN_STORAGE_KEY,
  VALID_TOKEN,
  fixtures,
  installBackend,
} from "../test/mockBackend";
import { AuthGate } from "./AuthGate";
import { AuthProvider } from "./AuthContext";

function renderApp() {
  return render(
    <AuthProvider>
      <AuthGate>
        <App />
      </AuthGate>
    </AuthProvider>
  );
}

async function signIn(user, { email = TEST_EMAIL, password = TEST_PASSWORD } = {}) {
  await user.type(screen.getByLabelText("Email"), email);
  await user.type(screen.getByLabelText("Password"), password);
  await user.click(screen.getByRole("button", { name: "Sign in" }));
}

const storedToken = () => window.sessionStorage.getItem(TOKEN_STORAGE_KEY);

describe("login screen", () => {
  it("starts empty, with no credentials pre-filled", () => {
    installBackend();
    renderApp();
    expect(screen.getByLabelText("Email").value).toBe("");
    expect(screen.getByLabelText("Password").value).toBe("");
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeTruthy();
  });

  it("validates empty fields without calling the backend", async () => {
    const { fetchMock } = installBackend();
    const user = userEvent.setup();
    renderApp();
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(screen.getByText("Enter your email address.")).toBeTruthy();
    expect(screen.getByText("Enter your password.")).toBeTruthy();
    expect(screen.getByLabelText("Email").getAttribute("aria-invalid")).toBe("true");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("rejects a malformed email address locally", async () => {
    const { fetchMock } = installBackend();
    const user = userEvent.setup();
    renderApp();
    await signIn(user, { email: "not-an-email", password: "x" });
    expect(screen.getByText("Enter a valid email address.")).toBeTruthy();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("shows the backend's message for invalid credentials and keeps the user signed out", async () => {
    installBackend();
    const user = userEvent.setup();
    renderApp();
    await signIn(user, { password: "wrong-password-999" });
    expect((await screen.findByRole("alert")).textContent).toContain("Invalid email or password.");
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeTruthy();
    expect(storedToken()).toBeNull();
    expect(screen.getByLabelText("Password").value).toBe(""); // rejected password is cleared
  });

  it("reports a network failure during login", async () => {
    const { state } = installBackend();
    state.networkDown = true;
    const user = userEvent.setup();
    renderApp();
    await signIn(user);
    expect((await screen.findByRole("alert")).textContent).toMatch(/unable to reach/i);
  });

  it("toggles password visibility", async () => {
    installBackend();
    const user = userEvent.setup();
    renderApp();
    const field = screen.getByLabelText("Password");
    expect(field.type).toBe("password");
    await user.click(screen.getByRole("button", { name: "Show password" }));
    expect(field.type).toBe("text");
    await user.click(screen.getByRole("button", { name: "Hide password" }));
    expect(field.type).toBe("password");
  });

  it("blocks repeated submissions while a login is in flight", async () => {
    const { state } = installBackend();
    let release;
    state.loginGate = new Promise((resolve) => {
      release = resolve;
    });
    const user = userEvent.setup();
    renderApp();
    await signIn(user);

    const busy = await screen.findByRole("button", { name: "Signing in..." });
    expect(busy.disabled).toBe(true);
    await user.click(busy);
    await user.keyboard("{Enter}");
    expect(state.calls.filter((c) => c.path === "/auth/login")).toHaveLength(1);

    await act(async () => release());
    await screen.findByText(fixtures.user.full_name);
    expect(state.calls.filter((c) => c.path === "/auth/login")).toHaveLength(1);
  });
});

describe("authenticated session", () => {
  it("logs in, shows the real user name and role, and loads the dashboard", async () => {
    const { state } = installBackend();
    const user = userEvent.setup();
    renderApp();
    await signIn(user);

    expect(await screen.findByText(fixtures.user.full_name)).toBeTruthy();
    expect(screen.getByText(fixtures.user.role)).toBeTruthy();
    expect(await screen.findByText("Available Stock Units")).toBeTruthy();
    expect(screen.getByText("Low-Stock Batches")).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Sign in" })).toBeNull();

    expect(storedToken()).toBe(VALID_TOKEN);
    const stored = JSON.stringify({ ...window.sessionStorage }) + JSON.stringify({ ...window.localStorage });
    expect(stored).not.toContain(TEST_PASSWORD);
    expect(state.calls.some((c) => c.path === "/auth/login")).toBe(true);
  });

  it("shows whatever role the backend returns (nothing is hardcoded)", async () => {
    installBackend({ user: { ...fixtures.user, full_name: "Test Inventory Lead", role: "Inventory Manager" } });
    const user = userEvent.setup();
    renderApp();
    await signIn(user);
    expect(await screen.findByText("Test Inventory Lead")).toBeTruthy();
    expect(screen.getByText("Inventory Manager")).toBeTruthy();
  });

  it("sends the Bearer token on every protected API call the dashboard makes", async () => {
    const { state } = installBackend();
    const user = userEvent.setup();
    renderApp();
    await signIn(user);
    await screen.findByText("Available Stock Units");

    const login = state.calls.find((c) => c.path === "/auth/login");
    expect(login.auth).toBe("");

    const protectedCalls = state.calls.filter((c) => !["/auth/login", "/health"].includes(c.path));
    const paths = protectedCalls.map((c) => c.path);
    for (const expected of ["/facilities", "/inventory/summary", "/consumption", "/inventory", "/shipments"]) {
      expect(paths).toContain(expected);
    }
    for (const call of protectedCalls) expect(call.auth).toBe(`Bearer ${VALID_TOKEN}`);
  });

  it("loads the other pages (inventory, facilities, medicines) with the token", async () => {
    const { state } = installBackend();
    const user = userEvent.setup();
    renderApp();
    await signIn(user);
    await screen.findByText("Available Stock Units");

    for (const label of ["Inventory Batches", "Facilities", "Medicines Catalog"]) {
      await user.click(screen.getByRole("button", { name: label }));
    }
    await waitFor(() => expect(state.calls.some((c) => c.path === "/medicines")).toBe(true));
    for (const call of state.calls.filter((c) => !["/auth/login", "/health"].includes(c.path))) {
      expect(call.auth).toBe(`Bearer ${VALID_TOKEN}`);
    }
    expect(screen.queryByText(/Request failed/)).toBeNull();
  });

  it("restores the session after a refresh by validating the stored token", async () => {
    const { state } = installBackend();
    window.sessionStorage.setItem(TOKEN_STORAGE_KEY, VALID_TOKEN);
    renderApp();
    expect(await screen.findByText(fixtures.user.full_name)).toBeTruthy();
    expect(await screen.findByText("Available Stock Units")).toBeTruthy();
    const me = state.calls.find((c) => c.path === "/auth/me");
    expect(me.auth).toBe(`Bearer ${VALID_TOKEN}`);
    expect(state.calls.some((c) => c.path === "/auth/login")).toBe(false);
    expect(screen.queryByRole("heading", { name: "Sign in" })).toBeNull();
  });

  it("shows nothing protected, and makes no data calls, until /auth/me confirms the stored token", async () => {
    const { state } = installBackend();
    let confirm;
    state.meGate = new Promise((resolve) => {
      confirm = resolve;
    });
    window.sessionStorage.setItem(TOKEN_STORAGE_KEY, VALID_TOKEN);
    renderApp();

    expect(await screen.findByText("Restoring your session...")).toBeTruthy();
    expect(screen.queryByText("Available Stock Units")).toBeNull();
    expect(screen.queryByRole("button", { name: "Log out" })).toBeNull();
    expect(state.calls.map((c) => c.path)).toEqual(["/auth/me"]);

    await act(async () => confirm());
    expect(await screen.findByText("Available Stock Units")).toBeTruthy();
  });

  it("never requests protected data with a token the backend has rejected", async () => {
    const { state } = installBackend();
    window.sessionStorage.setItem(TOKEN_STORAGE_KEY, "stale-or-forged-token");
    renderApp();
    await screen.findByRole("heading", { name: "Sign in" });
    const paths = new Set(state.calls.map((c) => c.path));
    expect([...paths]).toEqual(["/auth/me"]);
  });

  it("sends an invalid stored token back to the login screen and clears it", async () => {
    installBackend();
    window.sessionStorage.setItem(TOKEN_STORAGE_KEY, "stale-or-forged-token");
    renderApp();
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
    expect(screen.getByRole("status").textContent).toMatch(/session has expired/i);
    expect(storedToken()).toBeNull();
  });

  it("keeps the stored token and shows a message when the server is unreachable on refresh", async () => {
    const { state } = installBackend();
    state.networkDown = true;
    window.sessionStorage.setItem(TOKEN_STORAGE_KEY, VALID_TOKEN);
    renderApp();
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
    expect(screen.getByRole("status").textContent).toMatch(/unable to reach/i);
    expect(storedToken()).toBe(VALID_TOKEN);
  });

  it("redirects to login and clears the token when the token expires mid-session", async () => {
    const { state } = installBackend();
    const user = userEvent.setup();
    renderApp();
    await signIn(user);
    await screen.findByText("Available Stock Units");

    state.validTokens.clear(); // backend now rejects the token
    await user.click(screen.getByRole("button", { name: /Refresh/ }));

    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
    expect(screen.getByRole("status").textContent).toMatch(/session has expired/i);
    expect(storedToken()).toBeNull();
    expect(screen.queryByText("Available Stock Units")).toBeNull();
  });

  it("logs out: clears the token, shows the login screen and stops calling the API", async () => {
    const { state } = installBackend();
    const user = userEvent.setup();
    renderApp();
    await signIn(user);
    await screen.findByText("Available Stock Units");

    const callsBefore = state.calls.length;
    await user.click(screen.getByRole("button", { name: "Log out" }));

    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
    expect(storedToken()).toBeNull();
    expect(screen.queryByRole("status")).toBeNull(); // logging out is not an "expired" event
    expect(screen.queryByText(fixtures.user.full_name)).toBeNull();
    expect(state.calls.length).toBe(callsBefore);
  });

  it("shows a permission error on 403 and keeps the user signed in", async () => {
    installBackend({ forbidden: ["/inventory"] });
    const user = userEvent.setup();
    renderApp();
    await signIn(user);

    expect(await screen.findByText(/do not have permission/i)).toBeTruthy();
    expect(screen.getByText(fixtures.user.full_name)).toBeTruthy(); // still signed in
    expect(screen.getByRole("button", { name: "Log out" })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Sign in" })).toBeNull();
    expect(storedToken()).toBe(VALID_TOKEN);
  });
});

describe("secrets hygiene", () => {
  it("never writes tokens or passwords to the console", async () => {
    installBackend();
    const spies = ["log", "info", "warn", "error", "debug"].map((m) => vi.spyOn(console, m).mockImplementation(() => {}));
    const user = userEvent.setup();
    renderApp();
    await signIn(user, { password: "wrong-password-999" });
    await screen.findByRole("alert");
    await user.type(screen.getByLabelText("Password"), TEST_PASSWORD);
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await screen.findByText("Available Stock Units");
    await user.click(within(document.body).getByRole("button", { name: "Log out" }));

    const printed = JSON.stringify(spies.flatMap((s) => s.mock.calls.map((c) => c.map(String))));
    for (const secret of [VALID_TOKEN, TEST_PASSWORD, "wrong-password-999"]) {
      expect(printed).not.toContain(secret);
    }
  });
});
