const STATUS_STYLES = {
  EXPIRED: "bg-rose-100 text-rose-800 border-rose-200",
  EXPIRING_SOON: "bg-amber-100 text-amber-800 border-amber-200",
  WARNING: "bg-yellow-50 text-yellow-800 border-yellow-200",
  HEALTHY: "bg-emerald-50 text-emerald-700 border-emerald-200",
  OUT_OF_STOCK: "bg-rose-100 text-rose-800 border-rose-200",
  LOW_STOCK: "bg-orange-100 text-orange-800 border-orange-200",
  ADEQUATE: "bg-slate-100 text-slate-700 border-slate-200",
  IN_TRANSIT: "bg-blue-50 text-blue-700 border-blue-200",
  SCHEDULED: "bg-slate-100 text-slate-700 border-slate-200",
  DELAYED: "bg-rose-50 text-rose-700 border-rose-200",
  RECEIVED: "bg-emerald-50 text-emerald-700 border-emerald-200",
  CRITICAL: "bg-rose-100 text-rose-800 border-rose-200",
  HIGH: "bg-orange-100 text-orange-800 border-orange-200",
  MEDIUM: "bg-amber-100 text-amber-800 border-amber-200",
  LOW: "bg-emerald-50 text-emerald-700 border-emerald-200",
  INCREASING: "bg-amber-50 text-amber-800 border-amber-200",
  DECREASING: "bg-sky-50 text-sky-700 border-sky-200",
  STABLE: "bg-slate-100 text-slate-700 border-slate-200",
  INSUFFICIENT_DATA: "bg-slate-100 text-slate-600 border-slate-200",
  PENDING_APPROVAL: "bg-amber-50 text-amber-800 border-amber-200",
  APPROVED: "bg-indigo-50 text-indigo-700 border-indigo-200",
  REJECTED: "bg-rose-50 text-rose-700 border-rose-200",
  CANCELLED: "bg-slate-100 text-slate-600 border-slate-200",
  SUPERSEDED: "bg-slate-100 text-slate-600 border-slate-200",
  COMPLETED: "bg-emerald-50 text-emerald-700 border-emerald-200",
  ELIGIBLE: "bg-emerald-50 text-emerald-700 border-emerald-200",
};

const STATUS_LABELS = {
  EXPIRED: "Expired",
  EXPIRING_SOON: "Expiring <=30d",
  WARNING: "Expiring <=90d",
  HEALTHY: "Healthy",
  OUT_OF_STOCK: "Out of Stock",
  LOW_STOCK: "Low Stock",
  ADEQUATE: "Adequate",
  IN_TRANSIT: "In Transit",
  SCHEDULED: "Scheduled",
  DELAYED: "Delayed",
  RECEIVED: "Received",
  CRITICAL: "Critical",
  HIGH: "High",
  MEDIUM: "Medium",
  LOW: "Low",
  INCREASING: "Increasing",
  DECREASING: "Decreasing",
  STABLE: "Stable",
  INSUFFICIENT_DATA: "Insufficient Data",
  PENDING_APPROVAL: "Pending Approval",
  APPROVED: "Approved",
  REJECTED: "Rejected",
  CANCELLED: "Cancelled",
  SUPERSEDED: "Superseded",
  COMPLETED: "Completed",
  ELIGIBLE: "Eligible",
};

export function StatusBadge({ status }) {
  const style = STATUS_STYLES[status] || "bg-slate-100 text-slate-700 border-slate-200";
  const label = STATUS_LABELS[status] || status;
  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${style}`}>
      {label}
    </span>
  );
}
