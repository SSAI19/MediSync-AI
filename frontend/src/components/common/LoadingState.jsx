export function LoadingState({ label = "Loading database records..." }) {
  return (
    <div
      role="status"
      aria-live="polite"
      aria-busy="true"
      className="flex flex-col items-center justify-center rounded-xl border border-slate-200 bg-white py-16 text-slate-500"
    >
      <div
        aria-hidden="true"
        className="h-8 w-8 animate-spin rounded-full border-2 border-slate-200 border-t-blue-600"
      />
      <p className="mt-3 text-sm font-medium">{label}</p>
    </div>
  );
}
