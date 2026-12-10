import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, setUnauthorizedHandler } from "../api/client";
import { clearToken, getToken, setToken } from "./tokenStorage";

const SESSION_EXPIRED_NOTICE = "Your session has expired. Please sign in again.";

const AuthContext = createContext(null);

// status: "loading" (checking a stored token) | "authenticated" | "unauthenticated"
export function AuthProvider({ children }) {
  const [state, setState] = useState(() => ({
    status: getToken() ? "loading" : "unauthenticated",
    user: null,
    notice: "",
  }));

  // Ends the session when the backend rejects the token. `tokenUsed` guards against a late 401
  // from an old request wiping out a newer login.
  const expireSession = useCallback((tokenUsed) => {
    if (tokenUsed && getToken() !== tokenUsed) return;
    clearToken();
    setState({ status: "unauthenticated", user: null, notice: SESSION_EXPIRED_NOTICE });
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(expireSession);
    return () => setUnauthorizedHandler(null);
  }, [expireSession]);

  // Restore the session after a page refresh by validating the stored token with the backend.
  useEffect(() => {
    if (!getToken()) return undefined;
    let cancelled = false;
    api
      .getMe()
      .then((user) => {
        if (!cancelled) setState({ status: "authenticated", user, notice: "" });
      })
      .catch((err) => {
        if (cancelled || err.status === 401) return; // 401 is handled by expireSession
        // Server unreachable or failing: show the login screen but keep the token so a reload retries.
        setState({ status: "unauthenticated", user: null, notice: err.message });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const login = useCallback(async (email, password) => {
    const data = await api.login({ email, password });
    if (!data?.access_token || !data?.user) {
      throw new Error("The server returned an unexpected response.");
    }
    setToken(data.access_token);
    setState({ status: "authenticated", user: data.user, notice: "" });
    return data.user;
  }, []);

  const logout = useCallback(() => {
    clearToken();
    setState({ status: "unauthenticated", user: null, notice: "" });
  }, []);

  const value = useMemo(() => ({ ...state, login, logout }), [state, login, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside <AuthProvider>.");
  return context;
}
