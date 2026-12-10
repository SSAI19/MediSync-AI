import { StatusBadge } from "../common/StatusBadge";

export function InventoryTable({ batches, compact = false }) {
  if (!batches.length) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
        No inventory batches match the current filters.
      </div>
    );
  }

  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="overflow-x-auto">
        <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
          <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500">
            <tr>
              <th className="px-4 py-3">Batch</th>
              <th className="px-4 py-3">Medicine</th>
              {!compact && <th className="px-4 py-3">Facility</th>}
              <th className="px-4 py-3 text-right">Available</th>
              {!compact && <th className="px-4 py-3 text-right">Reserved</th>}
              <th className="px-4 py-3">Expiry Date</th>
              <th className="px-4 py-3">Expiry Risk</th>
              <th className="px-4 py-3">Stock Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 bg-white">
            {batches.map((batch) => (
              <tr key={batch.id} className="hover:bg-slate-50">
                <td className="whitespace-nowrap px-4 py-3 font-mono text-xs font-medium text-slate-700">
                  {batch.batch_number}
                </td>
                <td className="px-4 py-3">
                  <div className="font-medium text-slate-900">{batch.medicine_name}</div>
                  <div className="text-xs text-slate-500">
                    {batch.medicine_code} · {batch.medicine_category}
                  </div>
                </td>
                {!compact && (
                  <td className="px-4 py-3 text-slate-700">
                    <div className="font-medium">{batch.facility_name}</div>
                    <div className="text-xs text-slate-500">{batch.storage_location}</div>
                  </td>
                )}
                <td className="whitespace-nowrap px-4 py-3 text-right font-semibold text-slate-900">
                  {batch.available_quantity.toLocaleString()}{" "}
                  <span className="text-xs font-normal text-slate-500">{batch.unit_of_measure}</span>
                </td>
                {!compact && (
                  <td className="whitespace-nowrap px-4 py-3 text-right text-slate-600">
                    {batch.reserved_quantity.toLocaleString()}
                  </td>
                )}
                <td className="whitespace-nowrap px-4 py-3 text-slate-700">
                  <div>{batch.expiry_date}</div>
                  <div className="text-xs text-slate-500">{batch.days_until_expiry}d remaining</div>
                </td>
                <td className="whitespace-nowrap px-4 py-3">
                  <StatusBadge status={batch.expiry_status} />
                </td>
                <td className="whitespace-nowrap px-4 py-3">
                  <StatusBadge status={batch.stock_status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
