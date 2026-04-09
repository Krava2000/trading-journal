"use client";
import { useState, useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { CreditCard, Download, ExternalLink, Crown, Check } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { useT } from "@/lib/useT";
import { useMySubscription } from "@/lib/queries";
import { useInvoices, useCreateCheckout, useCreatePortal } from "@/lib/queries";
import api from "@/lib/api";

export default function BillingPage() {
  const t = useT();
  const qc = useQueryClient();
  const { data: sub } = useMySubscription();
  const { data: invoices = [], isLoading: loadingInvoices } = useInvoices();
  const checkout = useCreateCheckout();
  const portal = useCreatePortal();
  const [billingPeriod, setBillingPeriod] = useState<"month" | "6mo" | "12mo">("month");

  useEffect(() => {
    api.post("/billing/sync").then(() => {
      qc.invalidateQueries({ queryKey: ["subscription"] });
      qc.invalidateQueries({ queryKey: ["billing", "invoices"] });
    }).catch(() => {});
  }, []);

  const currentPlan = sub?.plan || "free";

  const handleUpgrade = async () => {
    const planId = billingPeriod === "month" ? "pro" : billingPeriod === "6mo" ? "pro_plus_6" : "pro_plus_12";
    const { url } = await checkout.mutateAsync(planId);
    window.location.href = url;
  };

  const handleManage = async () => {
    try {
      const { url } = await portal.mutateAsync();
      window.location.href = url;
    } catch {}
  };

  const premiumPrice = billingPeriod === "month" ? t("landing.pricePremiumMonth") : billingPeriod === "6mo" ? t("landing.pricePremium6") : t("landing.pricePremium12");
  const premiumPeriod = billingPeriod === "month" ? t("landing.periodMonth") : billingPeriod === "6mo" ? t("landing.period6mo") : t("landing.period12mo");
  const premiumSub = billingPeriod === "6mo" ? `${t("landing.perMonth6")} · ${t("landing.save6")}` : billingPeriod === "12mo" ? `${t("landing.perMonth12")} · ${t("landing.save12")}` : null;

  const freeFeatures = [1,2,3,4,5,6].map((i) => t(`landing.pricingFeatFree${i}`));
  const proFeatures = [1,2,3,4,5,6,7].map((i) => t(`landing.pricingFeatPro${i}`));

  return (
    <div className="p-6 max-w-4xl mx-auto space-y-8">
      <div>
        <h2 className="text-xl font-bold">{t("billing.title")}</h2>
        <p className="text-sm text-muted-foreground mt-1">{t("billing.subtitle")}</p>
      </div>

      {/* Current plan */}
      <Card>
        <CardContent className="p-6">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-sm text-muted-foreground">{t("billing.currentPlan")}</p>
              <p className="text-2xl font-bold mt-1">
                <span className={currentPlan !== "free" ? "text-violet-400" : ""}>{currentPlan === "free" ? "Free" : t("landing.planPremium")}</span>
              </p>
              {sub?.current_period_end && currentPlan !== "free" && (
                <p className="text-xs text-muted-foreground mt-1">
                  {t("billing.renewsOn")} {new Date(sub.current_period_end).toLocaleDateString()}
                </p>
              )}
            </div>
            {currentPlan !== "free" && (
              <Button variant="outline" onClick={handleManage} disabled={portal.isPending} className="gap-2">
                <CreditCard size={14} /> {t("billing.manage")}
              </Button>
            )}
          </div>
        </CardContent>
      </Card>

      {/* Plans — 2 columns matching landing page */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6 max-w-3xl mx-auto">
        {/* Free */}
        <Card className={`flex ${currentPlan === "free" ? "border-primary" : ""}`}>
          <CardContent className="p-6 flex flex-col flex-1">
            <h3 className="font-bold text-lg mb-1">{t("landing.planFree")}</h3>
            <p className="text-sm text-muted-foreground mb-4">{t("landing.descFree")}</p>
            <div className="flex items-baseline gap-1 mb-6">
              <span className="text-4xl font-bold">{t("landing.priceFree")}</span>
              <span className="text-sm text-muted-foreground">{t("landing.periodForever")}</span>
            </div>
            <ul className="space-y-2 flex-1">
              {freeFeatures.map((f) => (
                <li key={f} className="flex items-center gap-2 text-sm">
                  <Check size={14} className="text-green-400 shrink-0" /> {f}
                </li>
              ))}
            </ul>
            {currentPlan === "free" ? (
              <Button disabled className="w-full mt-4">{t("billing.current")}</Button>
            ) : (
              <Button variant="outline" disabled className="w-full mt-4">{t("billing.free")}</Button>
            )}
          </CardContent>
        </Card>

        {/* Premium */}
        <Card className={`flex relative overflow-visible ${currentPlan !== "free" ? "border-primary" : "border-blue-500/30"}`}>
          {currentPlan === "free" && (
            <div className="absolute -top-3 left-1/2 -translate-x-1/2 px-3 py-1 bg-blue-600 rounded-full text-xs font-medium text-white">
              {t("landing.mostPopular")}
            </div>
          )}
          <CardContent className="p-6 flex flex-col flex-1">
            <div className="flex items-center gap-2 mb-1">
              <Crown size={18} className="text-violet-400" />
              <h3 className="font-bold text-lg">{t("landing.planPremium")}</h3>
            </div>
            <p className="text-sm text-muted-foreground mb-4">{t("landing.descPremium")}</p>

            {/* Billing toggle */}
            <div className="flex rounded-lg p-0.5 mb-4 bg-muted">
              {([["month", t("landing.billingMonth")], ["6mo", t("landing.billing6mo")], ["12mo", t("landing.billing12mo")]] as const).map(([key, label]) => (
                <button
                  key={key}
                  onClick={() => setBillingPeriod(key)}
                  className={`flex-1 py-1.5 rounded-md text-xs font-medium transition-colors ${billingPeriod === key ? "bg-blue-600 text-white" : "text-muted-foreground hover:text-foreground"}`}
                >{label}</button>
              ))}
            </div>

            <div className="flex items-baseline gap-1 mb-1">
              <span className="text-4xl font-bold">{premiumPrice}</span>
              <span className="text-sm text-muted-foreground">{premiumPeriod}</span>
            </div>
            {premiumSub && <p className="text-xs text-green-400 mb-5">{premiumSub}</p>}
            {!premiumSub && <div className="mb-5" />}

            <ul className="space-y-2 flex-1">
              {proFeatures.map((f) => (
                <li key={f} className="flex items-center gap-2 text-sm">
                  <Check size={14} className="text-green-400 shrink-0" /> {f}
                </li>
              ))}
            </ul>

            {currentPlan !== "free" ? (
              <Button disabled className="w-full mt-4">{t("billing.current")}</Button>
            ) : (
              <Button onClick={handleUpgrade} disabled={checkout.isPending} className="w-full mt-4">
                {t("billing.upgrade")}
              </Button>
            )}
          </CardContent>
        </Card>
      </div>

      <p className="text-xs text-muted-foreground text-center">{t("landing.paymentNote")}</p>

      {/* Invoices */}
      <div>
        <h3 className="text-lg font-bold mb-4">{t("billing.invoiceHistory")}</h3>
        {loadingInvoices ? (
          <p className="text-muted-foreground">Loading...</p>
        ) : invoices.length === 0 ? (
          <Card>
            <CardContent className="p-8 text-center text-muted-foreground">
              {t("billing.noInvoices")}
            </CardContent>
          </Card>
        ) : (
          <div className="space-y-2">
            {invoices.map((inv) => (
              <Card key={inv.id}>
                <CardContent className="p-4 flex items-center gap-4">
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 mb-0.5">
                      <span className="font-medium text-sm">{inv.number || inv.id}</span>
                      <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded ${inv.status === "paid" ? "bg-green-500/20 text-green-400" : "bg-yellow-500/20 text-yellow-400"}`}>
                        {inv.status.toUpperCase()}
                      </span>
                    </div>
                    <p className="text-xs text-muted-foreground">
                      {new Date(inv.created).toLocaleDateString()} &middot; {inv.amount} {inv.currency}
                    </p>
                  </div>
                  <div className="flex gap-2 shrink-0">
                    {inv.pdf_url && (
                      <a href={inv.pdf_url} target="_blank" rel="noopener noreferrer">
                        <Button variant="ghost" size="sm"><Download size={14} /></Button>
                      </a>
                    )}
                    {inv.hosted_url && (
                      <a href={inv.hosted_url} target="_blank" rel="noopener noreferrer">
                        <Button variant="ghost" size="sm"><ExternalLink size={14} /></Button>
                      </a>
                    )}
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
