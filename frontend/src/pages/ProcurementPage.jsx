import {
  AlertOctagon,
  CheckCircle2,
  ClipboardCheck,
  Clock,
  Eye,
  PackagePlus,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  X,
  XCircle,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { LoadingState } from "../components/common/LoadingState";
import { StatCard } from "../components/common/StatCard";
import { StatusBadge } from "../components/common/StatusBadge";
import { useDialogFocus } from "../components/common/useDialogFocus";

const DECISION_CONFIG = {
  approve: {
    label: "Approve Procurement Recommendation",
    confirmLabel: "Confirm Approval",
    description:
      "Approving records human authorization in the audit trail. It does NOT automatically place a real purchase order or modify physical inventory.",
    tone: "bg-indigo-600 hover:bg-indigo-700",
  },
  reject: {
    label: "Reject Procurement Recommendation",
    confirmLabel: "Confirm Rejection",
    description:
      "Rejecting closes this procurement recommendation without placing an order or altering facility inventory.",
    tone: "bg-rose-600 hover:bg-rose-700",
  },
};

function formatDateTime(isoValue) {
  if (!isoValue) return "—";
  try {
    return new Date(isoValue).toLocaleString();
  } catch {
    return String(isoValue);
  }
}

export function ProcurementPage({ selectedFacilityId = "", facilities = [], medicines = [] }) {
  const { user } = useAuth();
  const [facilityFilter, setFacilityFilter] = useState(selectedFacilityId);
  const [medicineFilter, setMedicineFilter] = useState("");
  const [urgencyFilter, setUrgencyFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");

  const [recommendations, setRecommendations] = useState([]);
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [actionNotice, setActionNotice] = useState("");
  const [generating, setGenerating] = useState(false);

  const [detailRec, setDetailRec] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [pendingConfirmation, setPendingConfirmation] = useState(null);
  const [decisionNotes, setDecisionNotes] = useState("");
  const [submittingDecision, setSubmittingDecision] = useState(false);
  const detailDialogRef = useDialogFocus(Boolean(detailRec && !pendingConfirmation));
  const confirmationDialogRef = useDialogFocus(Boolean(pendingConfirmation));

  useEffect(() => {
    setFacilityFilter(selectedFacilityId);
  }, [selectedFacilityId]);

  const canMutateRole = user?.role === "Admin" || user?.role === "Inventory Manager";

  const canActOnFacility = (recFacilityId) => {
    if (!canMutateRole) return false;
    if (user?.role === "Admin") return true;
    return user?.facility_id === recFacilityId;
  };

  const loadProcurementData = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const baseParams = {
        facility_id: facilityFilter || undefined,
        medicine_id: medicineFilter || undefined,
      };
      const [listRes, summaryRes] = await Promise.all([
        api.getProcurementRecommendations({
          ...baseParams,
          urgency: urgencyFilter || undefined,
          status: statusFilter || undefined,
          limit: 100,
        }),
        api.getProcurementSummary(baseParams),
      ]);
      setRecommendations(listRes.items || []);
      setSummary(summaryRes);
    } catch (err) {
      setError(err.message || "Failed to load procurement recommendations.");
    } finally {
      setLoading(false);
    }
  }, [facilityFilter, medicineFilter, urgencyFilter, statusFilter]);

  useEffect(() => {
    loadProcurementData();
  }, [loadProcurementData]);

  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.key !== "Escape") return;
      if (pendingConfirmation && !submittingDecision) {
        setPendingConfirmation(null);
        setDecisionNotes("");
      } else if (detailRec) {
        setDetailRec(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [pendingConfirmation, submittingDecision, detailRec]);

  const handleGenerate = async () => {
    setGenerating(true);
    setActionError("");
    setActionNotice("");
    try {
      const payload = {
        ...(facilityFilter ? { facility_id: Number(facilityFilter) } : {}),
        ...(medicineFilter ? { medicine_id: Number(medicineFilter) } : {}),
      };
      const res = await api.generateProcurementRecommendations(payload);
      setActionNotice(
        `Procurement evaluation complete: ${res.generated_count} new recommendation(s), ` +
          `${res.superseded_count} stale superseded, ${res.skipped_duplicate_count} unchanged skipped` +
          (res.insufficient_data_count > 0
            ? `, ${res.insufficient_data_count} skipped due to insufficient consumption history.`
            : ".")
      );
      await loadProcurementData();
    } catch (err) {
      setActionError(err.message || "Failed to generate procurement recommendations.");
    } finally {
      setGenerating(false);
    }
  };

  const openDetails = async (rec) => {
    setDetailRec(rec);
    setDetailLoading(true);
    try {
      const fresh = await api.getProcurementRecommendation(rec.id);
      setDetailRec(fresh);
    } catch {
      // Keep row snapshot if detail refresh fails or is unavailable
    } finally {
      setDetailLoading(false);
    }
  };

  const executeDecision = async () => {
    if (!pendingConfirmation) return;
    const { action, recommendation } = pendingConfirmation;
    setSubmittingDecision(true);
    setActionError("");
    setActionNotice("");
    try {
      const body = decisionNotes.trim() ? { notes: decisionNotes.trim() } : {};
      const updated =
        action === "approve"
          ? await api.approveProcurementRecommendation(recommendation.id, body)
          : await api.rejectProcurementRecommendation(recommendation.id, body);

      setActionNotice(
        `Procurement recommendation #${recommendation.id} (${recommendation.medicine_name}) marked ${updated.status}.`
      );
      if (detailRec?.id === recommendation.id) {
        setDetailRec(updated);
      }
      setPendingConfirmation(null);
      setDecisionNotes("");
      await loadProcurementData();
    } catch (err) {
      setActionNotice("");
      setActionError(err.message || `Failed to ${action} recommendation #${recommendation.id}.`);
      setPendingConfirmation(null);
      setDecisionNotes("");
      if (err?.status === 409) {
        if (detailRec?.id === recommendation.id) {
          setDetailRec(null);
        }
        await loadProcurementData();
      }
    } finally {
      setSubmittingDecision(false);
    }
  };

  return (
    <section
      aria-label="Intelligent Procurement Recommendations"
      data-dialog-focus-fallback
      tabIndex={-1}
      className="space-y-6"
    >
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <ShieldCheck className="h-5 w-5 text-blue-600" aria-hidden="true" />
            <h3 className="text-base font-semibold text-slate-900">
              Intelligent Procurement Recommendation Engine
            </h3>
            <span className="rounded-full bg-blue-50 px-2.5 py-0.5 text-[11px] font-semibold text-blue-700">
              Human Approval Required
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-500">
            Deterministic reorder-point and target-stock replenishment planning using usable inventory,
            incoming shipments, approved transfers, and forecasted demand. No automated POs are placed.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <select
            aria-label="Filter procurement by facility"
            value={facilityFilter}
            onChange={(e) => setFacilityFilter(e.target.value)}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700 shadow-sm focus:border-blue-500 focus:outline-none"
          >
            <option value="">All Facilities</option>
            {facilities.map((fac) => (
              <option key={fac.id} value={fac.id}>
                {fac.facility_name} ({fac.facility_code})
              </option>
            ))}
          </select>

          <select
            aria-label="Filter procurement by medicine"
            value={medicineFilter}
            onChange={(e) => setMedicineFilter(e.target.value)}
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
            aria-label="Filter procurement by urgency"
            value={urgencyFilter}
            onChange={(e) => setUrgencyFilter(e.target.value)}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700 shadow-sm focus:border-blue-500 focus:outline-none"
          >
            <option value="">All Urgencies</option>
            <option value="CRITICAL">Critical</option>
            <option value="HIGH">High</option>
            <option value="MEDIUM">Medium</option>
            <option value="LOW">Low</option>
          </select>

          <select
            aria-label="Filter procurement by status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700 shadow-sm focus:border-blue-500 focus:outline-none"
          >
            <option value="">All Statuses</option>
            <option value="PENDING_APPROVAL">Pending Approval</option>
            <option value="APPROVED">Approved</option>
            <option value="REJECTED">Rejected</option>
            <option value="SUPERSEDED">Superseded</option>
          </select>

          {canMutateRole && (
            <button
              type="button"
              onClick={handleGenerate}
              disabled={generating}
              className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-3.5 py-2 text-sm font-medium text-white shadow-sm hover:bg-blue-700 disabled:opacity-60"
            >
              {generating ? (
                <RefreshCw className="h-4 w-4 animate-spin" aria-hidden="true" />
              ) : (
                <Sparkles className="h-4 w-4" aria-hidden="true" />
              )}
              <span>{generating ? "Evaluating..." : "Generate Recommendations"}</span>
            </button>
          )}
        </div>
      </div>

      {!canMutateRole && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-800">
          Signed in as <strong>{user?.role}</strong>. You have read-only access to your facility&apos;s
          procurement recommendations; only Admin or authorized Inventory Managers can generate,
          approve, or reject recommendations.
        </div>
      )}

      {actionNotice && (
        <div
          role="status"
          className="flex items-center gap-2.5 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800"
        >
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" aria-hidden="true" />
          <span>{actionNotice}</span>
        </div>
      )}

      {actionError && <ErrorBanner message={actionError} onRetry={() => setActionError("")} />}

      {loading ? (
        <LoadingState label="Evaluating reorder points, incoming supply, and procurement requirements..." />
      ) : error ? (
        <ErrorBanner message={error} onRetry={loadProcurementData} />
      ) : (
        <>
          {summary && (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
              <StatCard
                title="Pending Recommendations"
                value={summary.pending_count.toLocaleString()}
                subtitle={`${summary.approved_count} approved · ${summary.rejected_count} rejected · ${summary.superseded_count} superseded`}
                icon={Clock}
                tone="amber"
              />
              <StatCard
                title="Critical Procurement Alerts"
                value={summary.critical_pending_count.toLocaleString()}
                subtitle={`${summary.high_pending_count} high · ${summary.medium_pending_count} medium pending`}
                icon={AlertOctagon}
                tone="rose"
              />
              <StatCard
                title="Total Suggested Purchase Qty"
                value={summary.total_suggested_quantity.toLocaleString()}
                subtitle={`Across ${summary.facilities_impacted} facility(s) awaiting review`}
                icon={PackagePlus}
                tone="blue"
              />
              <StatCard
                title="Approved Recommendations"
                value={summary.approved_count.toLocaleString()}
                subtitle={`${summary.total_approved_quantity.toLocaleString()} units signed off (no auto-PO)`}
                icon={ClipboardCheck}
                tone="emerald"
              />
            </div>
          )}

          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h4 className="text-sm font-semibold text-slate-900">
                  Procurement Replenishment Recommendations
                </h4>
                <p className="text-xs text-slate-500">
                  {recommendations.length} recommendation(s) matching current filters
                </p>
              </div>
            </div>

            {recommendations.length === 0 ? (
              <div className="py-10 text-center text-sm text-slate-500">
                No procurement recommendations match the current filters.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                  <thead className="bg-slate-50 font-semibold uppercase tracking-wider text-slate-600">
                    <tr>
                      <th scope="col" className="px-3 py-2.5">Facility &amp; Medicine</th>
                      <th scope="col" className="px-3 py-2.5 text-right">Stock &amp; Incoming</th>
                      <th scope="col" className="px-3 py-2.5 text-right">Demand &amp; Lead Time</th>
                      <th scope="col" className="px-3 py-2.5 text-right">ROP / Target</th>
                      <th scope="col" className="px-3 py-2.5 text-right">Suggested Qty</th>
                      <th scope="col" className="px-3 py-2.5">Urgency &amp; Status</th>
                      <th scope="col" className="px-3 py-2.5">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {recommendations.map((rec) => {
                      const canDecide =
                        rec.status === "PENDING_APPROVAL" && canActOnFacility(rec.facility_id);
                      const totalIncoming =
                        rec.incoming_shipments_stock + rec.approved_incoming_transfers;

                      return (
                        <tr key={rec.id} className="hover:bg-slate-50">
                          <td className="px-3 py-3">
                            <div className="font-semibold text-slate-900">
                              #{rec.id} · {rec.medicine_name}
                            </div>
                            <div className="text-[11px] text-slate-500">{rec.medicine_code}</div>
                            <div className="mt-1 text-[11px] font-medium text-slate-700">
                              {rec.facility_name} ({rec.facility_code})
                            </div>
                          </td>
                          <td className="whitespace-nowrap px-3 py-3 text-right">
                            <div className="font-medium text-slate-900">
                              Usable: {rec.current_usable_stock.toLocaleString()}
                            </div>
                            <div className="text-[11px] text-slate-500">
                              Reserved: {rec.reserved_stock.toLocaleString()} · Incoming:{" "}
                              {totalIncoming.toLocaleString()}
                            </div>
                            <div className="text-[11px] font-medium text-slate-700">
                              Net Position: {rec.effective_inventory_position.toLocaleString()}
                            </div>
                          </td>
                          <td className="whitespace-nowrap px-3 py-3 text-right">
                            <div className="font-medium text-slate-800">
                              {rec.forecasted_daily_demand.toFixed(1)}/day
                            </div>
                            <div className="text-[11px] text-slate-500">
                              Lead Time: {rec.supplier_lead_time}d (
                              {rec.forecasted_lead_time_demand.toFixed(0)} units)
                            </div>
                          </td>
                          <td className="whitespace-nowrap px-3 py-3 text-right">
                            <div className="text-slate-800">
                              ROP: {rec.reorder_point.toLocaleString()}
                            </div>
                            <div className="text-[11px] text-slate-500">
                              Target: {rec.target_stock_level.toLocaleString()}
                            </div>
                          </td>
                          <td className="whitespace-nowrap px-3 py-3 text-right">
                            <div className="font-bold text-blue-700">
                              {rec.suggested_quantity.toLocaleString()} {rec.unit_of_measure}
                            </div>
                            <div className="text-[11px] text-slate-500">
                              Created {rec.created_at ? rec.created_at.slice(0, 10) : "—"}
                            </div>
                          </td>
                          <td className="space-y-1 px-3 py-3">
                            <div>
                              <StatusBadge status={rec.urgency} />
                            </div>
                            <div>
                              <StatusBadge status={rec.status} />
                            </div>
                          </td>
                          <td className="whitespace-nowrap px-3 py-3">
                            <div className="flex flex-col gap-1.5">
                              <button
                                type="button"
                                onClick={() => openDetails(rec)}
                                aria-label={`View details for recommendation #${rec.id}`}
                                className="inline-flex items-center justify-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                              >
                                <Eye className="h-3 w-3" aria-hidden="true" />
                                Details
                              </button>
                              {canDecide && (
                                <>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setPendingConfirmation({
                                        action: "approve",
                                        recommendation: rec,
                                      })
                                    }
                                    aria-label={`Approve recommendation #${rec.id}`}
                                    className="inline-flex items-center justify-center gap-1 rounded-md bg-indigo-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-indigo-700"
                                  >
                                    <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                                    Approve
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setPendingConfirmation({
                                        action: "reject",
                                        recommendation: rec,
                                      })
                                    }
                                    aria-label={`Reject recommendation #${rec.id}`}
                                    className="inline-flex items-center justify-center gap-1 rounded-md border border-rose-200 bg-rose-50 px-2.5 py-1 text-[11px] font-medium text-rose-700 hover:bg-rose-100"
                                  >
                                    <XCircle className="h-3 w-3" aria-hidden="true" />
                                    Reject
                                  </button>
                                </>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}

      {detailRec && (
        <div
          ref={detailDialogRef}
          role="dialog"
          aria-modal="true"
          aria-labelledby="procurement-detail-title"
          tabIndex={-1}
          className="fixed inset-0 z-40 flex items-center justify-center bg-slate-900/50 p-4"
        >
          <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-xl border border-slate-200 bg-white p-6 shadow-xl">
            <div className="flex items-start justify-between gap-4 border-b border-slate-200 pb-3">
              <div>
                <h4 id="procurement-detail-title" className="text-base font-semibold text-slate-900">
                  Procurement Recommendation #{detailRec.id}
                </h4>
                <p className="mt-0.5 text-xs text-slate-500">
                  {detailRec.facility_name} ({detailRec.facility_code}) · {detailRec.medicine_name} (
                  {detailRec.medicine_code})
                </p>
              </div>
              <button
                type="button"
                aria-label="Close details dialog"
                onClick={() => setDetailRec(null)}
                className="rounded-lg p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-700"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {detailLoading && (
              <p className="mt-2 text-[11px] text-slate-500">Refreshing latest record...</p>
            )}

            <div className="mt-4 flex flex-wrap items-center gap-2">
              <StatusBadge status={detailRec.urgency} />
              <StatusBadge status={detailRec.status} />
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700">
                Stockout Risk: {detailRec.stockout_risk}
              </span>
            </div>

            <dl className="mt-4 grid grid-cols-2 gap-3 rounded-lg bg-slate-50 p-4 text-xs sm:grid-cols-3">
              <div>
                <dt className="text-slate-500">Current Usable Stock</dt>
                <dd className="mt-0.5 font-semibold text-slate-900">
                  {detailRec.current_usable_stock.toLocaleString()} {detailRec.unit_of_measure}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Reserved Stock (Excluded)</dt>
                <dd className="mt-0.5 font-semibold text-slate-900">
                  {detailRec.reserved_stock.toLocaleString()} {detailRec.unit_of_measure}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Incoming Shipments</dt>
                <dd className="mt-0.5 font-semibold text-slate-900">
                  {detailRec.incoming_shipments_stock.toLocaleString()}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Approved Transfers In</dt>
                <dd className="mt-0.5 font-semibold text-slate-900">
                  {detailRec.approved_incoming_transfers.toLocaleString()}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Net Inventory Position</dt>
                <dd className="mt-0.5 font-semibold text-slate-900">
                  {detailRec.effective_inventory_position.toLocaleString()}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Supplier Lead Time</dt>
                <dd className="mt-0.5 font-semibold text-slate-900">
                  {detailRec.supplier_lead_time} days
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Avg Daily Consumption</dt>
                <dd className="mt-0.5 font-semibold text-slate-900">
                  {detailRec.average_daily_consumption.toFixed(2)}/day
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Forecasted Daily Demand</dt>
                <dd className="mt-0.5 font-semibold text-slate-900">
                  {detailRec.forecasted_daily_demand.toFixed(2)}/day
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Lead-Time Demand</dt>
                <dd className="mt-0.5 font-semibold text-slate-900">
                  {detailRec.forecasted_lead_time_demand.toFixed(1)}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Safety / Min Stock</dt>
                <dd className="mt-0.5 font-semibold text-slate-900">
                  {detailRec.safety_stock_level.toLocaleString()} /{" "}
                  {detailRec.minimum_stock_level.toLocaleString()}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Reorder Point (ROP)</dt>
                <dd className="mt-0.5 font-semibold text-slate-900">
                  {detailRec.reorder_point.toLocaleString()}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Target Stock Level</dt>
                <dd className="mt-0.5 font-semibold text-slate-900">
                  {detailRec.target_stock_level.toLocaleString()}
                </dd>
              </div>
            </dl>

            <div className="mt-4 rounded-lg border border-blue-100 bg-blue-50 p-3.5 text-xs">
              <div className="font-semibold text-blue-900">
                Suggested Purchase Quantity: {detailRec.suggested_quantity.toLocaleString()}{" "}
                {detailRec.unit_of_measure}
              </div>
              <p className="mt-1 leading-relaxed text-blue-800">{detailRec.recommendation_reason}</p>
            </div>

            <div className="mt-3 grid grid-cols-1 gap-2 text-[11px] text-slate-500 sm:grid-cols-2">
              <div>Created: {formatDateTime(detailRec.created_at)}</div>
              <div>Reviewed: {formatDateTime(detailRec.reviewed_at)}</div>
              {detailRec.decision_notes && (
                <div className="sm:col-span-2 text-slate-700">
                  <strong>Decision Notes:</strong> {detailRec.decision_notes}
                </div>
              )}
            </div>

            <div className="mt-5 flex justify-end gap-2">
              {detailRec.status === "PENDING_APPROVAL" &&
                canActOnFacility(detailRec.facility_id) && (
                  <>
                    <button
                      type="button"
                      onClick={() =>
                        setPendingConfirmation({
                          action: "reject",
                          recommendation: detailRec,
                        })
                      }
                      className="rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs font-medium text-rose-700 hover:bg-rose-100"
                    >
                      Reject
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        setPendingConfirmation({
                          action: "approve",
                          recommendation: detailRec,
                        })
                      }
                      className="rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-700"
                    >
                      Approve
                    </button>
                  </>
                )}
              <button
                type="button"
                onClick={() => setDetailRec(null)}
                className="rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {pendingConfirmation && (
        <div
          ref={confirmationDialogRef}
          role="dialog"
          aria-modal="true"
          aria-labelledby="procurement-confirm-title"
          tabIndex={-1}
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
        >
          <div className="w-full max-w-md rounded-xl border border-slate-200 bg-white p-6 shadow-xl">
            <h4 id="procurement-confirm-title" className="text-base font-semibold text-slate-900">
              {DECISION_CONFIG[pendingConfirmation.action].label} (#
              {pendingConfirmation.recommendation.id})
            </h4>
            <p className="mt-2 text-xs leading-relaxed text-slate-600">
              {DECISION_CONFIG[pendingConfirmation.action].description}
            </p>
            <div className="mt-3 rounded-lg bg-slate-50 p-3 text-xs text-slate-700">
              <p className="font-semibold text-slate-900">
                {pendingConfirmation.recommendation.medicine_name} ·{" "}
                {pendingConfirmation.recommendation.suggested_quantity.toLocaleString()}{" "}
                {pendingConfirmation.recommendation.unit_of_measure}
              </p>
              <p className="mt-1">
                {pendingConfirmation.recommendation.facility_name} (
                {pendingConfirmation.recommendation.facility_code}) · Urgency:{" "}
                {pendingConfirmation.recommendation.urgency}
              </p>
            </div>
            <div className="mt-4">
              <label
                htmlFor="procurement-decision-notes"
                className="block text-xs font-medium text-slate-700"
              >
                Audit Notes (optional)
              </label>
              <input
                id="procurement-decision-notes"
                type="text"
                value={decisionNotes}
                onChange={(e) => setDecisionNotes(e.target.value)}
                placeholder="Approval justification or rejection reason..."
                className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
              />
            </div>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                disabled={submittingDecision}
                onClick={() => {
                  setPendingConfirmation(null);
                  setDecisionNotes("");
                }}
                className="rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={submittingDecision}
                onClick={executeDecision}
                className={`rounded-lg px-3.5 py-2 text-xs font-medium text-white disabled:opacity-60 ${DECISION_CONFIG[pendingConfirmation.action].tone}`}
              >
                {submittingDecision
                  ? "Processing..."
                  : DECISION_CONFIG[pendingConfirmation.action].confirmLabel}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
