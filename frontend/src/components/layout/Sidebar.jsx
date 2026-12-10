import {
  Activity,
  ArrowLeftRight,
  Bot,
  Building2,
  ClipboardList,
  LayoutDashboard,
  Package,
  Pill,
} from "lucide-react";

const NAV_ITEMS = [
  { id: "dashboard", label: "Network Overview", icon: LayoutDashboard },
  { id: "assistant", label: "AI Assistant", icon: Bot },
  { id: "redistribution", label: "Redistribution", icon: ArrowLeftRight },
  { id: "procurement", label: "Procurement", icon: ClipboardList },
  { id: "inventory", label: "Inventory Batches", icon: Package },
  { id: "facilities", label: "Facilities", icon: Building2 },
  { id: "medicines", label: "Medicines Catalog", icon: Pill },
];

export function Sidebar({ activePage, onNavigate }) {
  return (
    <aside className="flex w-64 shrink-0 flex-col border-r border-slate-200 bg-white">
      <div className="flex items-center gap-3 border-b border-slate-200 px-5 py-4">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-blue-600 text-white shadow-sm">
          <Activity className="h-5 w-5" />
        </div>
        <div>
          <h1 className="text-base font-bold tracking-tight text-slate-900">MediSync AI</h1>
          <p className="text-[11px] font-medium text-slate-500">Supply-Chain Intelligence</p>
        </div>
      </div>

      <nav className="flex-1 space-y-1 p-3">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const isActive = activePage === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => onNavigate(item.id)}
              className={`flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition ${
                isActive
                  ? "bg-blue-50 text-blue-700"
                  : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
              }`}
            >
              <Icon className="h-4 w-4" />
              <span>{item.label}</span>
            </button>
          );
        })}
      </nav>

      <div className="border-t border-slate-200 p-4">
        <div className="rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
          <p className="font-semibold text-slate-800">Phase 1: Data Foundation</p>
          <p className="mt-1 leading-relaxed text-slate-500">
            Live SQLite inventory, batches &amp; consumption history. ML forecasting hooks ready for Phase 2.
          </p>
        </div>
      </div>
    </aside>
  );
}
