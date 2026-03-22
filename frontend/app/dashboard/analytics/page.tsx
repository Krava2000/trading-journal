"use client";
import { useState, useMemo, useRef, useEffect } from "react";
import { useTrades, useAccounts, useAnalytics } from "@/lib/queries";
import { Trade, Confluence } from "@/lib/types";
import {
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
  BarChart, Bar, Cell, RadarChart, Radar, PolarGrid, PolarAngleAxis,
} from "recharts";
import { format } from "date-fns";
import { X, GripVertical, RotateCcw } from "lucide-react";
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

const DAY_NAMES = ["Вс", "Пн", "Вт", "Ср", "Чт", "Пт", "Сб"];

type DragProps = {
  draggable?: boolean;
  onDragStart?: (e: React.DragEvent) => void;
  onDragEnter?: (e: React.DragEvent) => void;
  onDragOver?: (e: React.DragEvent) => void;
  onDragEnd?: (e: React.DragEvent) => void;
};

function ResizableChart({
  defaultHeight = 220,
  title,
  subtitle,
  children,
  dragProps,
}: {
  defaultHeight?: number;
  title: string;
  subtitle?: string;
  children: (h: number) => React.ReactNode;
  dragProps?: DragProps;
}) {
  const [height, setHeight] = useState(defaultHeight);
  const [width, setWidth] = useState<number | string>("100%");
  const containerRef = useRef<HTMLDivElement>(null);
  const resizing = useRef(false);
  const startX = useRef(0);
  const startY = useRef(0);
  const startW = useRef(0);
  const startH = useRef(0);

  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (!resizing.current) return;
      setWidth(Math.max(200, startW.current + (e.clientX - startX.current)));
      setHeight(Math.max(80, startH.current + (e.clientY - startY.current)));
    };
    const onUp = () => { resizing.current = false; };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => { window.removeEventListener("mousemove", onMove); window.removeEventListener("mouseup", onUp); };
  }, []);

  const handleReset = (e: React.MouseEvent) => {
    e.stopPropagation();
    setHeight(defaultHeight);
    setWidth("100%");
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

  const { data: tradesData } = useTrades(accountId || undefined, undefined, 1, 5000, "open_time", "desc", undefined, true);
  const trades = tradesData?.items ?? [];
  const { data: accounts = [] } = useAccounts();
  const { data: analytics } = useAnalytics(accountId || undefined);

  const closedTrades = useMemo(() =>
    trades.filter((t) => t.profit_loss != null && t.close_time)
      .sort((a, b) => new Date(a.close_time!).getTime() - new Date(b.close_time!).getTime()),
    [trades]
  );

  // ── Confluence tab ─────────────────────────────────────────────────────────
  const filteredTrades = useMemo(() => {
    if (!symbolFilter) return trades;
    return trades.filter((t) => t.symbol.toLowerCase().includes(symbolFilter.toLowerCase()));
  }, [trades, symbolFilter]);

  const confStats = useMemo(() => {
    const map = new Map<number, { confluence: Confluence; trades: Trade[] }>();
    for (const trade of filteredTrades) {
      for (const conf of (trade.confluences ?? []) as Confluence[]) {
        if (!map.has(conf.id)) map.set(conf.id, { confluence: conf, trades: [] });
        map.get(conf.id)!.trades.push(trade);
      }
    }
    return Array.from(map.values()).map(({ confluence, trades: ct }) => ({
      confluence, ...computeStats(ct),
    }));
  }, [filteredTrades]);

  const sortedConfStats = useMemo(() => {
    return [...confStats].sort((a, b) => {
      const av = (a as Record<string, unknown>)[sortCol] as number ?? 0;
      const bv = (b as Record<string, unknown>)[sortCol] as number ?? 0;
      return sortDir === "desc" ? bv - av : av - bv;
    });
  }, [confStats, sortCol, sortDir]);

  const comboTrades = useMemo(() => {
    if (selectedConfs.size === 0) return [];
    return filteredTrades.filter((t) =>
      [...selectedConfs].every((id) => (t.confluences ?? []).some((c: Confluence) => c.id === id))
    );
  }, [filteredTrades, selectedConfs]);

  const comboStats = useMemo(() => computeStats(comboTrades), [comboTrades]);

  // ── Streaks tab ────────────────────────────────────────────────────────────
  const streakData = useMemo(() => {
    if (closedTrades.length === 0) return null;

    let curWin = 0, curLoss = 0, maxWin = 0, maxLoss = 0;
    let curStreak = 0, curType: "win" | "loss" | null = null;

    // compute R multiples
    const rVals = closedTrades.map(rMultiple).filter((r) => r !== null) as number[];
    const avgR = rVals.length ? rVals.reduce((s, r) => s + r, 0) / rVals.length : null;

    // drawdown from equity peak (относительно начального баланса счёта)
    const initialBalance = accountId
      ? (accounts.find((a) => String(a.id) === accountId)?.initial_balance ?? 0)
      : accounts.reduce((s, a) => s + a.initial_balance, 0);
    let equity = initialBalance, peak = initialBalance, maxDD = 0;
    const ddSeries: { date: string; dd: number }[] = [];
    for (const t of closedTrades) {
      equity += t.profit_loss!;
      if (equity > peak) peak = equity;
      const dd = peak > 0 ? ((peak - equity) / peak) * 100 : 0;
      if (dd > maxDD) maxDD = dd;
      ddSeries.push({ date: format(new Date(t.close_time!), "dd.MM"), dd: parseFloat(dd.toFixed(2)) });
    }

    // streaks
    for (const t of closedTrades) {
      const win = t.profit_loss! > 0;
      if (curType === null || (win && curType !== "win") || (!win && curType !== "loss")) {
        curType = win ? "win" : "loss";
        curStreak = 1;
      } else {
        curStreak++;
      }
      if (win) { curWin = curStreak; if (curWin > maxWin) maxWin = curWin; }
      else { curLoss = curStreak; if (curLoss > maxLoss) maxLoss = curLoss; }
    }

    // last streak (current)
    const lastTrade = closedTrades[closedTrades.length - 1];
    const isLastWin = lastTrade.profit_loss! > 0;
    let currentStreak = 0;
    for (let i = closedTrades.length - 1; i >= 0; i--) {
      const win = closedTrades[i].profit_loss! > 0;
      if (win === isLastWin) currentStreak++;
      else break;
    }

    return { maxWin, maxLoss, currentStreak, isLastWin, maxDD, avgR, ddSeries };
  }, [closedTrades]);

  // ── Time-of-day tab ────────────────────────────────────────────────────────
  const timeStats = useMemo(() => {
    // By hour
    const hourMap: Record<number, { wins: number; total: number; pnl: number }> = {};
    for (let h = 0; h < 24; h++) hourMap[h] = { wins: 0, total: 0, pnl: 0 };

    // By day of week
    const dayMap: Record<number, { wins: number; total: number; pnl: number }> = {};
    for (let d = 0; d < 7; d++) dayMap[d] = { wins: 0, total: 0, pnl: 0 };

    for (const t of closedTrades) {
      const dt = new Date(t.open_time);
      const h = dt.getHours();
      const d = dt.getDay();
      hourMap[h].total++;
      dayMap[d].total++;
      if (t.profit_loss! > 0) { hourMap[h].wins++; dayMap[d].wins++; }
      hourMap[h].pnl += t.profit_loss!;
      dayMap[d].pnl += t.profit_loss!;
    }

    const byHour = Object.entries(hourMap)
      .filter(([, v]) => v.total > 0)
      .map(([h, v]) => ({
        hour: `${h}:00`,
        winRate: v.total > 0 ? parseFloat(((v.wins / v.total) * 100).toFixed(1)) : 0,
        trades: v.total,
        pnl: parseFloat(v.pnl.toFixed(2)),
      }));

    const byDay = Object.entries(dayMap).map(([d, v]) => ({
      day: DAY_NAMES[Number(d)],
      dayIdx: Number(d),
      winRate: v.total > 0 ? parseFloat(((v.wins / v.total) * 100).toFixed(1)) : 0,
      trades: v.total,
      pnl: parseFloat(v.pnl.toFixed(2)),
    }));

    return { byHour, byDay };
  }, [closedTrades]);

  // ── Overview data ──────────────────────────────────────────────────────────
  const equityCurve = useMemo(() => {
    let equity = 0;
    return closedTrades.map((t) => {
      equity += t.profit_loss!;
      return { date: format(new Date(t.close_time!), "dd.MM"), equity: parseFloat(equity.toFixed(2)) };
    });
  }, [closedTrades]);

  const bySymbol = useMemo(() => {
    const map: Record<string, number> = {};
    trades.forEach((t) => {
      if (t.profit_loss != null) map[t.symbol] = (map[t.symbol] || 0) + t.profit_loss;
    });
    return Object.entries(map)
      .map(([symbol, pl]) => ({ symbol, pl: parseFloat(pl.toFixed(2)) }))
      .sort((a, b) => Math.abs(b.pl) - Math.abs(a.pl))
      .slice(0, 10);
  }, [trades]);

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

  const a = analytics;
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

          {overviewOrder.map((key) => {
            if (key === "equity" && equityCurve.length > 1) return (
              <ResizableChart key="equity" title="Equity Curve" defaultHeight={220} dragProps={makeDragProps("equity", setOverviewOrder)}>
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
              <ResizableChart key="symbol" title="P&L по инструментам" defaultHeight={220} dragProps={makeDragProps("symbol", setOverviewOrder)}>
                {(h) => (
                  <ResponsiveContainer width="100%" height={h}>
                    <BarChart data={bySymbol}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#374151" />
                      <XAxis dataKey="symbol" tick={{ fontSize: 11, fill: "#9ca3af" }} />
                      <YAxis tick={{ fontSize: 11, fill: "#9ca3af" }} />
                      <Tooltip contentStyle={{ background: "#1f2937", border: "1px solid #374151", borderRadius: 8 }} formatter={(v: unknown) => [`$${v}`, "P&L"]} />
                      <Bar dataKey="pl" radius={[4, 4, 0, 0]}>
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
            <span className="text-xs text-gray-500 ml-auto">{filteredTrades.filter((t) => t.profit_loss != null).length} трейдов с P&L</span>
          </div>

          <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
            <div className="px-5 py-4 border-b border-gray-800 flex items-center justify-between">
              <div>
                <h3 className="font-semibold">Статистика по конфлюенсам</h3>
                <p className="text-xs text-gray-500 mt-0.5">Кликни на строку, чтобы добавить в комбо-анализ</p>
              </div>
              {selectedConfs.size > 0 && <span className="text-xs text-blue-400">{selectedConfs.size} выбрано</span>}
            </div>

            {confStats.length === 0 ? (
              <div className="p-10 text-center text-gray-500 text-sm">Нет данных — добавь конфлюенсы к сделкам</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-xs text-gray-500 border-b border-gray-800">
                      {[
                        { key: "name", label: "Конфлюенс" },
                        { key: "count", label: "Трейдов" },
                        { key: "winRate", label: "Вин Рейт" },
                        { key: "wins", label: "Побед" },
                        { key: "losses", label: "Потерь" },
                        { key: "avgPnl", label: "Avg P&L" },
                        { key: "totalPnl", label: "Total P&L" },
                        { key: "profitFactor", label: "PF" },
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
                    {sortedConfStats.map(({ confluence, count, wins, losses, winRate, avgPnl, totalPnl, profitFactor }) => {
                      const sel = selectedConfs.has(confluence.id);
                      return (
                        <tr key={confluence.id} onClick={() => toggleConf(confluence.id)}
                          className={`border-b border-gray-800 cursor-pointer transition-colors ${sel ? "bg-blue-950/30 hover:bg-blue-950/50" : "hover:bg-gray-800/60"}`}
                        >
                          <td className="px-4 py-3">
                            <div className="flex items-center gap-2">
                              <div className="w-2.5 h-2.5 rounded-full flex-shrink-0" style={{ background: confluence.color }} />
                              <span className="font-medium">{confluence.name}</span>
                              {sel && <span className="text-xs bg-blue-600 text-white px-1.5 py-0.5 rounded">✓</span>}
                            </div>
                          </td>
                          <td className="px-4 py-3 text-gray-300">{count}</td>
                          <td className="px-4 py-3">
                            <div className="flex items-center gap-2">
                              <div className="h-1.5 w-14 bg-gray-700 rounded-full overflow-hidden flex-shrink-0">
                                <div className="h-full rounded-full" style={{ width: `${Math.min(winRate, 100)}%`, background: winBg(winRate) }} />
                              </div>
                              <span className={`font-medium ${winColor(winRate)}`}>{pct(winRate)}</span>
                            </div>
                          </td>
                          <td className="px-4 py-3 text-green-400">{wins}</td>
                          <td className="px-4 py-3 text-red-400">{losses}</td>
                          <td className={`px-4 py-3 font-medium ${avgPnl >= 0 ? "text-green-400" : "text-red-400"}`}>{fmt(avgPnl)}</td>
                          <td className={`px-4 py-3 font-medium ${totalPnl >= 0 ? "text-green-400" : "text-red-400"}`}>{fmt(totalPnl)}</td>
                          <td className="px-4 py-3 text-gray-300">{profitFactor === Infinity ? "∞" : profitFactor.toFixed(2)}</td>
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
                  const stat = confStats.find((s) => s.confluence.id === id);
                  if (!stat) return null;
                  return (
                    <div key={id} className="flex items-center gap-1.5 bg-blue-900/40 border border-blue-700/60 rounded-full px-3 py-1 text-xs">
                      <div className="w-2 h-2 rounded-full flex-shrink-0" style={{ background: stat.confluence.color }} />
                      {stat.confluence.name}
                      <button onClick={(e) => { e.stopPropagation(); toggleConf(id); }} className="ml-1 text-gray-400 hover:text-white">×</button>
                    </div>
                  );
                })}
              </div>
              {comboTrades.length === 0 ? (
                <p className="text-sm text-gray-500">Нет трейдов с такой комбинацией</p>
              ) : (
                <>
                <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3">
                  {[
                    { label: "Трейдов", value: String(comboStats.count) },
                    { label: "Вин Рейт", value: pct(comboStats.winRate), cls: winColor(comboStats.winRate) },
                    { label: "Побед", value: String(comboStats.wins), cls: "text-green-400" },
                    { label: "Потерь", value: String(comboStats.losses), cls: "text-red-400" },
                    { label: "Avg P&L", value: fmt(comboStats.avgPnl), cls: comboStats.avgPnl >= 0 ? "text-green-400" : "text-red-400" },
                    { label: "Total P&L", value: fmt(comboStats.totalPnl), cls: comboStats.totalPnl >= 0 ? "text-green-400" : "text-red-400" },
                    { label: "Profit Factor", value: comboStats.profitFactor === Infinity ? "∞" : comboStats.profitFactor.toFixed(2) },
                  ].map(({ label, value, cls }) => (
                    <div key={label} className="bg-gray-800 rounded-lg p-3 text-center">
                      <p className="text-xs text-gray-400 mb-1">{label}</p>
                      <p className={`text-base font-bold ${cls ?? ""}`}>{value}</p>
                    </div>
                  ))}
                </div>

                {/* Trades list */}
                <div className="mt-4">
                  <p className="text-xs text-gray-400 mb-2">Трейды ({comboTrades.length})</p>
                  <div className="overflow-x-auto max-h-72 overflow-y-auto border border-gray-800 rounded-lg">
                    <table className="w-full text-sm">
                      <thead className="bg-gray-800 sticky top-0">
                        <tr className="text-xs text-gray-400 uppercase">
                          <th className="px-3 py-2 text-left">Символ</th>
                          <th className="px-3 py-2 text-left">Напр.</th>
                          <th className="px-3 py-2 text-right">Вход</th>
                          <th className="px-3 py-2 text-right">Выход</th>
                          <th className="px-3 py-2 text-right">P&L</th>
                          <th className="px-3 py-2 text-right">R</th>
                          <th className="px-3 py-2 text-left">Дата</th>
                        </tr>
                      </thead>
                      <tbody>
                        {comboTrades.map((t) => {
                          const r = rMultiple(t);
                          return (
                            <tr key={t.id}
                              className="border-t border-gray-800/50 hover:bg-gray-800/40 cursor-pointer transition-colors"
                              onClick={() => { setEditTrade(t); setShowTradeModal(true); }}
                            >
                              <td className="px-3 py-2 font-medium">{t.symbol}</td>
                              <td className="px-3 py-2">
                                <span className={`text-xs font-bold px-1.5 py-0.5 rounded ${t.direction === "buy" ? "bg-green-900/50 text-green-400" : "bg-red-900/50 text-red-400"}`}>
                                  {t.direction.toUpperCase()}
                                </span>
                              </td>
                              <td className="px-3 py-2 text-right">{t.entry_price}</td>
                              <td className="px-3 py-2 text-right">{t.exit_price ?? "—"}</td>
                              <td className={`px-3 py-2 text-right font-medium ${t.profit_loss != null && t.profit_loss >= 0 ? "text-green-400" : "text-red-400"}`}>
                                {t.profit_loss != null ? fmt(t.profit_loss) : "—"}
                              </td>
                              <td className={`px-3 py-2 text-right ${r != null && r >= 0 ? "text-green-400" : "text-red-400"}`}>
                                {r != null ? `${r >= 0 ? "+" : ""}${r.toFixed(2)}R` : "—"}
                              </td>
                              <td className="px-3 py-2 text-gray-400">{format(new Date(t.open_time), "dd.MM.yy HH:mm")}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
                </>
              )}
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
                    value: `${streakData.currentStreak} ${streakData.isLastWin ? "побед" : "потерь"}`,
                    cls: streakData.isLastWin ? "text-green-400" : "text-red-400",
                    sub: streakData.isLastWin ? "Продолжаешь выигрывать" : "Осторожно — полоса потерь",
                  },
                  { label: "Макс серия побед", value: `${streakData.maxWin}`, cls: "text-green-400", sub: "Подряд" },
                  { label: "Макс серия потерь", value: `${streakData.maxLoss}`, cls: "text-red-400", sub: "Подряд" },
                  {
                    label: "Макс просадка",
                    value: `${streakData.maxDD.toFixed(1)}%`,
                    cls: streakData.maxDD > 10 ? "text-red-400" : streakData.maxDD > 5 ? "text-yellow-400" : "text-green-400",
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
              {streakData.avgR !== null && (
                <div className="bg-gray-900 border border-gray-800 rounded-xl p-5 flex items-center gap-6">
                  <div>
                    <p className="text-xs text-gray-500 mb-1">Средний R-Multiple</p>
                    <p className={`text-3xl font-bold ${streakData.avgR >= 0 ? "text-green-400" : "text-red-400"}`}>
                      {streakData.avgR >= 0 ? "+" : ""}{streakData.avgR.toFixed(2)}R
                    </p>
                    <p className="text-xs text-gray-600 mt-1">По трейдам с заданным SL и выходом</p>
                  </div>
                  <div className="flex-1">
                    <p className="text-xs text-gray-500 mb-2">Что означает R-Multiple</p>
                    <p className="text-sm text-gray-400">
                      {streakData.avgR >= 2 ? "Отличный риск-менеджмент — зарабатываешь в 2+ раза больше риска" :
                       streakData.avgR >= 1 ? "Хороший R — зарабатываешь больше чем рискуешь" :
                       streakData.avgR >= 0 ? "R меньше 1 — стоит улучшить соотношение риск/прибыль" :
                       "Отрицательный R — убыточная система, пересмотри подход"}
                    </p>
                  </div>
                </div>
              )}

              {/* Drawdown + R distribution — reorderable */}
              {streaksOrder.map((key) => {
                if (key === "dd" && streakData.ddSeries.length > 1) return (
                  <ResizableChart key="dd" title="Просадка от пика (%)" defaultHeight={200} dragProps={makeDragProps("dd", setStreaksOrder)}>
                    {(h) => (
                      <ResponsiveContainer width="100%" height={h}>
                        <LineChart data={streakData.ddSeries}>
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
                if (key === "rdist" && closedTrades.length > 0) {
                  const rData = closedTrades.map((t) => ({ r: rMultiple(t) })).filter((x) => x.r !== null);
                  if (rData.length === 0) return null;
                  const buckets: Record<string, number> = { "<-2R": 0, "-2R~-1R": 0, "-1R~0": 0, "0~1R": 0, "1R~2R": 0, ">2R": 0 };
                  for (const { r } of rData) {
                    const rv = r!;
                    if (rv < -2) buckets["<-2R"]++;
                    else if (rv < -1) buckets["-2R~-1R"]++;
                    else if (rv < 0) buckets["-1R~0"]++;
                    else if (rv < 1) buckets["0~1R"]++;
                    else if (rv < 2) buckets["1R~2R"]++;
                    else buckets[">2R"]++;
                  }
                  const chartData = Object.entries(buckets).map(([label, count]) => ({ label, count }));
                  return (
                  <ResizableChart key="rdist" title="Распределение R-Multiple" defaultHeight={180} dragProps={makeDragProps("rdist", setStreaksOrder)}>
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
          {closedTrades.length === 0 ? (
            <div className="text-center text-gray-500 py-16">Нет закрытых сделок</div>
          ) : (
            <>
              {/* By day of week */}
              <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
                <h3 className="font-semibold mb-1">Вин рейт по дням недели</h3>
                <p className="text-xs text-gray-500 mb-4">По времени открытия сделки · кликни на день чтобы увидеть трейды</p>
                <div className="grid grid-cols-7 gap-2">
                  {timeStats.byDay.map(({ day, dayIdx, winRate, trades: cnt, pnl }) => {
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

              {/* Trades for selected day */}
              {selectedDayIdx !== null && (() => {
                const dayTrades = closedTrades.filter((t) => new Date(t.open_time).getDay() === selectedDayIdx);
                const dayName = DAY_NAMES[selectedDayIdx];
                const dayPnl = dayTrades.reduce((s, t) => s + t.profit_loss!, 0);
                const dayWins = dayTrades.filter((t) => t.profit_loss! > 0).length;
                return (
                  <div className="bg-gray-900 border border-blue-800/50 rounded-xl p-5">
                    <div className="flex items-center justify-between mb-4">
                      <div>
                        <h3 className="font-semibold">Трейды — {dayName}</h3>
                        <p className="text-xs text-gray-500 mt-0.5">
                          {dayTrades.length} трейдов · {dayWins}W / {dayTrades.length - dayWins}L ·{" "}
                          <span className={dayPnl >= 0 ? "text-green-400" : "text-red-400"}>
                            {dayPnl >= 0 ? "+" : ""}${dayPnl.toFixed(2)}
                          </span>
                        </p>
                      </div>
                      <button onClick={() => setSelectedDayIdx(null)} className="text-gray-500 hover:text-white">
                        <X size={18} />
                      </button>
                    </div>
                    <div className="space-y-1 max-h-80 overflow-y-auto">
                      {dayTrades.sort((a, b) => new Date(b.open_time).getTime() - new Date(a.open_time).getTime()).map((t) => (
                        <div
                          key={t.id}
                          onClick={() => { setEditTrade(t); setShowTradeModal(true); }}
                          className="flex items-center gap-3 px-3 py-2.5 rounded-lg hover:bg-gray-800 cursor-pointer transition-colors"
                        >
                          <span className={`px-1.5 py-0.5 rounded text-xs font-medium ${t.direction === "buy" ? "bg-green-900 text-green-300" : "bg-red-900 text-red-300"}`}>
                            {t.direction.toUpperCase()}
                          </span>
                          <span className="text-sm font-medium w-24 truncate">{t.symbol}</span>
                          <span className="text-xs text-gray-500">{format(new Date(t.open_time), "dd.MM.yy HH:mm")}</span>
                          <span className="text-xs text-gray-500 ml-auto">{t.lots} лот</span>
                          <span className={`text-sm font-medium w-20 text-right ${t.profit_loss! >= 0 ? "text-green-400" : "text-red-400"}`}>
                            {t.profit_loss! >= 0 ? "+" : ""}${t.profit_loss!.toFixed(2)}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                );
              })()}

              {/* By hour */}
              <ResizableChart title="Вин рейт по часам" subtitle="В какое время торгуешь лучше всего" defaultHeight={200}>
                {(h) => (
                  <ResponsiveContainer width="100%" height={h}>
                    <BarChart data={timeStats.byHour} barSize={14}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#374151" />
                      <XAxis dataKey="hour" tick={{ fontSize: 10, fill: "#9ca3af" }} />
                      <YAxis domain={[0, 100]} tick={{ fontSize: 10, fill: "#9ca3af" }} tickFormatter={(v) => `${v}%`} />
                      <Tooltip
                        contentStyle={{ background: "#1f2937", border: "1px solid #374151", borderRadius: 8 }}
                        formatter={(v: unknown, name: unknown) => name === "winRate" ? [`${v}%`, "Вин рейт"] : [`${v}`, "Сделок"]}
                      />
                      <Bar dataKey="winRate" name="winRate" radius={[3, 3, 0, 0]}>
                        {timeStats.byHour.map((entry, i) => (
                          <Cell key={i} fill={winBg(entry.winRate)} />
                        ))}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                )}
              </ResizableChart>

              {/* Best/worst time summary */}
              {timeStats.byHour.length > 0 && (() => {
                const sorted = [...timeStats.byHour].filter((h) => h.trades >= 2).sort((a, b) => b.winRate - a.winRate);
                if (sorted.length === 0) return null;
                const best = sorted[0];
                const worst = sorted[sorted.length - 1];
                const bestDay = [...timeStats.byDay].filter((d) => d.trades >= 2).sort((a, b) => b.winRate - a.winRate)[0];
                const worstDay = [...timeStats.byDay].filter((d) => d.trades >= 2).sort((a, b) => a.winRate - b.winRate)[0];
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
