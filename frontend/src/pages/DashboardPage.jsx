import { lazy, Suspense } from "react";
import { AlertTriangle, Building2, Clock, Package, ThermometerSnowflake, Truck } from "lucide-react";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { DeferredSection } from "../components/common/DeferredSection";
import { LoadingState } from "../components/common/LoadingState";
import { StatCard } from "../components/common/StatCard";
import { StatusBadge } from "../components/common/StatusBadge";
import { InventoryTable } from "../components/tables/InventoryTable";

const PredictiveIntelligencePanel = lazy(() =>
  import("../components/analytics/PredictiveIntelligencePanel").then((module) => ({
    default: module.PredictiveIntelligencePanel,
  }))
);
const ConsumptionTrendChart = lazy(() =>
  import("../components/charts/ConsumptionTrendChart").then((module) => ({
    default: module.ConsumptionTrendChart,
  }))
);
const FacilityStockChart = lazy(() =>
  import("../components/charts/FacilityStockChart").then((module) => ({
    default: module.FacilityStockChart,
  }))
);

export function DashboardPage({
  summary,
  consumption,
  watchlistBatches,
  shipments,
  selectedFacilityId = "",
  medicines = [],
  refreshNonce = 0,
  loading,
  error,
  onRetry,
}) {
  if (loading) {
    return <LoadingState label="Loading live network metrics from SQLite..." />;
  }

  if (error) {
    return <ErrorBanner message={error} onRetry={onRetry} />;
  }

  if (!summary) {
    return null;
  }

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <StatCard
          title="Available Stock Units"
          value={summary.total_stock_units.toLocaleString()}
          subtitle={`Across ${summary.total_batches} active batches`}
          icon={Package}
          tone="blue"
        />
        <StatCard
          title="Cold-Chain Excursions"
          value={summary.cold_chain_excursions}
          subtitle={`${summary.unread_notifications} unread alerts`}
          icon={ThermometerSnowflake}
          tone="rose"
        />
        <StatCard
          title="Expiring <= 30 Days"
          value={summary.expiring_within_30_days + summary.expired_batches}
          subtitle={`${summary.expiring_within_90_days} more within 90 days`}
          icon={Clock}
          tone="amber"
        />
        <StatCard
          title="Low-Stock Batches"
          value={summary.low_stock_batches}
          subtitle={`${summary.total_facilities} facilities · ${summary.total_medicines} SKUs`}
          icon={AlertTriangle}
          tone="rose"
        />
        <StatCard
          title="Active Shipments"
          value={summary.active_incoming_shipments}
          subtitle="Scheduled, in transit, or delayed"
          icon={Truck}
          tone="indigo"
        />
      </div>

      <DeferredSection label="Inventory and consumption charts">
        <Suspense fallback={<LoadingState label="Loading charts..." />}>
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <FacilityStockChart data={summary.stock_by_facility} />
            <ConsumptionTrendChart
              data={consumption?.daily_totals || []}
              averageDaily={consumption?.average_daily_consumption || 0}
            />
          </div>
        </Suspense>
      </DeferredSection>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
        <div className="space-y-3 xl:col-span-2">
          <div>
            <h3 className="text-base font-semibold text-slate-900">
              Nearest-Expiry Inventory Watchlist
            </h3>
            <p className="text-xs text-slate-500">
              Earliest-expiring batches queried directly from SQLite
            </p>
          </div>
          <InventoryTable batches={watchlistBatches} />
        </div>

        <div className="space-y-4">
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <h3 className="text-base font-semibold text-slate-900">Incoming Shipments</h3>
            <p className="mb-4 text-xs text-slate-500">
              Expected replenishment deliveries with supplier lead times
            </p>
            <div className="space-y-3">
              {shipments.length === 0 ? (
                <p className="text-sm text-slate-500">No incoming shipments recorded.</p>
              ) : (
                shipments.slice(0, 5).map((shp) => (
                  <div
                    key={shp.id}
                    className="flex items-start justify-between gap-3 rounded-lg border border-slate-100 bg-slate-50 p-3"
                  >
                    <div>
                      <p className="text-xs font-semibold text-slate-900">{shp.medicine_name}</p>
                      <p className="text-xs text-slate-500">
                        {shp.facility_name} · {shp.expected_quantity.toLocaleString()} units
                      </p>
                      <p className="mt-1 text-[11px] text-slate-500">
                        ETA {shp.expected_arrival_date} ({shp.standard_supplier_lead_time}d std lead)
                      </p>
                    </div>
                    <StatusBadge status={shp.shipment_status} />
                  </div>
                ))
              )}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex items-center gap-2 text-slate-900">
              <Building2 className="h-4 w-4 text-blue-600" />
              <h3 className="text-sm font-semibold">Supply-Chain Pipeline Status</h3>
            </div>
            <div className="mt-3 grid grid-cols-2 gap-3 text-center">
              <div className="rounded-lg bg-slate-50 p-3">
                <p className="text-lg font-bold text-slate-900">
                  {summary.pending_transfer_proposals}
                </p>
                <p className="text-[11px] text-slate-500">Pending Transfers</p>
              </div>
              <div className="rounded-lg bg-slate-50 p-3">
                <p className="text-lg font-bold text-slate-900">
                  {summary.pending_procurement_recommendations}
                </p>
                <p className="text-[11px] text-slate-500">Procurement Suggestions</p>
              </div>
            </div>
            <p className="mt-3 text-xs leading-relaxed text-slate-500">
              All 12 relational tables are initialized in SQLite. Predictive demand forecasting,
              stockout risk, and FEFO expiry intelligence are connected live below.
            </p>
          </div>
        </div>
      </div>

      <DeferredSection label="Predictive intelligence">
        <Suspense fallback={<LoadingState label="Loading predictive intelligence..." />}>
          <PredictiveIntelligencePanel
            selectedFacilityId={selectedFacilityId}
            medicines={medicines}
            refreshNonce={refreshNonce}
          />
        </Suspense>
      </DeferredSection>
    </div>
  );
}
