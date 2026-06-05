"use client";
import { useEffect, useState, useMemo, useRef, useCallback } from "react";
import api from "@/lib/api";
import { useTrades, useAccounts, useAnalytics } from "@/lib/queries";
import { Trade, Account } from "@/lib/types";
import { tradePnL } from "@/lib/pnl";
import TradeCalendar from "@/components/TradeCalendar";
import ChartModal from "@/components/ChartModal";
import {
  BarChart, Bar, Cell, LineChart, Line, ScatterChart, Scatter,
  XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, ReferenceLine, Area, AreaChart,
} from "recharts";
import { format, startOfMonth, endOfMonth, subDays, addDays } from "date-fns";
import { fmtTradeTime, toAccountTime } from "@/lib/tradeTime";
import { Maximize2, GripHorizontal, RotateCcw } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Badge } from "@/components/ui/badge";
import { useT } from "@/lib/useT";
import { useCurrency } from "@/lib/useCurrency";
import { chartDateFormatters } from "@/lib/utils";

// ── Chart size persistence ────────────────────────────────────────────────────

type ChartSize = { width: number | null; height: number };
type SizesMap = Record<string, ChartSize>;

const DEFAULTS: SizesMap = {
  daily:    { width: null, height: 160 },
  recent:   { width: null, height: 160 },
  equity:   { width: null, height: 160 },
  drawdown: { width: null, height: 180 },
  timeperf: { width: null, height: 180 },
};

function useChartSizes() {
  const [sizes, setSizes] = useState<SizesMap>({ ...DEFAULTS });

  useEffect(() => {
    try {
      const saved = localStorage.getItem("chartSizes");
      if (saved) setSizes({ ...DEFAULTS, ...JSON.parse(saved) });
    } catch {
      // ignore
    }
  }, []);

  const setSize = useCallback((id: string, size: ChartSize) => {
    setSizes((prev) => {
      const next = { ...prev, [id]: size };
      localStorage.setItem("chartSizes", JSON.stringify(next));
      return next;
    });
  }, []);

  const resetSize = useCallback((id: string) => {
    setSizes((prev) => {
      const next = { ...prev, [id]: DEFAULTS[id] ?? { width: null, height: 160 } };
      localStorage.setItem("chartSizes", JSON.stringify(next));
      return next;
    });
  }, []);

  return { sizes, setSize, resetSize };
}

// ── Resizable wrapper ─────────────────────────────────────────────────────────

function ResizableCard({
  id, size, onResize, onReset, children,
}: {
  id: string;
  size: ChartSize;
  onResize: (id: string, s: ChartSize) => void;
  onReset: (id: string) => void;
  children: React.ReactNode;
}) {
  const t = useT();
  const containerRef = useRef<HTMLDivElement>(null);
  const dragRef = useRef<{ x: number; y: number; w: number; h: number } | null>(null);
  const isCustom = size.width !== DEFAULTS[id]?.width || size.height !== DEFAULTS[id]?.height;

  function onMouseDown(e: React.MouseEvent) {
    e.preventDefault();
    const rect = containerRef.current!.getBoundingClientRect();
    dragRef.current = {
      x: e.clientX,
      y: e.clientY,
      w: size.width ?? rect.width,
      h: size.height,
    };

    function onMove(ev: MouseEvent) {
      if (!dragRef.current) return;
      const dw = ev.clientX - dragRef.current.x;
      const dh = ev.clientY - dragRef.current.y;
      onResize(id, {
        width: Math.max(220, dragRef.current.w + dw),
        height: Math.max(80, dragRef.current.h + dh),
      });
    }

    function onUp() {
      dragRef.current = null;
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    }

    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  }

  return (
    <Card
      ref={containerRef}
      className="relative"
      style={{
        width: size.width ? size.width : undefined,
        flexShrink: size.width ? 0 : undefined,
        flex: size.width ? "none" : "1 1 0%",
        minWidth: 220,
      }}
    >
      {children}

      {/* Reset button — shown when size is custom */}
      {isCustom && (
        <Button
          variant="ghost"
          size="icon-xs"
          onClick={() => onReset(id)}
          title={t("calendar.resetSize")}
          className="absolute top-2 right-8 text-muted-foreground hover:text-foreground z-10"
        >
          <RotateCcw size={11} />
        </Button>
      )}

      {/* Resize handle — bottom-right corner */}
      <div
        onMouseDown={onMouseDown}
        title={t("calendar.resizeHandle")}
        className="absolute bottom-0 right-0 w-5 h-5 cursor-se-resize flex items-end justify-end p-1 text-muted-foreground hover:text-foreground transition-colors rounded-br-xl select-none"
      >
        <GripHorizontal size={12} style={{ transform: "rotate(45deg)" }} />
      </div>
    </Card>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

// ── Expandable, resizable chart card ──────────────────────────────────────────
// Module scope (NOT inside CalendarPage): a stable component identity so React
// reconciles on each parent render instead of unmounting + remounting the whole
// recharts subtree (expensive ResizeObserver re-measure + SVG re-layout).
function ChartCard({ id, title, hasData, renderChart, renderExpanded, sizes, setSize, resetSize, expandedChart, setExpandedChart, noDataText }: {
  id: string; title: string; hasData: boolean;
  renderChart: (h: number) => React.ReactNode;
  renderExpanded: () => React.ReactNode;
  sizes: SizesMap;
  setSize: (id: string, size: ChartSize) => void;
  resetSize: (id: string) => void;
  expandedChart: string | null;
  setExpandedChart: (v: string | null) => void;
  noDataText: string;
}) {
  const h = sizes[id]?.height ?? 160;
  return (
    <ResizableCard id={id} size={sizes[id] ?? DEFAULTS[id]} onResize={setSize} onReset={resetSize}>
      <CardContent className="p-4">
        <div className="flex items-center justify-between mb-3">
          <p className="text-xs font-semibold text-muted-foreground">{title}</p>
          {hasData && (
            <Button
              variant="ghost"
              size="icon-xs"
              onClick={() => setExpandedChart(id)}
              className="text-muted-foreground hover:text-foreground mr-4"
            >
              <Maximize2 size={13} />
            </Button>
          )}
        </div>
        {hasData ? renderChart(h) : (
          <div style={{ height: h }} className="flex items-center justify-center text-muted-foreground text-sm">
            {noDataText}
          </div>
        )}
      </CardContent>
      {expandedChart === id && (
        <ChartModal title={title} onClose={() => setExpandedChart(null)}>
          {renderExpanded()}
        </ChartModal>
      )}
    </ResizableCard>
  );
}


export default function CalendarPage() {
  const t = useT();
  const { symbol: currSym, formatNoSign: fmtAbs, convert } = useCurrency();
  const { data: accounts = [] } = useAccounts();
  const [activeTab, setActiveTab] = useState<"recent" | "open">("recent");
  const [expandedChart, setExpandedChart] = useState<string | null>(null);
  const { sizes, setSize, resetSize } = useChartSizes();

  // Calendar month state is lifted here so the data fetch below can scope
  // trades to the visible month. Before this refactor the page loaded up to
  // 2000 trades across all history just to render one month of cells.
  const [currentMonth, setCurrentMonth] = useState<Date>(new Date());
  const [initedMonth, setInitedMonth] = useState(false);

  // Tiny fetches for the sidebar tabs and the one-shot month auto-jump.
  // `recentData` doubles as the "latest trade" probe for the initial month.
  const { data: recentData } = useTrades({ pageSize: 10 });
  const { data: openData } = useTrades({ pageSize: 200, status: "open" });
  const recentTradesAll = useMemo(() => recentData?.items ?? [], [recentData]);
  const openTrades = useMemo(() => openData?.items ?? [], [openData]);

  // Jump to the month of the most recent trade once on first load.
  useEffect(() => {
    if (!initedMonth && recentTradesAll.length > 0) {
      const latest = recentTradesAll[0];
      setCurrentMonth(new Date(latest.close_time || latest.open_time));
      setInitedMonth(true);
    }
  }, [recentTradesAll, initedMonth]);

  // Month-scoped fetch. Pad ±10 days: the calendar grid renders partial
  // weeks from neighbouring months, and a trade opened late on the 31st
  // may close on the 1st of the next month.
  const fromDate = format(subDays(startOfMonth(currentMonth), 10), "yyyy-MM-dd");
  const toDate = format(addDays(endOfMonth(currentMonth), 10), "yyyy-MM-dd");
  const { data: tradesData } = useTrades({
    pageSize: 2000,
    fromDate,
    toDate,
  });
  const trades = tradesData?.items ?? [];

  function loadTrades() {
    // no-op: data is managed by TanStack Query
  }

  const closedTrades = useMemo(
    () => trades.filter((t) => t.profit_loss != null && t.close_time).sort(
      (a, b) => new Date(a.close_time!).getTime() - new Date(b.close_time!).getTime()
    ),
    [trades]
  );

  const dailyPnl = useMemo(() => {
    const map = new Map<string, number>();
    closedTrades.forEach((t) => {
      const key = fmtTradeTime(t, "MM/dd/yy", "close");
      map.set(key, (map.get(key) || 0) + convert(tradePnL(t)!, t.currency));
    });
    return Array.from(map.entries()).map(([date, pnl]) => ({ date, pnl: parseFloat(pnl.toFixed(2)) }));
  }, [closedTrades, convert]);

  const totalInitialBalance = useMemo(() =>
    accounts.reduce((s, a) => s + convert(a.initial_balance, a.currency), 0),
    [accounts, convert]
  );

  // The server equity series sums P&L in each trade's native currency without
  // conversion. When all accounts share one currency we can convert it correctly
  // (matching the per-trade daily-P&L bars); mixed-currency falls back to USD —
  // the same unavoidable limitation as the server-side aggregation itself.
  const acctCurrency = useMemo(() => {
    const curs = new Set(accounts.map((a) => a.currency));
    return curs.size === 1 ? [...curs][0] : null;
  }, [accounts]);

  // Equity curve from the server-computed series so the running balance reflects
  // the FULL trade history, not just the ±10-day window the calendar loads for
  // its grid (accumulating from totalInitialBalance over only the month-scoped
  // trades dropped everything before the visible month). analytics.equity_curve
  // is cumulative P&L (from 0) in trade currency; add the converted initial
  // balance to show absolute account balance, mirroring drawdownData below.
  const { data: analytics } = useAnalytics();
  const equityCurve = useMemo(
    () => (analytics?.equity_curve ?? []).map((d: { date: string; equity: number }) => ({
      date: d.date,
      balance: parseFloat((totalInitialBalance + convert(d.equity, acctCurrency)).toFixed(2)),
    })),
    [analytics?.equity_curve, totalInitialBalance, convert, acctCurrency],
  );
  const equityDateFmt = useMemo(() => chartDateFormatters(equityCurve.map((d) => d.date)), [equityCurve]);

  // Drawdown: % decline from historical equity peak. Uses the server-computed
  // series so the peak walks the full trade history, not just the month
  // window the calendar loads for its grid. Negated so the area dips below 0.
  const drawdownData = useMemo(
    () => (analytics?.streaks?.drawdown_series ?? []).map((d: { date: string; dd: number }) => ({
      date: d.date,
      drawdown: -d.dd,
    })),
    [analytics?.streaks],
  );
  const drawdownDateFmt = useMemo(() => chartDateFormatters(drawdownData.map((d) => d.date)), [drawdownData]);

  const timePerf = useMemo(() => closedTrades.map((t) => {
    const d = toAccountTime(t.open_time, t.account_timezone);
    const pnl = convert(tradePnL(t)!, t.currency);
    return { time: d.getHours() * 60 + d.getMinutes(), pnl, win: pnl >= 0 };
  }), [closedTrades, convert]);

  // Recent tab shows the 10 most recent trades globally (not scoped to the
  // currently-viewed month), so use the dedicated small fetch.
  const recentTrades = recentTradesAll;

  function formatMins(mins: number) {
    return `${Math.floor(mins / 60).toString().padStart(2, "0")}:${(mins % 60).toString().padStart(2, "0")}`;
  }

  const tt = {
    contentStyle: { background: "#111827", border: "1px solid #374151", borderRadius: 8, fontSize: 11, color: "#e5e7eb" },
    labelStyle: { color: "#9ca3af" },
  };

  function renderDailyPnl(height: number) {
    return (
      <ResponsiveContainer width="100%" height={height}>
        <BarChart data={dailyPnl} barSize={6}>
          <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" vertical={false} />
          <XAxis dataKey="date" tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} interval="preserveStartEnd" />
          <YAxis tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} axisLine={false}
            tickFormatter={(v) => `${currSym}${Math.abs(v) >= 1000 ? (v / 1000).toFixed(0) + "k" : v}`} />
          <Tooltip {...tt} formatter={(v) => [`${currSym}${Number(v)}`, "P&L"]} />
          <ReferenceLine y={0} stroke="#374151" />
          <Bar dataKey="pnl" radius={[2, 2, 0, 0]}>
            {dailyPnl.map((e, i) => <Cell key={i} fill={e.pnl >= 0 ? "#22c55e" : "#ef4444"} />)}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    );
  }

  function renderEquity(height: number) {
    return (
      <ResponsiveContainer width="100%" height={height}>
        <LineChart data={equityCurve}>
          <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
          <XAxis dataKey="date" tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} interval="preserveStartEnd" tickFormatter={equityDateFmt.tick} />
          <YAxis tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} axisLine={false}
            tickFormatter={(v) => `${currSym}${Math.abs(v) >= 1000 ? (v / 1000).toFixed(0) + "k" : v}`} />
          <Tooltip {...tt} formatter={(v) => [`${currSym}${Number(v).toFixed(2)}`, "Balance"]} labelFormatter={equityDateFmt.label} />
          <Line type="monotone" dataKey="balance" stroke="#6366f1" strokeWidth={2} dot={false} />
        </LineChart>
      </ResponsiveContainer>
    );
  }

  function renderDrawdown(height: number) {
    return (
      <ResponsiveContainer width="100%" height={height}>
        <AreaChart data={drawdownData}>
          <defs>
            <linearGradient id="ddGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="5%" stopColor="#ef4444" stopOpacity={0.3} />
              <stop offset="95%" stopColor="#ef4444" stopOpacity={0} />
            </linearGradient>
          </defs>
          <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
          <XAxis dataKey="date" tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} interval="preserveStartEnd" tickFormatter={drawdownDateFmt.tick} />
          <YAxis tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} axisLine={false}
            tickFormatter={(v) => `${v}%`} />
          <Tooltip {...tt} formatter={(v) => [`${Number(v).toFixed(2)}%`, "Drawdown"]} labelFormatter={drawdownDateFmt.label} />
          <Area type="monotone" dataKey="drawdown" stroke="#ef4444" strokeWidth={1.5} fill="url(#ddGrad)" />
        </AreaChart>
      </ResponsiveContainer>
    );
  }

  function renderTimePerf(height: number) {
    return (
      <ResponsiveContainer width="100%" height={height}>
        <ScatterChart>
          <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
          <XAxis dataKey="time" type="number" domain={[0, 1440]} tick={{ fontSize: 9, fill: "#6b7280" }}
            tickLine={false} tickFormatter={formatMins} ticks={[0, 360, 720, 1080, 1440]} />
          <YAxis dataKey="pnl" tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} axisLine={false}
            tickFormatter={(v) => `${currSym}${v}`} />
          <Tooltip {...tt} formatter={(v, name) =>
            name === "time" ? [formatMins(Number(v)), "Time"] : [`${currSym}${Number(v).toFixed(2)}`, "P&L"]} />
          <Scatter data={timePerf.filter((t) => t.win)} fill="#22c55e" opacity={0.7} r={3} />
          <Scatter data={timePerf.filter((t) => !t.win)} fill="#ef4444" opacity={0.7} r={3} />
        </ScatterChart>
      </ResponsiveContainer>
    );
  }

  return (
    <div className="p-5 space-y-4">
      {/* Top row — flex so cards can have independent widths */}
      <div className="flex gap-4 items-start flex-wrap">
        <ChartCard id="daily" title="Net daily P&L" hasData={dailyPnl.length > 0}
          renderChart={(h) => renderDailyPnl(h)}
          renderExpanded={() => renderDailyPnl(400)}
          sizes={sizes} setSize={setSize} resetSize={resetSize}
          expandedChart={expandedChart} setExpandedChart={setExpandedChart} noDataText={t("overview.noData")} />

        {/* Recent trades */}
        <ResizableCard id="recent" size={sizes.recent ?? DEFAULTS.recent} onResize={setSize} onReset={resetSize}>
          <CardContent className="p-4">
            <Tabs value={activeTab} onValueChange={(v) => setActiveTab(v as "recent" | "open")}>
              <TabsList variant="line" className="mb-3">
                <TabsTrigger value="recent" className="text-xs">{t("calendar.recentTrades")}</TabsTrigger>
                <TabsTrigger value="open" className="text-xs">{t("calendar.openPositions")} ({openTrades.length})</TabsTrigger>
              </TabsList>
            </Tabs>
            <div className="space-y-1 overflow-y-auto" style={{ height: sizes.recent?.height ?? 200 }}>
              {(activeTab === "recent" ? recentTrades : openTrades).map((t) => (
                <div key={t.id} className="flex items-center justify-between text-xs py-1">
                  <span className="text-muted-foreground w-20">{fmtTradeTime(t, "MM/dd/yyyy")}</span>
                  <span className="font-medium flex-1 text-center">{t.symbol}</span>
                  <span className={`font-semibold w-20 text-right ${
                    t.net_pnl == null ? "text-muted-foreground" : t.net_pnl >= 0 ? "text-green-400" : "text-red-400"
                  }`}>
                    {t.net_pnl != null ? fmtAbs(t.net_pnl, t.currency) : "—"}
                  </span>
                </div>
              ))}
              {(activeTab === "recent" ? recentTrades : openTrades).length === 0 && (
                <p className="text-center text-muted-foreground py-8 text-xs">{t("overview.noTrades")}</p>
              )}
            </div>
          </CardContent>
        </ResizableCard>

        <ChartCard id="equity" title="Account balance" hasData={equityCurve.length > 0}
          renderChart={(h) => renderEquity(h)}
          renderExpanded={() => renderEquity(400)}
          sizes={sizes} setSize={setSize} resetSize={resetSize}
          expandedChart={expandedChart} setExpandedChart={setExpandedChart} noDataText={t("overview.noData")} />
      </div>

      {/* Bottom row */}
      <div className="flex gap-4 items-start">
        <div className="flex-1 min-w-0">
          <TradeCalendar
            trades={trades}
            accounts={accounts}
            onTradeUpdated={loadTrades}
            currentMonth={currentMonth}
            onMonthChange={setCurrentMonth}
          />
        </div>

        <div className="space-y-4" style={{ flexShrink: 0 }}>
          <ChartCard id="drawdown" title="Drawdown" hasData={drawdownData.length > 0}
            renderChart={(h) => renderDrawdown(h)}
            renderExpanded={() => renderDrawdown(400)}
            sizes={sizes} setSize={setSize} resetSize={resetSize}
            expandedChart={expandedChart} setExpandedChart={setExpandedChart} noDataText={t("overview.noData")} />

          <ChartCard id="timeperf" title="Trade time performance" hasData={timePerf.length > 0}
            renderChart={(h) => renderTimePerf(h)}
            renderExpanded={() => renderTimePerf(400)}
            sizes={sizes} setSize={setSize} resetSize={resetSize}
            expandedChart={expandedChart} setExpandedChart={setExpandedChart} noDataText={t("overview.noData")} />
        </div>
      </div>
    </div>
  );
}
