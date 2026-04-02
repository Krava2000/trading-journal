"use client";
import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { Account } from "@/lib/types";
import { Plug, RefreshCw } from "lucide-react";
import { Plus, RefreshCcw } from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

const emptyForm = {
  name: "", broker: "", account_type: "real", currency: "USD",
  initial_balance: "", prop_firm: "", max_drawdown: "", profit_target: "",
  mt5_login: "", mt5_password: "", mt5_server: "",
  bybit_api_key: "", bybit_api_secret: "", bybit_testnet: false,
};

export default function AccountsPage() {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState(emptyForm);
  const queryClient = useQueryClient();

  async function load() {
    const res = await api.get<Account[]>("/accounts/");
    setAccounts(res.data);
  }

  useEffect(() => { load(); }, []);

  function set(k: string, v: string) { setForm((f) => ({ ...f, [k]: v })); }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api.post("/accounts/", {
        name: form.name,
        broker: form.broker || null,
        account_type: form.account_type,
        currency: form.currency,
        initial_balance: Number(form.initial_balance),
        prop_firm: form.prop_firm || null,
        max_drawdown: form.max_drawdown ? Number(form.max_drawdown) : null,
        profit_target: form.profit_target ? Number(form.profit_target) : null,
        mt5_login: form.mt5_login ? Number(form.mt5_login) : null,
        mt5_password: form.mt5_password || null,
        mt5_server: form.mt5_server || null,
        bybit_api_key: form.bybit_api_key || null,
        bybit_api_secret: form.bybit_api_secret || null,
        bybit_testnet: form.bybit_testnet,
      });
      setForm(emptyForm);
      setShowForm(false);
      load();
    } catch (e: any) {
      alert(e?.response?.data?.detail || "Ошибка при создании счёта");
    }
  }

  async function deleteAccount(id: number) {
    if (!confirm("Удалить счёт и все его сделки?")) return;
    await api.delete(`/accounts/${id}`);
    load();
  }

  const [syncing, setSyncing] = useState<number | null>(null);
  const [syncError, setSyncError] = useState<string | null>(null);

  async function syncAll() {
    setSyncing(-1);
    setSyncError(null);
    try {
      await api.post("/accounts/sync-all");
      pollSyncStatus(-1);
    } catch (e: any) {
      alert(e?.response?.data?.detail || "Ошибка синка");
      setSyncing(null);
    }
  }

  function pollSyncStatus(id: number) {
    const interval = setInterval(async () => {
      try {
        const { data } = await api.get("/accounts/sync-status");
        await load();
        if (data.state === "error") {
          setSyncError(data.error);
          setSyncing(null);
          clearInterval(interval);
        } else if (data.state === "idle" && data.accounts_done === data.accounts_total && data.accounts_total > 0) {
          setSyncing(null);
          clearInterval(interval);
          // Invalidate trades/analytics so other tabs show fresh data
          queryClient.invalidateQueries({ queryKey: ["trades"] });
          queryClient.invalidateQueries({ queryKey: ["analytics"] });
        }
      } catch {
        setSyncing(null);
        clearInterval(interval);
      }
    }, 2000);
    setTimeout(() => { clearInterval(interval); setSyncing(null); }, 120000);
  }

  async function connectMt5(id: number) {
    setSyncing(id);
    setSyncError(null);
    try {
      await api.post(`/accounts/${id}/connect-mt5`);
      pollSyncStatus(id);
    } catch (e: any) {
      alert(e?.response?.data?.detail || "Ошибка подключения");
      setSyncing(null);
    }
  }

  const typeBadgeVariant: Record<string, { variant: "default" | "secondary" | "outline"; className: string }> = {
    real: { variant: "default", className: "bg-green-900 text-green-300 border-transparent" },
    funded: { variant: "default", className: "bg-blue-900 text-blue-300 border-transparent" },
    challenge: { variant: "default", className: "bg-yellow-900 text-yellow-300 border-transparent" },
    demo: { variant: "secondary", className: "bg-muted text-muted-foreground border-transparent" },
  };

  return (
    <div className="p-6">
      <div className="flex items-center justify-between mb-5">
        <div>
          <h2 className="text-xl font-bold">Счета</h2>
          <p className="text-sm text-muted-foreground">{accounts.length} счетов</p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" onClick={syncAll} disabled={!!syncing}>
            <RefreshCcw size={16} className={syncing === -1 ? "animate-spin" : ""} />
            Синхронизировать все
          </Button>
          <Button onClick={() => setShowForm(true)}>
            <Plus size={16} /> Добавить счёт
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
        {accounts.map((acc) => (
          <Card key={acc.id} className="relative overflow-hidden">
            {/* Прогресс-бар синхронизации (анимированный пока идёт синк) */}
            {(syncing === acc.id || syncing === -1) && (
              <div className="absolute top-0 left-0 right-0 h-0.5 overflow-hidden bg-muted">
                <div className="h-full bg-blue-500 animate-[progress_1.5s_ease-in-out_infinite]"
                  style={{ width: "40%", animation: "progress 1.5s ease-in-out infinite" }}
                />
              </div>
            )}

            <CardHeader className="flex-row items-start justify-between">
              <div>
                <CardTitle>{acc.name}</CardTitle>
                <CardDescription>{acc.broker || acc.prop_firm || "—"}</CardDescription>
              </div>
              <div className="flex items-center gap-2">
                <Badge
                  variant={typeBadgeVariant[acc.account_type]?.variant ?? "secondary"}
                  className={typeBadgeVariant[acc.account_type]?.className}
                >
                  {acc.account_type}
                </Badge>
                <Button variant="ghost" size="icon-xs" onClick={() => deleteAccount(acc.id)} className="text-muted-foreground hover:text-destructive">
                  <svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>
                </Button>
              </div>
            </CardHeader>

            <CardContent>
              <p className="text-2xl font-bold mb-1">
                ${(acc.current_balance ?? acc.initial_balance).toLocaleString()}
                <span className="text-sm text-muted-foreground ml-1">{acc.currency}</span>
              </p>
              <div className="flex items-center gap-3 text-xs text-muted-foreground">
                <span>Начальный: ${acc.initial_balance.toLocaleString()}</span>
                {acc.trade_count > 0 && <span>• {acc.trade_count} сделок</span>}
              </div>

              {(acc.max_drawdown || acc.profit_target || acc.mt5_login || acc.bybit_api_key) && (
                <>
                  <Separator className="my-3" />
                  <div className="flex items-center justify-between flex-wrap gap-2">
                    <div className="flex gap-4 text-xs text-muted-foreground">
                      {acc.max_drawdown && <span>Max DD: {acc.max_drawdown}%</span>}
                      {acc.profit_target && <span>Цель: {acc.profit_target}%</span>}
                      {acc.mt5_login && (
                        <span className="flex items-center gap-1 text-green-500">
                          <Plug size={11} /> MT5 #{acc.mt5_login}
                        </span>
                      )}
                      {acc.bybit_api_key && (
                        <span className="flex items-center gap-1 text-yellow-500">
                          <Plug size={11} /> Bybit API
                        </span>
                      )}
                    </div>
                    {(acc.mt5_login || acc.bybit_api_key) && (
                      <div className="flex flex-col items-end gap-1">
                        <Button
                          variant="ghost"
                          size="xs"
                          onClick={() => connectMt5(acc.id)}
                          disabled={syncing === acc.id}
                          className="text-blue-400 hover:text-blue-300"
                        >
                          <RefreshCw size={11} className={syncing === acc.id ? "animate-spin" : ""} />
                          {syncing === acc.id ? "Синхронизация..." : "Синхронизировать"}
                        </Button>
                        {syncError && syncing !== acc.id && (
                          <span className="text-xs text-destructive">{syncError}</span>
                        )}
                      </div>
                    )}
                  </div>
                </>
              )}
            </CardContent>
          </Card>
        ))}
      </div>

      {/* Форма добавления */}
      <Dialog open={showForm} onOpenChange={setShowForm}>
        <DialogContent className="sm:max-w-lg" showCloseButton>
          <DialogHeader>
            <DialogTitle>Новый счёт</DialogTitle>
          </DialogHeader>

          <form onSubmit={handleSubmit} className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <div className="col-span-2">
                <Label className="text-xs text-muted-foreground mb-1">Название *</Label>
                <Input value={form.name} onChange={(e) => set("name", e.target.value)}
                  placeholder="ICMarkets Real, FTMO Challenge..."
                  required
                />
              </div>

              <div>
                <Label className="text-xs text-muted-foreground mb-1">Тип счёта</Label>
                <Select value={form.account_type} onValueChange={(v) => set("account_type", v ?? "real")}>
                  <SelectTrigger className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="real" label="Real">Real</SelectItem>
                    <SelectItem value="demo" label="Demo">Demo</SelectItem>
                    <SelectItem value="challenge" label="Challenge">Challenge</SelectItem>
                    <SelectItem value="funded" label="Funded">Funded</SelectItem>
                  </SelectContent>
                </Select>
              </div>

              <div>
                <Label className="text-xs text-muted-foreground mb-1">Валюта</Label>
                <Select value={form.currency} onValueChange={(v) => set("currency", v ?? "USD")}>
                  <SelectTrigger className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="USD" label="USD">USD</SelectItem>
                    <SelectItem value="EUR" label="EUR">EUR</SelectItem>
                    <SelectItem value="GBP" label="GBP">GBP</SelectItem>
                  </SelectContent>
                </Select>
              </div>

              <div>
                <Label className="text-xs text-muted-foreground mb-1">Брокер</Label>
                <Input value={form.broker} onChange={(e) => set("broker", e.target.value)}
                  placeholder="ICMarkets, Pepperstone..."
                />
              </div>

              <div>
                <Label className="text-xs text-muted-foreground mb-1">Начальный баланс *</Label>
                <Input type="number" value={form.initial_balance} onChange={(e) => set("initial_balance", e.target.value)}
                  placeholder="10000"
                  required
                />
              </div>

              <div>
                <Label className="text-xs text-muted-foreground mb-1">Проп фирма</Label>
                <Input value={form.prop_firm} onChange={(e) => set("prop_firm", e.target.value)}
                  placeholder="FTMO, Funded Next..."
                />
              </div>

              <div>
                <Label className="text-xs text-muted-foreground mb-1">Max Drawdown %</Label>
                <Input type="number" step="0.1" value={form.max_drawdown}
                  onChange={(e) => set("max_drawdown", e.target.value)}
                  placeholder="10"
                />
              </div>

              <div>
                <Label className="text-xs text-muted-foreground mb-1">Цель по прибыли %</Label>
                <Input type="number" step="0.1" value={form.profit_target}
                  onChange={(e) => set("profit_target", e.target.value)}
                  placeholder="10"
                />
              </div>
            </div>

            {/* MT5 секция */}
            <Separator />
            <div>
              <p className="text-xs text-muted-foreground mb-2">MT5 подключение <span className="opacity-60">(опционально — только Windows)</span></p>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <Label className="text-xs text-muted-foreground mb-1">Логин MT5</Label>
                  <Input type="number" value={form.mt5_login}
                    onChange={(e) => set("mt5_login", e.target.value)}
                    placeholder="12345678"
                  />
                </div>
                <div>
                  <Label className="text-xs text-muted-foreground mb-1">Сервер MT5</Label>
                  <Input value={form.mt5_server}
                    onChange={(e) => set("mt5_server", e.target.value)}
                    placeholder="ICMarkets-Live01"
                  />
                </div>
                <div className="col-span-2">
                  <Label className="text-xs text-muted-foreground mb-1">Пароль MT5</Label>
                  <Input type="password" value={form.mt5_password}
                    onChange={(e) => set("mt5_password", e.target.value)}
                    placeholder="Пароль от торгового счёта"
                  />
                </div>
              </div>
            </div>

            {/* Bybit секция */}
            <Separator />
            <div>
              <p className="text-xs text-muted-foreground mb-2">Bybit API <span className="opacity-60">(опционально — работает на любой ОС)</span></p>
              <div className="grid grid-cols-2 gap-3">
                <div className="col-span-2">
                  <Label className="text-xs text-muted-foreground mb-1">API Key</Label>
                  <Input value={form.bybit_api_key}
                    onChange={(e) => set("bybit_api_key", e.target.value)}
                    placeholder="xxxxxxxxxxxxxxxxxxx"
                  />
                </div>
                <div className="col-span-2">
                  <Label className="text-xs text-muted-foreground mb-1">API Secret</Label>
                  <Input type="password" value={form.bybit_api_secret}
                    onChange={(e) => set("bybit_api_secret", e.target.value)}
                    placeholder="xxxxxxxxxxxxxxxxxxx"
                  />
                </div>
                <div className="col-span-2 flex items-center gap-2">
                  <input type="checkbox" id="bybit_testnet" checked={form.bybit_testnet}
                    onChange={(e) => setForm(f => ({ ...f, bybit_testnet: e.target.checked }))}
                    className="rounded"
                  />
                  <Label htmlFor="bybit_testnet" className="text-xs text-muted-foreground">Testnet</Label>
                </div>
              </div>
            </div>

            <DialogFooter>
              <Button type="button" variant="ghost" onClick={() => setShowForm(false)}>
                Отмена
              </Button>
              <Button type="submit">
                Создать
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
