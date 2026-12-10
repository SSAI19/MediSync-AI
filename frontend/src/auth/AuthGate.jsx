import { LoadingState } from "../components/common/LoadingState";
import { LoginPage } from "../pages/LoginPage";
import { useAuth } from "./AuthContext";

// Renders the app only for an authenticated session; everyone else gets the login screen.
export function AuthGate({ children }) {
  const { status } = useAuth();

  if (status === "loading") {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 p-6">
        <div className="w-full max-w-md">
          <LoadingState label="Restoring your session..." />
        </div>
      </div>
    );
  }

  if (status !== "authenticated") return <LoginPage />;
  return children;
}
