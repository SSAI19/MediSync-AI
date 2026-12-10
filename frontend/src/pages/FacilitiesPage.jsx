import { Building2, MapPin, Phone, User } from "lucide-react";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { LoadingState } from "../components/common/LoadingState";

export function FacilitiesPage({ facilities, loading, error, onRetry }) {
  if (loading) {
    return <LoadingState label="Loading healthcare facilities..." />;
  }

  if (error) {
    return <ErrorBanner message={error} onRetry={onRetry} />;
  }

  return (
    <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
      {facilities.map((fac) => (
        <div
          key={fac.id}
          className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm transition hover:border-blue-200"
        >
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-start gap-3">
              <div className="rounded-lg bg-blue-50 p-2.5 text-blue-600">
                <Building2 className="h-5 w-5" />
              </div>
              <div>
                <span className="font-mono text-xs font-semibold text-blue-600">
                  {fac.facility_code}
                </span>
                <h3 className="text-base font-semibold text-slate-900">{fac.facility_name}</h3>
                <p className="text-xs text-slate-500">{fac.facility_type}</p>
              </div>
            </div>
            <span className="rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700">
              {fac.is_active ? "Active" : "Inactive"}
            </span>
          </div>

          <div className="mt-4 space-y-1.5 text-xs text-slate-600">
            <p className="inline-flex items-center gap-1.5">
              <MapPin className="h-3.5 w-3.5 text-slate-400" />
              {fac.address}, {fac.city}, {fac.state} ({fac.latitude.toFixed(4)}, {fac.longitude.toFixed(4)})
            </p>
            <div className="flex flex-wrap gap-4">
              <span className="inline-flex items-center gap-1.5">
                <User className="h-3.5 w-3.5 text-slate-400" />
                {fac.contact_person}
              </span>
              <span className="inline-flex items-center gap-1.5">
                <Phone className="h-3.5 w-3.5 text-slate-400" />
                {fac.contact_number}
              </span>
            </div>
          </div>

          <div className="mt-4 grid grid-cols-3 gap-3 rounded-lg bg-slate-50 p-3 text-center">
            <div>
              <p className="text-sm font-bold text-slate-900">
                {fac.total_stock_units.toLocaleString()}
              </p>
              <p className="text-[11px] text-slate-500">Available Units</p>
            </div>
            <div>
              <p className="text-sm font-bold text-amber-600">{fac.expiring_soon_batches}</p>
              <p className="text-[11px] text-slate-500">Expiring &lt;=30d</p>
            </div>
            <div>
              <p className="text-sm font-bold text-rose-600">{fac.low_stock_batches}</p>
              <p className="text-[11px] text-slate-500">Low-Stock Batches</p>
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
