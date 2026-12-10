import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

export function ForecastComparisonChart({
  forecasts,
  horizonDays,
  historyStartDate,
  historyEndDate,
  forecastStartDate,
  forecastEndDate,
}) {
  const chartData = (forecasts || []).slice(0, 8).map((item) => ({
    label: `${item.medicine_code} (${item.facility_code.split("-")[1] || item.facility_code})`,
    fullTitle: `${item.medicine_name} — ${item.facility_name}`,
    forecast_7d: item.forecast_7d,
    forecast_14d: item.forecast_14d,
    forecast_30d: item.forecast_30d,
    data_status: item.data_status,
  }));

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-semibold text-slate-900">
              Predicted Medicine Demand Comparison (7d / 14d / 30d)
            </h3>
            <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-[11px] font-semibold text-indigo-700">
              Prediction · Not Actual Consumption
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-500">
            {historyStartDate && historyEndDate
              ? `Baseline history: ${historyStartDate} to ${historyEndDate}`
              : "Baseline history window"}{" "}
            ·{" "}
            {forecastStartDate && forecastEndDate
              ? `Active ${horizonDays}d projection: ${forecastStartDate} to ${forecastEndDate}`
              : `Horizon: ${horizonDays} days`}
          </p>
        </div>
      </div>

      <div className="h-72 w-full">
        {chartData.length === 0 ? (
          <div className="flex h-full items-center justify-center text-sm text-slate-400">
            No forecast records match the selected filters.
          </div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData} margin={{ top: 8, right: 12, left: 0, bottom: 8 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis dataKey="label" tick={{ fontSize: 11, fill: "#64748b" }} />
              <YAxis tick={{ fontSize: 12, fill: "#64748b" }} />
              <Tooltip
                formatter={(value, name) => [Number(value).toLocaleString(), name]}
                labelFormatter={(label, payload) => payload?.[0]?.payload?.fullTitle || label}
                contentStyle={{
                  borderRadius: "0.5rem",
                  borderColor: "#e2e8f0",
                  fontSize: "12px",
                }}
              />
              <Legend wrapperStyle={{ fontSize: "12px" }} />
              <Bar dataKey="forecast_7d" name="7d Predicted" fill="#38bdf8" radius={[4, 4, 0, 0]} />
              <Bar dataKey="forecast_14d" name="14d Predicted" fill="#3b82f6" radius={[4, 4, 0, 0]} />
              <Bar dataKey="forecast_30d" name="30d Predicted" fill="#4f46e5" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        )}
      </div>
    </div>
  );
}
