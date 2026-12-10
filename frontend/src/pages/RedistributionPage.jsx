import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  PackageCheck,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Truck,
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

const ACTION_CONFIG = {
  approve: {
    label: "Approve Transfer",
    confirmLabel: "Confirm Approval",
    description:
      "Approving reserves the recommended quantity from the donor batch and preserves donor safety stock.",
    tone: "bg-indigo-600 hover:bg-indigo-700",
  },
  reject: {
    label: "Reject Transfer",
    confirmLabel: "Confirm Rejection",
    description: "Rejecting closes this proposal without modifying any facility inventory.",
    tone: "bg-rose-600 hover:bg-rose-700",
  },
  dispatch: {
    label: "Dispatch Shipment",
    confirmLabel: "Confirm Dispatch",
    description:
      "Dispatching marks the approved transfer IN_TRANSIT and deducts reserved stock from the donor batch.",
    tone: "bg-blue-600 hover:bg-blue-700",
  },
  receive: {
    label: "Receive Shipment",
    confirmLabel: "Confirm Receipt",
    description:
      "Receiving credits the transferred quantity into an active batch at the destination facility.",
    tone: "bg-emerald-600 hover:bg-emerald-700",
  },
};

export function RedistributionPage({ selectedFacilityId = "", medicines = [], onInventoryChanged }) {
  const { user } = useAuth();
  const [selectedMedicineId, setSelectedMedicineId] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [recommendations, setRecommendations] = useState([]);
  const [shortageFacilities, setShortageFacilities] = useState([]);
  const [surplusDonors, setSurplusDonors] = useState([]);
  const [rejectedAlternatives, setRejectedAlternatives] = useState([]);
  const [transfers, setTransfers] = useState([]);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [actionNotice, setActionNotice] = useState("");
  const [generating, setGenerating] = useState(false);
  const [pendingConfirmation, setPendingConfirmation] = useState(null);
  const [actionNotes, setActionNotes] = useState("");
  const [submittingAction, setSubmittingAction] = useState(false);
  const confirmationDialogRef = useDialogFocus(Boolean(pendingConfirmation));

  const canMutateRole = user?.role === "Admin" || user?.role === "Inventory Manager";

  const canActOnSide = (proposal, requiredSide) => {
    if (!canMutateRole) return false;
    if (user?.role === "Admin") return true;
    if (requiredSide === "source") return user?.facility_id === proposal.donor_facility_id;
    if (requiredSide === "destination") return user?.facility_id === proposal.receiver_facility_id;
    return false;
  };

  const loadData = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const params = {
        facility_id: selectedFacilityId || undefined,
        medicine_id: selectedMedicineId || undefined,
        status: statusFilter || undefined,
        limit: 50,
      };
      const [recRes, trfRes] = await Promise.all([
        api.getRedistributionRecommendations(params),
        api.getTransfers(params),
      ]);
      setRecommendations(recRes.items || []);
      setShortageFacilities(recRes.shortage_facilities || []);
      setSurplusDonors(recRes.surplus_donors || []);
      setTransfers(trfRes.items || []);
    } catch (err) {
      setError(err.message || "Failed to load redistribution intelligence.");
    } finally {
      setLoading(false);
    }
  }, [selectedFacilityId, selectedMedicineId, statusFilter]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleGenerate = async () => {
    setGenerating(true);
    setActionError("");
    setActionNotice("");
    try {
      const payload = {
        ...(selectedFacilityId ? { facility_id: Number(selectedFacilityId) } : {}),
        ...(selectedMedicineId ? { medicine_id: Number(selectedMedicineId) } : {}),
      };
      const res = await api.generateRedistributionRecommendations(payload);
      setRejectedAlternatives(res.rejected_recommendations || []);
      setActionNotice(
        `Evaluation complete: ${res.generated_count} new proposal(s) created, ` +
          `${res.skipped_duplicate_count} existing open pair(s) preserved, ` +
          `${res.rejected_count} unsafe/ineligible donor check(s) logged.`
      );
      await loadData();
    } catch (err) {
      setActionError(err.message || "Failed to generate redistribution recommendations.");
    } finally {
      setGenerating(false);
    }
  };

  const executeConfirmedAction = async () => {
    if (!pendingConfirmation) return;
    const { action, proposal } = pendingConfirmation;
    setSubmittingAction(true);
    setActionError("");
    setActionNotice("");
    try {
      const body = actionNotes.trim() ? { notes: actionNotes.trim() } : {};
      if (action === "approve") await api.approveTransfer(proposal.id, body);
      else if (action === "reject") await api.rejectTransfer(proposal.id, body);
      else if (action === "dispatch") await api.dispatchTransfer(proposal.id, body);
      else if (action === "receive") await api.receiveTransfer(proposal.id, body);

      setActionNotice(
        `Transfer #${proposal.id} (${proposal.medicine_name}) updated via ${action}.`
      );
      setPendingConfirmation(null);
      setActionNotes("");
      await loadData();
      if (onInventoryChanged && action !== "reject") {
        onInventoryChanged();
      }
    } catch (err) {
      setActionError(err.message || `Failed to ${action} transfer #${proposal.id}.`);
      setPendingConfirmation(null);
    } finally {
      setSubmittingAction(false);
    }
  };

  const pendingCount = transfers.filter((t) => t.approval_status === "PENDING_APPROVAL").length;
  const activeCount = transfers.filter((t) =>
    ["APPROVED", "IN_TRANSIT"].includes(t.approval_status)
  ).length;

  return (
    <div data-dialog-focus-fallback tabIndex={-1} className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <ShieldCheck className="h-5 w-5 text-blue-600" />
            <h3 className="text-base font-semibold text-slate-900">
              Smart Medicine Redistribution &amp; Transfer Workflow
            </h3>
            <span className="rounded-full bg-blue-50 px-2.5 py-0.5 text-[11px] font-semibold text-blue-700">
              Human Approval Required
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-500">
            Safety-validated inter-facility rebalancing preserving donor safety stock and FEFO shelf life.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <select
            aria-label="Filter redistribution by medicine"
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
            aria-label="Filter transfers by status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700 shadow-sm focus:border-blue-500 focus:outline-none"
          >
            <option value="">All Statuses</option>
            <option value="PENDING_APPROVAL">Pending Approval</option>
            <option value="APPROVED">Approved</option>
            <option value="IN_TRANSIT">In Transit</option>
            <option value="RECEIVED">Received</option>
            <option value="REJECTED">Rejected</option>
            <option value="CANCELLED">Cancelled</option>
          </select>

          {canMutateRole && (
            <button
              type="button"
              onClick={handleGenerate}
              disabled={generating}
              className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-3.5 py-2 text-sm font-medium text-white shadow-sm hover:bg-blue-700 disabled:opacity-60"
            >
              {generating ? (
                <RefreshCw className="h-4 w-4 animate-spin" />
              ) : (
                <Sparkles className="h-4 w-4" />
              )}
              <span>{generating ? "Evaluating..." : "Generate Recommendations"}</span>
            </button>
          )}
        </div>
      </div>

      {!canMutateRole && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-800">
          Signed in as <strong>{user?.role}</strong>. You have read-only visibility for your
          facility&apos;s transfers; only Admin or authorized Inventory Managers can generate, approve,
          dispatch, or receive transfers.
        </div>
      )}

      {actionNotice && (
        <div
          role="status"
          className="flex items-center gap-2.5 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800"
        >
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
          <span>{actionNotice}</span>
        </div>
      )}

      {actionError && <ErrorBanner message={actionError} onRetry={() => setActionError("")} />}

      {loading ? (
        <LoadingState label="Evaluating shortages, donor surplus pools, and transfer lifecycle..." />
      ) : error ? (
        <ErrorBanner message={error} onRetry={loadData} />
      ) : (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatCard
              title="Shortage Facilities"
              value={shortageFacilities.length}
              subtitle="Critical or high stockout risk pairs"
              icon={AlertTriangle}
              tone="rose"
            />
            <StatCard
              title="Surplus Donor Pools"
              value={surplusDonors.length}
              subtitle="Facilities above safety & reserved stock"
              icon={PackageCheck}
              tone="emerald"
            />
            <StatCard
              title="Pending Approvals"
              value={pendingCount}
              subtitle="Awaiting authorized human review"
              icon={ShieldCheck}
              tone="amber"
            />
            <StatCard
              title="Active Transfers"
              value={activeCount}
              subtitle="Approved or currently in transit"
              icon={Truck}
              tone="blue"
            />
          </div>

          <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <h4 className="text-sm font-semibold text-slate-900">Shortage Facilities</h4>
              <p className="mb-3 text-xs text-slate-500">
                Receivers with CRITICAL or HIGH stockout risk requiring replenishment
              </p>
              {shortageFacilities.length === 0 ? (
                <div className="py-6 text-center text-sm text-slate-400">
                  No shortage facilities match the current filter.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                    <thead className="bg-slate-50 font-semibold uppercase tracking-wider text-slate-500">
                      <tr>
                        <th className="px-3 py-2">Facility / Medicine</th>
                        <th className="px-3 py-2 text-right">Usable</th>
                        <th className="px-3 py-2 text-right">Shortage</th>
                        <th className="px-3 py-2">Stockout Date</th>
                        <th className="px-3 py-2">Risk</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 bg-white">
                      {shortageFacilities.slice(0, 8).map((s) => (
                        <tr key={`${s.facility_id}-${s.medicine_id}`} className="hover:bg-slate-50">
                          <td className="px-3 py-2">
                            <div className="font-semibold text-slate-900">{s.medicine_name}</div>
                            <div className="text-[11px] text-slate-500">
                              {s.facility_name} ({s.facility_code})
                            </div>
                          </td>
                          <td className="whitespace-nowrap px-3 py-2 text-right text-slate-700">
                            {s.usable_stock.toLocaleString()}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2 text-right font-semibold text-rose-700">
                            {s.projected_shortage_quantity.toLocaleString()} {s.unit_of_measure}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2 text-slate-700">
                            {s.expected_stockout_date || "Immediate"}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2">
                            <StatusBadge status={s.risk_level} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <h4 className="text-sm font-semibold text-slate-900">Potential Donor Facilities</h4>
              <p className="mb-3 text-xs text-slate-500">
                Transferable surplus = Usable Stock &minus; Reserved Stock &minus; Safety Stock
              </p>
              {surplusDonors.length === 0 ? (
                <div className="py-6 text-center text-sm text-slate-400">
                  No donor facilities currently hold transferable surplus.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                    <thead className="bg-slate-50 font-semibold uppercase tracking-wider text-slate-500">
                      <tr>
                        <th className="px-3 py-2">Donor / Medicine</th>
                        <th className="px-3 py-2 text-right">Usable</th>
                        <th className="px-3 py-2 text-right">Safety</th>
                        <th className="px-3 py-2 text-right">Transferable</th>
                        <th className="px-3 py-2 text-right">Batches</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 bg-white">
                      {surplusDonors.slice(0, 8).map((d) => (
                        <tr key={`${d.facility_id}-${d.medicine_id}`} className="hover:bg-slate-50">
                          <td className="px-3 py-2">
                            <div className="font-semibold text-slate-900">{d.medicine_name}</div>
                            <div className="text-[11px] text-slate-500">
                              {d.facility_name} ({d.facility_code})
                            </div>
                          </td>
                          <td className="whitespace-nowrap px-3 py-2 text-right text-slate-700">
                            {d.usable_stock.toLocaleString()}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2 text-right text-slate-500">
                            {d.safety_stock_level.toLocaleString()}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2 text-right font-semibold text-emerald-700">
                            +{d.transferable_quantity.toLocaleString()} {d.unit_of_measure}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2 text-right text-slate-700">
                            {d.eligible_batch_count}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h4 className="text-sm font-semibold text-slate-900">
                  Recommended Transfers &amp; Lifecycle Tracking
                </h4>
                <p className="text-xs text-slate-500">
                  {recommendations.length} proposal(s) matching current scope and status filter
                </p>
              </div>
            </div>

            {recommendations.length === 0 ? (
              <div className="py-10 text-center text-sm text-slate-400">
                No redistribution proposals match the current filters.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                  <thead className="bg-slate-50 font-semibold uppercase tracking-wider text-slate-500">
                    <tr>
                      <th className="px-3 py-2.5">Route &amp; Medicine</th>
                      <th className="px-3 py-2.5">Batch &amp; Expiry</th>
                      <th className="px-3 py-2.5 text-right">Qty &amp; Stock Impact</th>
                      <th className="px-3 py-2.5">Transit &amp; ETA</th>
                      <th className="px-3 py-2.5">Risk &amp; Status</th>
                      <th className="px-3 py-2.5">Explanation</th>
                      <th className="px-3 py-2.5">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {recommendations.map((rec) => {
                      const canApproveOrReject =
                        rec.approval_status === "PENDING_APPROVAL" && canActOnSide(rec, "source");
                      const canDispatch =
                        rec.approval_status === "APPROVED" && canActOnSide(rec, "source");
                      const canReceive =
                        rec.approval_status === "IN_TRANSIT" && canActOnSide(rec, "destination");

                      return (
                        <tr key={rec.id} className="hover:bg-slate-50">
                          <td className="px-3 py-3">
                            <div className="font-semibold text-slate-900">
                              #{rec.id} · {rec.medicine_name}
                            </div>
                            <div className="mt-1 flex items-center gap-1 text-[11px] text-slate-600">
                              <span>{rec.donor_facility_code}</span>
                              <ArrowRight className="h-3 w-3 text-slate-400" />
                              <span className="font-medium text-slate-800">
                                {rec.receiver_facility_code}
                              </span>
                            </div>
                          </td>
                          <td className="px-3 py-3">
                            <div className="font-mono font-medium text-slate-800">
                              {rec.batch_number || "Unassigned"}
                            </div>
                            <div className="text-[11px] text-slate-500">
                              Exp: {rec.batch_expiry_date || "—"}
                            </div>
                            <div className="text-[11px] text-emerald-700">{rec.expiry_suitability}</div>
                          </td>
                          <td className="whitespace-nowrap px-3 py-3 text-right">
                            <div className="font-bold text-blue-700">
                              {rec.recommended_quantity.toLocaleString()} {rec.unit_of_measure}
                            </div>
                            <div className="text-[11px] text-slate-500">
                              Donor: {rec.donor_stock_before} &rarr; {rec.donor_stock_after} (min{" "}
                              {rec.donor_safety_stock})
                            </div>
                            <div className="text-[11px] text-slate-500">
                              Receiver: {rec.receiver_stock_before} &rarr; {rec.receiver_stock_after}
                            </div>
                          </td>
                          <td className="whitespace-nowrap px-3 py-3 text-slate-700">
                            <div>{rec.transport_duration_days}d transit</div>
                            <div className="text-[11px] text-slate-500">
                              ETA: {rec.estimated_arrival_date}
                            </div>
                            {rec.dispatch_date && (
                              <div className="text-[11px] text-blue-600">
                                Dispatched: {rec.dispatch_date}
                              </div>
                            )}
                            {rec.received_date && (
                              <div className="text-[11px] text-emerald-700">
                                Received: {rec.received_date}
                              </div>
                            )}
                          </td>
                          <td className="space-y-1 px-3 py-3">
                            <div>
                              <StatusBadge status={rec.risk_level} />
                            </div>
                            <div>
                              <StatusBadge status={rec.eligibility_status} />
                            </div>
                            <div>
                              <StatusBadge status={rec.approval_status} />
                            </div>
                          </td>
                          <td className="max-w-xs px-3 py-3 text-[11px] leading-snug text-slate-600">
                            {rec.reason}
                          </td>
                          <td className="whitespace-nowrap px-3 py-3">
                            <div className="flex flex-col gap-1.5">
                              {canApproveOrReject && (
                                <>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setPendingConfirmation({ action: "approve", proposal: rec })
                                    }
                                    className="inline-flex items-center justify-center gap-1 rounded-md bg-indigo-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-indigo-700"
                                  >
                                    <CheckCircle2 className="h-3 w-3" />
                                    Approve
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setPendingConfirmation({ action: "reject", proposal: rec })
                                    }
                                    className="inline-flex items-center justify-center gap-1 rounded-md border border-rose-200 bg-rose-50 px-2.5 py-1 text-[11px] font-medium text-rose-700 hover:bg-rose-100"
                                  >
                                    <XCircle className="h-3 w-3" />
                                    Reject
                                  </button>
                                </>
                              )}
                              {canDispatch && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    setPendingConfirmation({ action: "dispatch", proposal: rec })
                                  }
                                  className="inline-flex items-center justify-center gap-1 rounded-md bg-blue-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-blue-700"
                                >
                                  <Truck className="h-3 w-3" />
                                  Dispatch
                                </button>
                              )}
                              {canReceive && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    setPendingConfirmation({ action: "receive", proposal: rec })
                                  }
                                  className="inline-flex items-center justify-center gap-1 rounded-md bg-emerald-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-emerald-700"
                                >
                                  <PackageCheck className="h-3 w-3" />
                                  Receive
                                </button>
                              )}
                              {!canApproveOrReject && !canDispatch && !canReceive && (
                                <span className="text-[11px] text-slate-400">No actions</span>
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

          {rejectedAlternatives.length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <h4 className="text-sm font-semibold text-slate-900">
                Rejected Donor / Batch Evaluations ({rejectedAlternatives.length})
              </h4>
              <p className="mb-3 text-xs text-slate-500">
                Safety checks prevented these candidate transfers from being proposed
              </p>
              <ul className="space-y-2 text-xs text-slate-600">
                {rejectedAlternatives.slice(0, 10).map((rej, idx) => (
                  <li
                    key={`${rej.donor_facility_id}-${rej.batch_number || idx}-${idx}`}
                    className="rounded-lg border border-slate-100 bg-slate-50 px-3 py-2"
                  >
                    <span className="font-semibold text-slate-800">
                      {rej.donor_facility_name} ({rej.donor_facility_code})
                    </span>
                    {rej.batch_number && (
                      <span className="ml-1 font-mono text-slate-500">[{rej.batch_number}]</span>
                    )}
                    {rej.receiver_facility_code && (
                      <span className="ml-1 text-slate-500">
                        &rarr; {rej.receiver_facility_code}
                      </span>
                    )}
                    : {rej.rejection_reason}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}

      {pendingConfirmation && (
        <div
          ref={confirmationDialogRef}
          role="dialog"
          aria-modal="true"
          aria-labelledby="transfer-confirm-title"
          tabIndex={-1}
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
        >
          <div className="w-full max-w-md rounded-xl border border-slate-200 bg-white p-6 shadow-xl">
            <h4 id="transfer-confirm-title" className="text-base font-semibold text-slate-900">
              {ACTION_CONFIG[pendingConfirmation.action].label} (#{pendingConfirmation.proposal.id})
            </h4>
            <p className="mt-2 text-xs leading-relaxed text-slate-600">
              {ACTION_CONFIG[pendingConfirmation.action].description}
            </p>
            <div className="mt-3 rounded-lg bg-slate-50 p-3 text-xs text-slate-700">
              <p className="font-semibold text-slate-900">
                {pendingConfirmation.proposal.medicine_name} ·{" "}
                {pendingConfirmation.proposal.recommended_quantity.toLocaleString()}{" "}
                {pendingConfirmation.proposal.unit_of_measure}
              </p>
              <p className="mt-1">
                {pendingConfirmation.proposal.donor_facility_name} &rarr;{" "}
                {pendingConfirmation.proposal.receiver_facility_name}
              </p>
            </div>
            <div className="mt-4">
              <label htmlFor="transfer-action-notes" className="block text-xs font-medium text-slate-700">
                Audit Notes (optional)
              </label>
              <input
                id="transfer-action-notes"
                type="text"
                value={actionNotes}
                onChange={(e) => setActionNotes(e.target.value)}
                placeholder="Reason or dispatch reference..."
                className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
              />
            </div>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                disabled={submittingAction}
                onClick={() => {
                  setPendingConfirmation(null);
                  setActionNotes("");
                }}
                className="rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={submittingAction}
                onClick={executeConfirmedAction}
                className={`rounded-lg px-3.5 py-2 text-xs font-medium text-white disabled:opacity-60 ${ACTION_CONFIG[pendingConfirmation.action].tone}`}
              >
                {submittingAction
                  ? "Processing..."
                  : ACTION_CONFIG[pendingConfirmation.action].confirmLabel}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
