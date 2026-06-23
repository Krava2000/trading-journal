"use client";
import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { Sparkles, Upload, Eye } from "lucide-react";
import { useMentorStore } from "@/store/mentor";
import { useLangStore } from "@/store/lang";
import TradeModal from "@/components/TradeModal";
import TradeCalendar from "@/components/TradeCalendar";
import PlanGate from "@/components/PlanGate";
import ChartModal from "@/components/ChartModal";
import { useQueryClient } from "@tanstack/react-query";
import { useAnalytics, useTrades, useAccounts, useMySubscription } from "@/lib/queries";
import { Trade, Account } from "@/lib/types";
import dynamic from "next/dynamic";
import { format, differenceInMinutes, startOfMonth, endOfMonth, startOfWeek, subDays, addDays } from "date-fns";

// recharts is code-split out of the overview route's first-load JS (see _charts.tsx).
const LoadingBox = () => <div className="h-full w-full" />;
const DailyPnlChart = dynamic(() => import("./_charts").then((m) => m.DailyPnlChart), { ssr: false, loading: LoadingBox });
const EquityChart = dynamic(() => import("./_charts").then((m) => m.EquityChart), { ssr: false, loading: LoadingBox });
const DrawdownChart = dynamic(() => import("./_charts").then((m) => m.DrawdownChart), { ssr: false, loading: LoadingBox });
import { fmtTradeTime } from "@/lib/tradeTime";
import {
  TrendingUp, TrendingDown, BarChart3,
  Target, Trophy, Flame, Zap, ArrowUpRight, ArrowDownRight,
  Maximize2, Info, X,
} from "lucide-react";
import { useCurrency } from "@/lib/useCurrency";
import { useDateAccountFilter } from "@/lib/useDateAccountFilter";
import { AccountMultiSelect } from "@/components/AccountMultiSelect";
import { chartDateFormatters } from "@/lib/utils";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useT } from "@/lib/useT";

// Net-result chart: aggregation period + which metric the bars show.
type PnlPeriod = "day" | "week" | "month";
type PnlMetric = "pnl" | "winrate" | "count" | "rr";
const PERIOD_LABEL: Record<PnlPeriod, string> = {
  day: "overview.byDays",
  week: "overview.byWeeks",
  month: "overview.byMonths",
};
const PNL_PERIOD_STORAGE = "dt_overview_pnl_period";
const PNL_METRIC_STORAGE = "dt_overview_pnl_metric";

// Inline labelled <select> rendered in the chart card header. Borderless so it
// reads like part of the title, not a form field.
function InlineLabeledSelect({ label, value, options, onChange }: {
  label: string;
  value: string;
  options: { value: string; label: string }[];
  onChange: (v: string) => void;
}) {
  return (
    <span className="text-xs font-semibold text-muted-foreground flex items-center gap-1">
      {label}
      <Select value={value} onValueChange={(v) => v && onChange(v)}>
        <SelectTrigger size="sm" className="h-7 gap-1 border-0 bg-transparent px-1.5 text-xs font-semibold text-foreground shadow-none hover:bg-muted/50 focus-visible:ring-0 dark:bg-transparent dark:hover:bg-muted/50">
          <SelectValue>{() => options.find((o) => o.value === value)?.label ?? ""}</SelectValue>
        </SelectTrigger>
        <SelectContent>
          {options.map((o) => (
            <SelectItem key={o.value} value={o.value} label={o.label}>{o.label}</SelectItem>
          ))}
        </SelectContent>
      </Select>
    </span>
  );
}

// ── Expandable chart card ─────────────────────────────────────────
// Module scope (NOT defined inside DashboardPage): a stable component identity so
// React reconciles on each parent render instead of unmounting + remounting the
// whole recharts subtree (ResizeObserver re-measure + SVG re-layout).
function ChartCard({ id, title, titleControl, hasData, renderChart, renderExpanded, className, expandedChart, setExpandedChart, noDataText }: {
  id: string; title: string; titleControl?: React.ReactNode; hasData: boolean; className?: string;
  renderChart: (h: number) => React.ReactNode;
  renderExpanded: () => React.ReactNode;
  expandedChart: string | null;
  setExpandedChart: (v: string | null) => void;
  noDataText: string;
}) {
  return (
    <Card className={className}>
      <CardContent className="p-4">
        <div className="flex items-center justify-between mb-3 gap-2">
          {titleControl ?? (
            <p className="text-xs font-semibold text-muted-foreground flex items-center gap-1.5">
              {title}
              <Info size={12} className="text-muted-foreground/50" />
            </p>
          )}
          {hasData && (
            <Button variant="ghost" size="icon-xs" onClick={() => setExpandedChart(id)} className="text-muted-foreground hover:text-foreground">
              <Maximize2 size={13} />
            </Button>
          )}
        </div>
        {hasData ? renderChart(180) : (
          <div className="h-[180px] flex items-center justify-center text-muted-foreground text-sm">{noDataText}</div>
        )}
      </CardContent>
      {expandedChart === id && (
        <ChartModal title={title} onClose={() => setExpandedChart(null)}>
          {renderExpanded()}
        </ChartModal>
      )}
    </Card>
  );
}


export default function DashboardPage() {
  const filter = useDateAccountFilter();
  const { accountIds, setAccountIds, fromDate, setFromDate, toDate, setToDate } = filter;
  const { data: analytics } = useAnalytics(filter.params.accountId, undefined, filter.params.fromDate, filter.params.toDate);
  const { data: accounts = [] } = useAccounts();
  const { data: recentData } = useTrades({
    accountId: filter.params.accountId,
    pageSize: 30,
    fromDate: filter.params.fromDate,
    toDate: filter.params.toDate,
  });
  const { data: sub } = useMySubscription();
  const isPro = (sub?.plan || "free") !== "free";
  // Unfiltered total-trades probe driving the welcome modal: we want to know
  // whether the user has ANY trades anywhere, independent of the page-level
  // account/date filter. page_size=1 keeps the payload tiny — only `.total`
  // is consulted.
  const { data: emptyProbe } = useTrades({ pageSize: 1 });
  const isMentorView = !!useMentorStore((s) => s.viewingStudentId);
  const lang = useLangStore((s) => s.lang);
  const router = useRouter();
  // Welcome-modal open state is *derived* from probe + dismiss flag — no
  // effect needed. Every fresh mount of /dashboard resets `welcomeDismissed`
  // to false, so the gate re-appears each time the user lands on Обзор
  // while empty. The dismiss flag only silences it for the current view.
  const [welcomeDismissed, setWelcomeDismissed] = useState(false);
  const welcomeOpen = !welcomeDismissed && !isMentorView && emptyProbe?.total === 0;
  const setWelcomeOpen = (open: boolean) => { if (!open) setWelcomeDismissed(true); };

  const openDemo = async () => {
    setWelcomeOpen(false);
    try {
      // Replays the landing-page demoLogin flow: POST /auth/demo with
      // credentials → backend rewrites the access_token cookie to the demo
      // user's session. We deliberately use same-tab navigation rather than
      // target="_blank": the cookie is shared across tabs of the same origin,
      // so a "demo in new tab" would silently overwrite the user's own
      // session in the original tab as soon as they clicked anything there.
      const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api"}/auth/demo?lang=${lang}`, { method: "POST", credentials: "include" });
      if (res.ok) window.location.href = "/dashboard";
    } catch { /* ignore — leaves them on Обзор */ }
  };
  const openImport = () => { setWelcomeOpen(false); router.push("/dashboard/accounts"); };
  const [editTrade, setEditTrade] = useState<Trade | null>(null);
  const [expandedChart, setExpandedChart] = useState<string | null>(null);
  // Net-result chart period + metric. Initialise to defaults so the server and
  // first client render agree — reading localStorage in the initialiser renders
  // the persisted value on the client but the default on the server (no
  // localStorage), which is a hydration mismatch. Restore prefs after mount.
  const [pnlPeriod, setPnlPeriod] = useState<PnlPeriod>("day");
  const [pnlMetric, setPnlMetric] = useState<PnlMetric>("pnl");
  useEffect(() => {
    try {
      const p = localStorage.getItem(PNL_PERIOD_STORAGE);
      if (p === "week" || p === "month") setPnlPeriod(p);
      const m = localStorage.getItem(PNL_METRIC_STORAGE);
      if (m === "winrate" || m === "count" || m === "rr") setPnlMetric(m);
    } catch { /* ignore (SSR or storage disabled) */ }
  }, []);
  // Persist on change (in the handler, not a watcher effect, so the mount-time
  // default never clobbers the stored value before the restore effect reads it).
  const changePeriod = (p: PnlPeriod) => { setPnlPeriod(p); try { localStorage.setItem(PNL_PERIOD_STORAGE, p); } catch { /* ignore */ } };
  const changeMetric = (m: PnlMetric) => { setPnlMetric(m); try { localStorage.setItem(PNL_METRIC_STORAGE, m); } catch { /* ignore */ } };
  const qc = useQueryClient();
  const t = useT();
  const { symbol: currSym, format: fmtCurrency, formatNoSign: fmtAbs, convert } = useCurrency();

  const a = analytics;
  const recentTrades = recentData?.items ?? [];
  // ── Server-computed data from analytics endpoint ───────────────────────
  const todayPnl = a?.today_stats?.pnl ?? 0;
  const todayCount = a?.today_stats?.count ?? 0;
  const weekPnl = a?.week_stats?.pnl ?? 0;
  const weekCount = a?.week_stats?.count ?? 0;
  // Analytics aggregates are summed server-side in each trade's native currency;
  // convert to the user's display currency so the charts match the (converted)
  // scalar cards and the currSym axis. When all accounts share one currency we
  // convert from it; mixed-currency falls back to USD (the unavoidable server-
  // aggregation limitation), matching the calendar page.
  const acctCurrency = useMemo(() => {
    const curs = new Set(accounts.map((acc) => acc.currency));
    return curs.size === 1 ? [...curs][0] : null;
  }, [accounts]);
  // Only pnl is currency-converted; count/wins are plain tallies.
  // Only pnl is currency-converted; count/wins/rr are plain tallies.
  const dailyPnl = useMemo(() => (a?.daily_pnl ?? []).map((d) => ({ date: d.date, pnl: convert(d.pnl, acctCurrency), count: d.count ?? 0, wins: d.wins ?? 0, rrSum: d.rr_sum ?? 0, rrCount: d.rr_count ?? 0 })), [a?.daily_pnl, convert, acctCurrency]);
  // Aggregate the per-day series into the selected period. Days come from the
  // server already bucketed in each account's TZ; weeks/months just sum those
  // (pnl/count/wins/rr are all additive, so re-bucketing client-side is exact).
  // rrSum/rrCount only count trades that have a valid R (stop-loss + exit).
  // daily_pnl keys are "MM/DD/YY".
  const periodAgg = useMemo(() => {
    if (pnlPeriod === "day") return dailyPnl.map((d, i) => ({ sortKey: i, date: d.date, pnl: d.pnl, count: d.count, wins: d.wins, rrSum: d.rrSum, rrCount: d.rrCount }));
    const buckets = new Map<string, { sortKey: number; date: string; pnl: number; count: number; wins: number; rrSum: number; rrCount: number }>();
    for (const d of dailyPnl) {
      const [mm, dd, yy] = d.date.split("/").map(Number);
      const dt = new Date(2000 + yy, mm - 1, dd);
      const start = pnlPeriod === "week" ? startOfWeek(dt, { weekStartsOn: 1 }) : startOfMonth(dt);
      const label = format(start, pnlPeriod === "week" ? "MM/dd/yy" : "MM/yy");
      const b = buckets.get(label);
      if (b) { b.pnl += d.pnl; b.count += d.count; b.wins += d.wins; b.rrSum += d.rrSum; b.rrCount += d.rrCount; }
      else buckets.set(label, { sortKey: start.getTime(), date: label, pnl: d.pnl, count: d.count, wins: d.wins, rrSum: d.rrSum, rrCount: d.rrCount });
    }
    return [...buckets.values()].sort((x, y) => x.sortKey - y.sortKey);
  }, [dailyPnl, pnlPeriod]);
  // Map each bucket to the value the bars should show for the chosen metric.
  // RR is null for a bucket with no RR-eligible trades -> the bar is skipped
  // (a gap) rather than drawn as a misleading 0.
  const chartData = useMemo<{ date: string; value: number | null }[]>(() => periodAgg.map((b) => ({
    date: b.date,
    value: pnlMetric === "pnl" ? Math.round(b.pnl * 100) / 100
      : pnlMetric === "winrate" ? (b.count ? Math.round((b.wins / b.count) * 1000) / 10 : 0)
      : pnlMetric === "rr" ? (b.rrCount ? Math.round((b.rrSum / b.rrCount) * 100) / 100 : null)
      : b.count,
  })), [periodAgg, pnlMetric]);
  const equityCurve = useMemo(() => (a?.equity_curve ?? []).map((d: { date: string; equity: number }) => ({ date: d.date, balance: convert(d.equity, acctCurrency) })), [a?.equity_curve, convert, acctCurrency]);
  // dd is a PERCENT (server: (peak-eq)/peak*100), not a money amount — never run
  // it through convert() or it gets scaled by the FX rate. Axis/tooltip use "%".
  const drawdownData = useMemo(() => (a?.streaks?.drawdown_series ?? []).map((d: { date: string; dd: number }) => ({ date: d.date, drawdown: -d.dd })), [a?.streaks]);
  const equityDateFmt = useMemo(() => chartDateFormatters(equityCurve.map((d) => d.date)), [equityCurve]);
  const drawdownDateFmt = useMemo(() => chartDateFormatters(drawdownData.map((d) => d.date)), [drawdownData]);

  // Day win % from daily P&L
  const dayWinPct = useMemo(() => {
    if (!dailyPnl.length) return "0";
    const winDays = dailyPnl.filter((d: { pnl: number }) => d.pnl >= 0).length;
    return ((winDays / dailyPnl.length) * 100).toFixed(1);
  }, [dailyPnl]);

  const streaks = a?.streaks;

  // Return on deposit: total P&L as % of the summed in-scope account deposits.
  // null when no deposit is set (avoid divide-by-zero) → card shows money only.
  const returnPct = useMemo(() => {
    if (!a || !a.initial_balance || a.initial_balance <= 0) return null;
    return (a.total_profit_loss / a.initial_balance) * 100;
  }, [a]);

  const fmt = (n: number) => fmtCurrency(n);
  const fmtK = (v: number) => `${currSym}${Math.abs(v) >= 1000 ? (v / 1000).toFixed(0) + "k" : v}`;

  // Per-metric bar colour / axis / tooltip formatting for the net-result chart.
  // pnl & rr colour by sign; winrate by the 50% line; count is a flat colour.
  const metricColor: (v: number | null) => string = pnlMetric === "count"
    ? () => "#6366f1"
    : pnlMetric === "winrate"
      ? (v) => ((v ?? 0) >= 50 ? "#22c55e" : "#ef4444")
      : (v) => ((v ?? 0) >= 0 ? "#22c55e" : "#ef4444");
  const metricYFmt = pnlMetric === "winrate" ? (v: number) => `${v}%` : pnlMetric === "count" ? (v: number) => String(v) : pnlMetric === "rr" ? (v: number) => `${v}R` : fmtK;
  const metricTipFmt = pnlMetric === "winrate" ? (v: number) => `${v}%` : pnlMetric === "count" ? (v: number) => String(v) : pnlMetric === "rr" ? (v: number) => `${v}R` : (v: number) => `${currSym}${v}`;
  const metricTipName = pnlMetric === "winrate" ? t("overview.winRate") : pnlMetric === "count" ? t("overview.metricCount") : pnlMetric === "rr" ? t("overview.metricRR") : t("overview.metricPnl");


  // ── Chart renderers ─────────────────────────────────────────────────

  function renderDailyPnl(height: number) {
    return <div style={{ height }}><DailyPnlChart data={chartData} yFmt={metricYFmt} tipFmt={metricTipFmt} tipName={metricTipName} colorOf={metricColor} /></div>;
  }

  function renderEquity(height: number) {
    return <div style={{ height }}><EquityChart data={equityCurve} fmtK={fmtK} currSym={currSym} dateFmt={equityDateFmt} /></div>;
  }

  function renderDrawdown(height: number) {
    return <div style={{ height }}><DrawdownChart data={drawdownData} dateFmt={drawdownDateFmt} /></div>;
  }


  return (
    <div className="p-3 sm:p-5 space-y-4">
      {/* ── Header ─────────────────────────────────────────────────────────── */}
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div>
          <h2 className="text-lg sm:text-xl font-bold">{t("overview.title")}</h2>
          <p className="text-muted-foreground text-xs sm:text-sm">{t("overview.subtitle")}</p>
        </div>
        <div className="flex items-center gap-2">
          {accounts.length > 1 && (
            <AccountMultiSelect
              accounts={accounts}
              selected={accountIds}
              onChange={setAccountIds}
              className="w-[140px] sm:w-[260px]"
            />
          )}
          <DatePicker value={fromDate} onChange={setFromDate} placeholder={t("trades.from")} className="w-[130px]" />
          <span className="text-muted-foreground">—</span>
          <DatePicker value={toDate} onChange={setToDate} placeholder={t("trades.to")} className="w-[130px]" />
          {filter.hasActive && (
            <Button variant="ghost" size="sm" onClick={filter.clear}>
              <X size={14} />
            </Button>
          )}
        </div>
      </div>

      {/* ── Row 1: Key Stats (TradeZilla-style top cards) ──────────────────── */}
      <div className="grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-8 gap-2 sm:gap-3">
        {[
          { label: t("overview.totalPnl"), value: a ? fmt(a.total_profit_loss) : "—", sub: a ? (
            <>
              {a.total_trades} {t("overview.trades")}
              {returnPct != null && (
                <span className={`ml-1 font-semibold ${returnPct >= 0 ? "text-green-400" : "text-red-400"}`}>· {returnPct >= 0 ? "+" : ""}{returnPct.toFixed(1)}%</span>
              )}
            </>
          ) : undefined, positive: a ? a.total_profit_loss >= 0 : undefined },
          { label: t("overview.winRate"), value: a ? `${a.win_rate}%` : "—", positive: a ? a.win_rate >= 50 : undefined, pct: a?.win_rate },
          { label: t("overview.profitFactor"), value: a ? a.profit_factor.toFixed(2) : "—", positive: a ? a.profit_factor >= 1 : undefined },
          { label: t("overview.dayWinPct"), value: `${dayWinPct}%`, positive: Number(dayWinPct) >= 50 },
          { label: t("overview.avgWinLoss"), value: a ? (
            <>
              <span className="text-green-400">{fmt(a.avg_profit)}</span>
              <span className="text-muted-foreground font-normal"> / </span>
              <span className="text-red-400">{fmt(a.avg_loss)}</span>
            </>
          ) : "—" },
          // Zero-trade days/weeks stay neutral — a green +$0.00 reads as profit
          { label: t("overview.today"), value: fmt(todayPnl), sub: `${todayCount} ${t("overview.trades")}`, positive: todayCount > 0 ? todayPnl >= 0 : undefined },
          { label: t("overview.thisWeek"), value: fmt(weekPnl), sub: `${weekCount} ${t("overview.trades")}`, positive: weekCount > 0 ? weekPnl >= 0 : undefined },
          {
            label: t("overview.currentStreak"),
            value: streaks ? `${Math.abs(streaks.current_streak)} ${streaks.is_current_win ? t("overview.streakWin") : t("overview.streakLoss")}` : "—",
            positive: streaks?.is_current_win,
          },
        ].map(({ label, value, sub, positive, pct }) => (
          <Card key={label}>
            <CardContent className="p-3">
              <p className="text-[10px] text-muted-foreground mb-1 truncate">{label}</p>
              <p className={`text-base font-bold leading-tight tabular-nums ${positive === true ? "text-green-400" : positive === false ? "text-red-400" : ""}`}>
                {value}
              </p>
              {sub && <p className="text-[10px] text-muted-foreground mt-0.5">{sub}</p>}
              {pct != null && (
                <div className="mt-1.5 h-1 rounded-full bg-muted overflow-hidden">
                  <div className={`h-full rounded-full ${pct >= 50 ? "bg-green-500" : "bg-red-500"}`} style={{ width: `${Math.min(100, pct)}%` }} />
                </div>
              )}
            </CardContent>
          </Card>
        ))}
      </div>

      {/* ── Row 2: Daily P&L | Equity | Drawdown ─────────────────────────── */}
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3 sm:gap-4">
        <ChartCard id="daily"
          title={`${metricTipName} — ${t("overview.resultBy")} ${t(PERIOD_LABEL[pnlPeriod])}`}
          titleControl={
            <div className="flex items-center gap-x-3 gap-y-1 flex-wrap min-w-0">
              <InlineLabeledSelect
                label={`${t("overview.resultBy")}:`}
                value={pnlPeriod}
                options={[
                  { value: "day", label: t("overview.byDays") },
                  { value: "week", label: t("overview.byWeeks") },
                  { value: "month", label: t("overview.byMonths") },
                ]}
                onChange={(v) => changePeriod(v as PnlPeriod)}
              />
              <InlineLabeledSelect
                label={`${t("overview.filterBy")}:`}
                value={pnlMetric}
                options={[
                  { value: "pnl", label: t("overview.metricPnl") },
                  { value: "winrate", label: t("overview.winRate") },
                  { value: "count", label: t("overview.metricCount") },
                  { value: "rr", label: t("overview.metricRR") },
                ]}
                onChange={(v) => changeMetric(v as PnlMetric)}
              />
            </div>
          }
          hasData={chartData.some((d) => d.value != null)}
          renderChart={(h) => renderDailyPnl(h)} renderExpanded={() => renderDailyPnl(400)}
          expandedChart={expandedChart} setExpandedChart={setExpandedChart} noDataText={t("overview.noData")} />

        <ChartCard id="equity" title={t("overview.accountBalance")} hasData={equityCurve.length > 0}
          renderChart={(h) => renderEquity(h)} renderExpanded={() => renderEquity(400)}
          expandedChart={expandedChart} setExpandedChart={setExpandedChart} noDataText={t("overview.noData")} />

        <ChartCard id="drawdown" title={t("overview.drawdownChart")} hasData={drawdownData.length > 0}
          renderChart={(h) => renderDrawdown(h)} renderExpanded={() => renderDrawdown(400)}
          expandedChart={expandedChart} setExpandedChart={setExpandedChart} noDataText={t("overview.noData")} />
      </div>

      {/* ── Row 3: Calendar + Latest Trades ─────────────────────────────── */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-3 sm:gap-4 items-start">
        <div className="xl:col-span-2">
          <DashboardCalendar
            accounts={accounts}
            accountId={filter.params.accountId}
            initialLatestTrade={recentData?.items?.[0]}
            onTradeUpdated={() => {
              qc.invalidateQueries({ queryKey: ["trades"] });
              qc.invalidateQueries({ queryKey: ["analytics"] });
            }}
          />
        </div>

        <Card className="xl:sticky xl:top-4">
          <CardContent className="p-4">
            <div className="flex items-center justify-between mb-3">
              <p className="text-xs font-semibold text-muted-foreground">{t("overview.recentTrades")}</p>
              <Link href="/dashboard/trades" className="text-xs text-primary hover:underline">{t("overview.allTrades")}</Link>
            </div>
            <div className="space-y-0.5 overflow-y-auto overflow-x-hidden max-h-[480px]">
              {recentTrades.map((tr: Trade) => (
                <div key={tr.id} onClick={() => setEditTrade(tr)}
                  className="flex items-center text-xs py-2 cursor-pointer hover:bg-muted/50 rounded px-2 -mx-1 transition-colors">
                  <span className="text-muted-foreground w-20 shrink-0">{tr.close_time ? fmtTradeTime(tr, "dd.MM.yy", "close") : "—"}</span>
                  {/* Hide broker feed suffixes (.raw, .pro, …) — full name in the tooltip */}
                  <span className="font-medium flex-1 truncate" title={tr.symbol}>{tr.symbol.replace(/\.[a-z0-9]{1,6}$/i, "")}</span>
                  <span className={`font-semibold shrink-0 tabular-nums ${
                    tr.net_pnl == null ? "text-muted-foreground" : tr.net_pnl >= 0 ? "text-green-400" : "text-red-400"
                  }`}>
                    {tr.net_pnl != null ? fmtAbs(tr.net_pnl, tr.currency) : "—"}
                  </span>
                </div>
              ))}
              {recentTrades.length === 0 && (
                <p className="text-center text-muted-foreground py-8 text-xs">{t("overview.noTrades")}</p>
              )}
            </div>
          </CardContent>
        </Card>
      </div>


      {/* Trade edit modal */}
      {editTrade && (
        <TradeModal
          key={editTrade.id}
          trade={editTrade}
          accounts={accounts}
          onClose={() => setEditTrade(null)}
          onSaved={() => {
            setEditTrade(null);
            qc.invalidateQueries({ queryKey: ["trades"] });
            qc.invalidateQueries({ queryKey: ["analytics"] });
          }}
        />
      )}

      {/* Empty-state gate: appears on every mount of /dashboard while the user
          has 0 trades anywhere (any account, any source). Three exits: demo,
          import, or dismiss. No persistence flag — re-shown each visit until
          they actually have data. Suppressed in mentor mode. */}
      <Dialog open={welcomeOpen} onOpenChange={setWelcomeOpen}>
        <DialogContent className="max-w-md sm:max-w-md">
          <DialogTitle className="text-base font-semibold">{t("overview.welcomeTitle")}</DialogTitle>
          <div className="grid gap-2">
            <Button
              onClick={openDemo}
              variant="ghost"
              className="justify-start gap-3 h-12 bg-primary/10 text-primary hover:bg-primary/15 hover:text-primary"
            >
              <Sparkles size={18} className="shrink-0" />
              <span>{t("overview.welcomeDemo")}</span>
            </Button>
            <Button onClick={openImport} variant="outline" className="justify-start gap-3 h-12">
              <Upload size={18} className="shrink-0" />
              <span>{t("overview.welcomeImport")}</span>
            </Button>
            <Button onClick={() => setWelcomeOpen(false)} variant="ghost" className="justify-start gap-3 h-12">
              <Eye size={18} className="shrink-0" />
              <span>{t("overview.welcomeBrowse")}</span>
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}

/** Isolated calendar section. Owning the month state here prevents the top
 *  charts (which derive from `/analytics`, not from this month's trades)
 *  from re-rendering when the user navigates between months. */
function DashboardCalendar({
  accounts,
  accountId,
  initialLatestTrade,
  onTradeUpdated,
}: {
  accounts: Account[];
  accountId?: string;
  initialLatestTrade?: Trade;
  onTradeUpdated: () => void;
}) {
  const [month, setMonth] = useState<Date>(() => {
    if (initialLatestTrade) {
      return new Date(initialLatestTrade.close_time || initialLatestTrade.open_time);
    }
    return new Date();
  });
  const [inited, setInited] = useState(!!initialLatestTrade);
  useEffect(() => {
    if (!inited && initialLatestTrade) {
      setMonth(new Date(initialLatestTrade.close_time || initialLatestTrade.open_time));
      setInited(true);
    }
  }, [inited, initialLatestTrade]);

  const fromDate = format(subDays(startOfMonth(month), 10), "yyyy-MM-dd");
  const toDate = format(addDays(endOfMonth(month), 10), "yyyy-MM-dd");
  const { data: calendarData } = useTrades({
    accountId,
    pageSize: 2000,
    fromDate,
    toDate,
  });

  return (
    <TradeCalendar
      trades={calendarData?.items ?? []}
      accounts={accounts}
      currentMonth={month}
      onMonthChange={setMonth}
      onTradeUpdated={onTradeUpdated}
    />
  );
}
