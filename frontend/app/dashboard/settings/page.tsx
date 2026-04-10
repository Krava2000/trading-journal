"use client";
import { useState } from "react";
import Link from "next/link";
import { Card, CardContent } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { Select, SelectTrigger, SelectValue, SelectContent, SelectItem } from "@/components/ui/select";
import { UserCheck, Trash2, Sun, Moon, Check, CreditCard } from "lucide-react";
import { useActiveAccount } from "@/lib/useActiveAccount";
import { useAccounts, useMySubscription } from "@/lib/queries";
import { useAuthStore } from "@/store/auth";
import { useThemeStore } from "@/store/theme";
import type { AccentColor } from "@/store/theme";
import { useLangStore } from "@/store/lang";
import { useT } from "@/lib/useT";
import { useConfirm } from "@/components/ui/confirm-dialog";
import api from "@/lib/api";

const CURRENCIES = [
  { code: "USD", label: "USD ($)" },
  { code: "RUB", label: "RUB (₽)" },
  { code: "EUR", label: "EUR (€)" },
];

const ACCENTS: { value: AccentColor; labelKey: string; swatch: string }[] = [
  { value: "blue", labelKey: "color.blue", swatch: "#3b82f6" },
  { value: "green", labelKey: "color.green", swatch: "#22c55e" },
  { value: "neutral", labelKey: "color.neutral", swatch: "#737373" },
  { value: "orange", labelKey: "color.orange", swatch: "#f97316" },
  { value: "red", labelKey: "color.red", swatch: "#ef4444" },
  { value: "rose", labelKey: "color.rose", swatch: "#f43f5e" },
  { value: "violet", labelKey: "color.violet", swatch: "#8b5cf6" },
  { value: "yellow", labelKey: "color.yellow", swatch: "#eab308" },
];

const LANGUAGES = [
  { code: "en" as const, label: "English" },
  { code: "ru" as const, label: "Русский" },
];

export default function SettingsPage() {
  const t = useT();
  const confirm = useConfirm();
  const { user, logout, fetchMe } = useAuthStore();
  const { theme, accent, toggleTheme, setAccent } = useThemeStore();
  const { lang, setLang } = useLangStore();
  const { data: accounts = [] } = useAccounts();
  const { enabled, accountId, setEnabled, setAccountId } = useActiveAccount();
  const { data: sub } = useMySubscription();
  const plan = sub?.plan || "free";
  const isPro = plan === "pro" || plan === "gold" || plan === "max";
  const [deleting, setDeleting] = useState(false);

  const handleCurrencyChange = async (currency: string) => {
    await api.patch("/auth/me", { base_currency: currency });
    await fetchMe();
  };

  const handleDeleteAccount = async () => {
    const ok = await confirm({
      description: t("nav.deleteAccountConfirm"),
      variant: "destructive",
      requireText: t("nav.deleteAccountWord"),
    });
    if (!ok) return;
    setDeleting(true);
    try {
      await api.delete("/auth/me");
      logout();
    } catch {
      alert("Failed to delete account");
      setDeleting(false);
    }
  };

  return (
    <div className="p-6 max-w-2xl mx-auto space-y-6">
      <h1 className="text-2xl font-bold">{t("nav.settings")}</h1>

      {/* ── Appearance ───────────────────────────────────────────────────── */}
      <Card>
        <CardContent className="p-5 space-y-5">
          <h2 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide">{t("settings.appearance")}</h2>

          {/* Theme toggle */}
          <div className="flex items-center justify-between">
            <div>
              <p className="font-medium text-sm">{t("settings.theme")}</p>
              <p className="text-xs text-muted-foreground">{t("settings.themeDesc")}</p>
            </div>
            <Button variant="outline" size="sm" onClick={toggleTheme} className="gap-2">
              {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
              {t(theme === "dark" ? "nav.lightTheme" : "nav.darkTheme")}
            </Button>
          </div>

          {/* Accent color */}
          <div>
            <p className="font-medium text-sm mb-2">{t("nav.themeColor")}</p>
            <div className="flex flex-wrap gap-2">
              {ACCENTS.map(({ value, labelKey, swatch }) => (
                <button
                  key={value}
                  onClick={() => setAccent(value)}
                  className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm border transition-colors ${accent === value ? "border-primary bg-primary/10" : "border-border hover:bg-accent"}`}
                >
                  <span className="w-3 h-3 rounded-full shrink-0" style={{ background: swatch }} />
                  {t(labelKey)}
                  {accent === value && <Check size={12} className="text-primary" />}
                </button>
              ))}
            </div>
          </div>

          {/* Language */}
          <div className="flex items-center justify-between">
            <div>
              <p className="font-medium text-sm">{t("settings.language")}</p>
            </div>
            <div className="flex gap-2">
              {LANGUAGES.map(({ code, label }) => (
                <button
                  key={code}
                  onClick={() => setLang(code)}
                  className={`px-3 py-1.5 rounded-lg text-sm border transition-colors ${lang === code ? "border-primary bg-primary/10 font-medium" : "border-border hover:bg-accent"}`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          {/* Currency */}
          <div className="flex items-center justify-between">
            <div>
              <p className="font-medium text-sm">{t("settings.currency")}</p>
              <p className="text-xs text-muted-foreground">{t("settings.currencyDesc")}</p>
            </div>
            <div className="flex gap-2">
              {CURRENCIES.map(({ code, label }) => (
                <button
                  key={code}
                  onClick={() => handleCurrencyChange(code)}
                  className={`px-3 py-1.5 rounded-lg text-sm border transition-colors ${(user?.base_currency || "USD") === code ? "border-primary bg-primary/10 font-medium" : "border-border hover:bg-accent"}`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
        </CardContent>
      </Card>

      {/* ── Single account mode ──────────────────────────────────────────── */}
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

      {/* ── Subscription (Pro users only — billing is hidden from sidebar) */}
      {isPro && (
        <Card>
          <CardContent className="p-5">
            <h2 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide mb-4">{t("settings.subscription")}</h2>
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-3">
                <CreditCard size={20} className="text-violet-400" />
                <div>
                  <p className="font-medium text-sm">{t("billing.currentPlan")}: <span className="text-violet-400">{t("landing.planPremium")}</span></p>
                  <p className="text-xs text-muted-foreground">{t("settings.subscriptionDesc")}</p>
                </div>
              </div>
              <Link href="/dashboard/billing">
                <Button variant="outline" size="sm">{t("billing.manage")}</Button>
              </Link>
            </div>
          </CardContent>
        </Card>
      )}

      {/* ── Danger zone ──────────────────────────────────────────────────── */}
      <Card className="border-red-500/20">
        <CardContent className="p-5">
          <h2 className="text-sm font-semibold text-red-500 mb-3">{t("settings.dangerZone")}</h2>
          <div className="flex items-center justify-between">
            <div>
              <p className="font-medium text-sm">{t("nav.deleteAccount")}</p>
              <p className="text-xs text-muted-foreground">{t("settings.deleteDesc")}</p>
            </div>
            <Button
              variant="outline"
              size="sm"
              className="border-red-500/30 text-red-500 hover:bg-red-500/10"
              onClick={handleDeleteAccount}
              disabled={deleting}
            >
              <Trash2 size={14} className="mr-2" />
              {deleting ? t("common.loading") : t("nav.deleteAccount")}
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
