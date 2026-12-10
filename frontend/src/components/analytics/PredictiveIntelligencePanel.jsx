import { Activity, AlertOctagon, CalendarClock, Hourglass, ShieldAlert, TrendingUp } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../../api/client";
import { ForecastComparisonChart } from "../charts/ForecastComparisonChart";
import { ErrorBanner } from "../common/ErrorBanner";
import { LoadingState } from "../common/LoadingState";
import { StatCard } from "../common/StatCard";
import { StatusBadge } from "../common/StatusBadge";

export function PredictiveIntelligencePanel({ selectedFacilityId, medicines = [], refreshNonce = 0 }) {
  const [selectedMedicineId, setSelectedMedicineId] = useState("");
  const [horizonDays, setHorizonDays] = useState(30);
  const [riskFilter, setRiskFilter] = useState("");
  const [expiryDays, setExpiryDays] = useState(30);

  const [summary, setSummary] = useState(null);
  const [forecastData, setForecastData] = useState(null);
  const [stockoutData, setStockoutData] = useState(null);
  const [expiryData, setExpiryData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const loadAnalytics = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const baseParams = {
        facility_id: selectedFacilityId || undefined,
        medicine_id: selectedMedicineId || undefined,
      };
      const [summaryRes, forecastRes, riskRes, expiryRes] = await Promise.all([
        api.getAnalyticsSummary(baseParams),
        api.getAnalyticsForecast({ ...baseParams, horizon_days: horizonDays, limit: 25 }),
        api.getStockoutRisks({ ...baseParams, risk_level: riskFilter || undefined, limit: 25 }),
        api.getExpiryRisks({ ...baseParams, days: expiryDays, limit: 25 }),
      ]);
      setSummary(summaryRes);
      setForecastData(forecastRes);
      setStockoutData(riskRes);
      setExpiryData(expiryRes);
    } catch (err) {
      setError(err.message || "Failed to load predictive intelligence analytics.");
    } finally {
      setLoading(false);
    }
  }, [selectedFacilityId, selectedMedicineId, horizonDays, riskFilter, expiryDays, refreshNonce]);

  useEffect(() => {
    loadAnalytics();
  }, [loadAnalytics]);

  const forecasts = forecastData?.items || [];
  const stockoutRisks = stockoutData?.items || [];
  const expiryAlerts = expiryData?.items || [];

  return (
    <section aria-label="Predictive Intelligence & Inventory Risk" className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <TrendingUp className="h-5 w-5 text-indigo-600" />
            <h3 className="text-base font-semibold text-slate-900">
              Predictive Intelligence &amp; Inventory Risk
            </h3>
            <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-[11px] font-semibold text-indigo-700">
              Deterministic Statistical Baseline
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-500">
            {forecastData
              ? `History window ${forecastData.history_start_date} to ${forecastData.history_end_date} · Predicted horizon ${forecastData.forecast_start_date} to ${forecastData.forecast_end_date} (${horizonDays}d)`
              : "Demand forecasts, stockout risk classifications, and FEFO expiry risk"}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <select
            aria-label="Filter analytics by medicine"
            value={selectedMedicineId}
            onChange={(e) => setSelectedMedicineId(e.target.value)}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700 shadow-sm focus:border-blue-500 focus:outline-none"
          >
            <option value="">All Medicines</option>
            {medicines.map((med) => (
              <option key={med.id} value={med.id}>
                {med.medicine_name} ({med.medicine_code})
              </option>
            ))}
          </select>

          <select
            aria-label="Forecast horizon"
            value={horizonDays}
            onChange={(e) => setHorizonDays(Number(e.target.value))}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700 shadow-sm focus:border-blue-500 focus:outline-none"
          >
            <option value={7}>7-Day Forecast</option>
            <option value={14}>14-Day Forecast</option>
            <option value={30}>30-Day Forecast</option>
          </select>

          <select
            aria-label="Filter by stockout risk level"
            value={riskFilter}
            onChange={(e) => setRiskFilter(e.target.value)}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700 shadow-sm focus:border-blue-500 focus:outline-none"
          >
            <option value="">All Risk Levels</option>
            <option value="CRITICAL">Critical Risk</option>
            <option value="HIGH">High Risk</option>
            <option value="MEDIUM">Medium Risk</option>
            <option value="LOW">Low Risk</option>
          </select>

          <select
            aria-label="Expiry risk window"
            value={expiryDays}
            onChange={(e) => setExpiryDays(Number(e.target.value))}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700 shadow-sm focus:border-blue-500 focus:outline-none"
          >
            <option value={7}>Expiry &lt;= 7d</option>
            <option value={30}>Expiry &lt;= 30d</option>
            <option value={60}>Expiry &lt;= 60d</option>
          </select>
        </div>
      </div>

      {loading ? (
        <LoadingState label="Computing predictive demand, stockout risk, and FEFO expiry intelligence..." />
      ) : error ? (
        <ErrorBanner message={error} onRetry={loadAnalytics} />
      ) : (
        <>
          {summary && (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
              <StatCard
                title="Pairs Analyzed"
                value={summary.total_combinations_analyzed}
                subtitle={`Analysis date ${summary.analysis_date} · ${summary.history_window_days}d history`}
                icon={Activity}
                tone="indigo"
              />
              <StatCard
                title="Critical / High Stockout"
                value={summary.critical_stockout_risks + summary.high_stockout_risks}
                subtitle={`${summary.critical_stockout_risks} critical · ${summary.high_stockout_risks} high · ${summary.medicines_approaching_stockout} <=14d`}
                icon={AlertOctagon}
                tone="rose"
              />
              <StatCard
                title="Expiry Risk Quantity"
                value={summary.total_quantity_at_expiry_risk.toLocaleString()}
                subtitle={`${summary.total_potential_wastage_units.toLocaleString()} projected wastage units`}
                icon={Hourglass}
                tone="amber"
              />
              <StatCard
                title="Expiring Batches (<=60d)"
                value={summary.total_expiring_batches}
                subtitle={`${summary.expired_batches} expired · ${summary.expiring_within_7_days} <=7d · ${summary.expiring_within_30_days} <=30d`}
                icon={CalendarClock}
                tone="blue"
              />
            </div>
          )}

          <ForecastComparisonChart
            forecasts={forecasts}
            horizonDays={horizonDays}
            historyStartDate={forecastData?.history_start_date}
            historyEndDate={forecastData?.history_end_date}
            forecastStartDate={forecastData?.forecast_start_date}
            forecastEndDate={forecastData?.forecast_end_date}
          />

          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="flex items-center gap-2">
                  <ShieldAlert className="h-4 w-4 text-rose-600" />
                  <h4 className="text-sm font-semibold text-slate-900">
                    Stockout Risk Predictions &amp; Supply Coverage
                  </h4>
                </div>
                <p className="text-xs text-slate-500">
                  {stockoutData
                    ? `${stockoutData.total} matching pairs (${stockoutData.critical_count} critical, ${stockoutData.high_count} high, ${stockoutData.medium_count} medium, ${stockoutData.low_count} low)`
                    : "Facility-medicine stockout risk classifications"}
                </p>
              </div>
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
                Predicted Stockout Dates
              </span>
            </div>

            {stockoutRisks.length === 0 ? (
              <div className="py-8 text-center text-sm text-slate-400">
                No stockout risk records match the selected filters.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                  <thead className="bg-slate-50 font-semibold uppercase tracking-wider text-slate-500">
                    <tr>
                      <th className="px-3 py-2.5">Facility / Medicine</th>
                      <th className="px-3 py-2.5 text-right">Usable (Res.)</th>
                      <th className="px-3 py-2.5 text-right">Hist / Pred Daily</th>
                      <th className="px-3 py-2.5 text-right">Days Left</th>
                      <th className="px-3 py-2.5">Est. Stockout</th>
                      <th className="px-3 py-2.5 text-right">30d Shortage</th>
                      <th className="px-3 py-2.5">Incoming</th>
                      <th className="px-3 py-2.5">Risk</th>
                      <th className="px-3 py-2.5">Rationale</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {stockoutRisks.slice(0, 12).map((row) => (
                      <tr key={`${row.facility_id}-${row.medicine_id}`} className="hover:bg-slate-50">
                        <td className="px-3 py-2.5">
                          <div className="font-semibold text-slate-900">{row.medicine_name}</div>
                          <div className="text-[11px] text-slate-500">
                            {row.facility_name} ({row.facility_code})
                          </div>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-right font-medium text-slate-900">
                          {row.current_usable_quantity.toLocaleString()}{" "}
                          <span className="text-slate-400">({row.reserved_quantity})</span>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-right text-slate-700">
                          {row.average_daily_consumption.toFixed(1)} /{" "}
                          <span className="font-semibold text-indigo-700">
                            {row.forecast_daily_demand.toFixed(1)}
                          </span>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-right font-semibold text-slate-900">
                          {row.days_of_stock !== null ? `${row.days_of_stock.toFixed(1)}d` : "N/A"}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-slate-700">
                          {row.expected_stockout_date || "Not projected"}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-right font-semibold text-rose-700">
                          {row.projected_shortage_quantity > 0
                            ? row.projected_shortage_quantity.toLocaleString()
                            : "0"}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-slate-700">
                          {row.incoming_quantity > 0 ? (
                            <div>
                              <span className="font-medium">+{row.incoming_quantity.toLocaleString()}</span>
                              <div className="text-[11px] text-slate-500">
                                {row.earliest_incoming_arrival}
                                {row.has_delayed_shipment ? " (Delayed)" : ""}
                              </div>
                            </div>
                          ) : (
                            <span className="text-slate-400">None</span>
                          )}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5">
                          <StatusBadge status={row.risk_level} />
                        </td>
                        <td className="max-w-xs px-3 py-2.5 text-[11px] leading-snug text-slate-600">
                          {row.explanation}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h4 className="text-sm font-semibold text-slate-900">
                    Predicted Demand ({horizonDays}-Day Horizon)
                  </h4>
                  <p className="text-xs text-slate-500">
                    {forecastData?.prediction_notice ||
                      "Predicted demand derived from historical consumption records."}
                  </p>
                </div>
              </div>

              {forecasts.length === 0 ? (
                <div className="py-8 text-center text-sm text-slate-400">
                  No forecasts available for the selected filters.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                    <thead className="bg-slate-50 font-semibold uppercase tracking-wider text-slate-500">
                      <tr>
                        <th className="px-3 py-2">Medicine / Facility</th>
                        <th className="px-3 py-2 text-right">Hist Avg/d</th>
                        <th className="px-3 py-2 text-right">Pred {horizonDays}d</th>
                        <th className="px-3 py-2">Trend</th>
                        <th className="px-3 py-2">Confidence</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 bg-white">
                      {forecasts.slice(0, 8).map((fc) => (
                        <tr key={`${fc.facility_id}-${fc.medicine_id}`} className="hover:bg-slate-50">
                          <td className="px-3 py-2">
                            <div className="font-semibold text-slate-900">{fc.medicine_name}</div>
                            <div className="text-[11px] text-slate-500">{fc.facility_name}</div>
                          </td>
                          <td className="whitespace-nowrap px-3 py-2 text-right text-slate-700">
                            {fc.average_daily_consumption.toFixed(1)}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2 text-right font-semibold text-indigo-700">
                            {fc.data_status === "INSUFFICIENT_DATA" || fc.projected_demand === null
                              ? "Insufficient data"
                              : `${Number(fc.projected_demand).toLocaleString()} ${fc.unit_of_measure}`}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2">
                            <StatusBadge status={fc.trend_direction} />
                          </td>
                          <td className="whitespace-nowrap px-3 py-2">
                            <StatusBadge
                              status={
                                fc.data_status === "INSUFFICIENT_DATA"
                                  ? "INSUFFICIENT_DATA"
                                  : fc.confidence_level
                              }
                            />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h4 className="text-sm font-semibold text-slate-900">
                    FEFO Expiry Intelligence (&lt;= {expiryDays} Days)
                  </h4>
                  <p className="text-xs text-slate-500">
                    {expiryData
                      ? `${expiryData.total} batches (${expiryData.expired_count} expired, ${expiryData.within_7_days_count} <=7d, ${expiryData.within_30_days_count} <=30d, ${expiryData.within_60_days_count} <=60d)`
                      : "Batch-level expiry risk ordered by First Expiry, First Out"}
                  </p>
                </div>
              </div>

              {expiryAlerts.length === 0 ? (
                <div className="py-8 text-center text-sm text-slate-400">
                  No batches expiring within {expiryDays} days for the selected filters.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                    <thead className="bg-slate-50 font-semibold uppercase tracking-wider text-slate-500">
                      <tr>
                        <th className="px-3 py-2">Batch / Medicine</th>
                        <th className="px-3 py-2">Expiry (FEFO)</th>
                        <th className="px-3 py-2 text-right">Avail (Res.)</th>
                        <th className="px-3 py-2 text-right">At Risk</th>
                        <th className="px-3 py-2">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 bg-white">
                      {expiryAlerts.slice(0, 8).map((item) => (
                        <tr key={item.batch_id} className="hover:bg-slate-50">
                          <td className="px-3 py-2">
                            <div className="font-mono font-semibold text-slate-900">
                              #{item.fefo_rank} · {item.batch_number}
                            </div>
                            <div className="text-[11px] text-slate-500">
                              {item.medicine_name} · {item.facility_code}
                            </div>
                            {item.restriction_reason && (
                              <div className="text-[11px] text-rose-600">{item.restriction_reason}</div>
                            )}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2 text-slate-700">
                            <div>{item.expiry_date}</div>
                            <div className="text-[11px] text-slate-500">
                              {item.days_until_expiry < 0
                                ? `${Math.abs(item.days_until_expiry)}d overdue`
                                : `${item.days_until_expiry}d left`}
                            </div>
                          </td>
                          <td className="whitespace-nowrap px-3 py-2 text-right text-slate-900">
                            {item.available_quantity.toLocaleString()}{" "}
                            <span className="text-slate-400">({item.reserved_quantity})</span>
                          </td>
                          <td className="whitespace-nowrap px-3 py-2 text-right font-semibold text-amber-700">
                            {item.potential_wastage_quantity.toLocaleString()}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2">
                            <StatusBadge status={item.expiry_risk_level} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </section>
  );
}
