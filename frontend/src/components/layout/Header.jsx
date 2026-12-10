import { Database, LogOut, RefreshCw } from "lucide-react";
import { useAuth } from "../../auth/AuthContext";

export function Header({ health, facilities, selectedFacilityId, onFacilityChange, onRefresh }) {
  const isHealthy = health?.status === "ok" && health?.database === "connected";
  const { user, logout } = useAuth();

  return (
    <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 bg-white px-6 py-4">
      <div>
        <h2 className="text-lg font-semibold text-slate-900">Multi-Facility Supply Chain Monitor</h2>
        <p className="text-xs text-slate-500">Real-time inventory telemetry backed by SQLite</p>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <div className="flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium">
          <Database className={`h-3.5 w-3.5 ${isHealthy ? "text-emerald-600" : "text-amber-500"}`} />
          <span className="text-slate-700">
            {isHealthy ? "SQLite Connected" : "Checking API..."}
          </span>
        </div>

        <select
          aria-label="Filter by facility"
          value={selectedFacilityId}
          onChange={(e) => onFacilityChange(e.target.value)}
          className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700 shadow-sm focus:border-blue-500 focus:outline-none"
        >
          <option value="">All Healthcare Facilities</option>
          {facilities.map((fac) => (
            <option key={fac.id} value={fac.id}>
              {fac.facility_name} ({fac.facility_code})
            </option>
          ))}
        </select>

        <button
          type="button"
          onClick={onRefresh}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 shadow-sm hover:bg-slate-50"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          <span>Refresh</span>
        </button>

        {user && (
          <div className="flex items-center gap-3 border-l border-slate-200 pl-3">
            <div className="min-w-0 text-right leading-tight" title={user.email}>
              <p className="max-w-[12rem] truncate text-sm font-semibold text-slate-900">{user.full_name}</p>
              <p className="text-[11px] font-medium text-blue-700">{user.role}</p>
            </div>
            <button
              type="button"
              onClick={logout}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 shadow-sm hover:bg-slate-50"
            >
              <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Log out</span>
            </button>
          </div>
        )}
      </div>
    </header>
  );
}
