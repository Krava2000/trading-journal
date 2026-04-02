"use client";
import { useEffect, useState } from "react";
import api from "@/lib/api";
import { Analytics, Account } from "@/lib/types";
import { Wallet, UserCheck } from "lucide-react";
import { useActiveAccount } from "@/lib/useActiveAccount";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Switch } from "@/components/ui/switch";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

function StatCard({ label, value, sub, positive }: {
  label: string; value: string; sub?: string; positive?: boolean;
}) {
  return (
    <Card>
      <CardContent className="p-5">
        <p className="text-sm text-muted-foreground mb-1">{label}</p>
        <p className={`text-2xl font-bold ${positive === true ? "text-green-400" : positive === false ? "text-red-400" : ""}`}>
          {value}
        </p>
        {sub && <p className="text-xs text-muted-foreground mt-1">{sub}</p>}
      </CardContent>
    </Card>
  );
}

export default function DashboardPage() {
  const [analytics, setAnalytics] = useState<Analytics | null>(null);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const { enabled, accountId, setEnabled, setAccountId } = useActiveAccount();

  useEffect(() => {
    api.get<Analytics>("/trades/analytics").then((r) => setAnalytics(r.data));
    api.get<Account[]>("/accounts/").then((r) => {
      setAccounts(r.data);
      if (r.data.length === 1 && !accountId) {
        setAccountId(r.data[0].id);
      }
    });
  }, []);

  const a = analytics;

  const typeBadge = (type: string) => {
    const v = type === "real" ? "default" : type === "funded" ? "secondary" : "outline";
    return <Badge variant={v as "default" | "secondary" | "outline"}>{type}</Badge>;
  };

  return (
    <div className="p-6 space-y-6">
      <div>
        <h2 className="text-xl font-bold">Обзор</h2>
        <p className="text-muted-foreground text-sm">Общая статистика по всем счетам</p>
      </div>

      <div className="grid grid-cols-2 xl:grid-cols-4 gap-4">
        <StatCard label="Всего сделок" value={a ? String(a.total_trades) : "—"} sub={a ? `${a.winning_trades}W / ${a.losing_trades}L` : undefined} />
        <StatCard label="Винрейт" value={a ? `${a.win_rate}%` : "—"} positive={a ? a.win_rate >= 50 : undefined} />
        <StatCard label="Profit Factor" value={a ? String(a.profit_factor) : "—"} positive={a ? a.profit_factor >= 1 : undefined} />
        <StatCard label="Общий P&L" value={a ? `$${a.total_profit_loss.toFixed(2)}` : "—"} positive={a ? a.total_profit_loss >= 0 : undefined} />
        <StatCard label="Средняя прибыль" value={a ? `$${a.avg_profit}` : "—"} positive={true} />
        <StatCard label="Средний убыток" value={a ? `$${a.avg_loss}` : "—"} positive={false} />
        <StatCard label="Лучшая сделка" value={a ? `$${a.best_trade}` : "—"} positive={true} />
        <StatCard label="Худшая сделка" value={a ? `$${a.worst_trade}` : "—"} positive={false} />
      </div>

      {/* Single account mode */}
      <Card>
        <CardContent className="p-5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <UserCheck size={20} className={enabled ? "text-primary" : "text-muted-foreground"} />
              <div>
                <p className="font-medium text-sm">Менеджмент одного аккаунта</p>
                <p className="text-xs text-muted-foreground">Все операции автоматически используют выбранный счёт</p>
              </div>
            </div>
            <Switch checked={enabled} onCheckedChange={setEnabled} />
          </div>
          {enabled && (
            <div className="mt-4 pt-4 border-t border-border">
              <Label className="mb-1">Активный счёт</Label>
              {accounts.length === 0 ? (
                <p className="text-xs text-muted-foreground">
                  Сначала <a href="/dashboard/accounts" className="text-primary hover:underline">добавьте счёт</a>
                </p>
              ) : (
                <Select value={accountId ? String(accountId) : null} onValueChange={(v) => setAccountId(v === "none" ? null : Number(v))}>
                  <SelectTrigger className="w-full max-w-xs">
                    <SelectValue placeholder="— выберите счёт —">{(value: string) => { const a = accounts.find(x => String(x.id) === value); return a ? a.name : "— выберите счёт —"; }}</SelectValue>
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="none" label="— выберите счёт —">— выберите счёт —</SelectItem>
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

      {/* Accounts */}
      <div>
        <h3 className="text-lg font-semibold mb-3">Счета</h3>
        {accounts.length === 0 ? (
          <Card>
            <CardContent className="p-8 text-center text-muted-foreground">
              <Wallet size={32} className="mx-auto mb-2 opacity-40" />
              <p>Нет счетов. <a href="/dashboard/accounts" className="text-primary hover:underline">Добавить счёт</a></p>
            </CardContent>
          </Card>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            {accounts.map((acc) => (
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
                    ${(acc.current_balance ?? acc.initial_balance).toLocaleString()}
                  </p>
                  <p className="text-xs text-muted-foreground mt-1">
                    Начальный: ${acc.initial_balance.toLocaleString()}
                  </p>
                  {acc.max_drawdown && (
                    <p className="text-xs text-muted-foreground">Max DD: {acc.max_drawdown}%</p>
                  )}
                </CardContent>
              </Card>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
