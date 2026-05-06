"use client";
import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import TradeModal from "@/components/TradeModal";
import TradeCalendar from "@/components/TradeCalendar";
import PlanGate from "@/components/PlanGate";
import ChartModal from "@/components/ChartModal";
import { useQueryClient } from "@tanstack/react-query";
import { useAnalytics, useTrades, useAccounts, useMySubscription } from "@/lib/queries";
import { Trade, Account } from "@/lib/types";
import {
  AreaChart, Area, BarChart, Bar, Cell,
  XAxis, YAxis, CartesianGrid,
  Tooltip, ResponsiveContainer, ReferenceLine,
} from "recharts";
import { format, differenceInMinutes, startOfMonth, endOfMonth, subDays, addDays } from "date-fns";
import {
  TrendingUp, TrendingDown, BarChart3,
  Target, Trophy, Flame, Zap, ArrowUpRight, ArrowDownRight,
  Download, Upload, Maximize2, Info, X,
} from "lucide-react";
import { useCurrency } from "@/lib/useCurrency";
import { useDateAccountFilter } from "@/lib/useDateAccountFilter";
import { chartDateFormatters } from "@/lib/utils";
import api from "@/lib/api";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { useT } from "@/lib/useT";
import { useConfirm } from "@/components/ui/confirm-dialog";

const tt = {
  contentStyle: { background: "#111827", border: "1px solid #374151", borderRadius: 8, fontSize: 11, color: "#e5e7eb" },
  itemStyle: { color: "#e5e7eb" },
  labelStyle: { color: "#9ca3af" },
};

export default function DashboardPage() {
  const filter = useDateAccountFilter();
  const { accountId, setAccountId, fromDate, setFromDate, toDate, setToDate } = filter;
  const { data: analytics } = useAnalytics(filter.params.accountId, undefined, filter.params.fromDate, filter.params.toDate);
  const { data: accounts = [] } = useAccounts();
  const { data: recentData } = useTrades(filter.params.accountId, undefined, 1, 30, "open_time", "desc", undefined, false, filter.params.fromDate, filter.params.toDate);
  const { data: sub } = useMySubscription();
  const isPro = (sub?.plan || "free") !== "free";
  const [editTrade, setEditTrade] = useState<Trade | null>(null);
  const [expandedChart, setExpandedChart] = useState<string | null>(null);
  const qc = useQueryClient();
  const t = useT();
  const confirmDialog = useConfirm();
  const { symbol: currSym, format: fmtCurrency, formatNoSign: fmtAbs, convert } = useCurrency();

  const a = analytics;
  const recentTrades = recentData?.items ?? [];
  // ── Server-computed data from analytics endpoint ───────────────────────
  const todayPnl = a?.today_stats?.pnl ?? 0;
  const todayCount = a?.today_stats?.count ?? 0;
  const weekPnl = a?.week_stats?.pnl ?? 0;
  const weekCount = a?.week_stats?.count ?? 0;
  const dailyPnl = a?.daily_pnl ?? [];
  const equityCurve = useMemo(() => (a?.equity_curve ?? []).map((d: { date: string; equity: number }) => ({ date: d.date, balance: d.equity })), [a?.equity_curve]);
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

  const fmt = (n: number) => fmtCurrency(n);
  const fmtK = (v: number) => `${currSym}${Math.abs(v) >= 1000 ? (v / 1000).toFixed(0) + "k" : v}`;


  // ── Chart renderers ─────────────────────────────────────────────────

  function renderDailyPnl(height: number) {
    return (
      <ResponsiveContainer width="100%" height={height}>
        <BarChart data={dailyPnl} barSize={6}>
          <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" vertical={false} />
          <XAxis dataKey="date" tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} interval="preserveStartEnd" />
          <YAxis tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} axisLine={false} tickFormatter={fmtK} />
          <Tooltip {...tt} formatter={(v: unknown) => [`${currSym}${Number(v)}`, "P&L"]} />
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
        <AreaChart data={equityCurve}>
          <defs>
            <linearGradient id="eqGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#6366f1" stopOpacity={0.3} />
              <stop offset="100%" stopColor="#6366f1" stopOpacity={0} />
            </linearGradient>
          </defs>
          <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
          <XAxis dataKey="date" tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} interval="preserveStartEnd" tickFormatter={equityDateFmt.tick} />
          <YAxis tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} axisLine={false} tickFormatter={fmtK} domain={["dataMin", "dataMax"]} />
          <Tooltip {...tt} formatter={(v: unknown) => [`${currSym}${Number(v).toFixed(2)}`, "Balance"]} labelFormatter={equityDateFmt.label} />
          <Area type="monotone" dataKey="balance" stroke="#6366f1" strokeWidth={2} fill="url(#eqGrad)" />
        </AreaChart>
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
          <YAxis tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} axisLine={false} tickFormatter={(v) => `${v}%`} />
          <Tooltip {...tt} formatter={(v: unknown) => [`${Number(v).toFixed(2)}%`, "Drawdown"]} labelFormatter={drawdownDateFmt.label} />
          <Area type="monotone" dataKey="drawdown" stroke="#ef4444" strokeWidth={1.5} fill="url(#ddGrad)" />
        </AreaChart>
      </ResponsiveContainer>
    );
  }


  // ── Expandable chart card ─────────────────────────────────────────

  function ChartCard({ id, title, hasData, renderChart, renderExpanded, className }: {
    id: string; title: string; hasData: boolean; className?: string;
    renderChart: (h: number) => React.ReactNode;
    renderExpanded: () => React.ReactNode;
  }) {
    return (
      <Card className={className}>
        <CardContent className="p-4">
          <div className="flex items-center justify-between mb-3">
            <p className="text-xs font-semibold text-muted-foreground flex items-center gap-1.5">
              {title}
              <Info size={12} className="text-muted-foreground/50" />
            </p>
            {hasData && (
              <Button variant="ghost" size="icon-xs" onClick={() => setExpandedChart(id)} className="text-muted-foreground hover:text-foreground">
                <Maximize2 size={13} />
              </Button>
            )}
          </div>
          {hasData ? renderChart(180) : (
            <div className="h-[180px] flex items-center justify-center text-muted-foreground text-sm">{t("overview.noData")}</div>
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
            <select
              value={accountId}
              onChange={(e) => setAccountId(e.target.value)}
              className="h-9 rounded-md border border-input bg-background px-3 text-sm text-foreground"
            >
              <option value="">{t("overview.allAccounts")}</option>
              {accounts.map((acc) => (
                <option key={acc.id} value={acc.id}>{acc.name}</option>
              ))}
            </select>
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
        {/* Export/Import temporarily disabled
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={async () => {
            try {
              const res = await api.get("/backup/export", { responseType: "blob" });
              const url = URL.createObjectURL(res.data);
              const link = document.createElement("a");
              link.href = url;
              link.download = `trading-journal-backup-${format(new Date(), "yyyy-MM-dd")}.zip`;
              link.click();
              URL.revokeObjectURL(url);
            } catch { alert("Export failed"); }
          }}>
            <Download size={14} className="mr-1.5" />
            {t("overview.exportBackup")}
          </Button>
          <Button variant="outline" size="sm" onClick={() => {
            const input = document.createElement("input");
            input.type = "file";
            input.accept = ".zip";
            input.onchange = async () => {
              const file = input.files?.[0];
              if (!file) return;
              const ok = await confirmDialog({ description: t("overview.importConfirm") });
              if (!ok) return;
              try {
                const form = new FormData();
                form.append("file", file);
                const res = await api.post("/backup/import", form);
                const d = res.data;
                alert(`${t("overview.importSuccess")}\n${t("overview.importAccounts")}: ${d.accounts}\n${t("overview.importTrades")}: ${d.trades}\n${t("overview.importImages")}: ${d.images}`);
                qc.invalidateQueries();
              } catch { alert("Import failed"); }
            };
            input.click();
          }}>
            <Upload size={14} className="mr-1.5" />
            {t("overview.importBackup")}
          </Button>
        </div>
        */}
      </div>

      {/* ── Row 1: Key Stats (TradeZilla-style top cards) ──────────────────── */}
      <div className="grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-8 gap-2 sm:gap-3">
        {[
          { label: t("overview.totalPnl"), value: a ? fmt(a.total_profit_loss) : "—", sub: a ? `${a.total_trades} ${t("overview.trades")}` : undefined, positive: a ? a.total_profit_loss >= 0 : undefined },
          { label: t("overview.winRate"), value: a ? `${a.win_rate}%` : "—", positive: a ? a.win_rate >= 50 : undefined, pct: a?.win_rate },
          { label: t("overview.profitFactor"), value: a ? a.profit_factor.toFixed(2) : "—", positive: a ? a.profit_factor >= 1 : undefined },
          { label: t("overview.dayWinPct"), value: `${dayWinPct}%`, positive: Number(dayWinPct) >= 50 },
          { label: t("overview.avgWinLoss"), value: a ? `${convert(a.avg_profit).toFixed(2)} / ${convert(a.avg_loss).toFixed(2)}` : "—" },
          { label: t("overview.today"), value: fmt(todayPnl), sub: `${todayCount} ${t("overview.trades")}`, positive: todayPnl >= 0 },
          { label: t("overview.thisWeek"), value: fmt(weekPnl), sub: `${weekCount} ${t("overview.trades")}`, positive: weekPnl >= 0 },
          {
            label: t("overview.currentStreak"),
            value: streaks ? `${Math.abs(streaks.current_streak)} ${streaks.is_current_win ? "W" : "L"}` : "—",
            positive: streaks?.is_current_win,
          },
        ].map(({ label, value, sub, positive, pct }) => (
          <Card key={label}>
            <CardContent className="p-3">
              <p className="text-[10px] text-muted-foreground mb-1 truncate">{label}</p>
              <p className={`text-base font-bold leading-tight ${positive === true ? "text-green-400" : positive === false ? "text-red-400" : ""}`}>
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
        <ChartCard id="daily" title={t("overview.netDailyPnl")} hasData={dailyPnl.length > 0}
          renderChart={(h) => renderDailyPnl(h)} renderExpanded={() => renderDailyPnl(400)} />

        <ChartCard id="equity" title={t("overview.accountBalance")} hasData={equityCurve.length > 0}
          renderChart={(h) => renderEquity(h)} renderExpanded={() => renderEquity(400)} />

        <ChartCard id="drawdown" title={t("overview.drawdownChart")} hasData={drawdownData.length > 0}
          renderChart={(h) => renderDrawdown(h)} renderExpanded={() => renderDrawdown(400)} />
      </div>

      {/* ── Row 3: Calendar + Latest Trades ─────────────────────────────── */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-3 sm:gap-4 items-start">
        <div className="xl:col-span-2">
          <DashboardCalendar
            accounts={accounts}
            accountId={accountId || undefined}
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
                  <span className="text-muted-foreground w-20 shrink-0">{tr.close_time ? format(new Date(tr.close_time), "dd.MM.yy") : "—"}</span>
                  <span className="font-medium flex-1 truncate">{tr.symbol}</span>
                  <span className={`font-semibold shrink-0 ${
                    tr.profit_loss == null ? "text-muted-foreground" : tr.profit_loss >= 0 ? "text-green-400" : "text-red-400"
                  }`}>
                    {tr.profit_loss != null ? fmtAbs(tr.profit_loss, tr.currency) : "—"}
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
  const { data: calendarData } = useTrades(
    accountId, undefined, 1, 2000,
    "open_time", "desc", undefined, false,
    fromDate, toDate,
  );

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
