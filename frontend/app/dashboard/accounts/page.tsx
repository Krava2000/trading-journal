"use client";
import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { Account } from "@/lib/types";
import { Plug, RefreshCw } from "lucide-react";
import { Plus, RefreshCcw, CheckCircle2, X, Lock } from "lucide-react";
import { useMySubscription } from "@/lib/queries";
import { useT } from "@/lib/useT";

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
  const t = useT();
  const { data: sub } = useMySubscription();
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState(emptyForm);
  const queryClient = useQueryClient();

  async function load() {
    const res = await api.get<Account[]>("/accounts/");
    setAccounts(res.data);
  }

  useEffect(() => { load(); }, []);

  const plan = sub?.plan || "free";
  const accountLimit = plan === "max" ? 999 : plan === "gold" ? 3 : 1;
  const accountLimitReached = accounts.length >= accountLimit;

  function set(k: string, v: string) { setForm((f) => ({ ...f, [k]: v })); }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    try {
      const res = await api.post("/accounts/", {
        name: form.name,
        broker: form.broker || null,
        account_type: form.account_type,
        currency: form.currency,
        initial_balance: form.initial_balance ? Number(form.initial_balance) : 0,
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
      const newAcc = res.data;
      const hasMt5 = form.mt5_login && form.mt5_password;
      setToast({
        message: t("accounts.created"),
        action: hasMt5 ? {
          label: t("accounts.syncNow"),
          onClick: () => { connectMt5(newAcc.id); setToast(null); },
        } : undefined,
      });
      setTimeout(() => setToast(null), 8000);
    } catch (e: any) {
      alert(e?.response?.data?.detail || t("accounts.errorCreate"));
    }
  }

  async function deleteAccount(id: number) {
    if (!confirm(t("accounts.confirmDelete"))) return;
    await api.delete(`/accounts/${id}`);
    load();
  }

  const [syncing, setSyncing] = useState<number | null>(null);
  const [syncErrors, setSyncErrors] = useState<Record<string, string>>({});
  const [toast, setToast] = useState<{ message: string; action?: { label: string; onClick: () => void } } | null>(null);
  const [cooldowns, setCooldowns] = useState<Record<string, number>>({});

  useEffect(() => {
    try {
      const saved = localStorage.getItem("sync_cooldowns");
      if (saved) {
        const map: Record<string, number> = JSON.parse(saved);
        const now = Date.now();
        const restored: Record<string, number> = {};
        for (const [key, until] of Object.entries(map)) {
          const remaining = Math.ceil((until - now) / 1000);
          if (remaining > 0) restored[key] = remaining;
        }
        if (Object.keys(restored).length > 0) setCooldowns(restored);
      }
    } catch { /* ignore */ }
  }, []);

  useEffect(() => {
    const hasAny = Object.values(cooldowns).some((v) => v > 0);
    if (!hasAny) return;
    const timer = setInterval(() => {
      setCooldowns((prev) => {
        const next: Record<string, number> = {};
        for (const [key, val] of Object.entries(prev)) {
          if (val > 1) next[key] = val - 1;
        }
        return next;
      });
    }, 1000);
    return () => clearInterval(timer);
  }, [Object.keys(cooldowns).length]);

  function startCooldown(key: string) {
    setCooldowns((prev) => ({ ...prev, [key]: 60 }));
    try {
      const saved = JSON.parse(localStorage.getItem("sync_cooldowns") || "{}");
      saved[key] = Date.now() + 60000;
      localStorage.setItem("sync_cooldowns", JSON.stringify(saved));
    } catch { /* ignore */ }
  }

  function getCooldown(key: string) { return cooldowns[key] || 0; }

  async function syncAll() {
    if (getCooldown("all") > 0) return;
    setSyncing(-1);
    setSyncErrors({});
    try {
      await api.post("/accounts/sync-all");
      startCooldown("all");
      pollSyncStatus(-1);
    } catch (e: any) {
      alert(e?.response?.data?.detail || t("accounts.syncError"));
      setSyncing(null);
    }
  }

  function pollSyncStatus(id: number) {
    // Wait 3s for sync to start, then check once
    setTimeout(async () => {
      try {
        const { data } = await api.get("/accounts/sync-status");
        if (data.account_errors && Object.keys(data.account_errors).length > 0) {
          setSyncErrors(data.account_errors);
        }
      } catch { /* ignore */ }
      setSyncing(null);
      load();
      queryClient.invalidateQueries({ queryKey: ["trades"] });
      queryClient.invalidateQueries({ queryKey: ["analytics"] });
    }, 5000);
  }

  async function connectMt5(id: number) {
    if (getCooldown(String(id)) > 0) return;
    setSyncing(id);
    setSyncErrors({});
    try {
      await api.post(`/accounts/${id}/connect-mt5`);
      startCooldown(String(id));
      pollSyncStatus(id);
    } catch (e: any) {
      alert(e?.response?.data?.detail || t("accounts.connectError"));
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
          <h2 className="text-xl font-bold">{t("accounts.title")}</h2>
          <p className="text-sm text-muted-foreground">{accounts.length} {t("accounts.countLabel")}</p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" onClick={syncAll} disabled={!!syncing || getCooldown("all") > 0}>
            <RefreshCcw size={16} className={syncing === -1 ? "animate-spin" : ""} />
            {getCooldown("all") > 0 ? `${getCooldown("all")}s` : t("accounts.syncAll")}
          </Button>
          <Button onClick={() => setShowForm(true)} disabled={accountLimitReached}>
            <Plus size={16} /> {t("accounts.addAccount")}
            {accountLimitReached && <Lock size={12} className="ml-1" />}
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
        {accounts.map((acc, idx) => {
          const isOverLimit = idx >= accountLimit;
          return (
          <Card key={acc.id} className={`relative overflow-hidden ${isOverLimit ? "opacity-50" : ""}`}>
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
                <span>{t("accounts.initial")}: ${acc.initial_balance.toLocaleString()}</span>
                {acc.trade_count > 0 && <span>• {acc.trade_count} {t("accounts.trades")}</span>}
              </div>

              {(acc.max_drawdown || acc.profit_target || acc.mt5_login) && (
                <>
                  <Separator className="my-3" />
                  <div className="flex items-center justify-between flex-wrap gap-2">
                    <div className="flex gap-4 text-xs text-muted-foreground">
                      {acc.max_drawdown && <span>Max DD: {acc.max_drawdown}%</span>}
                      {acc.profit_target && <span>{t("accounts.target")}: {acc.profit_target}%</span>}
                      {acc.mt5_login && (
                        <span className="flex items-center gap-1 text-green-500">
                          <Plug size={11} /> MT5 #{acc.mt5_login}
                        </span>
                      )}
                    </div>
                    {acc.mt5_login && (
                      <div className="flex flex-col items-end gap-1">
                        <Button
                          variant="ghost"
                          size="xs"
                          onClick={() => !isOverLimit && connectMt5(acc.id)}
                          disabled={syncing === acc.id || getCooldown(String(acc.id)) > 0 || isOverLimit}
                          className="text-blue-400 hover:text-blue-300"
                        >
                          <RefreshCw size={11} className={syncing === acc.id ? "animate-spin" : ""} />
                          {isOverLimit ? <Lock size={11} /> : syncing === acc.id ? t("accounts.syncing") : getCooldown(String(acc.id)) > 0 ? `${getCooldown(String(acc.id))}s` : t("accounts.sync")}
                        </Button>
                        {syncErrors[String(acc.id)] && (
                          <span className="text-xs text-destructive">{syncErrors[String(acc.id)]}</span>
                        )}
                      </div>
                    )}
                  </div>
                </>
              )}
            </CardContent>
          </Card>
          );
        })}
      </div>

      {/* Форма добавления */}
      <Dialog open={showForm} onOpenChange={setShowForm}>
        <DialogContent className="sm:max-w-lg" showCloseButton>
          <DialogHeader>
            <DialogTitle>{t("accounts.newAccount")}</DialogTitle>
          </DialogHeader>

          <form onSubmit={handleSubmit} className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <div className="col-span-2">
                <Label className="text-xs text-muted-foreground mb-1">{t("accounts.nameLabel")}</Label>
                <Input value={form.name} onChange={(e) => set("name", e.target.value)}
                  placeholder={t("accounts.namePlaceholder")}
                  required
                />
              </div>

              <div>
                <Label className="text-xs text-muted-foreground mb-1">{t("accounts.accountType")}</Label>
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
                <Label className="text-xs text-muted-foreground mb-1">{t("accounts.currency")}</Label>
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
                <Label className="text-xs text-muted-foreground mb-1">{t("accounts.broker")}</Label>
                <Input value={form.broker} onChange={(e) => set("broker", e.target.value)}
                  placeholder={t("accounts.brokerPlaceholder")}
                />
              </div>

              <div>
                <Label className="text-xs text-muted-foreground mb-1">{t("accounts.initialBalance")}</Label>
                <Input type="number" value={form.initial_balance} onChange={(e) => set("initial_balance", e.target.value)}
                  placeholder={t("accounts.initialBalanceAuto")}
                />
              </div>

              <div>
                <Label className="text-xs text-muted-foreground mb-1">{t("accounts.propFirm")}</Label>
                <Input value={form.prop_firm} onChange={(e) => set("prop_firm", e.target.value)}
                  placeholder={t("accounts.propFirmPlaceholder")}
                />
              </div>

              <div>
                <Label className="text-xs text-muted-foreground mb-1">{t("accounts.maxDrawdown")}</Label>
                <Input type="number" step="0.1" value={form.max_drawdown}
                  onChange={(e) => set("max_drawdown", e.target.value)}
                  placeholder="10"
                />
              </div>

              <div>
                <Label className="text-xs text-muted-foreground mb-1">{t("accounts.profitTarget")}</Label>
                <Input type="number" step="0.1" value={form.profit_target}
                  onChange={(e) => set("profit_target", e.target.value)}
                  placeholder="10"
                />
              </div>
            </div>

            {/* MT5 секция */}
            <Separator />
            <div>
              <p className="text-xs text-muted-foreground mb-2">{t("accounts.mt5Section")}</p>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <Label className="text-xs text-muted-foreground mb-1">{t("accounts.mt5Login")}</Label>
                  <Input type="number" value={form.mt5_login}
                    onChange={(e) => set("mt5_login", e.target.value)}
                    placeholder="12345678"
                  />
                </div>
                <div>
                  <Label className="text-xs text-muted-foreground mb-1">{t("accounts.mt5Server")}</Label>
                  <Input value={form.mt5_server}
                    onChange={(e) => set("mt5_server", e.target.value)}
                    placeholder="ICMarkets-Live01"
                  />
                </div>
                <div className="col-span-2">
                  <Label className="text-xs text-muted-foreground mb-1">{t("accounts.mt5Password")}</Label>
                  <Input type="password" value={form.mt5_password}
                    onChange={(e) => set("mt5_password", e.target.value)}
                    placeholder={t("accounts.mt5PasswordPlaceholder")}
                  />
                </div>
              </div>
            </div>

            {/* Bybit секция скрыта */}

            <DialogFooter>
              <Button type="button" variant="ghost" onClick={() => setShowForm(false)}>
                {t("accounts.cancel")}
              </Button>
              <Button type="submit">
                {t("accounts.create")}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Toast notification */}
      {toast && (
        <div className="fixed bottom-6 right-6 z-50 flex items-center gap-3 px-5 py-3 rounded-xl bg-green-600 text-white shadow-2xl animate-in slide-in-from-bottom-4">
          <CheckCircle2 size={18} />
          <span className="text-sm font-medium">{toast.message}</span>
          {toast.action && (
            <button
              onClick={toast.action.onClick}
              className="ml-2 px-3 py-1 rounded-lg bg-white/20 hover:bg-white/30 text-xs font-semibold transition-colors"
            >
              {toast.action.label}
            </button>
          )}
          <button onClick={() => setToast(null)} className="ml-1 opacity-60 hover:opacity-100">
            <X size={14} />
          </button>
        </div>
      )}
    </div>
  );
}
