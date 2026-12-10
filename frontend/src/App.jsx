import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { api } from "./api/client";
import { Header } from "./components/layout/Header";
import { Sidebar } from "./components/layout/Sidebar";
import { LoadingState } from "./components/common/LoadingState";

const AssistantPage = lazy(() =>
  import("./pages/AssistantPage").then((module) => ({ default: module.AssistantPage }))
);
const DashboardPage = lazy(() =>
  import("./pages/DashboardPage").then((module) => ({ default: module.DashboardPage }))
);
const FacilitiesPage = lazy(() =>
  import("./pages/FacilitiesPage").then((module) => ({ default: module.FacilitiesPage }))
);
const InventoryPage = lazy(() =>
  import("./pages/InventoryPage").then((module) => ({ default: module.InventoryPage }))
);
const MedicinesPage = lazy(() =>
  import("./pages/MedicinesPage").then((module) => ({ default: module.MedicinesPage }))
);
const ProcurementPage = lazy(() =>
  import("./pages/ProcurementPage").then((module) => ({ default: module.ProcurementPage }))
);
const RedistributionPage = lazy(() =>
  import("./pages/RedistributionPage").then((module) => ({ default: module.RedistributionPage }))
);

export default function App() {
  const [activePage, setActivePage] = useState("dashboard");
  const [selectedFacilityId, setSelectedFacilityId] = useState("");
  const [health, setHealth] = useState(null);
  const [facilities, setFacilities] = useState([]);
  const [medicines, setMedicines] = useState([]);
  const [summary, setSummary] = useState(null);
  const [consumption, setConsumption] = useState(null);
  const [watchlistBatches, setWatchlistBatches] = useState([]);
  const [shipments, setShipments] = useState([]);
  const [refreshNonce, setRefreshNonce] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const loadNetworkData = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [
        healthData,
        facilitiesData,
        medicinesData,
        summaryData,
        consumptionData,
        batchesData,
        shipmentsData,
      ] = await Promise.all([
        api.getHealth(),
        api.getFacilities({ limit: 100 }),
        api.getMedicines({ limit: 100 }),
        api.getInventorySummary({ facility_id: selectedFacilityId }),
        api.getConsumptionAnalytics({ facility_id: selectedFacilityId, days: 90 }),
        api.getInventoryBatches({ facility_id: selectedFacilityId, limit: 8 }),
        api.getIncomingShipments({ facility_id: selectedFacilityId, limit: 20 }),
      ]);

      setHealth(healthData);
      setFacilities(facilitiesData.items || []);
      setMedicines(medicinesData.items || []);
      setSummary(summaryData);
      setConsumption(consumptionData);
      setWatchlistBatches(batchesData.items || []);
      setShipments(shipmentsData.items || []);
      setRefreshNonce((n) => n + 1);
    } catch (err) {
      setError(
        err.message || "Unable to connect to MediSync AI backend. Ensure FastAPI is running on port 8000."
      );
    } finally {
      setLoading(false);
    }
  }, [selectedFacilityId]);

  useEffect(() => {
    loadNetworkData();
  }, [loadNetworkData]);

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900">
      <Sidebar activePage={activePage} onNavigate={setActivePage} />

      <div className="flex min-w-0 flex-1 flex-col">
        <Header
          health={health}
          facilities={facilities}
          selectedFacilityId={selectedFacilityId}
          onFacilityChange={setSelectedFacilityId}
          onRefresh={loadNetworkData}
        />

        <main className="flex-1 p-6">
          <Suspense fallback={<LoadingState label="Loading page..." />}>
            {activePage === "dashboard" && (
              <DashboardPage
                summary={summary}
                consumption={consumption}
                watchlistBatches={watchlistBatches}
                shipments={shipments}
                selectedFacilityId={selectedFacilityId}
                medicines={medicines}
                refreshNonce={refreshNonce}
                loading={loading}
                error={error}
                onRetry={loadNetworkData}
              />
            )}

            {activePage === "assistant" && (
              <AssistantPage selectedFacilityId={selectedFacilityId} />
            )}

            {activePage === "redistribution" && (
              <RedistributionPage
                selectedFacilityId={selectedFacilityId}
                medicines={medicines}
                onInventoryChanged={loadNetworkData}
              />
            )}

            {activePage === "procurement" && (
              <ProcurementPage
                selectedFacilityId={selectedFacilityId}
                facilities={facilities}
                medicines={medicines}
              />
            )}

            {activePage === "inventory" && (
              <InventoryPage selectedFacilityId={selectedFacilityId} />
            )}

            {activePage === "facilities" && (
              <FacilitiesPage
                facilities={facilities}
                loading={loading}
                error={error}
                onRetry={loadNetworkData}
              />
            )}

            {activePage === "medicines" && <MedicinesPage />}
          </Suspense>
        </main>
      </div>
    </div>
  );
}
