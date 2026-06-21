"use client";
import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { Account } from "@/lib/types";
import { Plug, RefreshCw } from "lucide-react";
import { Plus, RefreshCcw, CheckCircle2, Lock, Upload, HelpCircle, FileUp, Zap, ArrowLeft, Pencil, Youtube } from "lucide-react";
import { useMySubscription } from "@/lib/queries";
import { notifyError, notifyInfo, getErrorMessage, syncErrorsForScope, type SyncScope } from "@/lib/errors";
import { toast } from "sonner";
import { useT } from "@/lib/useT";
import { useLangStore } from "@/store/lang";
import { useMentorStore } from "@/store/mentor";
import { setPendingImport } from "@/lib/pendingImport";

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
  binance_api_key: "", binance_api_secret: "", binance_testnet: false,
  timezone: "UTC",
};

// Curated broker timezones, styled to match the picker in ReplayModal:
// GMT±N (region / known brokers). Values are IANA names so DST is handled
// automatically — that's why winter/summer offsets appear as a single entry.
const TZ_PRESETS: Array<{ v: string; label: string }> = [
  { v: "UTC",                 label: "UTC (crypto / Binance / Bybit)" },
  { v: "Europe/Athens",       label: "GMT+2/+3 (MT5 EET — большинство MT5-брокеров)" },
  { v: "Europe/Moscow",       label: "GMT+3 (Moscow, без перехода)" },
  { v: "Europe/Kiev",         label: "GMT+2/+3 (Kyiv)" },
  { v: "Europe/London",       label: "GMT+0/+1 (London)" },
  { v: "Europe/Berlin",       label: "GMT+1/+2 (Central Europe)" },
  { v: "America/New_York",    label: "GMT-5/-4 (New York — OANDA, NinjaTrader)" },
  { v: "America/Chicago",     label: "GMT-6/-5 (Chicago — CME)" },
  { v: "America/Los_Angeles", label: "GMT-8/-7 (US Pacific)" },
  { v: "America/Sao_Paulo",   label: "GMT-3 (São Paulo)" },
  { v: "Asia/Dubai",          label: "GMT+4 (Dubai)" },
  { v: "Asia/Karachi",        label: "GMT+5 (Karachi)" },
  { v: "Asia/Bangkok",        label: "GMT+7 (Bangkok / Jakarta)" },
  { v: "Asia/Singapore",      label: "GMT+8 (Singapore / HK / China)" },
  { v: "Asia/Tokyo",          label: "GMT+9 (Tokyo / Seoul)" },
  { v: "Australia/Sydney",    label: "GMT+10/+11 (Sydney)" },
  { v: "Pacific/Auckland",    label: "GMT+12/+13 (Auckland)" },
];

export default function AccountsPage() {
  const t = useT();
  const { data: sub } = useMySubscription();
  const isMentorView = !!useMentorStore((s) => s.viewingStudentId);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [showPicker, setShowPicker] = useState(false);
  const [platform, setPlatform] = useState<"mt5" | "binance" | "bybit" | "ctrader" | "manual" | null>(null);
  // cTrader integration is pending Spotware KYC review (app status = Submitted).
  // Until it's Active, hide the entry point in the picker via an env flag so
  // public users don't see an option that errors out on click. Local dev sets
  // NEXT_PUBLIC_CTRADER_ENABLED=true in .env.local; prod leaves it unset.
  const ctraderUiEnabled = process.env.NEXT_PUBLIC_CTRADER_ENABLED === "true";
  // cTrader OAuth state. `ctraderPicker` carries the list returned from the
  // callback plus the link_state handshake token; showing the modal lets
  // the user pick which trading accounts to import.
  type CtraderPickerAccount = {
    ctrader_account_id: number;
    broker_name?: string;
    account_number?: string | number;
    live?: boolean;
    balance?: number;
    currency?: string;
  };
  const [ctraderPicker, setCtraderPicker] = useState<{
    link_state: string;
    accounts: CtraderPickerAccount[];
  } | null>(null);
  const [ctraderSelected, setCtraderSelected] = useState<Set<number>>(new Set());
  const [ctraderBusy, setCtraderBusy] = useState(false);
  const [ctraderError, setCtraderError] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [showSyncDays, setShowSyncDays] = useState<number | null>(null); // account id for exchange sync days picker
  const [syncDaysExchange, setSyncDaysExchange] = useState<"binance" | "bybit">("binance");
  const [syncDays, setSyncDays] = useState("30");
  const [form, setForm] = useState(emptyForm);
  const [importFile, setImportFile] = useState<File | null>(null);
  const [showServerGuide, setShowServerGuide] = useState(false);
  const [showAutoSyncPicker, setShowAutoSyncPicker] = useState(false);
  const [importSuccess, setImportSuccess] = useState<{ name: string; count: number } | null>(null);
  const queryClient = useQueryClient();
  const router = useRouter();

  async function load() {
    const res = await api.get<Account[]>("/accounts/");
    setAccounts(res.data);
    // Other pages (trades, dashboard) read accounts via TanStack Query.
    // This page maintains its own local list, so any time it refreshes we
    // also nudge the shared cache — otherwise newly-created accounts won't
    // appear elsewhere until a hard reload.
    queryClient.invalidateQueries({ queryKey: ["accounts"] });
  }

  useEffect(() => { load(); }, []);

  // cTrader OAuth popup → postMessage handshake. The callback HTML page
  // posts { kind: 'ctrader', payload } to this window after Spotware bounces
  // the user back. In dev the backend runs on a different port than the
  // frontend, so accept either origin.
  useEffect(() => {
    const apiOrigin = (() => {
      try { return new URL(process.env.NEXT_PUBLIC_API_URL || "").origin; }
      catch { return ""; }
    })();
    function onMessage(ev: MessageEvent) {
      if (ev.origin !== window.location.origin && ev.origin !== apiOrigin) return;
      const data: unknown = ev.data;
      if (!data || typeof data !== "object" || (data as { kind?: string }).kind !== "ctrader") return;
      const payload = (data as { payload?: { ok?: boolean; error?: string; link_state?: string; accounts?: unknown } }).payload ?? {};
      if (!payload.ok) {
        setCtraderError(payload.error || t("accounts.ctraderOauthFailed"));
        return;
      }
      const accs = (payload.accounts ?? []) as CtraderPickerAccount[];
      if (!payload.link_state || accs.length === 0) {
        setCtraderError(t("accounts.ctraderNoAccounts"));
        return;
      }
      setCtraderError("");
      setCtraderSelected(new Set(accs.map((a) => a.ctrader_account_id)));
      setCtraderPicker({ link_state: payload.link_state, accounts: accs });
    }
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
    // Intentionally exclude t/ctraderPicker: we only want a stable listener.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function openCtraderConnect() {
    setCtraderError("");
    try {
      const res = await api.post<{ authorize_url: string }>("/accounts/ctrader/authorize");
      // Centered popup so it doesn't get lost behind the main window.
      const w = 600, h = 720;
      const left = Math.max(0, window.screenX + (window.outerWidth - w) / 2);
      const top = Math.max(0, window.screenY + (window.outerHeight - h) / 2);
      window.open(
        res.data.authorize_url, "ctrader-oauth",
        `width=${w},height=${h},left=${left},top=${top}`,
      );
    } catch (e) {
      setCtraderError(getErrorMessage(e, "accounts.ctraderOauthFailed"));
    }
  }

  async function handleCtraderLink() {
    if (!ctraderPicker || ctraderSelected.size === 0) return;
    setCtraderBusy(true);
    setCtraderError("");
    try {
      await api.post("/accounts/ctrader/link", {
        state: ctraderPicker.link_state,
        ctrader_account_ids: Array.from(ctraderSelected),
      });
      setCtraderPicker(null);
      setCtraderSelected(new Set());
      await load();
    } catch (e) {
      setCtraderError(getErrorMessage(e, "accounts.ctraderLinkFailed"));
    } finally {
      setCtraderBusy(false);
    }
  }

  const plan = sub?.plan || "free";
  const isPro = plan === "pro" || plan === "gold" || plan === "max";
  const accountLimit = isPro ? 999 : 1;
  const accountLimitReached = accounts.length >= accountLimit;

  function set(k: string, v: string) { setForm((f) => ({ ...f, [k]: v })); }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    try {
      // Only send credentials for the chosen platform. Without this gate,
      // stale form state (browser autofill, dialogs cancelled mid-edit) can
      // leak e.g. a bybit_api_key into a Universal account, making it show
      // up under multiple platform groups in the list.
      const isMt5 = platform === "mt5";
      const isBinance = platform === "binance";
      const isBybit = platform === "bybit";
      const res = await api.post("/accounts/", {
        name: form.name,
        broker: form.broker || null,
        account_type: form.account_type,
        currency: form.currency,
        initial_balance: form.initial_balance ? Number(form.initial_balance) : 0,
        prop_firm: form.prop_firm || null,
        max_drawdown: form.max_drawdown ? Number(form.max_drawdown) : null,
        profit_target: form.profit_target ? Number(form.profit_target) : null,
        mt5_login: isMt5 && form.mt5_login ? Number(form.mt5_login) : null,
        mt5_password: isMt5 ? form.mt5_password || null : null,
        mt5_server: isMt5 ? form.mt5_server || null : null,
        bybit_api_key: isBybit ? form.bybit_api_key || null : null,
        bybit_api_secret: isBybit ? form.bybit_api_secret || null : null,
        bybit_testnet: isBybit ? form.bybit_testnet : false,
        binance_api_key: isBinance ? form.binance_api_key || null : null,
        binance_api_secret: isBinance ? form.binance_api_secret || null : null,
        binance_testnet: isBinance ? form.binance_testnet : false,
        timezone: form.timezone || "UTC",
      });
      const newAcc = res.data;
      const hasMt5 = form.mt5_login && form.mt5_password;
      const hasBinance = form.binance_api_key && form.binance_api_secret;
      const hasBybit = form.bybit_api_key && form.bybit_api_secret;

      // If file import account — import trades immediately
      let importCount = 0;
      let importError = "";
      let importErrorStatus = 0;
      if (platform === "manual" && importFile) {
        try {
          const fd = new FormData();
          fd.append("file", importFile);
          const importRes = await api.post(`/trades/import-csv?account_id=${newAcc.id}&currency=${form.currency || "USD"}`, fd, {
            headers: { "Content-Type": "multipart/form-data" },
          });
          importCount = importRes.data.imported ?? 0;
          queryClient.invalidateQueries({ queryKey: ["trades"] });
        } catch (err: any) {
          importError = err?.response?.data?.detail || "Import failed";
          importErrorStatus = err?.response?.status ?? 0;
        }
      }

      const accName = form.name;
      const hadFile = !!importFile;
      // If the CSV/XLSX wasn't recognized, route the user to the trades-page
      // manual column mapper so they can finish what they started. Hard
      // blockers (too-large / ZIP / empty) show as a plain toast — those
      // aren't fixable via column mapping.
      const lowerErr = importError.toLowerCase();
      const isFormatError =
        platform === "manual" &&
        hadFile &&
        importErrorStatus === 400 &&
        !lowerErr.includes("too large") &&
        !lowerErr.includes("zip") &&
        !lowerErr.includes("empty") &&
        !lowerErr.includes("пустой");

      // Hand the file to the trades-page mapper before clearing form state.
      if (isFormatError && importFile) {
        setPendingImport({
          file: importFile,
          accountId: newAcc.id,
          currency: form.currency || "USD",
        });
      }

      setForm(emptyForm);
      setImportFile(null);
      setShowForm(false);
      setPlatform(null);
      load();

      if (isFormatError) {
        // Auto-detect failed — jump straight to the manual column mapper
        // on the trades page. The original file is already handed off via
        // setPendingImport above, so the mapper opens with the file ready.
        router.push(`/dashboard/trades?openImport=${newAcc.id}`);
        return;
      }

      // Show import success dialog for file imports, toast for others
      if (platform === "manual" && hadFile && !importError) {
        setImportSuccess({ name: accName, count: importCount });
      } else {
        const msg = t("accounts.created") + (importError ? ` · ${importError}` : "");
        const syncAction = hasMt5
          ? { label: t("accounts.syncNow"), onClick: () => connectMt5(newAcc.id) }
          : hasBinance
          ? { label: t("accounts.syncNow"), onClick: () => connectExchangePrompt(newAcc.id, "binance") }
          : hasBybit
          ? { label: t("accounts.syncNow"), onClick: () => connectExchangePrompt(newAcc.id, "bybit") }
          : undefined;
        if (syncAction) {
          toast.success(msg, { action: syncAction });
        } else {
          toast.success(msg);
        }
      }
    } catch (e) {
      notifyError(e, "accounts.errorCreate");
    }
  }

  const [deleteTarget, setDeleteTarget] = useState<Account | null>(null);
  const [deleteConfirmText, setDeleteConfirmText] = useState("");
  const [editBalanceTarget, setEditBalanceTarget] = useState<Account | null>(null);
  const [editBalanceValue, setEditBalanceValue] = useState("");
  const [editBalanceSaving, setEditBalanceSaving] = useState(false);

  const [editTzTarget, setEditTzTarget] = useState<Account | null>(null);
  const [editTzValue, setEditTzValue] = useState<string>("UTC");
  const [editTzSaving, setEditTzSaving] = useState(false);

  async function saveTimezone() {
    if (!editTzTarget) return;
    setEditTzSaving(true);
    try {
      await api.patch(`/accounts/${editTzTarget.id}`, { timezone: editTzValue });
      setEditTzTarget(null);
      await load();
      // Display of every existing trade for this account shifts when TZ
      // changes — invalidate trade-driven caches so the next dashboard view
      // re-renders with the new bucketing.
      await queryClient.invalidateQueries({ queryKey: ["trades"] });
      await queryClient.invalidateQueries({ queryKey: ["analytics"], refetchType: "all" });
    } catch (e) {
      notifyError(e);
    } finally {
      setEditTzSaving(false);
    }
  }

  async function saveInitialBalance() {
    if (!editBalanceTarget) return;
    const raw = editBalanceValue.replace(",", ".").trim();
    const num = Number(raw);
    if (!Number.isFinite(num) || num < 0) return;
    setEditBalanceSaving(true);
    try {
      await api.patch(`/accounts/${editBalanceTarget.id}`, { initial_balance: num });
      setEditBalanceTarget(null);
      setEditBalanceValue("");
      await load();
      // refetchType:"all" also refetches inactive queries — drawdown/equity
      // live on the dashboard page, which is unmounted while we're here.
      await queryClient.invalidateQueries({ queryKey: ["analytics"], refetchType: "all" });
    } catch (e) {
      notifyError(e);
    } finally {
      setEditBalanceSaving(false);
    }
  }

  async function deleteAccount() {
    if (!deleteTarget) return;
    await api.delete(`/accounts/${deleteTarget.id}`);
    setDeleteTarget(null);
    setDeleteConfirmText("");
    load();
  }

  const [syncing, setSyncing] = useState<number | null>(null);
  const [syncErrors, setSyncErrors] = useState<Record<string, string>>({});
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const toastedErrorsRef = useRef<Set<string>>(new Set());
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
    setCooldowns((prev) => ({ ...prev, [key]: 30 }));
    try {
      const saved = JSON.parse(localStorage.getItem("sync_cooldowns") || "{}");
      saved[key] = Date.now() + 30000;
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
      pollSyncStatus("all");
    } catch (e) {
      notifyError(e, "accounts.syncError");
      setSyncing(null);
    }
  }

  function pollSyncStatus(scope: SyncScope = "all") {
    if (pollRef.current) clearInterval(pollRef.current);
    toastedErrorsRef.current.clear();
    let attempts = 0;
    // MT5 can take ~70s to fail a bad account (kill+restart = 2×30s init timeouts),
    // so the poll must outlive that or the error lands after we've stopped listening.
    const MAX_POLLS = 75; // ×2s ≈ 150s safety backstop

    type StatusData = { account_errors?: Record<string, unknown>; errors_by_broker?: Record<string, unknown>; state?: string };
    const surface = (data: StatusData) => {
      // Inline per-account errors are MT5-only — show them only when this sync touched MT5.
      if ((scope === "all" || scope === "mt5") && data.account_errors && Object.keys(data.account_errors).length > 0) {
        setSyncErrors(
          Object.fromEntries(
            Object.entries(data.account_errors).map(([k, v]) => [k, getErrorMessage(v)]),
          ),
        );
      }
      // Toast only the broker(s) actually synced — each broker keeps its last error
      // stickily, so an unscoped global error would re-fire another broker's stale failure.
      syncErrorsForScope(data, scope).forEach(({ key, error }) => {
        if (!toastedErrorsRef.current.has(key)) {
          toastedErrorsRef.current.add(key);
          notifyError(error);
        }
      });
    };
    const finish = () => {
      clearInterval(pollRef.current!);
      pollRef.current = null;
      setSyncing(null);
      load();
      queryClient.invalidateQueries({ queryKey: ["trades"] });
      queryClient.invalidateQueries({ queryKey: ["analytics"] });
    };

    pollRef.current = setInterval(async () => {
      attempts++;
      if (attempts > MAX_POLLS) {
        // Deadline hit — do one last check so a slow error isn't silently dropped,
        // and tell the user if it's genuinely still running rather than leaving silence.
        try {
          const { data } = await api.get("/accounts/sync-status");
          surface(data);
          if (data.state === "syncing") notifyInfo("accounts.syncStillRunning");
        } catch { /* ignore */ }
        finish();
        return;
      }
      try {
        const { data } = await api.get("/accounts/sync-status");
        surface(data);
        if (data.state === "syncing") return;
      } catch { /* ignore */ }
      finish();
    }, 2000);
  }

  async function connectMt5(id: number) {
    if (getCooldown(String(id)) > 0) return;
    setSyncing(id);
    setSyncErrors({});
    try {
      await api.post(`/accounts/${id}/connect-mt5`);
      startCooldown(String(id));
      pollSyncStatus("mt5");
    } catch (e) {
      notifyError(e, "accounts.connectError");
      setSyncing(null);
    }
  }

  function connectExchangePrompt(id: number, exchange: "binance" | "bybit") {
    if (getCooldown(String(id)) > 0) return;
    setSyncDays("30");
    setSyncDaysExchange(exchange);
    setShowSyncDays(id);
  }

  async function connectExchange(id: number, days: number, exchange: "binance" | "bybit") {
    setSyncing(id);
    setSyncErrors({});
    try {
      await api.post(`/accounts/${id}/connect-${exchange}?days=${days}`);
      startCooldown(String(id));
      pollSyncStatus(exchange);
    } catch (e) {
      notifyError(e, "accounts.connectError");
      setSyncing(null);
    }
  }

  async function connectCtrader(id: number) {
    if (getCooldown(String(id)) > 0) return;
    setSyncing(id);
    setSyncErrors({});
    try {
      await api.post(`/accounts/${id}/connect-ctrader`);
      startCooldown(String(id));
      pollSyncStatus("ctrader");
    } catch (e) {
      notifyError(e, "accounts.connectError");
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
    <div className="p-3 sm:p-6">
      <div className="flex items-center justify-between mb-4 sm:mb-5">
        <div>
          <h2 className="text-lg sm:text-xl font-bold">{t("accounts.title")}</h2>
          <p className="text-xs sm:text-sm text-muted-foreground">{accounts.length} {t("accounts.countLabel")}</p>
        </div>
        <div className="flex items-center gap-4">
          <p className="text-xs text-muted-foreground hidden sm:block">
            {t("accounts.importHelp")}{" "}
            <a href="/blog" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">{t("accounts.importHelpLink")}</a>
          </p>
        <div className="flex gap-2">
          {!isMentorView && <Button variant="outline" size="sm" onClick={syncAll} disabled={!!syncing || getCooldown("all") > 0}>
            <RefreshCcw size={16} className={syncing === -1 ? "animate-spin" : ""} />
            <span className="hidden sm:inline">{getCooldown("all") > 0 ? `${getCooldown("all")}s` : syncing === -1 ? t("accounts.syncing") : t("accounts.syncAll")}</span>
          </Button>}
          {!isMentorView && <Button size="sm" onClick={() => setShowPicker(true)} disabled={accountLimitReached}>
            <Plus size={16} /> <span className="hidden sm:inline">{t("accounts.addAccount")}</span>
            {accountLimitReached && <Lock size={12} className="ml-1" />}
          </Button>}
        </div>
        </div>
      </div>

      {/* Empty state — two equal boxes */}
      {accounts.length === 0 && !isMentorView && (
        <div className="flex items-center justify-center min-h-[60vh]">
          <div className="max-w-2xl w-full">
            <div className="text-center mb-8">
              <h3 className="text-xl font-bold mb-2">{t("accounts.emptyTitle")}</h3>
              <p className="text-sm text-muted-foreground">{t("accounts.emptySubtitle")}</p>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {/* File import */}
              <button
                onClick={() => { setPlatform("manual"); setShowForm(true); }}
                className="relative flex flex-col items-center gap-4 p-8 rounded-2xl border border-border hover:border-green-500/50 hover:bg-green-500/5 transition-all cursor-pointer text-center"
              >
                <div className="w-14 h-14 rounded-xl bg-green-500/10 flex items-center justify-center">
                  <FileUp size={28} className="text-green-500" />
                </div>
                <div>
                  <p className="font-semibold text-base mb-1">{t("accounts.fileImportTitle")}</p>
                  <p className="text-xs text-muted-foreground">{t("accounts.fileImportDesc")}</p>
                </div>
              </button>
              {/* Auto-sync */}
              <button
                onClick={() => setShowAutoSyncPicker(true)}
                className="flex flex-col items-center gap-4 p-8 rounded-2xl border border-border hover:border-blue-500/50 hover:bg-blue-500/5 transition-all cursor-pointer text-center"
              >
                <div className="w-14 h-14 rounded-xl bg-blue-500/10 flex items-center justify-center">
                  <Zap size={28} className="text-blue-500" />
                </div>
                <div>
                  <p className="font-semibold text-base mb-1">{t("accounts.autoSyncTitle")}</p>
                  <p className="text-xs text-muted-foreground">{t("accounts.autoSyncDesc")}</p>
                </div>
              </button>
            </div>
            {/* YouTube tutorial — new-user lifeline. CSV import is where people
                quietly give up; a short video rescues them and feeds the only
                channel that converts. */}
            <a
              href="https://www.youtube.com/watch?v=7L81BJLGRMY"
              target="_blank"
              rel="noopener noreferrer"
              className="mt-4 flex items-center gap-4 p-5 rounded-2xl border border-border hover:border-red-500/50 hover:bg-red-500/5 transition-all"
            >
              <div className="w-12 h-12 rounded-xl bg-red-500/10 flex items-center justify-center shrink-0">
                <Youtube size={26} className="text-red-500" />
              </div>
              <div className="text-left flex-1 min-w-0">
                <p className="font-semibold text-sm mb-0.5">{t("accounts.videoTutorialTitle")}</p>
                <p className="text-xs text-muted-foreground">{t("accounts.videoTutorialDesc")}</p>
              </div>
            </a>
          </div>
        </div>
      )}

      {(() => {
        if (accounts.length === 0) return null;
        const mt5Accounts = accounts.filter(a => a.mt5_login);
        const binanceAccounts = accounts.filter(a => (a as any).binance_api_key);
        const bybitAccounts = accounts.filter(a => (a as any).bybit_api_key && !a.mt5_login);
        const ctraderAccounts = accounts.filter(a => !!a.ctrader_account_id);
        const otherAccounts = accounts.filter(a =>
          !a.mt5_login
          && !(a as any).binance_api_key
          && !(a as any).bybit_api_key
          && !a.ctrader_account_id
        );
        const sections = [
          { key: "mt5", label: "MetaTrader 5", icon: "📊", accounts: mt5Accounts },
          { key: "binance", label: "Binance", icon: "🔶", accounts: binanceAccounts },
          { key: "bybit", label: "Bybit", icon: "⚡", accounts: bybitAccounts },
          { key: "ctrader", label: "cTrader", icon: "🅒", accounts: ctraderAccounts },
          { key: "other", label: t("accounts.manual"), accounts: otherAccounts },
        ].filter(s => s.accounts.length > 0);

        return sections.map(section => (
          <div key={section.key} className="mb-6">
            <h3 className="text-sm font-semibold text-muted-foreground uppercase tracking-wider mb-3 flex items-center gap-2">
              {section.icon && <span>{section.icon}</span>}
              {section.label}
              <span className="text-xs font-normal">({section.accounts.length})</span>
            </h3>
            <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-3 sm:gap-4">
              {section.accounts.map((acc) => {
                const idx = accounts.indexOf(acc);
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
                  variant={acc.is_backtest ? "secondary" : (typeBadgeVariant[acc.account_type]?.variant ?? "secondary")}
                  className={acc.is_backtest ? "" : typeBadgeVariant[acc.account_type]?.className}
                >
                  {/* Backtest is a workspace mode, not a broker classification —
                      always wins over account_type for display. */}
                  {acc.is_backtest ? t("backtest.typeLabel") : acc.account_type}
                </Badge>
                {!isMentorView && <Button variant="ghost" size="icon-xs" onClick={() => { setDeleteTarget(acc); setDeleteConfirmText(""); }} className="text-muted-foreground hover:text-destructive">
                  <svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>
                </Button>}
              </div>
            </CardHeader>

            <CardContent>
              <p className="text-2xl font-bold mb-1">
                ${(acc.current_balance ?? acc.initial_balance).toLocaleString()}
                <span className="text-sm text-muted-foreground ml-1">
                  {acc.binance_api_key ? "USDⓈ-M" : acc.currency}
                </span>
              </p>
              <div className="flex items-center gap-3 text-xs text-muted-foreground">
                <span className="inline-flex items-center gap-1">
                  {t("accounts.initial")}: ${acc.initial_balance.toLocaleString()}
                  {!isMentorView && (
                    <button
                      type="button"
                      onClick={() => {
                        setEditBalanceTarget(acc);
                        setEditBalanceValue(String(acc.initial_balance ?? 0));
                      }}
                      className="opacity-60 hover:opacity-100 hover:text-foreground transition"
                      title={t("accounts.editInitialBalance")}
                    >
                      <Pencil size={11} />
                    </button>
                  )}
                </span>
                {acc.trade_count > 0 && <span>• {acc.trade_count} {t("accounts.trades")}</span>}
                <span className="inline-flex items-center gap-1">
                  • TZ: {acc.timezone || "UTC"}
                  {!isMentorView && (
                    <button
                      type="button"
                      onClick={() => {
                        setEditTzTarget(acc);
                        setEditTzValue(acc.timezone || "UTC");
                      }}
                      className="opacity-60 hover:opacity-100 hover:text-foreground transition"
                      title={t("accounts.editTimezone")}
                    >
                      <Pencil size={11} />
                    </button>
                  )}
                </span>
              </div>

              {(acc.max_drawdown || acc.profit_target || acc.mt5_login || acc.binance_api_key || acc.bybit_api_key || acc.ctrader_account_id) && (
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
                      {acc.binance_api_key && (
                        <span className="flex items-center gap-1 text-yellow-500">
                          <Plug size={11} /> Binance
                        </span>
                      )}
                      {acc.bybit_api_key && (
                        <span className="flex items-center gap-1 text-orange-500">
                          <Plug size={11} /> Bybit
                        </span>
                      )}
                      {acc.ctrader_account_id && (
                        <span className="flex items-center gap-1 text-red-400">
                          <Plug size={11} /> cTrader #{acc.ctrader_account_id}
                          {acc.ctrader_needs_reauth && (
                            <span className="ml-1 text-yellow-400">⚠ {t("accounts.ctraderReauth")}</span>
                          )}
                        </span>
                      )}
                    </div>
                    {!isMentorView && (acc.mt5_login || acc.binance_api_key || acc.bybit_api_key || acc.ctrader_account_id) && (
                      <div className="flex flex-col items-end gap-1">
                        <Button
                          variant="ghost"
                          size="xs"
                          onClick={() => {
                            if (isOverLimit) return;
                            if (acc.mt5_login) connectMt5(acc.id);
                            else if (acc.binance_api_key) connectExchangePrompt(acc.id, "binance");
                            else if (acc.bybit_api_key) connectExchangePrompt(acc.id, "bybit");
                            else if (acc.ctrader_account_id) connectCtrader(acc.id);
                          }}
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
          </div>
        ));
      })()}

      {/* Platform picker */}
      {/* Platform picker — two-tier: file import (dominant) + auto-sync */}
      <Dialog open={showPicker} onOpenChange={setShowPicker}>
        <DialogContent className="sm:max-w-lg" showCloseButton>
          <DialogHeader>
            <DialogTitle>{t("accounts.choosePlatform")}</DialogTitle>
          </DialogHeader>
          <div className="space-y-3 py-2">
            {/* File import — primary option */}
            <button
              onClick={() => { setPlatform("manual"); setShowPicker(false); setShowForm(true); }}
              className="relative w-full flex items-center gap-4 p-4 rounded-xl border border-border hover:border-green-500/30 hover:bg-green-500/5 transition-all cursor-pointer text-left"
            >
              <div className="w-10 h-10 rounded-lg bg-green-500/10 flex items-center justify-center shrink-0">
                <FileUp size={20} className="text-green-500" />
              </div>
              <div>
                <p className="font-semibold text-sm mb-0.5">{t("accounts.fileImportTitle")}</p>
                <p className="text-xs text-muted-foreground">{t("accounts.fileImportDesc")}</p>
              </div>
            </button>

            {/* Auto-sync — secondary */}
            <button
              onClick={() => { setShowPicker(false); setShowAutoSyncPicker(true); }}
              className="w-full flex items-center gap-4 p-4 rounded-xl border border-border hover:border-blue-500/30 hover:bg-blue-500/5 transition-all cursor-pointer text-left"
            >
              <div className="w-10 h-10 rounded-lg bg-blue-500/10 flex items-center justify-center shrink-0">
                <Zap size={20} className="text-blue-500" />
              </div>
              <div>
                <p className="font-medium text-sm mb-0.5">{t("accounts.autoSyncTitle")}</p>
                <p className="text-xs text-muted-foreground">{t("accounts.autoSyncDesc")}</p>
              </div>
            </button>
          </div>
        </DialogContent>
      </Dialog>

      {/* Auto-sync broker picker */}
      <Dialog open={showAutoSyncPicker} onOpenChange={setShowAutoSyncPicker}>
        <DialogContent className="sm:max-w-lg" showCloseButton>
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <button onClick={() => { setShowAutoSyncPicker(false); setShowPicker(true); }} className="text-muted-foreground hover:text-foreground">
                <ArrowLeft size={18} />
              </button>
              {t("accounts.autoSyncChoose")}
            </DialogTitle>
          </DialogHeader>
          <div className={`grid gap-3 py-2 ${ctraderUiEnabled ? "grid-cols-2 md:grid-cols-4" : "grid-cols-3"}`}>
            <button
              onClick={() => { setPlatform("mt5"); setShowAutoSyncPicker(false); setShowForm(true); }}
              className="flex flex-col items-center gap-3 p-5 rounded-xl border border-border hover:border-primary hover:bg-muted/50 transition-all cursor-pointer"
            >
              <svg width="44" height="44" viewBox="0 0 48 48" fill="none">
                <rect width="48" height="48" rx="12" fill="#2563eb" fillOpacity="0.1"/>
                <text x="24" y="30" textAnchor="middle" fill="#3b82f6" fontSize="16" fontWeight="700" fontFamily="system-ui">MT5</text>
              </svg>
              <span className="font-semibold text-sm">MetaTrader 5</span>
              <span className="text-[11px] text-muted-foreground text-center">{t("accounts.mt5Desc")}</span>
            </button>
            <button
              onClick={() => { setPlatform("binance"); setShowAutoSyncPicker(false); setShowForm(true); }}
              className="flex flex-col items-center gap-3 p-5 rounded-xl border border-border hover:border-yellow-500 hover:bg-muted/50 transition-all cursor-pointer"
            >
              <svg width="44" height="44" viewBox="0 0 48 48" fill="none">
                <rect width="48" height="48" rx="12" fill="#1e2026"/>
                <g transform="translate(9,9) scale(0.012)">
                  <path fill="#f3ba2f" d="M764.48,1050.52,1250,565l485.75,485.73,282.5-282.5L1250,0,482,768l282.49,282.5M0,1250,282.51,967.45,565,1249.94,282.49,1532.45Zm764.48,199.51L1250,1935l485.74-485.72,282.65,282.35-.14.15L1250,2500,482,1732l-.4-.4,282.91-282.12M1935,1250.12l282.51-282.51L2500,1250.1,2217.5,1532.61Z"/>
                  <path fill="#f3ba2f" d="M1536.52,1249.85h.12L1250,963.19,1038.13,1175h0l-24.34,24.35-50.2,50.21-.4.39.4.41L1250,1536.81l286.66-286.66.14-.16-.26-.14"/>
                </g>
              </svg>
              <span className="font-semibold text-sm">Binance</span>
              <span className="text-[11px] text-muted-foreground text-center">{t("accounts.binanceDesc")}</span>
            </button>
            <button
              onClick={() => { setPlatform("bybit"); setShowAutoSyncPicker(false); setShowForm(true); }}
              className="flex flex-col items-center gap-3 p-5 rounded-xl border border-border hover:border-orange-500 hover:bg-muted/50 transition-all cursor-pointer"
            >
              <svg width="44" height="44" viewBox="0 0 48 48" fill="none">
                <rect width="48" height="48" rx="12" fill="#1a1a2e"/>
                <text x="24" y="28" textAnchor="middle" fill="#ffffff" fontSize="11" fontWeight="800" fontFamily="system-ui" letterSpacing="0.5">BYB<tspan fill="#f7a600" dy="-2">I</tspan><tspan dy="2">T</tspan></text>
              </svg>
              <span className="font-semibold text-sm">Bybit</span>
              <span className="text-[11px] text-muted-foreground text-center">{t("accounts.bybitDesc")}</span>
            </button>
            {ctraderUiEnabled && (
              <button
                onClick={() => { setPlatform("ctrader"); setShowAutoSyncPicker(false); openCtraderConnect(); }}
                className="flex flex-col items-center gap-3 p-5 rounded-xl border border-border hover:border-sky-500 hover:bg-muted/50 transition-all cursor-pointer"
              >
                <svg width="44" height="44" viewBox="0 0 48 48" fill="none">
                  <rect width="48" height="48" rx="12" fill="#0ea5e9" fillOpacity="0.12"/>
                  <text x="24" y="30" textAnchor="middle" fill="#38bdf8" fontSize="13" fontWeight="700" fontFamily="system-ui">cT</text>
                </svg>
                <span className="font-semibold text-sm">cTrader</span>
                <span className="text-[11px] text-muted-foreground text-center">{t("accounts.ctraderDesc")}</span>
              </button>
            )}
          </div>
          {ctraderError && (
            <p className="text-xs text-red-400 mt-2 text-center">{ctraderError}</p>
          )}
        </DialogContent>
      </Dialog>

      {/* cTrader account picker — opens after OAuth popup succeeds and the
          user has at least one cTrader trading account under their login. */}
      <Dialog open={!!ctraderPicker} onOpenChange={(open) => { if (!open) setCtraderPicker(null); }}>
        <DialogContent className="sm:max-w-lg" showCloseButton>
          <DialogHeader>
            <DialogTitle>{t("accounts.ctraderPickerTitle")}</DialogTitle>
          </DialogHeader>
          <p className="text-xs text-muted-foreground mb-2">
            {t("accounts.ctraderPickerHint")}
          </p>
          <div className="space-y-2 max-h-80 overflow-y-auto">
            {ctraderPicker?.accounts.map((a) => {
              const checked = ctraderSelected.has(a.ctrader_account_id);
              return (
                <label
                  key={a.ctrader_account_id}
                  className={`flex items-center gap-3 rounded-lg border px-3 py-2 cursor-pointer transition ${checked ? "border-primary bg-primary/5" : "border-border hover:border-muted-foreground/40"}`}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => setCtraderSelected((prev) => {
                      const next = new Set(prev);
                      if (next.has(a.ctrader_account_id)) next.delete(a.ctrader_account_id);
                      else next.add(a.ctrader_account_id);
                      return next;
                    })}
                    className="size-4 accent-primary"
                  />
                  <div className="flex-1 min-w-0">
                    <div className="text-sm font-medium truncate">
                      {a.broker_name || "cTrader"}{" "}
                      <span className="text-muted-foreground font-normal">#{a.account_number ?? a.ctrader_account_id}</span>
                    </div>
                    <div className="text-[11px] text-muted-foreground flex items-center gap-2">
                      <span>{a.live ? t("accounts.ctraderLive") : t("accounts.ctraderDemo")}</span>
                      {typeof a.balance === "number" && (
                        <span>• {a.balance.toLocaleString()} {a.currency ?? ""}</span>
                      )}
                    </div>
                  </div>
                </label>
              );
            })}
          </div>
          {ctraderError && (
            <p className="text-xs text-red-400">{ctraderError}</p>
          )}
          <DialogFooter>
            <Button variant="ghost" onClick={() => setCtraderPicker(null)}>
              {t("accounts.cancel")}
            </Button>
            <Button
              onClick={handleCtraderLink}
              disabled={ctraderBusy || ctraderSelected.size === 0}
            >
              {ctraderBusy ? t("accounts.linking") : t("accounts.linkCtrader")}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Binance sync days picker */}
      <Dialog open={showSyncDays !== null} onOpenChange={() => setShowSyncDays(null)}>
        <DialogContent className="sm:max-w-sm" showCloseButton>
          <DialogHeader>
            <DialogTitle>{t("accounts.syncHistory")}</DialogTitle>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div>
              <Label className="text-xs text-muted-foreground mb-2 block">{t("accounts.syncDaysLabel")}</Label>
              <Select value={syncDays} onValueChange={(v) => v && setSyncDays(v)}>
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="7" label="7 days">7 {t("accounts.days")} (~5s)</SelectItem>
                  <SelectItem value="30" label="30 days">30 {t("accounts.days")} (~15s)</SelectItem>
                  <SelectItem value="90" label="90 days">90 {t("accounts.days")} (~30s)</SelectItem>
                  <SelectItem value="180" label="6 months">180 {t("accounts.days")} (~1m)</SelectItem>
                  <SelectItem value="365" label="1 year">365 {t("accounts.days")} (~2m)</SelectItem>
                  <SelectItem value="735" label="2 years">735 {t("accounts.days")} (~4m)</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <p className="text-xs text-muted-foreground">{t("accounts.syncDaysWarning")}</p>
            <Button className="w-full" onClick={() => {
              const id = showSyncDays!;
              const exchange = syncDaysExchange;
              setShowSyncDays(null);
              connectExchange(id, Number(syncDays), exchange);
            }}>
              {t("accounts.startSync")}
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* Форма добавления */}
      <Dialog open={showForm} onOpenChange={(open) => {
        setShowForm(open);
        if (!open) {
          // Always start the next open from a blank form. Without this, fields
          // typed (or browser-autofilled) into a previously-cancelled dialog
          // can carry into the next account creation.
          setForm(emptyForm);
          setImportFile(null);
          setPlatform(null);
        }
      }}>
        <DialogContent className="sm:max-w-lg" showCloseButton>
          <DialogHeader>
            <DialogTitle>{t("accounts.newAccount")}</DialogTitle>
          </DialogHeader>

          <form onSubmit={handleSubmit} className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <div className={platform === "manual" ? "col-span-1" : "col-span-2"}>
                <Label className="text-xs text-muted-foreground mb-1">{t("accounts.nameLabel")}</Label>
                <Input value={form.name} onChange={(e) => set("name", e.target.value)}
                  placeholder={t("accounts.namePlaceholder")}
                  required
                />
              </div>

              <div>
                <Label className="text-xs text-muted-foreground mb-1">{t("accounts.currency")}</Label>
                <Select value={form.currency} onValueChange={(v) => set("currency", v ?? "USD")}>
                  <SelectTrigger className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="USD" label="USD ($)">USD ($)</SelectItem>
                    <SelectItem value="EUR" label="EUR (€)">EUR (€)</SelectItem>
                    <SelectItem value="GBP" label="GBP (£)">GBP (£)</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>

            <div>
              <Label className="text-xs text-muted-foreground mb-1">{t("accounts.timezone")}</Label>
              <Select value={form.timezone} onValueChange={(v) => set("timezone", v ?? "UTC")}>
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {TZ_PRESETS.map((tz) => (
                    <SelectItem key={tz.v} value={tz.v} label={tz.label}>{tz.label}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            {/* Initial balance — only for manual accounts. Sync-based
                accounts get it auto-filled from the broker on first sync. */}
            {platform === "manual" && (
              <div>
                <Label className="text-xs text-muted-foreground mb-1">
                  {t("accounts.initialBalance")}
                  <span className="ml-1 opacity-60">({t("accounts.optional")})</span>
                </Label>
                <Input
                  type="number"
                  step="0.01"
                  min="0"
                  value={form.initial_balance}
                  onChange={(e) => set("initial_balance", e.target.value)}
                  placeholder="0"
                />
              </div>
            )}

            {/* Import file for file-import accounts */}
            {platform === "manual" && (
              <div>
                <label className="flex items-center justify-center gap-2 px-4 py-4 rounded-lg border-2 border-dashed border-border hover:border-green-500/50 cursor-pointer transition-colors text-sm text-muted-foreground">
                  <Upload size={16} />
                  {importFile ? importFile.name : t("accounts.importChooseFile")}
                  <input
                    type="file"
                    accept=".csv,.xlsx,.xls,.html,.htm,.xml"
                    className="hidden"
                    onChange={(e) => setImportFile(e.target.files?.[0] ?? null)}
                  />
                </label>
                {importFile && (
                  <button type="button" onClick={() => setImportFile(null)} className="text-xs text-muted-foreground hover:text-foreground mt-1 underline underline-offset-2">
                    {t("accounts.importRemoveFile")}
                  </button>
                )}
              </div>
            )}

            {/* Platform-specific credentials */}
            {platform !== "manual" && <Separator />}
            {platform === "mt5" && (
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
                    <div className="flex items-center justify-between mb-1">
                      <Label className="text-xs text-muted-foreground">{t("accounts.mt5Server")}</Label>
                      <button type="button" onClick={() => setShowServerGuide(true)}
                        className="inline-flex items-center gap-1 text-[11px] text-amber-500 hover:text-amber-400 transition-colors"
                      >
                        <HelpCircle className="w-3 h-3" />
                        {t("accounts.mt5ServerGuide")}
                      </button>
                    </div>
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
            )}
            {platform === "binance" && (
              <div>
                <p className="text-xs text-muted-foreground mb-2">{t("accounts.binanceSection")}</p>
                <div className="grid grid-cols-1 gap-3">
                  <div>
                    <Label className="text-xs text-muted-foreground mb-1">{t("accounts.binanceApiKey")}</Label>
                    <Input value={form.binance_api_key}
                      onChange={(e) => set("binance_api_key", e.target.value)}
                      placeholder="API Key"
                    />
                  </div>
                  <div>
                    <Label className="text-xs text-muted-foreground mb-1">{t("accounts.binanceApiSecret")}</Label>
                    <Input type="password" value={form.binance_api_secret}
                      onChange={(e) => set("binance_api_secret", e.target.value)}
                      placeholder="API Secret"
                    />
                  </div>
                </div>
              </div>
            )}
            {platform === "bybit" && (
              <div>
                <p className="text-xs text-muted-foreground mb-2">{t("accounts.bybitSection")}</p>
                <div className="grid grid-cols-1 gap-3">
                  <div>
                    <Label className="text-xs text-muted-foreground mb-1">{t("accounts.bybitApiKey")}</Label>
                    <Input value={form.bybit_api_key}
                      onChange={(e) => set("bybit_api_key", e.target.value)}
                      placeholder="API Key"
                    />
                  </div>
                  <div>
                    <Label className="text-xs text-muted-foreground mb-1">{t("accounts.bybitApiSecret")}</Label>
                    <Input type="password" value={form.bybit_api_secret}
                      onChange={(e) => set("bybit_api_secret", e.target.value)}
                      placeholder="API Secret"
                    />
                  </div>
                </div>
              </div>
            )}

            <DialogFooter>
              <Button type="button" variant="ghost" onClick={() => {
                setShowForm(false);
                setForm(emptyForm);
                setImportFile(null);
                setPlatform(null);
              }}>
                {t("accounts.cancel")}
              </Button>
              <Button type="submit">
                {t("accounts.create")}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Import success dialog */}
      <Dialog open={importSuccess !== null} onOpenChange={() => setImportSuccess(null)}>
        <DialogContent className="sm:max-w-sm" showCloseButton>
          <div className="flex flex-col items-center text-center py-4 gap-4">
            <div className="w-14 h-14 rounded-full bg-green-500/10 flex items-center justify-center">
              <CheckCircle2 size={28} className="text-green-500" />
            </div>
            <div>
              <h3 className="text-lg font-semibold mb-1">{t("accounts.importSuccessTitle")}</h3>
              <p className="text-sm text-muted-foreground">
                {t("accounts.importSuccessMessage", { name: importSuccess?.name ?? "", count: String(importSuccess?.count ?? 0) })}
              </p>
            </div>
            <div className="rounded-lg bg-muted/50 border border-border px-4 py-3 text-xs text-muted-foreground text-left">
              {t("accounts.importSuccessHint")}
            </div>
            <Button onClick={() => setImportSuccess(null)} className="w-full">
              {t("accounts.importSuccessOk")}
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* Delete confirmation modal */}
      {deleteTarget && (
        <div className="fixed inset-0 z-[200] flex items-center justify-center bg-black/50" onClick={() => setDeleteTarget(null)}>
          <div className="w-96 rounded-xl border border-border bg-popover p-6 shadow-2xl space-y-4" onClick={(e) => e.stopPropagation()}>
            <div className="space-y-2">
              <p className="font-semibold text-base text-destructive">{t("accounts.deleteTitle")}</p>
              <p className="text-sm text-muted-foreground">
                {t("accounts.deleteWarning", { name: deleteTarget.name, count: String(deleteTarget.trade_count) })}
              </p>
              <p className="text-sm font-medium text-destructive bg-destructive/10 border border-destructive/30 rounded-md px-3 py-2">
                {t("accounts.deleteWarningDanger")}
              </p>
            </div>
            <div className="space-y-1.5">
              <label className="text-xs text-muted-foreground">{t("accounts.deleteTypeYes")}</label>
              <input
                type="text"
                value={deleteConfirmText}
                onChange={(e) => setDeleteConfirmText(e.target.value)}
                className="w-full px-3 py-2 rounded-lg border border-border bg-background text-sm focus:outline-none focus:ring-2 focus:ring-destructive/50"
                autoFocus
              />
            </div>
            <div className="flex justify-end gap-2">
              <button
                onClick={() => setDeleteTarget(null)}
                className="px-4 py-2 rounded-lg text-sm text-muted-foreground hover:bg-muted transition-colors"
              >
                {t("accounts.cancel")}
              </button>
              <button
                onClick={deleteAccount}
                disabled={deleteConfirmText !== (useLangStore.getState().lang === "ru" ? "УДАЛИТЬ" : "DELETE")}
                className="px-4 py-2 rounded-lg text-sm font-medium bg-destructive text-destructive-foreground hover:opacity-90 transition-opacity disabled:opacity-30 disabled:cursor-not-allowed"
              >
                {t("accounts.deleteBtn")}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Edit initial balance dialog */}
      <Dialog
        open={editBalanceTarget !== null}
        onOpenChange={(open) => { if (!open) { setEditBalanceTarget(null); setEditBalanceValue(""); } }}
      >
        <DialogContent className="sm:max-w-sm" showCloseButton>
          <DialogHeader>
            <DialogTitle>{t("accounts.editInitialBalance")}</DialogTitle>
          </DialogHeader>
          <form
            onSubmit={(e) => { e.preventDefault(); saveInitialBalance(); }}
            className="space-y-4 py-2"
          >
            <div>
              <Label className="text-xs text-muted-foreground mb-1">
                {t("accounts.initialBalance")}
                {editBalanceTarget?.currency ? ` (${editBalanceTarget.currency})` : ""}
              </Label>
              <Input
                type="number"
                step="0.01"
                min="0"
                value={editBalanceValue}
                onChange={(e) => setEditBalanceValue(e.target.value)}
                autoFocus
                required
              />
            </div>
            <DialogFooter>
              <Button type="button" variant="ghost" onClick={() => setEditBalanceTarget(null)}>
                {t("accounts.cancel")}
              </Button>
              <Button type="submit" disabled={editBalanceSaving}>
                {editBalanceSaving ? "…" : t("accounts.save")}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Edit timezone dialog */}
      <Dialog
        open={editTzTarget !== null}
        onOpenChange={(open) => { if (!open) setEditTzTarget(null); }}
      >
        <DialogContent className="sm:max-w-md" showCloseButton>
          <DialogHeader>
            <DialogTitle>{t("accounts.editTimezone")}</DialogTitle>
          </DialogHeader>
          <form
            onSubmit={(e) => { e.preventDefault(); saveTimezone(); }}
            className="space-y-4 py-2"
          >
            <div>
              <Label className="text-xs text-muted-foreground mb-1">{t("accounts.timezone")}</Label>
              <Select value={editTzValue} onValueChange={(v) => setEditTzValue(v ?? "UTC")}>
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {TZ_PRESETS.map((tz) => (
                    <SelectItem key={tz.v} value={tz.v} label={tz.label}>{tz.label}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <p className="text-[11px] text-amber-500/90 mt-2">
                {t("accounts.editTimezoneWarning")}
              </p>
            </div>
            <DialogFooter>
              <Button type="button" variant="ghost" onClick={() => setEditTzTarget(null)}>
                {t("accounts.cancel")}
              </Button>
              <Button type="submit" disabled={editTzSaving}>
                {editTzSaving ? "…" : t("accounts.save")}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* MT5 Server Guide Dialog */}
      <Dialog open={showServerGuide} onOpenChange={setShowServerGuide}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>{t("accounts.mt5ServerGuideTitle")}</DialogTitle>
          </DialogHeader>
          <div className="text-sm text-muted-foreground space-y-3">
            <p>{t("accounts.mt5ServerGuideText1")}</p>
            <div className="rounded-lg border border-border overflow-hidden">
              <img src="/guides/mt5-server.png" alt="MT5 server name" className="w-full" />
            </div>
            <p>{t("accounts.mt5ServerGuideText2")}</p>
            <p>{t("accounts.mt5ServerGuideText3")}</p>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
