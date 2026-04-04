"use client";
import { useMemo, useState } from "react";
import Link from "next/link";
import TradeModal from "@/components/TradeModal";
import { useQueryClient } from "@tanstack/react-query";
import { useAnalytics, useTrades, useAccounts } from "@/lib/queries";
import { Trade } from "@/lib/types";
import { useActiveAccount } from "@/lib/useActiveAccount";
import {
  AreaChart, Area, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { format, isToday, startOfWeek, isAfter } from "date-fns";
import {
  Wallet, UserCheck, TrendingUp, TrendingDown, BarChart3,
  Target, Trophy, Flame, Zap, ArrowUpRight, ArrowDownRight,
  Download, Upload,
} from "lucide-react";
import api from "@/lib/api";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Switch } from "@/components/ui/switch";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useT } from "@/lib/useT";

export default function DashboardPage() {
  const { data: analytics } = useAnalytics();
  const { data: accounts = [] } = useAccounts();
  const { data: recentData } = useTrades(undefined, undefined, 1, 5, "open_time", "desc", undefined, false);
  const { data: allData } = useTrades(undefined, undefined, 1, 5000, "open_time", "desc", "closed", false);
  const { enabled, accountId, setEnabled, setAccountId } = useActiveAccount();
  const [editTrade, setEditTrade] = useState<Trade | null>(null);
  const qc = useQueryClient();
  const t = useT();

  const a = analytics;
  const recentTrades = recentData?.items ?? [];
  const allTrades = allData?.items ?? [];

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

  // Mini equity (last 30 points)
  const miniEquity = useMemo(() => {
    const curve = a?.equity_curve ?? [];
    return curve.slice(-30);
  }, [a]);

  const streaks = a?.streaks;

  const typeBadge = (type: string) => {
    const v = type === "real" ? "default" : type === "funded" ? "secondary" : "outline";
    return <Badge variant={v as "default" | "secondary" | "outline"}>{type}</Badge>;
  };

  const fmt = (n: number) => (n >= 0 ? `+$${n.toFixed(2)}` : `-$${Math.abs(n).toFixed(2)}`);

  return (
    <div className="p-6 space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-bold">{t("overview.title")}</h2>
          <p className="text-muted-foreground text-sm">{t("overview.subtitle")}</p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={async () => {
            try {
              const res = await api.get("/backup/export", { responseType: "blob" });
              const url = URL.createObjectURL(res.data);
              const a = document.createElement("a");
              a.href = url;
              a.download = `trading-journal-backup-${format(new Date(), "yyyy-MM-dd")}.zip`;
              a.click();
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
      </div>

      {/* ── Hero: Today / Week / Streak ────────────────────────────────────────── */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <Card className="bg-gradient-to-br from-blue-500/10 to-blue-600/5 border-blue-500/20">
          <CardContent className="p-5">
            <div className="flex items-center gap-3 mb-3">
              <div className="p-2 rounded-lg bg-blue-500/20">
                <Zap size={18} className="text-blue-400" />
              </div>
              <span className="text-sm text-muted-foreground">{t("overview.today")}</span>
            </div>
            <p className={`text-2xl font-bold ${todayPnl >= 0 ? "text-green-400" : "text-red-400"}`}>
              {fmt(todayPnl)}
            </p>
            <p className="text-xs text-muted-foreground mt-1">{todayCount} {t("overview.trades")}</p>
          </CardContent>
        </Card>

        <Card className="bg-gradient-to-br from-violet-500/10 to-violet-600/5 border-violet-500/20">
          <CardContent className="p-5">
            <div className="flex items-center gap-3 mb-3">
              <div className="p-2 rounded-lg bg-violet-500/20">
                <BarChart3 size={18} className="text-violet-400" />
              </div>
              <span className="text-sm text-muted-foreground">{t("overview.thisWeek")}</span>
            </div>
            <p className={`text-2xl font-bold ${weekPnl >= 0 ? "text-green-400" : "text-red-400"}`}>
              {fmt(weekPnl)}
            </p>
            <p className="text-xs text-muted-foreground mt-1">{weekCount} {t("overview.trades")}</p>
          </CardContent>
        </Card>

        <Card className="bg-gradient-to-br from-orange-500/10 to-orange-600/5 border-orange-500/20">
          <CardContent className="p-5">
            <div className="flex items-center gap-3 mb-3">
              <div className="p-2 rounded-lg bg-orange-500/20">
                <Flame size={18} className="text-orange-400" />
              </div>
              <span className="text-sm text-muted-foreground">{t("overview.currentStreak")}</span>
            </div>
            <p className="text-2xl font-bold">
              {streaks ? (
                <span className={streaks.is_current_win ? "text-green-400" : "text-red-400"}>
                  {Math.abs(streaks.current_streak)} {streaks.is_current_win ? t("overview.wins") : t("overview.losses")}
                </span>
              ) : "—"}
            </p>
            <p className="text-xs text-muted-foreground mt-1">
              {t("overview.max")}: {streaks?.max_win_streak ?? 0}W / {streaks?.max_loss_streak ?? 0}L
            </p>
          </CardContent>
        </Card>
      </div>

      {/* ── Main Stats Grid ────────────────────────────────────────────────────── */}
      <div className="grid grid-cols-2 xl:grid-cols-4 gap-4">
        {[
          { label: t("overview.totalTrades"), value: a ? String(a.total_trades) : "—", sub: a ? `${a.winning_trades}W / ${a.losing_trades}L` : undefined, icon: Target, color: "text-blue-400" },
          { label: t("overview.winRate"), value: a ? `${a.win_rate}%` : "—", sub: undefined, icon: Trophy, color: "text-green-400", positive: a ? a.win_rate >= 50 : undefined, pct: a?.win_rate },
          { label: t("overview.profitFactor"), value: a ? String(a.profit_factor) : "—", icon: BarChart3, color: "text-violet-400", positive: a ? a.profit_factor >= 1 : undefined },
          { label: t("overview.totalPnl"), value: a ? `$${a.total_profit_loss.toFixed(2)}` : "—", icon: TrendingUp, color: "text-emerald-400", positive: a ? a.total_profit_loss >= 0 : undefined },
          { label: t("overview.avgProfit"), value: a ? `$${a.avg_profit}` : "—", icon: ArrowUpRight, color: "text-green-400", positive: true },
          { label: t("overview.avgLoss"), value: a ? `$${a.avg_loss}` : "—", icon: ArrowDownRight, color: "text-red-400", positive: false },
          { label: t("overview.bestTrade"), value: a ? `$${a.best_trade}` : "—", icon: TrendingUp, color: "text-green-400", positive: true },
          { label: t("overview.worstTrade"), value: a ? `$${a.worst_trade}` : "—", icon: TrendingDown, color: "text-red-400", positive: false },
        ].map(({ label, value, sub, icon: Icon, color, positive, pct }) => (
          <Card key={label}>
            <CardContent className="p-5">
              <div className="flex items-center justify-between mb-2">
                <p className="text-sm text-muted-foreground">{label}</p>
                <Icon size={16} className={color} />
              </div>
              <p className={`text-2xl font-bold ${positive === true ? "text-green-400" : positive === false ? "text-red-400" : ""}`}>
                {value}
              </p>
              {sub && <p className="text-xs text-muted-foreground mt-1">{sub}</p>}
              {pct != null && (
                <div className="mt-2 h-1.5 rounded-full bg-muted overflow-hidden">
                  <div
                    className={`h-full rounded-full transition-all ${pct >= 50 ? "bg-green-500" : "bg-red-500"}`}
                    style={{ width: `${Math.min(100, pct)}%` }}
                  />
                </div>
              )}
            </CardContent>
          </Card>
        ))}
      </div>

      {/* ── Equity Mini-Chart + Recent Trades ──────────────────────────────────── */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {/* Mini equity */}
        <Card>
          <CardContent className="p-5">
            <div className="flex items-center justify-between mb-3">
              <p className="font-semibold text-sm">{t("overview.equityCurve")}</p>
              <span className="text-xs text-muted-foreground">{t("overview.last30")}</span>
            </div>
            {miniEquity.length > 1 ? (
              <ResponsiveContainer width="100%" height={140}>
                <AreaChart data={miniEquity}>
                  <defs>
                    <linearGradient id="miniEqGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#3b82f6" stopOpacity={0.3} />
                      <stop offset="100%" stopColor="#3b82f6" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <XAxis dataKey="date" hide />
                  <YAxis hide />
                  <Tooltip
                    contentStyle={{ background: "#1f2937", border: "1px solid #374151", borderRadius: 8, fontSize: 12, color: "#e5e7eb" }}
                    labelStyle={{ color: "#9ca3af" }}
                    formatter={(v: unknown) => [`$${Number(v).toFixed(2)}`, "Equity"]}
                  />
                  <Area type="monotone" dataKey="equity" stroke="#3b82f6" strokeWidth={2} fill="url(#miniEqGrad)" dot={false} />
                </AreaChart>
              </ResponsiveContainer>
            ) : (
              <div className="h-[140px] flex items-center justify-center text-muted-foreground text-sm">{t("overview.noData")}</div>
            )}
          </CardContent>
        </Card>

        {/* Recent trades */}
        <Card>
          <CardContent className="p-5">
            <div className="flex items-center justify-between mb-3">
              <p className="font-semibold text-sm">{t("overview.recentTrades")}</p>
              <Link href="/dashboard/trades" className="text-xs text-primary hover:underline">{t("overview.allTrades")}</Link>
            </div>
            {recentTrades.length === 0 ? (
              <div className="h-[140px] flex items-center justify-center text-muted-foreground text-sm">{t("overview.noTrades")}</div>
            ) : (
              <div className="space-y-2">
                {recentTrades.map((tr: Trade) => (
                  <div key={tr.id} onClick={() => setEditTrade(tr)} className="flex items-center justify-between py-1.5 border-b border-border/50 last:border-0 cursor-pointer hover:bg-muted/50 rounded-lg px-2 -mx-2 transition-colors">
                    <div className="flex items-center gap-3">
                      <Badge
                        variant={tr.direction === "buy" ? "default" : "destructive"}
                        className="text-[10px] w-10 justify-center"
                      >
                        {tr.direction === "buy" ? "BUY" : "SELL"}
                      </Badge>
                      <span className="text-sm font-medium">{tr.symbol}</span>
                    </div>
                    <div className="text-right">
                      <span className={`text-sm font-semibold ${
                        tr.profit_loss == null ? "text-muted-foreground" : tr.profit_loss >= 0 ? "text-green-400" : "text-red-400"
                      }`}>
                        {tr.profit_loss != null ? fmt(tr.profit_loss) : t("common.open")}
                      </span>
                      <p className="text-[10px] text-muted-foreground">
                        {format(new Date(tr.open_time), "dd.MM HH:mm")}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      {/* ── Single account mode ────────────────────────────────────────────────── */}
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
                    <SelectValue placeholder={t("overview.selectAccount")}>{(value: string) => { const a = accounts.find(x => String(x.id) === value); return a ? a.name : t("overview.selectAccount"); }}</SelectValue>
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="none" label={t("overview.selectAccount")}>{t("overview.selectAccount")}</SelectItem>
                    {accounts.map((a) => (
                      <SelectItem key={a.id} value={String(a.id)} label={a.name}>{a.name}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      {/* ── Accounts ───────────────────────────────────────────────────────────── */}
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
                    <p className="text-xl font-bold">
                      ${balance.toLocaleString()}
                    </p>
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
