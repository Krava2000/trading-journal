"use client";
import { useState, useMemo, useRef, useEffect } from "react";
import { useTrades, useAccounts, useAnalytics } from "@/lib/queries";
import { Trade, Confluence, Account, ConfluenceStatItem } from "@/lib/types";
import {
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
  BarChart, Bar, Cell, RadarChart, Radar, PolarGrid, PolarAngleAxis,
} from "recharts";
import { format } from "date-fns";
import { X, GripVertical, RotateCcw, ChevronUp, ChevronDown } from "lucide-react";
import TradeModal from "@/components/TradeModal";
import { useQueryClient } from "@tanstack/react-query";

type Tab = "overview" | "confluences" | "streaks" | "time";
type SortDir = "asc" | "desc";

function computeStats(trades: Trade[]) {
  const pnlTrades = trades.filter((t) => t.profit_loss != null);
  const wins = pnlTrades.filter((t) => t.profit_loss! > 0);
  const losses = pnlTrades.filter((t) => t.profit_loss! < 0);
  const totalPnl = pnlTrades.reduce((s, t) => s + t.profit_loss!, 0);
  const grossProfit = wins.reduce((s, t) => s + t.profit_loss!, 0);
  const grossLoss = Math.abs(losses.reduce((s, t) => s + t.profit_loss!, 0));
  const winRate = pnlTrades.length > 0 ? (wins.length / pnlTrades.length) * 100 : 0;
  const profitFactor = grossLoss > 0 ? grossProfit / grossLoss : grossProfit > 0 ? Infinity : 0;
  const avgPnl = pnlTrades.length > 0 ? totalPnl / pnlTrades.length : 0;
  return { count: pnlTrades.length, wins: wins.length, losses: losses.length, winRate, totalPnl, avgPnl, profitFactor };
}

function rMultiple(t: Trade): number | null {
  if (!t.stop_loss || !t.exit_price) return null;
  const risk = Math.abs(t.entry_price - t.stop_loss);
  if (risk === 0) return null;
  const reward = t.direction === "buy"
    ? t.exit_price - t.entry_price
    : t.entry_price - t.exit_price;
  return reward / risk;
}

const fmt = (n: number) => (n >= 0 ? `+$${n.toFixed(2)}` : `-$${Math.abs(n).toFixed(2)}`);
const pct = (n: number) => `${n.toFixed(1)}%`;
const winColor = (wr: number) => (wr >= 60 ? "text-green-400" : wr >= 45 ? "text-yellow-400" : "text-red-400");
const winBg = (wr: number) => (wr >= 60 ? "#22c55e" : wr >= 45 ? "#f59e0b" : "#ef4444");


type DragProps = {
  draggable?: boolean;
  onDragStart?: (e: React.DragEvent) => void;
  onDragEnter?: (e: React.DragEvent) => void;
  onDragOver?: (e: React.DragEvent) => void;
  onDragEnd?: (e: React.DragEvent) => void;
};

function ResizableChart({
  id,
  defaultHeight = 220,
  title,
  subtitle,
  children,
  dragProps,
}: {
  id: string;
  defaultHeight?: number;
  title: string;
  subtitle?: string;
  children: (h: number) => React.ReactNode;
  dragProps?: DragProps;
}) {
  const storageKey = `chart-size-${id}`;
  const [height, setHeight] = useState(() => {
    if (typeof window === "undefined") return defaultHeight;
    try { const s = JSON.parse(localStorage.getItem(storageKey) || "{}"); return s.h ?? defaultHeight; } catch { return defaultHeight; }
  });
  const [width, setWidth] = useState<number | string>(() => {
    if (typeof window === "undefined") return "100%";
    try { const s = JSON.parse(localStorage.getItem(storageKey) || "{}"); return s.w ?? "100%"; } catch { return "100%"; }
  });
  const containerRef = useRef<HTMLDivElement>(null);
  const resizing = useRef(false);
  const startX = useRef(0);
  const startY = useRef(0);
  const startW = useRef(0);
  const startH = useRef(0);

  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (!resizing.current) return;
      const newW = Math.max(200, startW.current + (e.clientX - startX.current));
      const newH = Math.max(80, startH.current + (e.clientY - startY.current));
      setWidth(newW);
      setHeight(newH);
    };
    const onUp = () => {
      if (resizing.current) {
        resizing.current = false;
        // persist on mouse up
        const el = containerRef.current;
        const w = el?.offsetWidth ?? "100%";
        setHeight((h: number) => { localStorage.setItem(storageKey, JSON.stringify({ w, h })); return h; });
      }
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => { window.removeEventListener("mousemove", onMove); window.removeEventListener("mouseup", onUp); };
  }, [storageKey]);

  const handleReset = (e: React.MouseEvent) => {
    e.stopPropagation();
    setHeight(defaultHeight);
    setWidth("100%");
    localStorage.removeItem(storageKey);
  };

  return (
    <div
      ref={containerRef}
      className="bg-gray-900 border border-gray-800 rounded-xl p-5 pb-3 relative select-none"
      style={{ width, boxSizing: "border-box" }}
      {...dragProps}
      onDragStart={(e) => {
        if (resizing.current) { e.preventDefault(); return; }
        dragProps?.onDragStart?.(e);
      }}
    >
      {/* Header with drag handle + title + reset */}
      <div className="flex items-center justify-between mb-1">
        <div className="flex items-center gap-2">
          {dragProps && (
            <span className="cursor-grab active:cursor-grabbing text-gray-600 hover:text-gray-400 transition-colors" title="Перетащи для перестановки">
              <GripVertical size={14} />
            </span>
          )}
          <h3 className="font-semibold">{title}</h3>
        </div>
        <button
          onClick={handleReset}
          className="text-gray-600 hover:text-gray-300 p-1 rounded transition-colors"
          title="Сбросить размер"
        >
          <RotateCcw size={12} />
        </button>
      </div>
      {subtitle && <p className="text-xs text-gray-500 mb-3">{subtitle}</p>}
      {!subtitle && <div className="mb-3" />}
      {children(height)}
      {/* Corner resize handle */}
      <div
        onMouseDown={(e) => {
          const currentW = containerRef.current?.offsetWidth ?? 600;
          resizing.current = true;
          startX.current = e.clientX;
          startY.current = e.clientY;
          startW.current = currentW;
          startH.current = height;
          setWidth(currentW);
          e.preventDefault();
        }}
        className="absolute bottom-0 right-0 w-6 h-6 cursor-se-resize flex items-end justify-end p-1 group"
        title="Потяни чтобы изменить размер"
      >
        <svg width="10" height="10" viewBox="0 0 10 10" className="text-gray-600 group-hover:text-blue-400 transition-colors" fill="currentColor">
          <path d="M0 10L10 0V10H0Z" />
        </svg>
      </div>
    </div>
  );
}

/* ── Trades List Modal (reusable) ──────────────────────────────────────────── */
type ITSortKey = "open_time" | "profit_loss" | "lots" | "entry_price" | "exit_price";

function TradesListModal({
  title,
  baseTrades,
  accounts,
  onClose,
  onEditTrade,
}: {
  title: string;
  baseTrades: Trade[];
  accounts: Account[];
  onClose: () => void;
  onEditTrade: (t: Trade) => void;
}) {
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [sortKey, setSortKey] = useState<ITSortKey>("open_time");
  const [sortDir, setSortDir] = useState<SortDir>("desc");

  const filtered = useMemo(() => {
    let list = baseTrades;
    if (dateFrom) {
      const from = new Date(dateFrom).getTime();
      list = list.filter((t) => new Date(t.open_time).getTime() >= from);
    }
    if (dateTo) {
      const to = new Date(dateTo + "T23:59:59").getTime();
      list = list.filter((t) => new Date(t.open_time).getTime() <= to);
    }
    return list;
  }, [baseTrades, dateFrom, dateTo]);

  const sorted = useMemo(() => {
    return [...filtered].sort((a, b) => {
      let av: number, bv: number;
      if (sortKey === "open_time") {
        av = new Date(a.open_time).getTime();
        bv = new Date(b.open_time).getTime();
      } else {
        av = (a[sortKey] as number) ?? 0;
        bv = (b[sortKey] as number) ?? 0;
      }
      return sortDir === "desc" ? bv - av : av - bv;
    });
  }, [filtered, sortKey, sortDir]);

  const stats = useMemo(() => computeStats(filtered), [filtered]);

  function handleSort(col: ITSortKey) {
    if (sortKey === col) setSortDir((d) => (d === "desc" ? "asc" : "desc"));
    else { setSortKey(col); setSortDir("desc"); }
  }

  const SortIcon = ({ col }: { col: ITSortKey }) => {
    if (sortKey !== col) return <ChevronDown className="w-3 h-3 text-gray-600 inline ml-0.5" />;
    return sortDir === "desc"
      ? <ChevronDown className="w-3 h-3 text-blue-400 inline ml-0.5" />
      : <ChevronUp className="w-3 h-3 text-blue-400 inline ml-0.5" />;
  };

  const accountMap = useMemo(() => {
    const m: Record<number, string> = {};
    accounts.forEach((a) => (m[a.id] = a.name));
    return m;
  }, [accounts]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={onClose}>
      <div
        className="bg-gray-900 border border-gray-700 rounded-xl w-[95vw] max-w-5xl max-h-[85vh] flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-3 border-b border-gray-800">
          <div>
            <h3 className="text-lg font-bold">{title}</h3>
            <p className="text-xs text-gray-400">
              {stats.count} трейдов · Винрейт {stats.winRate.toFixed(1)}% ·{" "}
              <span className={stats.totalPnl >= 0 ? "text-green-400" : "text-red-400"}>
                {fmt(stats.totalPnl)}
              </span>
            </p>
          </div>
          <button onClick={onClose} className="text-gray-400 hover:text-white"><X className="w-5 h-5" /></button>
        </div>

        {/* Filters */}
        <div className="flex items-center gap-3 px-5 py-2 border-b border-gray-800 text-sm">
          <span className="text-gray-400">Дата:</span>
          <input
            type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)}
            className="bg-gray-800 border border-gray-700 rounded px-2 py-1 text-sm focus:outline-none focus:border-blue-500"
          />
          <span className="text-gray-500">—</span>
          <input
            type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)}
            className="bg-gray-800 border border-gray-700 rounded px-2 py-1 text-sm focus:outline-none focus:border-blue-500"
          />
          {(dateFrom || dateTo) && (
            <button onClick={() => { setDateFrom(""); setDateTo(""); }} className="text-xs text-gray-500 hover:text-white">
              Сбросить
            </button>
          )}
        </div>

        {/* Table */}
        <div className="overflow-y-auto flex-1 px-2">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-gray-900 z-10">
              <tr className="text-gray-400 text-xs">
                <th className="text-left px-3 py-2">Аккаунт</th>
                <th className="text-left px-3 py-2">Направл.</th>
                <th className="px-3 py-2 text-right cursor-pointer select-none" onClick={() => handleSort("entry_price")}>
                  Вход<SortIcon col="entry_price" />
                </th>
                <th className="px-3 py-2 text-right cursor-pointer select-none" onClick={() => handleSort("exit_price")}>
                  Выход<SortIcon col="exit_price" />
                </th>
                <th className="px-3 py-2 text-right cursor-pointer select-none" onClick={() => handleSort("lots")}>
                  Лоты<SortIcon col="lots" />
                </th>
                <th className="px-3 py-2 text-right cursor-pointer select-none" onClick={() => handleSort("profit_loss")}>
                  P&L<SortIcon col="profit_loss" />
                </th>
                <th className="px-3 py-2 text-left cursor-pointer select-none" onClick={() => handleSort("open_time")}>
                  Дата<SortIcon col="open_time" />
                </th>
                <th className="px-3 py-2 text-center">R</th>
              </tr>
            </thead>
            <tbody>
              {sorted.map((t) => {
                const r = rMultiple(t);
                return (
                  <tr
                    key={t.id}
                    onClick={() => onEditTrade(t)}
                    className="border-t border-gray-800/50 hover:bg-gray-800/60 cursor-pointer transition-colors"
                  >
                    <td className="px-3 py-2 text-gray-400">{accountMap[t.account_id] ?? "—"}</td>
                    <td className="px-3 py-2">
                      <span className={`text-xs font-medium px-1.5 py-0.5 rounded ${
                        t.direction === "buy" ? "bg-green-900/40 text-green-400" : "bg-red-900/40 text-red-400"
                      }`}>
                        {t.direction.toUpperCase()}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-right font-mono text-xs">{t.entry_price}</td>
                    <td className="px-3 py-2 text-right font-mono text-xs">{t.exit_price ?? "—"}</td>
                    <td className="px-3 py-2 text-right">{t.lots}</td>
                    <td className={`px-3 py-2 text-right font-medium ${
                      t.profit_loss == null ? "text-gray-500" : t.profit_loss >= 0 ? "text-green-400" : "text-red-400"
                    }`}>
                      {t.profit_loss != null ? fmt(t.profit_loss) : "—"}
                    </td>
                    <td className="px-3 py-2 text-gray-300 text-xs">
                      {format(new Date(t.open_time), "dd.MM.yy HH:mm")}
                    </td>
                    <td className="px-3 py-2 text-center text-xs">
                      {r != null ? (
                        <span className={r >= 0 ? "text-green-400" : "text-red-400"}>
                          {r >= 0 ? "+" : ""}{r.toFixed(2)}R
                        </span>
                      ) : "—"}
                    </td>
                  </tr>
                );
              })}
              {sorted.length === 0 && (
                <tr><td colSpan={8} className="text-center py-8 text-gray-500">Нет трейдов за выбранный период</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

/* ── Lazy Trades Modal (fetches trades on demand) ─────────────────────────── */
function LazyTradesModal({
  title,
  accountId,
  symbol,
  filterFn,
  accounts,
  onClose,
  onEditTrade,
}: {
  title: string;
  accountId?: string;
  symbol?: string;
  filterFn?: (t: Trade) => boolean;
  accounts: Account[];
  onClose: () => void;
  onEditTrade: (t: Trade) => void;
}) {
  const { data } = useTrades(accountId, symbol, 1, 5000, "open_time", "desc", undefined, true);
  const trades = useMemo(() => {
    const items = data?.items ?? [];
    return filterFn ? items.filter(filterFn) : items;
  }, [data, filterFn]);

  return (
    <TradesListModal
      title={title}
      baseTrades={trades}
      accounts={accounts}
      onClose={onClose}
      onEditTrade={onEditTrade}
    />
  );
}

export default function AnalyticsPage() {
  const [tab, setTab] = useState<Tab>("overview");
  const [accountId, setAccountId] = useState("");
  const [symbolFilter, setSymbolFilter] = useState("");
  const [selectedConfs, setSelectedConfs] = useState<Set<number>>(new Set());
  const [sortCol, setSortCol] = useState("winRate");
  const [sortDir, setSortDir] = useState<SortDir>("desc");
  const [selectedDayIdx, setSelectedDayIdx] = useState<number | null>(null);
  const [editTrade, setEditTrade] = useState<Trade | null>(null);
  const [showTradeModal, setShowTradeModal] = useState(false);
  const [instrumentSymbol, setInstrumentSymbol] = useState<string | null>(null);
  const [selectedHour, setSelectedHour] = useState<number | null>(null);
  const qc = useQueryClient();

  // Chart order per tab
  const [overviewOrder, setOverviewOrder] = useState(["equity", "symbol"]);
  const [streaksOrder, setStreaksOrder] = useState(["dd", "rdist"]);
  const dragKey = useRef<string | null>(null);
  const dragOverKey = useRef<string | null>(null);

  function makeDragProps(key: string, setOrder: React.Dispatch<React.SetStateAction<string[]>>): DragProps {
    return {
      draggable: true,
      onDragStart: () => { dragKey.current = key; },
      onDragEnter: () => { dragOverKey.current = key; },
      onDragOver: (e) => e.preventDefault(),
      onDragEnd: () => {
        if (dragKey.current && dragOverKey.current && dragKey.current !== dragOverKey.current) {
          setOrder(prev => {
            const copy = [...prev];
            const fi = copy.indexOf(dragKey.current!);
            const ti = copy.indexOf(dragOverKey.current!);
            if (fi < 0 || ti < 0) return prev;
            copy.splice(fi, 1);
            copy.splice(ti, 0, dragKey.current!);
            return copy;
          });
        }
        dragKey.current = null;
        dragOverKey.current = null;
      },
    };
  }

  const { data: accounts = [] } = useAccounts();
  const { data: analytics } = useAnalytics(accountId || undefined);

  // Derived from analytics (server-computed)
  const a = analytics;
  const equityCurve = a?.equity_curve ?? [];
  const bySymbol = a?.by_symbol ?? [];
  const streakData = a?.streaks ?? null;
  const timeStats = a?.time_stats ?? { by_hour: [], by_day: [] };
  const byHour = useMemo(() => timeStats.by_hour.map((h) => ({ ...h, winRate: h.win_rate })), [timeStats]);
  const byDay = useMemo(() => timeStats.by_day.map((d) => ({ ...d, winRate: d.win_rate, dayIdx: d.day_idx })), [timeStats]);
  const longShortStats = a?.long_short ?? { long_win_rate: null, short_win_rate: null, long_pnl: null, short_pnl: null };
  const cancelStats = a?.cancel_stats ?? { cancel_pct: null, avg_daily_cancel_pct: null };

  // Confluence stats from backend
  const confStatsRaw = a?.confluence_stats ?? [];
  const sortedConfStats = useMemo(() => {
    return [...confStatsRaw].sort((aa, bb) => {
      const av = (aa as unknown as Record<string, number>)[sortCol] ?? 0;
      const bv = (bb as unknown as Record<string, number>)[sortCol] ?? 0;
      return sortDir === "desc" ? bv - av : av - bv;
    });
  }, [confStatsRaw, sortCol, sortDir]);

  // ── Helpers ────────────────────────────────────────────────────────────────
  function handleSortClick(col: string) {
    if (sortCol === col) setSortDir((d) => (d === "desc" ? "asc" : "desc"));
    else { setSortCol(col); setSortDir("desc"); }
  }

  function toggleConf(id: number) {
    setSelectedConfs((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  }

  const TABS: { key: Tab; label: string }[] = [
    { key: "overview", label: "Обзор" },
    { key: "confluences", label: "Конфлюенсы" },
    { key: "streaks", label: "Серии" },
    { key: "time", label: "Время" },
  ];

  return (
    <>
    <div className="p-6 space-y-6 overflow-x-auto">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-bold">Аналитика</h2>
          <p className="text-sm text-gray-400">Детальный анализ торговли</p>
        </div>
        <select value={accountId} onChange={(e) => setAccountId(e.target.value)}
          className="bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
        >
          <option value="">Все счета</option>
          {accounts.map((acc) => <option key={acc.id} value={String(acc.id)}>{acc.name}</option>)}
        </select>
      </div>

      {/* Tabs */}
      <div className="flex gap-1 border-b border-gray-800">
        {TABS.map(({ key, label }) => (
          <button key={key} onClick={() => setTab(key)}
            className={`px-4 py-2 text-sm font-medium transition-colors border-b-2 ${
              tab === key ? "border-blue-500 text-white" : "border-transparent text-gray-400 hover:text-white"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {/* ── OVERVIEW ─────────────────────────────────────────────────────────── */}
      {tab === "overview" && (
        <>
          <div className="grid grid-cols-3 xl:grid-cols-6 gap-3">
            {[
              { label: "Сделок", value: a?.total_trades ?? "—" },
              { label: "Винрейт", value: a ? `${a.win_rate}%` : "—" },
              { label: "Profit Factor", value: a?.profit_factor ?? "—" },
              { label: "Общий P&L", value: a ? `$${a.total_profit_loss}` : "—" },
              { label: "Avg RR", value: a?.avg_rr ? `${a.avg_rr}:1` : "—" },
              { label: "Avg Win", value: a ? `$${a.avg_profit}` : "—" },
            ].map(({ label, value }) => (
              <div key={label} className="bg-gray-900 border border-gray-800 rounded-xl p-4 text-center">
                <p className="text-xs text-gray-400 mb-1">{label}</p>
                <p className="text-lg font-bold">{String(value)}</p>
              </div>
            ))}
          </div>

          <div className="grid grid-cols-3 xl:grid-cols-6 gap-3">
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-4 text-center">
              <p className="text-xs text-gray-400 mb-1">Винрейт Long</p>
              <p className="text-lg font-bold text-green-400">{longShortStats.long_win_rate != null ? `${longShortStats.long_win_rate}%` : "—"}</p>
            </div>
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-4 text-center">
              <p className="text-xs text-gray-400 mb-1">Винрейт Short</p>
              <p className="text-lg font-bold text-red-400">{longShortStats.short_win_rate != null ? `${longShortStats.short_win_rate}%` : "—"}</p>
            </div>
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-4 text-center">
              <p className="text-xs text-gray-400 mb-1">P&L Long</p>
              <p className={`text-lg font-bold ${longShortStats.long_pnl == null ? "" : longShortStats.long_pnl >= 0 ? "text-green-400" : "text-red-400"}`}>
                {longShortStats.long_pnl != null ? fmt(longShortStats.long_pnl) : "—"}
              </p>
            </div>
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-4 text-center">
              <p className="text-xs text-gray-400 mb-1">P&L Short</p>
              <p className={`text-lg font-bold ${longShortStats.short_pnl == null ? "" : longShortStats.short_pnl >= 0 ? "text-green-400" : "text-red-400"}`}>
                {longShortStats.short_pnl != null ? fmt(longShortStats.short_pnl) : "—"}
              </p>
            </div>
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-4 text-center">
              <p className="text-xs text-gray-400 mb-1">% Отменённых сделок</p>
              <p className="text-lg font-bold text-orange-400">{cancelStats.cancel_pct != null ? `${cancelStats.cancel_pct}%` : "—"}</p>
            </div>
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-4 text-center">
              <p className="text-xs text-gray-400 mb-1">Ср. % отмен сделок/день</p>
              <p className="text-lg font-bold text-orange-400">{cancelStats.avg_daily_cancel_pct != null ? `${cancelStats.avg_daily_cancel_pct}%` : "—"}</p>
            </div>
          </div>

          {overviewOrder.map((key) => {
            if (key === "equity" && equityCurve.length > 1) return (
              <ResizableChart id="equity" key="equity" title="Equity Curve" defaultHeight={220} dragProps={makeDragProps("equity", setOverviewOrder)}>
                {(h) => (
                  <ResponsiveContainer width="100%" height={h}>
                    <LineChart data={equityCurve}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#374151" />
                      <XAxis dataKey="date" tick={{ fontSize: 11, fill: "#9ca3af" }} />
                      <YAxis tick={{ fontSize: 11, fill: "#9ca3af" }} />
                      <Tooltip contentStyle={{ background: "#1f2937", border: "1px solid #374151", borderRadius: 8 }} labelStyle={{ color: "#9ca3af" }} />
                      <Line type="monotone" dataKey="equity" stroke="#3b82f6" strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
                    </LineChart>
                  </ResponsiveContainer>
                )}
              </ResizableChart>
            );
            if (key === "symbol" && bySymbol.length > 0) return (
              <ResizableChart id="symbol" key="symbol" title="P&L по инструментам" defaultHeight={220} dragProps={makeDragProps("symbol", setOverviewOrder)}>
                {(h) => (
                  <ResponsiveContainer width="100%" height={h}>
                    <BarChart data={bySymbol} onClick={(state) => { if (state?.activeLabel) setInstrumentSymbol(String(state.activeLabel)); }} style={{ cursor: "pointer", outline: "none" }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#374151" horizontal={true} vertical={false} />
                      <XAxis dataKey="symbol" tick={{ fontSize: 11, fill: "#9ca3af" }} axisLine={false} tickLine={false} />
                      <YAxis tick={{ fontSize: 11, fill: "#9ca3af" }} axisLine={false} tickLine={false} />
                      <Tooltip cursor={{ fill: "rgba(255,255,255,0.05)" }} contentStyle={{ background: "#1f2937", border: "1px solid #374151", borderRadius: 8 }} formatter={(v: unknown) => [`$${v}`, "P&L"]} />
                      <Bar dataKey="pl" radius={[4, 4, 0, 0]} activeBar={false}>
                        {bySymbol.map((entry, i) => <Cell key={i} fill={entry.pl >= 0 ? "#22c55e" : "#ef4444"} />)}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                )}
              </ResizableChart>
            );
            return null;
          })}
        </>
      )}

      {/* ── CONFLUENCES ──────────────────────────────────────────────────────── */}
      {tab === "confluences" && (
        <div className="space-y-6">
          <div className="flex items-center gap-3">
            <input value={symbolFilter} onChange={(e) => setSymbolFilter(e.target.value)}
              placeholder="Фильтр по символу (XAUUSD, BTCUSDT...)"
              className="bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500 w-64"
            />
            {symbolFilter && <button onClick={() => setSymbolFilter("")} className="text-xs text-gray-400 hover:text-white">Сбросить</button>}
            <span className="text-xs text-gray-500 ml-auto">{a?.total_trades ?? 0} трейдов с P&L</span>
          </div>

          <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
            <div className="px-5 py-4 border-b border-gray-800 flex items-center justify-between">
              <div>
                <h3 className="font-semibold">Статистика по конфлюенсам</h3>
                <p className="text-xs text-gray-500 mt-0.5">Кликни на строку, чтобы добавить в комбо-анализ</p>
              </div>
              {selectedConfs.size > 0 && <span className="text-xs text-blue-400">{selectedConfs.size} выбрано</span>}
            </div>

            {confStatsRaw.length === 0 ? (
              <div className="p-10 text-center text-gray-500 text-sm">Нет данных — добавь конфлюенсы к сделкам</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-xs text-gray-500 border-b border-gray-800">
                      {[
                        { key: "name", label: "Конфлюенс" },
                        { key: "count", label: "Трейдов" },
                        { key: "win_rate", label: "Вин Рейт" },
                        { key: "wins", label: "Побед" },
                        { key: "losses", label: "Потерь" },
                        { key: "avg_pnl", label: "Avg P&L" },
                        { key: "total_pnl", label: "Total P&L" },
                        { key: "profit_factor", label: "PF" },
                      ].map(({ key, label }) => (
                        <th key={key} onClick={() => key !== "name" && handleSortClick(key)}
                          className={`px-4 py-3 text-left select-none uppercase tracking-wide ${key !== "name" ? "cursor-pointer hover:text-white" : ""} ${sortCol === key ? "text-white" : ""}`}
                        >
                          {label}{sortCol === key && <span className="ml-1 text-blue-400">{sortDir === "desc" ? "↓" : "↑"}</span>}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {sortedConfStats.map((cs) => {
                      const sel = selectedConfs.has(cs.confluence_id);
                      return (
                        <tr key={cs.confluence_id} onClick={() => toggleConf(cs.confluence_id)}
                          className={`border-b border-gray-800 cursor-pointer transition-colors ${sel ? "bg-blue-950/30 hover:bg-blue-950/50" : "hover:bg-gray-800/60"}`}
                        >
                          <td className="px-4 py-3">
                            <div className="flex items-center gap-2">
                              <div className="w-2.5 h-2.5 rounded-full flex-shrink-0" style={{ background: cs.confluence_color }} />
                              <span className="font-medium">{cs.confluence_name}</span>
                              {sel && <span className="text-xs bg-blue-600 text-white px-1.5 py-0.5 rounded">✓</span>}
                            </div>
                          </td>
                          <td className="px-4 py-3 text-gray-300">{cs.count}</td>
                          <td className="px-4 py-3">
                            <div className="flex items-center gap-2">
                              <div className="h-1.5 w-14 bg-gray-700 rounded-full overflow-hidden flex-shrink-0">
                                <div className="h-full rounded-full" style={{ width: `${Math.min(cs.win_rate, 100)}%`, background: winBg(cs.win_rate) }} />
                              </div>
                              <span className={`font-medium ${winColor(cs.win_rate)}`}>{pct(cs.win_rate)}</span>
                            </div>
                          </td>
                          <td className="px-4 py-3 text-green-400">{cs.wins}</td>
                          <td className="px-4 py-3 text-red-400">{cs.losses}</td>
                          <td className={`px-4 py-3 font-medium ${cs.avg_pnl >= 0 ? "text-green-400" : "text-red-400"}`}>{fmt(cs.avg_pnl)}</td>
                          <td className={`px-4 py-3 font-medium ${cs.total_pnl >= 0 ? "text-green-400" : "text-red-400"}`}>{fmt(cs.total_pnl)}</td>
                          <td className="px-4 py-3 text-gray-300">{cs.profit_factor.toFixed(2)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {selectedConfs.size > 0 && (
            <div className="bg-gray-900 border border-blue-800/60 rounded-xl p-5 space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <h3 className="font-semibold">Комбо-анализ</h3>
                  <p className="text-xs text-gray-400 mt-0.5">Трейды, в которых присутствуют ВСЕ выбранные конфлюенсы</p>
                </div>
                <button onClick={() => setSelectedConfs(new Set())}
                  className="text-xs text-gray-400 hover:text-white px-3 py-1 rounded border border-gray-700 hover:border-gray-500 transition-colors"
                >Сбросить выбор</button>
              </div>
              <div className="flex flex-wrap gap-2">
                {[...selectedConfs].map((id) => {
                  const stat = confStatsRaw.find((s) => s.confluence_id === id);
                  if (!stat) return null;
                  return (
                    <div key={id} className="flex items-center gap-1.5 bg-blue-900/40 border border-blue-700/60 rounded-full px-3 py-1 text-xs">
                      <div className="w-2 h-2 rounded-full flex-shrink-0" style={{ background: stat.confluence_color }} />
                      {stat.confluence_name}
                      <button onClick={(e) => { e.stopPropagation(); toggleConf(id); }} className="ml-1 text-gray-400 hover:text-white">×</button>
                    </div>
                  );
                })}
              </div>
              <p className="text-sm text-gray-500">Комбо-анализ: выбери конфлюенсы для сравнения</p>
            </div>
          )}
        </div>
      )}

      {/* ── STREAKS ──────────────────────────────────────────────────────────── */}
      {tab === "streaks" && (
        <div className="space-y-6">
          {!streakData ? (
            <div className="text-center text-gray-500 py-16">Нет закрытых сделок</div>
          ) : (
            <>
              {/* Streak cards */}
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
                {[
                  {
                    label: "Текущая серия",
                    value: `${streakData.current_streak} ${streakData.is_current_win ? "побед" : "потерь"}`,
                    cls: streakData.is_current_win ? "text-green-400" : "text-red-400",
                    sub: streakData.is_current_win ? "Продолжаешь выигрывать" : "Осторожно — полоса потерь",
                  },
                  { label: "Макс серия побед", value: `${streakData.max_win_streak}`, cls: "text-green-400", sub: "Подряд" },
                  { label: "Макс серия потерь", value: `${streakData.max_loss_streak}`, cls: "text-red-400", sub: "Подряд" },
                  {
                    label: "Макс просадка",
                    value: `${streakData.max_drawdown_pct.toFixed(1)}%`,
                    cls: streakData.max_drawdown_pct > 10 ? "text-red-400" : streakData.max_drawdown_pct > 5 ? "text-yellow-400" : "text-green-400",
                    sub: "От пика эквити",
                  },
                ].map(({ label, value, cls, sub }) => (
                  <div key={label} className="bg-gray-900 border border-gray-800 rounded-xl p-5">
                    <p className="text-xs text-gray-500 mb-1">{label}</p>
                    <p className={`text-2xl font-bold ${cls}`}>{value}</p>
                    <p className="text-xs text-gray-600 mt-1">{sub}</p>
                  </div>
                ))}
              </div>

              {/* Avg R */}
              {streakData.avg_r !== null && (
                <div className="bg-gray-900 border border-gray-800 rounded-xl p-5 flex items-center gap-6">
                  <div>
                    <p className="text-xs text-gray-500 mb-1">Средний R-Multiple</p>
                    <p className={`text-3xl font-bold ${streakData.avg_r >= 0 ? "text-green-400" : "text-red-400"}`}>
                      {streakData.avg_r >= 0 ? "+" : ""}{streakData.avg_r.toFixed(2)}R
                    </p>
                    <p className="text-xs text-gray-600 mt-1">По трейдам с заданным SL и выходом</p>
                  </div>
                  <div className="flex-1">
                    <p className="text-xs text-gray-500 mb-2">Что означает R-Multiple</p>
                    <p className="text-sm text-gray-400">
                      {streakData.avg_r >= 2 ? "Отличный риск-менеджмент — зарабатываешь в 2+ раза больше риска" :
                       streakData.avg_r >= 1 ? "Хороший R — зарабатываешь больше чем рискуешь" :
                       streakData.avg_r >= 0 ? "R меньше 1 — стоит улучшить соотношение риск/прибыль" :
                       "Отрицательный R — убыточная система, пересмотри подход"}
                    </p>
                  </div>
                </div>
              )}

              {/* Drawdown + R distribution — reorderable */}
              {streaksOrder.map((key) => {
                if (key === "dd" && streakData.drawdown_series.length > 1) return (
                  <ResizableChart id="dd" key="dd" title="Просадка от пика (%)" defaultHeight={200} dragProps={makeDragProps("dd", setStreaksOrder)}>
                    {(h) => (
                      <ResponsiveContainer width="100%" height={h}>
                        <LineChart data={streakData.drawdown_series}>
                          <CartesianGrid strokeDasharray="3 3" stroke="#374151" />
                          <XAxis dataKey="date" tick={{ fontSize: 11, fill: "#9ca3af" }} />
                          <YAxis tick={{ fontSize: 11, fill: "#9ca3af" }} />
                          <Tooltip contentStyle={{ background: "#1f2937", border: "1px solid #374151", borderRadius: 8 }} formatter={(v: unknown) => [`${v}%`, "Просадка"]} />
                          <Line type="monotone" dataKey="dd" stroke="#ef4444" strokeWidth={2} dot={false} />
                        </LineChart>
                      </ResponsiveContainer>
                    )}
                  </ResizableChart>
                );
                if (key === "rdist" && streakData.r_distribution && streakData.r_distribution.length > 0) {
                  const chartData = streakData.r_distribution;
                  return (
                  <ResizableChart id="rdist" key="rdist" title="Распределение R-Multiple" defaultHeight={180} dragProps={makeDragProps("rdist", setStreaksOrder)}>
                    {(h) => (
                      <ResponsiveContainer width="100%" height={h}>
                        <BarChart data={chartData}>
                          <CartesianGrid strokeDasharray="3 3" stroke="#374151" />
                          <XAxis dataKey="label" tick={{ fontSize: 11, fill: "#9ca3af" }} />
                          <YAxis tick={{ fontSize: 11, fill: "#9ca3af" }} />
                          <Tooltip contentStyle={{ background: "#1f2937", border: "1px solid #374151", borderRadius: 8 }} />
                          <Bar dataKey="count" radius={[4, 4, 0, 0]}>
                            {chartData.map((entry, i) => (
                              <Cell key={i} fill={i < 3 ? "#ef4444" : "#22c55e"} />
                            ))}
                          </Bar>
                        </BarChart>
                      </ResponsiveContainer>
                    )}
                  </ResizableChart>
                  );
                }
                return null;
              })}
            </>
          )}
        </div>
      )}

      {/* ── TIME ─────────────────────────────────────────────────────────────── */}
      {tab === "time" && (
        <div className="space-y-6">
          {byHour.length === 0 ? (
            <div className="text-center text-gray-500 py-16">Нет закрытых сделок</div>
          ) : (
            <>
              {/* By day of week */}
              <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
                <h3 className="font-semibold mb-1">Вин рейт по дням недели</h3>
                <p className="text-xs text-gray-500 mb-4">По времени открытия сделки · кликни на день чтобы увидеть трейды</p>
                <div className="grid grid-cols-7 gap-2">
                  {byDay.map(({ day, dayIdx, winRate, trades: cnt, pnl }) => {
                    const isSelected = selectedDayIdx === dayIdx;
                    return (
                      <div
                        key={day}
                        className={`text-center rounded-xl p-1 transition-colors ${cnt > 0 ? "cursor-pointer hover:bg-gray-800" : ""} ${isSelected ? "ring-2 ring-blue-500 bg-gray-800" : ""}`}
                        onClick={() => cnt > 0 && setSelectedDayIdx(isSelected ? null : dayIdx)}
                      >
                        <div className="text-xs text-gray-500 mb-2">{day}</div>
                        <div className="relative h-24 bg-gray-800 rounded-lg overflow-hidden flex items-end justify-center">
                          <div
                            className="w-full rounded-t-lg transition-opacity"
                            style={{
                              height: `${Math.max(winRate, 5)}%`,
                              background: winBg(winRate),
                              opacity: cnt > 0 ? 1 : 0.2,
                            }}
                          />
                        </div>
                        <div className={`text-xs font-bold mt-1 ${cnt > 0 ? winColor(winRate) : "text-gray-600"}`}>
                          {cnt > 0 ? `${winRate}%` : "—"}
                        </div>
                        <div className="text-xs text-gray-600">{cnt > 0 ? `${cnt} тр.` : ""}</div>
                        <div className={`text-xs ${pnl >= 0 ? "text-green-500" : "text-red-500"}`}>
                          {cnt > 0 ? (pnl >= 0 ? `+$${pnl.toFixed(0)}` : `-$${Math.abs(pnl).toFixed(0)}`) : ""}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Selected day summary */}
              {selectedDayIdx !== null && (() => {
                const dayStat = byDay.find((d) => d.dayIdx === selectedDayIdx);
                if (!dayStat) return null;
                return (
                  <div className="bg-gray-900 border border-blue-800/50 rounded-xl p-5">
                    <div className="flex items-center justify-between">
                      <div>
                        <h3 className="font-semibold">{dayStat.day}</h3>
                        <p className="text-xs text-gray-500 mt-0.5">
                          {dayStat.trades} трейдов · Винрейт {dayStat.winRate}% ·{" "}
                          <span className={dayStat.pnl >= 0 ? "text-green-400" : "text-red-400"}>
                            {fmt(dayStat.pnl)}
                          </span>
                        </p>
                      </div>
                      <button onClick={() => setSelectedDayIdx(null)} className="text-gray-500 hover:text-white">
                        <X size={18} />
                      </button>
                    </div>
                  </div>
                );
              })()}

              {/* By hour */}
              <ResizableChart id="hourly-wr" title="Вин рейт по часам" subtitle="В какое время торгуешь лучше всего" defaultHeight={200}>
                {(h) => (
                  <ResponsiveContainer width="100%" height={h}>
                    <BarChart data={byHour} barSize={14} onClick={(state) => { if (state?.activeLabel) setSelectedHour(parseInt(String(state.activeLabel))); }} style={{ cursor: "pointer", outline: "none" }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#374151" />
                      <XAxis dataKey="hour" tick={{ fontSize: 10, fill: "#9ca3af" }} />
                      <YAxis domain={[0, 100]} tick={{ fontSize: 10, fill: "#9ca3af" }} tickFormatter={(v) => `${v}%`} />
                      <Tooltip
                        cursor={{ fill: "rgba(255,255,255,0.05)" }}
                        contentStyle={{ background: "#1f2937", border: "1px solid #374151", borderRadius: 8 }}
                        formatter={(v: unknown, name: unknown) => name === "winRate" ? [`${v}%`, "Вин рейт"] : [`${v}`, "Сделок"]}
                      />
                      <Bar dataKey="winRate" name="winRate" radius={[3, 3, 0, 0]} activeBar={false}>
                        {byHour.map((entry, i) => (
                          <Cell key={i} fill={winBg(entry.winRate)} />
                        ))}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                )}
              </ResizableChart>

              {/* Best/worst time summary */}
              {byHour.length > 0 && (() => {
                const sorted = [...byHour].filter((h) => h.trades >= 2).sort((a, b) => b.winRate - a.winRate);
                if (sorted.length === 0) return null;
                const best = sorted[0];
                const worst = sorted[sorted.length - 1];
                const bestDay = [...byDay].filter((d) => d.trades >= 2).sort((a, b) => b.winRate - a.winRate)[0];
                const worstDay = [...byDay].filter((d) => d.trades >= 2).sort((a, b) => a.winRate - b.winRate)[0];
                return (
                  <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
                    {[
                      { label: "Лучший час", value: best.hour, sub: `${best.winRate}% вин рейт`, cls: "text-green-400" },
                      { label: "Худший час", value: worst.hour, sub: `${worst.winRate}% вин рейт`, cls: "text-red-400" },
                      bestDay && { label: "Лучший день", value: bestDay.day, sub: `${bestDay.winRate}% вин рейт`, cls: "text-green-400" },
                      worstDay && { label: "Худший день", value: worstDay.day, sub: `${worstDay.winRate}% вин рейт`, cls: "text-red-400" },
                    ].filter(Boolean).map((item) => {
                      const { label, value, sub, cls } = item as { label: string; value: string; sub: string; cls: string };
                      return (
                        <div key={label} className="bg-gray-900 border border-gray-800 rounded-xl p-4 text-center">
                          <p className="text-xs text-gray-500 mb-1">{label}</p>
                          <p className={`text-xl font-bold ${cls}`}>{value}</p>
                          <p className="text-xs text-gray-600 mt-1">{sub}</p>
                        </div>
                      );
                    })}
                  </div>
                );
              })()}
            </>
          )}
        </div>
      )}
    </div>

    {instrumentSymbol && !showTradeModal && (
      <LazyTradesModal
        title={instrumentSymbol}
        accountId={accountId || undefined}
        symbol={instrumentSymbol}
        accounts={accounts}
        onClose={() => setInstrumentSymbol(null)}
        onEditTrade={(t) => { setEditTrade(t); setShowTradeModal(true); }}
      />
    )}

    {selectedHour !== null && !showTradeModal && (
      <LazyTradesModal
        title={`Трейды в ${selectedHour}:00`}
        accountId={accountId || undefined}
        filterFn={(t) => new Date(t.open_time).getHours() === selectedHour}
        accounts={accounts}
        onClose={() => setSelectedHour(null)}
        onEditTrade={(t) => { setEditTrade(t); setShowTradeModal(true); }}
      />
    )}

    {showTradeModal && (
      <TradeModal
        trade={editTrade}
        accounts={accounts}
        onClose={() => { setShowTradeModal(false); setEditTrade(null); }}
        onSaved={() => { qc.invalidateQueries({ queryKey: ["trades"] }); qc.invalidateQueries({ queryKey: ["analytics"] }); }}
      />
    )}
    </>
  );
}
