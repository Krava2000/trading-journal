"use client";
import { useState, useMemo, useRef, useCallback, useSyncExternalStore } from "react";
import api from "@/lib/api";
import { useTrades, useAccounts, useAnalytics } from "@/lib/queries";
import { Trade, Account } from "@/lib/types";
import { tradePnL } from "@/lib/pnl";
import TradeCalendar from "@/components/TradeCalendar";
import ChartModal from "@/components/ChartModal";
import dynamic from "next/dynamic";
import { format, startOfMonth, endOfMonth, subDays, addDays } from "date-fns";

// recharts is code-split out of the calendar route's first-load JS (see _charts.tsx).
const CalLoadingBox = () => <div className="h-full w-full" />;
const DailyPnlChart = dynamic(() => import("./_charts").then((m) => m.DailyPnlChart), { ssr: false, loading: CalLoadingBox });
const EquityChart = dynamic(() => import("./_charts").then((m) => m.EquityChart), { ssr: false, loading: CalLoadingBox });
const DrawdownChart = dynamic(() => import("./_charts").then((m) => m.DrawdownChart), { ssr: false, loading: CalLoadingBox });
const TimePerfChart = dynamic(() => import("./_charts").then((m) => m.TimePerfChart), { ssr: false, loading: CalLoadingBox });
import { fmtTradeTime, toAccountTime } from "@/lib/tradeTime";
import { Maximize2, GripHorizontal, RotateCcw } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Badge } from "@/components/ui/badge";
import { useT } from "@/lib/useT";
import { useCurrency } from "@/lib/useCurrency";
import { chartDateFormatters } from "@/lib/utils";
import { useIsMobile } from "@/hooks/useIsMobile";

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

// Sizes live in a module-level store backed by localStorage and read through
// useSyncExternalStore: the server snapshot is DEFAULTS, the first client read
// lazily loads the saved sizes, and React swaps them in right after hydration
// without a mismatch (replaces the old load-in-effect + setState pattern).
let sizesCache: SizesMap | null = null;
const sizeListeners = new Set<() => void>();

const readSizes = (): SizesMap => {
  if (sizesCache !== null) return sizesCache;
  let loaded: SizesMap;
  try {
    const saved = localStorage.getItem("chartSizes");
    loaded = saved ? { ...DEFAULTS, ...JSON.parse(saved) } : { ...DEFAULTS };
  } catch {
    loaded = { ...DEFAULTS };
  }
  sizesCache = loaded;
  return loaded;
};
const readServerSizes = (): SizesMap => DEFAULTS;
const subscribeSizes = (cb: () => void) => {
  sizeListeners.add(cb);
  return () => sizeListeners.delete(cb);
};
const writeSizes = (next: SizesMap, persist: boolean) => {
  sizesCache = next;
  // Live drag updates skip the localStorage write: the resize handle coalesces
  // them to one per animation frame, and a synchronous JSON.stringify +
  // localStorage write per mousemove (~60/sec) was measurably janky.
  // Persistence happens once on mouseup via setSize.
  if (persist) {
    try { localStorage.setItem("chartSizes", JSON.stringify(next)); } catch { /* ignore */ }
  }
  sizeListeners.forEach((l) => l());
};

function useChartSizes() {
  const sizes = useSyncExternalStore(subscribeSizes, readSizes, readServerSizes);

  const setSizeLive = useCallback((id: string, size: ChartSize) => {
    writeSizes({ ...readSizes(), [id]: size }, false);
  }, []);

  const setSize = useCallback((id: string, size: ChartSize) => {
    writeSizes({ ...readSizes(), [id]: size }, true);
  }, []);

  const resetSize = useCallback((id: string) => {
    writeSizes({ ...readSizes(), [id]: DEFAULTS[id] ?? { width: null, height: 160 } }, true);
  }, []);

  return { sizes, setSize, setSizeLive, resetSize };
}

// ── Resizable wrapper ─────────────────────────────────────────────────────────

function ResizableCard({
  id, size, onResize, onResizeLive, onReset, children,
}: {
  id: string;
  size: ChartSize;
  onResize: (id: string, s: ChartSize) => void;
  onResizeLive: (id: string, s: ChartSize) => void;
  onReset: (id: string) => void;
  children: React.ReactNode;
}) {
  const t = useT();
  const isMobile = useIsMobile();
  const containerRef = useRef<HTMLDivElement>(null);
  const dragRef = useRef<{ x: number; y: number; w: number; h: number } | null>(null);

  const isCustom = size.width !== DEFAULTS[id]?.width || size.height !== DEFAULTS[id]?.height;

  function onMouseDown(e: React.MouseEvent) {
    e.preventDefault();
    const rect = containerRef.current!.getBoundingClientRect();
    const start = {
      x: e.clientX,
      y: e.clientY,
      w: size.width ?? rect.width,
      h: size.height,
    };
    dragRef.current = start;
    let latest: ChartSize = { width: start.w, height: start.h };
    let rafId: number | null = null;

    function onMove(ev: MouseEvent) {
      latest = {
        width: Math.max(220, start.w + (ev.clientX - start.x)),
        height: Math.max(80, start.h + (ev.clientY - start.y)),
      };
      // Coalesce to one state update per frame (no localStorage write here).
      if (rafId == null) {
        rafId = requestAnimationFrame(() => {
          rafId = null;
          onResizeLive(id, latest);
        });
      }
    }

    function onUp() {
      dragRef.current = null;
      if (rafId != null) cancelAnimationFrame(rafId);
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
      // Single persist on release.
      onResize(id, latest);
    }

    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  }

  return (
    <Card
      ref={containerRef}
      className="relative max-md:w-full max-w-full"
      style={{
        width: !isMobile && size.width ? size.width : undefined,
        flexShrink: !isMobile && size.width ? 0 : undefined,
        flex: !isMobile && size.width ? "none" : "1 1 0%",
        minWidth: isMobile ? 0 : 220,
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
          className="hidden md:inline-flex absolute top-2 right-8 text-muted-foreground hover:text-foreground z-10"
        >
          <RotateCcw size={11} />
        </Button>
      )}

      {/* Resize handle — bottom-right corner */}
      <div
        onMouseDown={onMouseDown}
        title={t("calendar.resizeHandle")}
        className="absolute bottom-0 right-0 w-5 h-5 cursor-se-resize hidden md:flex items-end justify-end p-1 text-muted-foreground hover:text-foreground transition-colors rounded-br-xl select-none"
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
function ChartCard({ id, title, hasData, renderChart, renderExpanded, sizes, setSize, setSizeLive, resetSize, expandedChart, setExpandedChart, noDataText }: {
  id: string; title: string; hasData: boolean;
  renderChart: (h: number) => React.ReactNode;
  renderExpanded: () => React.ReactNode;
  sizes: SizesMap;
  setSize: (id: string, size: ChartSize) => void;
  setSizeLive: (id: string, size: ChartSize) => void;
  resetSize: (id: string) => void;
  expandedChart: string | null;
  setExpandedChart: (v: string | null) => void;
  noDataText: string;
}) {
  const h = sizes[id]?.height ?? 160;
  return (
    <ResizableCard id={id} size={sizes[id] ?? DEFAULTS[id]} onResize={setSize} onResizeLive={setSizeLive} onReset={resetSize}>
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
  const { sizes, setSize, setSizeLive, resetSize } = useChartSizes();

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

  // Jump to the month of the most recent trade once on first load ("adjust
  // state during render" — skips the wasted commit+refetch of an effect pass).
  if (!initedMonth && recentTradesAll.length > 0) {
    const latest = recentTradesAll[0];
    setCurrentMonth(new Date(latest.close_time || latest.open_time));
    setInitedMonth(true);
  }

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

  function renderDailyPnl(height: number) {
    return <div style={{ height }}><DailyPnlChart data={dailyPnl} currSym={currSym} /></div>;
  }

  function renderEquity(height: number) {
    return <div style={{ height }}><EquityChart data={equityCurve} currSym={currSym} dateFmt={equityDateFmt} /></div>;
  }

  function renderDrawdown(height: number) {
    return <div style={{ height }}><DrawdownChart data={drawdownData} dateFmt={drawdownDateFmt} /></div>;
  }

  function renderTimePerf(height: number) {
    return <div style={{ height }}><TimePerfChart data={timePerf} currSym={currSym} /></div>;
  }

  return (
    <div className="p-3 sm:p-5 space-y-4">
      {/* Top row — flex so cards can have independent widths */}
      <div className="flex flex-col md:flex-row gap-4 items-stretch md:items-start md:flex-wrap">
        <ChartCard id="daily" title="Net daily P&L" hasData={dailyPnl.length > 0}
          renderChart={(h) => renderDailyPnl(h)}
          renderExpanded={() => renderDailyPnl(400)}
          sizes={sizes} setSize={setSize} setSizeLive={setSizeLive} resetSize={resetSize}
          expandedChart={expandedChart} setExpandedChart={setExpandedChart} noDataText={t("overview.noData")} />

        {/* Recent trades */}
        <ResizableCard id="recent" size={sizes.recent ?? DEFAULTS.recent} onResize={setSize} onResizeLive={setSizeLive} onReset={resetSize}>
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
          sizes={sizes} setSize={setSize} setSizeLive={setSizeLive} resetSize={resetSize}
          expandedChart={expandedChart} setExpandedChart={setExpandedChart} noDataText={t("overview.noData")} />
      </div>

      {/* Bottom row */}
      <div className="flex flex-col lg:flex-row gap-4 items-stretch lg:items-start">
        <div className="flex-1 min-w-0">
          <TradeCalendar
            trades={trades}
            accounts={accounts}
            onTradeUpdated={loadTrades}
            currentMonth={currentMonth}
            onMonthChange={setCurrentMonth}
          />
        </div>

        <div className="space-y-4 w-full lg:w-auto" style={{ flexShrink: 0 }}>
          <ChartCard id="drawdown" title="Drawdown" hasData={drawdownData.length > 0}
            renderChart={(h) => renderDrawdown(h)}
            renderExpanded={() => renderDrawdown(400)}
            sizes={sizes} setSize={setSize} setSizeLive={setSizeLive} resetSize={resetSize}
            expandedChart={expandedChart} setExpandedChart={setExpandedChart} noDataText={t("overview.noData")} />

          <ChartCard id="timeperf" title="Trade time performance" hasData={timePerf.length > 0}
            renderChart={(h) => renderTimePerf(h)}
            renderExpanded={() => renderTimePerf(400)}
            sizes={sizes} setSize={setSize} setSizeLive={setSizeLive} resetSize={resetSize}
            expandedChart={expandedChart} setExpandedChart={setExpandedChart} noDataText={t("overview.noData")} />
        </div>
      </div>
    </div>
  );
}
