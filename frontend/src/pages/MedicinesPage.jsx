import { Search, Snowflake } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { LoadingState } from "../components/common/LoadingState";

export function MedicinesPage() {
  const [medicines, setMedicines] = useState([]);
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const loadMedicines = async () => {
    setLoading(true);
    setError("");
    try {
      const data = await api.getMedicines({ search, category, limit: 100 });
      setMedicines(data.items || []);
    } catch (err) {
      setError(err.message || "Failed to load medicines catalog.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadMedicines();
  }, [search, category]);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="relative min-w-[240px] flex-1">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search medicine name, generic name, or code..."
            className="w-full rounded-lg border border-slate-200 py-2 pl-9 pr-3 text-sm focus:border-blue-500 focus:outline-none"
          />
        </div>

        <select
          aria-label="Filter by category"
          value={category}
          onChange={(e) => setCategory(e.target.value)}
          className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700 focus:border-blue-500 focus:outline-none"
        >
          <option value="">All Therapeutic Categories</option>
          <option value="Antibiotic">Antibiotic</option>
          <option value="Analgesic">Analgesic</option>
          <option value="Cardiovascular">Cardiovascular</option>
          <option value="Emergency">Emergency</option>
          <option value="Endocrinology">Endocrinology</option>
          <option value="Gastrointestinal">Gastrointestinal</option>
          <option value="IV Fluid">IV Fluid</option>
          <option value="Maternal Care">Maternal Care</option>
          <option value="Respiratory">Respiratory</option>
          <option value="Vaccine">Vaccine</option>
        </select>
      </div>

      {loading ? (
        <LoadingState label="Loading medicines catalog..." />
      ) : error ? (
        <ErrorBanner message={error} onRetry={loadMedicines} />
      ) : (
        <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
              <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-4 py-3">Code</th>
                  <th className="px-4 py-3">Medicine</th>
                  <th className="px-4 py-3">Category</th>
                  <th className="px-4 py-3">Lead Time</th>
                  <th className="px-4 py-3 text-right">Min / Safety</th>
                  <th className="px-4 py-3 text-right">Network Available</th>
                  <th className="px-4 py-3">Nearest Expiry</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {medicines.map((med) => (
                  <tr key={med.id} className="hover:bg-slate-50">
                    <td className="whitespace-nowrap px-4 py-3 font-mono text-xs font-medium text-slate-700">
                      {med.medicine_code}
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2 font-medium text-slate-900">
                        <span>{med.medicine_name}</span>
                        {med.requires_cold_chain && (
                          <span
                            title="Cold chain required"
                            className="inline-flex items-center gap-1 rounded-full bg-cyan-50 px-2 py-0.5 text-[11px] font-medium text-cyan-700"
                          >
                            <Snowflake className="h-3 w-3" />
                            Cold
                          </span>
                        )}
                      </div>
                      <div className="text-xs text-slate-500">
                        {med.generic_name} · {med.dosage_form} ({med.strength})
                      </div>
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-slate-700">{med.category}</td>
                    <td className="whitespace-nowrap px-4 py-3 text-slate-700">
                      {med.standard_supplier_lead_time} days
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-right text-slate-700">
                      {med.minimum_stock_level} / {med.safety_stock_level}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-right font-semibold text-slate-900">
                      {med.total_available_units.toLocaleString()}{" "}
                      <span className="text-xs font-normal text-slate-500">
                        {med.unit_of_measure}
                      </span>
                      <div className="text-xs font-normal text-slate-500">
                        {med.batch_count} batches · {med.facilities_stocking} sites
                      </div>
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-slate-700">
                      {med.nearest_expiry_date || "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
