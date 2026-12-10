import {
  AlertTriangle,
  Bot,
  Database,
  RefreshCw,
  Send,
  ShieldAlert,
  Sparkles,
  Trash2,
  User as UserIcon,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { ErrorBanner } from "../components/common/ErrorBanner";

const SUGGESTED_QUESTIONS = [
  "Show critical stock alerts.",
  "Which medicines may run out this week?",
  "Explain my facility's inventory health.",
  "Show medicines expiring soon.",
  "Explain pending procurement recommendations.",
  "Find redistribution opportunities.",
];

const CONTENT_TYPE_BADGES = {
  VERIFIED_DATA: {
    label: "Verified Data",
    className: "bg-emerald-50 text-emerald-700 border-emerald-200",
  },
  FORECAST: {
    label: "Forecast",
    className: "bg-indigo-50 text-indigo-700 border-indigo-200",
  },
  RECOMMENDATION: {
    label: "Recommendation",
    className: "bg-blue-50 text-blue-700 border-blue-200",
  },
  HYPOTHETICAL_SIMULATION: {
    label: "Hypothetical Simulation",
    className: "bg-amber-50 text-amber-800 border-amber-200",
  },
  POLICY_REFUSAL: {
    label: "Security Policy",
    className: "bg-rose-50 text-rose-700 border-rose-200",
  },
};

const SOURCE_TYPE_LABELS = {
  INVENTORY: "Inventory Summary",
  STOCKOUT_FORECAST: "Stockout Forecast",
  EXPIRY_ANALYSIS: "Expiry Analysis",
  REDISTRIBUTION_RECOMMENDATION: "Redistribution Recommendation",
  PROCUREMENT_RECOMMENDATION: "Procurement Recommendation",
  FACILITY_SUMMARY: "Facility Summary",
};

export function AssistantPage({ selectedFacilityId = "" }) {
  const { user } = useAuth();
  const [assistantStatus, setAssistantStatus] = useState(null);
  const [statusLoading, setStatusLoading] = useState(true);
  const [statusError, setStatusError] = useState("");

  const [messages, setMessages] = useState([]);
  const [inputText, setInputText] = useState("");
  const [validationError, setValidationError] = useState("");
  const [sending, setSending] = useState(false);
  const [chatError, setChatError] = useState("");
  const [lastFailedMessage, setLastFailedMessage] = useState("");

  const inFlightRef = useRef(false);
  const prevUserIdRef = useRef(user?.id);

  // Never carry conversation state across different authenticated user sessions
  useEffect(() => {
    if (prevUserIdRef.current !== user?.id) {
      prevUserIdRef.current = user?.id;
      setMessages([]);
      setInputText("");
      setValidationError("");
      setChatError("");
      setLastFailedMessage("");
    }
  }, [user?.id]);

  const loadStatus = useCallback(async () => {
    setStatusLoading(true);
    setStatusError("");
    try {
      const res = await api.getAssistantStatus();
      setAssistantStatus(res);
    } catch (err) {
      setStatusError(err.message || "Unable to verify AI assistant readiness.");
    } finally {
      setStatusLoading(false);
    }
  }, []);

  useEffect(() => {
    loadStatus();
  }, [loadStatus]);

  const submitQuestion = async (rawText, { isRetry = false } = {}) => {
    if (inFlightRef.current) return;
    const trimmed = rawText.trim();
    if (!trimmed) {
      setValidationError("Enter a question before sending.");
      return;
    }
    if (trimmed.length > 1200) {
      setValidationError("Question cannot exceed 1,200 characters.");
      return;
    }

    setValidationError("");
    setChatError("");
    setLastFailedMessage("");

    const priorMessages = isRetry ? messages.slice(0, -1) : messages;
    const historyPayload = priorMessages.slice(-8).map((m) => ({
      role: m.role,
      content: m.content,
    }));

    if (!isRetry) {
      const userMsg = {
        id: `user-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        role: "user",
        content: trimmed,
      };
      setMessages((prev) => [...prev, userMsg]);
      setInputText("");
    }
    inFlightRef.current = true;
    setSending(true);

    try {
      const payload = {
        message: trimmed,
        history: historyPayload,
        ...(selectedFacilityId ? { facility_id: Number(selectedFacilityId) } : {}),
      };
      const res = await api.sendAssistantMessage(payload);
      const assistantMsg = {
        id: `assistant-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        role: "assistant",
        content: res.reply,
        sources: res.sources || [],
        contentTypes: res.content_types || [],
        warnings: res.warnings || [],
        providerStatus: res.provider_status,
        model: res.model,
        contextMetadata: res.context_metadata,
      };
      setMessages((prev) => [...prev, assistantMsg]);
    } catch (err) {
      setChatError(err.message || "Unable to generate assistant response.");
      setLastFailedMessage(trimmed);
    } finally {
      inFlightRef.current = false;
      setSending(false);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    submitQuestion(inputText);
  };

  const handleRetry = () => {
    if (!lastFailedMessage || sending) return;
    submitQuestion(lastFailedMessage, { isRetry: true });
  };

  const handleClear = () => {
    if (sending) return;
    setMessages([]);
    setValidationError("");
    setChatError("");
    setLastFailedMessage("");
  };

  const providerUnavailable =
    assistantStatus && (!assistantStatus.enabled || !assistantStatus.configured);

  return (
    <section aria-label="MediSync Intelligence Assistant" className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-600 text-white">
              <Bot className="h-4 w-4" aria-hidden="true" />
            </div>
            <div>
              <h3 className="text-base font-semibold text-slate-900">
                MediSync Intelligence Assistant
              </h3>
              <p className="text-xs font-medium text-blue-700">
                Ask. Understand. Act with confidence.
              </p>
            </div>
            {assistantStatus && (
              <span
                className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                  assistantStatus.status === "READY"
                    ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                    : "border-amber-200 bg-amber-50 text-amber-800"
                }`}
              >
                {assistantStatus.status === "READY"
                  ? `Gemini Ready (${assistantStatus.model})`
                  : assistantStatus.status === "DISABLED"
                  ? "Assistant Disabled"
                  : "Provider Not Configured"}
              </span>
            )}
          </div>
          <p className="mt-2 text-xs text-slate-500">
            Advisory, read-only assistant grounded in live MediSync inventory, forecasts, expiry alerts,
            redistribution proposals, and procurement recommendations. Respects your facility permissions.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={loadStatus}
            disabled={statusLoading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${statusLoading ? "animate-spin" : ""}`} aria-hidden="true" />
            <span>Check Status</span>
          </button>
          <button
            type="button"
            onClick={handleClear}
            disabled={sending || messages.length === 0}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Clear Conversation</span>
          </button>
        </div>
      </div>

      {statusError && <ErrorBanner message={statusError} onRetry={loadStatus} />}

      {providerUnavailable && (
        <div
          role="alert"
          className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3.5 text-xs text-amber-900"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" aria-hidden="true" />
          <div>
            <p className="font-semibold">AI Provider Unavailable</p>
            <p className="mt-0.5 leading-relaxed">{assistantStatus.message}</p>
          </div>
        </div>
      )}

      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <p className="mb-2.5 text-xs font-semibold uppercase tracking-wider text-slate-500">
          Suggested Operational Questions
        </p>
        <div className="flex flex-wrap gap-2">
          {SUGGESTED_QUESTIONS.map((q) => (
            <button
              key={q}
              type="button"
              disabled={sending}
              onClick={() => submitQuestion(q)}
              className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:border-blue-300 hover:bg-blue-50 hover:text-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:opacity-50"
            >
              <Sparkles className="h-3 w-3 text-blue-600" aria-hidden="true" />
              <span>{q}</span>
            </button>
          ))}
        </div>
      </div>

      <div className="rounded-xl border border-slate-200 bg-white shadow-sm">
        <div
          aria-live="polite"
          aria-label="Conversation messages"
          className="min-h-[320px] max-h-[520px] space-y-4 overflow-y-auto p-5"
        >
          {messages.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-12 text-center">
              <div className="flex h-12 w-12 items-center justify-center rounded-full bg-blue-50 text-blue-600">
                <Bot className="h-6 w-6" aria-hidden="true" />
              </div>
              <h4 className="mt-3 text-sm font-semibold text-slate-900">
                Ready to inspect your supply chain
              </h4>
              <p className="mt-1 max-w-md text-xs leading-relaxed text-slate-500">
                Select a suggested prompt above or ask about critical stockouts, batch expiry,
                redistribution transfers, or procurement calculations. Every answer is grounded in
                verified backend data.
              </p>
            </div>
          ) : (
            messages.map((msg) =>
              msg.role === "user" ? (
                <div key={msg.id} className="flex justify-end">
                  <div className="flex max-w-2xl items-start gap-2.5 rounded-xl bg-blue-600 px-4 py-3 text-sm text-white shadow-sm">
                    <div className="whitespace-pre-wrap leading-relaxed">{msg.content}</div>
                    <UserIcon className="mt-0.5 h-4 w-4 shrink-0 text-blue-100" aria-hidden="true" />
                  </div>
                </div>
              ) : (
                <div key={msg.id} className="flex justify-start">
                  <div className="max-w-3xl space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-800">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="inline-flex items-center gap-1 text-xs font-semibold text-slate-900">
                        <Bot className="h-3.5 w-3.5 text-blue-600" aria-hidden="true" />
                        MediSync Intelligence Assistant
                      </span>
                      {(msg.contentTypes || []).map((ct) => {
                        const badge = CONTENT_TYPE_BADGES[ct];
                        if (!badge) return null;
                        return (
                          <span
                            key={ct}
                            className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${badge.className}`}
                          >
                            {badge.label}
                          </span>
                        );
                      })}
                    </div>

                    <div className="whitespace-pre-wrap text-sm leading-relaxed text-slate-800">
                      {msg.content}
                    </div>

                    {msg.warnings && msg.warnings.length > 0 && (
                      <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                        <div className="flex items-center gap-1.5 font-semibold">
                          <ShieldAlert className="h-3.5 w-3.5 text-amber-600" aria-hidden="true" />
                          <span>Notes &amp; Data Limitations</span>
                        </div>
                        <ul className="mt-1 list-disc space-y-0.5 pl-4">
                          {msg.warnings.map((w, idx) => (
                            <li key={idx}>{w}</li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {msg.sources && msg.sources.length > 0 && (
                      <div className="border-t border-slate-200 pt-2.5">
                        <p className="mb-1.5 flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                          <Database className="h-3 w-3" aria-hidden="true" />
                          Verified Backend Sources
                        </p>
                        <div className="flex flex-wrap gap-1.5">
                          {msg.sources.map((src, idx) => (
                            <div
                              key={`${src.source_type}-${src.record_id || idx}-${idx}`}
                              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] text-slate-700"
                              title={src.summary}
                            >
                              <span className="font-semibold text-blue-700">
                                {SOURCE_TYPE_LABELS[src.source_type] || src.source_type}
                              </span>
                              <span className="ml-1 text-slate-600">· {src.label}</span>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              )
            )
          )}

          {sending && (
            <div
              role="status"
              aria-live="polite"
              className="flex items-center gap-2.5 rounded-xl border border-blue-100 bg-blue-50 px-4 py-3 text-xs font-medium text-blue-800"
            >
              <RefreshCw className="h-4 w-4 animate-spin text-blue-600" aria-hidden="true" />
              <span>Retrieving verified MediSync backend data and generating explanation...</span>
            </div>
          )}
        </div>

        {chatError && (
          <div className="border-t border-slate-200 p-4">
            <ErrorBanner
              message={chatError}
              onRetry={lastFailedMessage ? handleRetry : undefined}
            />
          </div>
        )}

        <form onSubmit={handleSubmit} className="border-t border-slate-200 bg-slate-50 p-4">
          <label htmlFor="assistant-message-input" className="block text-xs font-medium text-slate-700">
            Ask a supply-chain question
          </label>
          <div className="mt-1.5 flex flex-col gap-2 sm:flex-row">
            <input
              id="assistant-message-input"
              type="text"
              value={inputText}
              maxLength={1200}
              disabled={sending}
              onChange={(e) => {
                setInputText(e.target.value);
                if (validationError) setValidationError("");
              }}
              placeholder="e.g., Why is Amoxicillin at critical risk? or Explain pending procurement recommendations."
              aria-invalid={validationError ? "true" : "false"}
              className="flex-1 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm text-slate-900 shadow-sm focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:bg-slate-100"
            />
            <button
              type="submit"
              disabled={sending}
              className="inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white shadow-sm hover:bg-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:ring-offset-1 disabled:opacity-60"
            >
              <Send className="h-4 w-4" aria-hidden="true" />
              <span>{sending ? "Sending..." : "Send"}</span>
            </button>
          </div>
          {validationError && (
            <p role="alert" className="mt-1.5 text-xs font-medium text-rose-700">
              {validationError}
            </p>
          )}
        </form>
      </div>
    </section>
  );
}
