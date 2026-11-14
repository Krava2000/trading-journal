"use client";
import { useState } from "react";
import Link from "next/link";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Trash2, Sun, Moon, Check, CreditCard, Download } from "lucide-react";
import { useDataExport } from "@/lib/useDataExport";
import { useMySubscription } from "@/lib/queries";
import { useAuthStore } from "@/store/auth";
import { useThemeStore } from "@/store/theme";
import type { AccentColor } from "@/store/theme";
import { useLangStore } from "@/store/lang";
import { useT } from "@/lib/useT";
import { useConfirm } from "@/components/ui/confirm-dialog";
import api from "@/lib/api";
import { notifyError } from "@/lib/errors";
import { CURRENCIES, currencyLabel } from "@/lib/currencies";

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
  const { data: sub } = useMySubscription();
  const plan = sub?.plan || "free";
  const isPro = plan === "pro" || plan === "gold" || plan === "max";
  const [deleting, setDeleting] = useState(false);
  const dataExport = useDataExport();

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
    } catch (e) {
      notifyError(e);
      setDeleting(false);
    }
  };

  return (
    <div className="p-3 sm:p-6 max-w-2xl mx-auto space-y-4 sm:space-y-6">
      <h1 className="text-2xl font-bold">{t("nav.settings")}</h1>

      {/* ── Data export (service shutdown 2026-11-30) ─────────────────────── */}
      <Card className="border-amber-500/30">
        <CardContent className="p-5 space-y-3">
          <h2 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide">{t("shutdown.settingsTitle")}</h2>
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <p className="font-medium text-sm">{t("shutdown.bannerText")}</p>
              <p className="text-xs text-muted-foreground mt-0.5">{t("shutdown.exportHint")}</p>
            </div>
            <Button onClick={dataExport.download} disabled={dataExport.loading} className="gap-2 shrink-0">
              <Download size={14} />
              {dataExport.loading ? t("shutdown.exportLoading") : t("shutdown.exportButton")}
            </Button>
          </div>
        </CardContent>
      </Card>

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
            <div className="flex flex-wrap justify-end gap-2">
              {CURRENCIES.map(({ code }) => (
                <button
                  key={code}
                  onClick={() => handleCurrencyChange(code)}
                  className={`px-3 py-1.5 rounded-lg text-sm border transition-colors ${(user?.base_currency || "USD") === code ? "border-primary bg-primary/10 font-medium" : "border-border hover:bg-accent"}`}
                >
                  {currencyLabel(code)}
                </button>
              ))}
            </div>
          </div>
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

    </div>
  );
}
