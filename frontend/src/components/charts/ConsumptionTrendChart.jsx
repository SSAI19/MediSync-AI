import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

export function ConsumptionTrendChart({ data, averageDaily }) {
  const formatted = data.map((point) => ({
    ...point,
    shortDate: point.consumption_date.slice(5),
  }));

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="mb-4 flex items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">Historical Medicine Consumption (90d)</h3>
          <p className="text-xs text-slate-500">
            Daily dispensed units aggregated from consumption records
          </p>
        </div>
        <div className="rounded-lg bg-slate-50 px-3 py-1.5 text-right">
          <p className="text-[11px] text-slate-500">Avg Daily</p>
          <p className="text-sm font-semibold text-slate-900">
            {Number(averageDaily || 0).toLocaleString()} units
          </p>
        </div>
      </div>
      <div className="h-64 w-full">
        {formatted.length === 0 ? (
          <div className="flex h-full items-center justify-center text-sm text-slate-400">
            No consumption history found.
          </div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={formatted} margin={{ top: 8, right: 12, left: 0, bottom: 8 }}>
              <defs>
                <linearGradient id="consumptionFill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#0ea5e9" stopOpacity={0.35} />
                  <stop offset="95%" stopColor="#0ea5e9" stopOpacity={0.02} />
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis dataKey="shortDate" tick={{ fontSize: 11, fill: "#64748b" }} minTickGap={16} />
              <YAxis tick={{ fontSize: 12, fill: "#64748b" }} />
              <Tooltip
                formatter={(value) => [Number(value).toLocaleString(), "Consumed Units"]}
                labelFormatter={(label) => `Date: ${label}`}
                contentStyle={{
                  borderRadius: "0.5rem",
                  borderColor: "#e2e8f0",
                  fontSize: "12px",
                }}
              />
              <Area
                type="monotone"
                dataKey="total_consumed"
                stroke="#0284c7"
                strokeWidth={2}
                fillOpacity={1}
                fill="url(#consumptionFill)"
              />
            </AreaChart>
          </ResponsiveContainer>
        )}
      </div>
    </div>
  );
}
