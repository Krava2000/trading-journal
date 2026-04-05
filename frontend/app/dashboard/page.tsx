"use client";
import { useMemo, useState } from "react";
import Link from "next/link";
import TradeModal from "@/components/TradeModal";
import TradeCalendar from "@/components/TradeCalendar";
import PlanGate from "@/components/PlanGate";
import ChartModal from "@/components/ChartModal";
import { useQueryClient } from "@tanstack/react-query";
import { useAnalytics, useTrades, useAccounts } from "@/lib/queries";
import { Trade } from "@/lib/types";
import { useActiveAccount } from "@/lib/useActiveAccount";
import {
  AreaChart, Area, BarChart, Bar, Cell, LineChart, Line,
  ScatterChart, Scatter, XAxis, YAxis, CartesianGrid,
  Tooltip, ResponsiveContainer, ReferenceLine,
} from "recharts";
import { format, isToday, startOfWeek, isAfter, differenceInMinutes } from "date-fns";
import {
  Wallet, UserCheck, TrendingUp, TrendingDown, BarChart3,
  Target, Trophy, Flame, Zap, ArrowUpRight, ArrowDownRight,
  Download, Upload, Maximize2, Info,
} from "lucide-react";
import api from "@/lib/api";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Switch } from "@/components/ui/switch";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useT } from "@/lib/useT";

const tt = {
  contentStyle: { background: "#111827", border: "1px solid #374151", borderRadius: 8, fontSize: 11, color: "#e5e7eb" },
  itemStyle: { color: "#e5e7eb" },
  labelStyle: { color: "#9ca3af" },
};

export default function DashboardPage() {
  const { data: analytics } = useAnalytics();
  const { data: accounts = [] } = useAccounts();
  const { data: recentData } = useTrades(undefined, undefined, 1, 10, "open_time", "desc", undefined, false);
  const { data: allData } = useTrades(undefined, undefined, 1, 5000, "open_time", "desc", "closed", false);
  const { enabled, accountId, setEnabled, setAccountId } = useActiveAccount();
  const [editTrade, setEditTrade] = useState<Trade | null>(null);
  const [expandedChart, setExpandedChart] = useState<string | null>(null);
  const qc = useQueryClient();
  const t = useT();

  const a = analytics;
  const recentTrades = recentData?.items ?? [];
  const allTrades = allData?.items ?? [];
  // Closed trades sorted by close_time
  const closedTrades = useMemo(
    () => allTrades.filter((tr) => tr.profit_loss != null && tr.close_time)
      .sort((a, b) => new Date(a.close_time!).getTime() - new Date(b.close_time!).getTime()),
    [allTrades]
  );

  // Today & this week stats
  const { todayPnl, todayCount, weekPnl, weekCount } = useMemo(() => {
    const now = new Date();
    const weekStart = startOfWeek(now, { weekStartsOn: 1 });
    let tPnl = 0, tCnt = 0, wPnl = 0, wCnt = 0;
    allTrades.forEach((tr) => {
      const d = new Date(tr.close_time || tr.open_time);
      if (tr.profit_loss != null) {
        if (isToday(d)) { tPnl += tr.profit_loss; tCnt++; }
        if (isAfter(d, weekStart)) { wPnl += tr.profit_loss; wCnt++; }
      }
    });
    return { todayPnl: tPnl, todayCount: tCnt, weekPnl: wPnl, weekCount: wCnt };
  }, [allTrades]);

  // Daily P&L bars
  const dailyPnl = useMemo(() => {
    const map = new Map<string, number>();
    closedTrades.forEach((tr) => {
      const key = format(new Date(tr.close_time!), "MM/dd/yy");
      map.set(key, (map.get(key) || 0) + tr.profit_loss!);
    });
    return Array.from(map.entries()).map(([date, pnl]) => ({ date, pnl: parseFloat(pnl.toFixed(2)) }));
  }, [closedTrades]);

  // Equity curve (cumulative)
  const totalInitialBalance = useMemo(() =>
    accounts.reduce((s, acc) => s + acc.initial_balance, 0),
    [accounts]
  );

  const equityCurve = useMemo(() => {
    let equity = totalInitialBalance;
    return closedTrades.map((tr) => {
      equity += tr.profit_loss!;
      return { date: format(new Date(tr.close_time!), "MM/dd/yy"), balance: parseFloat(equity.toFixed(2)) };
    });
  }, [closedTrades, totalInitialBalance]);

  // Drawdown
  const drawdownData = useMemo(() => {
    let equity = totalInitialBalance, peak = totalInitialBalance;
    return closedTrades.map((tr) => {
      equity += tr.profit_loss!;
      if (equity > peak) peak = equity;
      return { date: format(new Date(tr.close_time!), "MM/dd/yy"), drawdown: parseFloat((equity - peak).toFixed(2)) };
    });
  }, [closedTrades, totalInitialBalance]);

  // Time performance scatter
  const timePerf = useMemo(() => closedTrades.map((tr) => {
    const d = new Date(tr.open_time);
    return { time: d.getHours() * 60 + d.getMinutes(), pnl: tr.profit_loss!, win: tr.profit_loss! >= 0 };
  }), [closedTrades]);

  // Trade duration performance scatter
  const durationPerf = useMemo(() => {
    return closedTrades
      .filter((tr) => tr.close_time)
      .map((tr) => {
        const mins = differenceInMinutes(new Date(tr.close_time!), new Date(tr.open_time));
        return { duration: Math.max(1, mins), pnl: tr.profit_loss!, win: tr.profit_loss! >= 0 };
      });
  }, [closedTrades]);

  // Day win %
  const dayWinPct = useMemo(() => {
    const map = new Map<string, { wins: number; total: number }>();
    closedTrades.forEach((tr) => {
      const key = format(new Date(tr.close_time!), "yyyy-MM-dd");
      const entry = map.get(key) || { wins: 0, total: 0 };
      entry.total++;
      if (tr.profit_loss! >= 0) entry.wins++;
      map.set(key, entry);
    });
    let winDays = 0, totalDays = 0;
    map.forEach(({ wins, total }) => {
      totalDays++;
      // A winning day = net P&L >= 0
    });
    // Recalculate based on daily net P&L
    const pnlMap = new Map<string, number>();
    closedTrades.forEach((tr) => {
      const key = format(new Date(tr.close_time!), "yyyy-MM-dd");
      pnlMap.set(key, (pnlMap.get(key) || 0) + tr.profit_loss!);
    });
    pnlMap.forEach((pnl) => { if (pnl >= 0) winDays++; });
    totalDays = pnlMap.size;
    return totalDays > 0 ? ((winDays / totalDays) * 100).toFixed(1) : "0";
  }, [closedTrades]);

  const streaks = a?.streaks;

  const fmt = (n: number) => (n >= 0 ? `+$${n.toFixed(2)}` : `-$${Math.abs(n).toFixed(2)}`);
  const fmtK = (v: number) => `$${Math.abs(v) >= 1000 ? (v / 1000).toFixed(0) + "k" : v}`;

  function formatDuration(mins: number) {
    if (mins < 60) return `${mins}m`;
    if (mins < 1440) return `${Math.floor(mins / 60)}h${mins % 60 > 0 ? `${mins % 60}m` : ""}`;
    return `${Math.floor(mins / 1440)}d${Math.floor((mins % 1440) / 60) > 0 ? `${Math.floor((mins % 1440) / 60)}h` : ""}`;
  }
  function formatMins(mins: number) {
    return `${Math.floor(mins / 60).toString().padStart(2, "0")}:${(mins % 60).toString().padStart(2, "0")}`;
  }

  // Duration ticks
  const durationTicks = useMemo(() => {
    if (durationPerf.length === 0) return [];
    const max = Math.max(...durationPerf.map((d) => d.duration));
    if (max <= 60) return [1, 15, 30, 45, 60];
    if (max <= 480) return [1, 60, 120, 240, 480];
    if (max <= 1440) return [1, 60, 240, 720, 1440];
    return [1, 60, 1440, 1440 * 3, 1440 * 7];
  }, [durationPerf]);

  // ── Chart renderers ─────────────────────────────────────────────────

  function renderDailyPnl(height: number) {
    return (
      <ResponsiveContainer width="100%" height={height}>
        <BarChart data={dailyPnl} barSize={6}>
          <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" vertical={false} />
          <XAxis dataKey="date" tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} interval="preserveStartEnd" />
          <YAxis tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} axisLine={false} tickFormatter={fmtK} />
          <Tooltip {...tt} formatter={(v: unknown) => [`$${Number(v)}`, "P&L"]} />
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
          <XAxis dataKey="date" tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} interval="preserveStartEnd" />
          <YAxis tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} axisLine={false} tickFormatter={fmtK} domain={["dataMin", "dataMax"]} />
          <Tooltip {...tt} formatter={(v: unknown) => [`$${Number(v).toFixed(2)}`, "Balance"]} />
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
          <XAxis dataKey="date" tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} interval="preserveStartEnd" />
          <YAxis tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} axisLine={false} tickFormatter={(v) => `$${v}`} />
          <Tooltip {...tt} formatter={(v: unknown) => [`$${Number(v).toFixed(2)}`, "Drawdown"]} />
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
            tickFormatter={(v) => `$${v}`} />
          <Tooltip {...tt} formatter={(v: unknown, name: unknown) =>
            String(name) === "time" ? [formatMins(Number(v)), "Time"] : [`$${Number(v).toFixed(2)}`, "P&L"]} />
          <Scatter data={timePerf.filter((d) => d.win)} fill="#22c55e" opacity={0.7} r={3} />
          <Scatter data={timePerf.filter((d) => !d.win)} fill="#ef4444" opacity={0.7} r={3} />
        </ScatterChart>
      </ResponsiveContainer>
    );
  }

  function renderDurationPerf(height: number) {
    return (
      <ResponsiveContainer width="100%" height={height}>
        <ScatterChart>
          <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
          <XAxis dataKey="duration" type="number" tick={{ fontSize: 9, fill: "#6b7280" }}
            tickLine={false} tickFormatter={formatDuration} ticks={durationTicks} scale="log" domain={["auto", "auto"]} />
          <YAxis dataKey="pnl" tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} axisLine={false}
            tickFormatter={(v) => `$${v}`} />
          <Tooltip {...tt} formatter={(v: unknown, name: unknown) =>
            String(name) === "duration" ? [formatDuration(Number(v)), "Duration"] : [`$${Number(v).toFixed(2)}`, "P&L"]} />
          <Scatter data={durationPerf.filter((d) => d.win)} fill="#22c55e" opacity={0.7} r={3} />
          <Scatter data={durationPerf.filter((d) => !d.win)} fill="#ef4444" opacity={0.7} r={3} />
        </ScatterChart>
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

  const typeBadge = (type: string) => {
    const v = type === "real" ? "default" : type === "funded" ? "secondary" : "outline";
    return <Badge variant={v as "default" | "secondary" | "outline"}>{type}</Badge>;
  };

  return (
    <div className="p-5 space-y-4">
      {/* ── Header ─────────────────────────────────────────────────────────── */}
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-bold">{t("overview.title")}</h2>
          <p className="text-muted-foreground text-sm">{t("overview.subtitle")}</p>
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
              if (!confirm(t("overview.importConfirm"))) return;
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
      <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-8 gap-3">
        {[
          { label: t("overview.totalPnl"), value: a ? fmt(a.total_profit_loss) : "—", sub: a ? `${a.total_trades} ${t("overview.trades")}` : undefined, positive: a ? a.total_profit_loss >= 0 : undefined },
          { label: t("overview.winRate"), value: a ? `${a.win_rate}%` : "—", positive: a ? a.win_rate >= 50 : undefined, pct: a?.win_rate },
          { label: t("overview.profitFactor"), value: a ? a.profit_factor.toFixed(2) : "—", positive: a ? a.profit_factor >= 1 : undefined },
          { label: t("overview.dayWinPct"), value: `${dayWinPct}%`, positive: Number(dayWinPct) >= 50 },
          { label: t("overview.avgWinLoss"), value: a ? `${a.avg_profit} / ${a.avg_loss}` : "—" },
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

      {/* ── Row 2: Net daily P&L | Recent trades | Account balance ──────── */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <PlanGate requiredPlan="gold">
          <ChartCard id="daily" title={t("overview.netDailyPnl")} hasData={dailyPnl.length > 0}
            renderChart={(h) => renderDailyPnl(h)} renderExpanded={() => renderDailyPnl(400)} />
        </PlanGate>

        {/* Recent trades */}
        <Card>
          <CardContent className="p-4">
            <div className="flex items-center justify-between mb-3">
              <p className="text-xs font-semibold text-muted-foreground">{t("overview.recentTrades")}</p>
              <Link href="/dashboard/trades" className="text-xs text-primary hover:underline">{t("overview.allTrades")}</Link>
            </div>
            <div className="space-y-0.5 overflow-y-auto max-h-[180px]">
              <div className="flex items-center text-[10px] text-muted-foreground font-medium py-1 border-b border-border">
                <span className="w-20">Close Date</span>
                <span className="flex-1 text-center">Symbol</span>
                <span className="w-20 text-right">Net P&L</span>
              </div>
              {recentTrades.map((tr: Trade) => (
                <div key={tr.id} onClick={() => setEditTrade(tr)}
                  className="flex items-center text-xs py-1.5 cursor-pointer hover:bg-muted/50 rounded px-1 -mx-1 transition-colors">
                  <span className="text-muted-foreground w-20">{tr.close_time ? format(new Date(tr.close_time), "MM/dd/yyyy") : "—"}</span>
                  <span className="font-medium flex-1 text-center">{tr.symbol}</span>
                  <span className={`font-semibold w-20 text-right ${
                    tr.profit_loss == null ? "text-muted-foreground" : tr.profit_loss >= 0 ? "text-green-400" : "text-red-400"
                  }`}>
                    {tr.profit_loss != null ? `$${tr.profit_loss.toFixed(2)}` : "—"}
                  </span>
                </div>
              ))}
              {recentTrades.length === 0 && (
                <p className="text-center text-muted-foreground py-8 text-xs">{t("overview.noTrades")}</p>
              )}
            </div>
          </CardContent>
        </Card>

        <ChartCard id="equity" title={t("overview.accountBalance")} hasData={equityCurve.length > 0}
          renderChart={(h) => renderEquity(h)} renderExpanded={() => renderEquity(400)} />
      </div>

      {/* ── Row 3: Calendar + Drawdown / Time / Duration ─────────────────── */}
      <div className="flex gap-4 items-start">
        <div className="flex-1 min-w-0">
          <TradeCalendar trades={allTrades} accounts={accounts} onTradeUpdated={() => {
            qc.invalidateQueries({ queryKey: ["trades"] });
            qc.invalidateQueries({ queryKey: ["analytics"] });
          }} />
        </div>

        <div className="hidden xl:flex flex-col gap-4 w-[360px] shrink-0">
          <PlanGate requiredPlan="gold">
            <ChartCard id="drawdown" title={t("overview.drawdownChart")} hasData={drawdownData.length > 0}
              renderChart={(h) => renderDrawdown(h)} renderExpanded={() => renderDrawdown(400)} />
          </PlanGate>

          <PlanGate requiredPlan="gold">
            <ChartCard id="timeperf" title={t("overview.timePerformance")} hasData={timePerf.length > 0}
              renderChart={(h) => renderTimePerf(h)} renderExpanded={() => renderTimePerf(400)} />
          </PlanGate>
        </div>
      </div>

      {/* ── Row 4: Trade duration performance (full width) ────────────────── */}
      <PlanGate requiredPlan="gold">
        <ChartCard id="duration" title={t("overview.tradeDuration")} hasData={durationPerf.length > 0}
          className="xl:max-w-[calc(100%-360px-1rem)]"
          renderChart={(h) => renderDurationPerf(h)} renderExpanded={() => renderDurationPerf(400)} />
      </PlanGate>

      {/* ── Drawdown / Time perf for smaller screens ──────────────────────── */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 xl:hidden">
        <PlanGate requiredPlan="gold">
          <ChartCard id="drawdown-sm" title={t("overview.drawdownChart")} hasData={drawdownData.length > 0}
            renderChart={(h) => renderDrawdown(h)} renderExpanded={() => renderDrawdown(400)} />
        </PlanGate>
        <PlanGate requiredPlan="gold">
          <ChartCard id="timeperf-sm" title={t("overview.timePerformance")} hasData={timePerf.length > 0}
            renderChart={(h) => renderTimePerf(h)} renderExpanded={() => renderTimePerf(400)} />
        </PlanGate>
      </div>

      {/* ── Single account mode ────────────────────────────────────────────── */}
      <Card>
        <CardContent className="p-5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <UserCheck size={20} className={enabled ? "text-primary" : "text-muted-foreground"} />
              <div>
                <p className="font-medium text-sm">{t("overview.singleAccount")}</p>
                <p className="text-xs text-muted-foreground">{t("overview.singleAccountDesc")}</p>
              </div>
            </div>
            <Switch checked={enabled} onCheckedChange={setEnabled} />
          </div>
          {enabled && (
            <div className="mt-4 pt-4 border-t border-border">
              <Label className="mb-1">{t("overview.activeAccount")}</Label>
              {accounts.length === 0 ? (
                <p className="text-xs text-muted-foreground">
                  <Link href="/dashboard/accounts" className="text-primary hover:underline">{t("overview.addAccount")}</Link>
                </p>
              ) : (
                <Select value={accountId ? String(accountId) : null} onValueChange={(v) => setAccountId(v === "none" ? null : Number(v))}>
                  <SelectTrigger className="w-full max-w-xs">
                    <SelectValue placeholder={t("overview.selectAccount")}>{(value: string) => { const acc = accounts.find(x => String(x.id) === value); return acc ? acc.name : t("overview.selectAccount"); }}</SelectValue>
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="none" label={t("overview.selectAccount")}>{t("overview.selectAccount")}</SelectItem>
                    {accounts.map((acc) => (
                      <SelectItem key={acc.id} value={String(acc.id)} label={acc.name}>{acc.name}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      {/* ── Accounts ───────────────────────────────────────────────────────── */}
      <div>
        <h3 className="text-lg font-semibold mb-3">{t("overview.accounts")}</h3>
        {accounts.length === 0 ? (
          <Card>
            <CardContent className="p-8 text-center text-muted-foreground">
              <Wallet size={32} className="mx-auto mb-2 opacity-40" />
              <p>{t("overview.noAccounts")} <Link href="/dashboard/accounts" className="text-primary hover:underline">{t("overview.addAccountLink")}</Link></p>
            </CardContent>
          </Card>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            {accounts.map((acc) => {
              const balance = acc.current_balance ?? acc.initial_balance;
              const pnl = balance - acc.initial_balance;
              const ddUsed = acc.max_drawdown && acc.initial_balance
                ? Math.max(0, ((acc.initial_balance - balance) / acc.initial_balance) * 100)
                : null;
              return (
                <Card key={acc.id}>
                  <CardContent className="p-5">
                    <div className="flex justify-between items-start mb-3">
                      <div>
                        <p className="font-semibold">{acc.name}</p>
                        <p className="text-xs text-muted-foreground">{acc.broker || acc.prop_firm || "—"}</p>
                      </div>
                      {typeBadge(acc.account_type)}
                    </div>
                    <p className="text-xl font-bold">${balance.toLocaleString()}</p>
                    <div className="flex items-center gap-2 mt-1">
                      <span className={`text-xs font-medium ${pnl >= 0 ? "text-green-400" : "text-red-400"}`}>
                        {pnl >= 0 ? "+" : ""}${pnl.toFixed(2)}
                      </span>
                      <span className="text-xs text-muted-foreground">
                        {t("overview.from")} ${acc.initial_balance.toLocaleString()}
                      </span>
                    </div>
                    {acc.max_drawdown && ddUsed != null && (
                      <div className="mt-3">
                        <div className="flex justify-between text-[10px] text-muted-foreground mb-1">
                          <span>{t("overview.drawdown")}</span>
                          <span>{ddUsed.toFixed(1)}% / {acc.max_drawdown}%</span>
                        </div>
                        <div className="h-1.5 rounded-full bg-muted overflow-hidden">
                          <div
                            className={`h-full rounded-full transition-all ${
                              ddUsed / acc.max_drawdown > 0.8 ? "bg-red-500" : ddUsed / acc.max_drawdown > 0.5 ? "bg-yellow-500" : "bg-green-500"
                            }`}
                            style={{ width: `${Math.min(100, (ddUsed / acc.max_drawdown) * 100)}%` }}
                          />
                        </div>
                      </div>
                    )}
                  </CardContent>
                </Card>
              );
            })}
          </div>
        )}
      </div>

      {/* Trade edit modal */}
      {editTrade && (
        <TradeModal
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
