import { Search } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { LoadingState } from "../components/common/LoadingState";
import { InventoryTable } from "../components/tables/InventoryTable";

export function InventoryPage({ selectedFacilityId }) {
  const [batches, setBatches] = useState([]);
  const [total, setTotal] = useState(0);
  const [search, setSearch] = useState("");
  const [expiryStatus, setExpiryStatus] = useState("");
  const [stockStatus, setStockStatus] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const loadBatches = async () => {
    setLoading(true);
    setError("");
    try {
      const data = await api.getInventoryBatches({
        facility_id: selectedFacilityId,
        expiry_status: expiryStatus,
        stock_status: stockStatus,
        search,
        limit: 100,
      });
      setBatches(data.items);
      setTotal(data.total);
    } catch (err) {
      setError(err.message || "Failed to load inventory batches.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadBatches();
  }, [selectedFacilityId, expiryStatus, stockStatus, search]);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="relative min-w-[240px] flex-1">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search batch number, medicine, SKU, or facility..."
            className="w-full rounded-lg border border-slate-200 py-2 pl-9 pr-3 text-sm focus:border-blue-500 focus:outline-none"
          />
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <select
            aria-label="Filter by expiry status"
            value={expiryStatus}
            onChange={(e) => setExpiryStatus(e.target.value)}
            className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700 focus:border-blue-500 focus:outline-none"
          >
            <option value="">All Expiry Windows</option>
            <option value="EXPIRED">Expired</option>
            <option value="EXPIRING_SOON">Expiring &lt;= 30d</option>
            <option value="WARNING">Expiring &lt;= 90d</option>
            <option value="HEALTHY">Healthy (&gt; 90d)</option>
          </select>

          <select
            aria-label="Filter by stock status"
            value={stockStatus}
            onChange={(e) => setStockStatus(e.target.value)}
            className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700 focus:border-blue-500 focus:outline-none"
          >
            <option value="">All Stock Levels</option>
            <option value="LOW_STOCK">Low Stock</option>
            <option value="OUT_OF_STOCK">Out of Stock</option>
            <option value="ADEQUATE">Adequate</option>
          </select>

          <span className="text-xs font-medium text-slate-500">{total} batches found</span>
        </div>
      </div>

      {loading ? (
        <LoadingState label="Querying inventory batches..." />
      ) : error ? (
        <ErrorBanner message={error} onRetry={loadBatches} />
      ) : (
        <InventoryTable batches={batches} />
      )}
    </div>
  );
}
