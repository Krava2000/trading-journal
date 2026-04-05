"use client";
import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { CreditCard, Download, ExternalLink, Crown, Zap, Check } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { useT } from "@/lib/useT";
import { useMySubscription } from "@/lib/queries";
import { useInvoices, useCreateCheckout, useCreatePortal } from "@/lib/queries";
import api from "@/lib/api";

const PLANS = [
  {
    id: "free",
    icon: null,
    features: ["1 account", "Basic dashboard", "Manual trades"],
  },
  {
    id: "gold",
    price: "€15",
    icon: Crown,
    features: ["3 accounts", "Full analytics", "Trade editing", "Calendar details"],
  },
  {
    id: "max",
    price: "€30",
    icon: Zap,
    features: ["Unlimited accounts", "Everything in Gold", "Priority support", "Export/Import"],
  },
];

export default function BillingPage() {
  const t = useT();
  const qc = useQueryClient();
  const { data: sub } = useMySubscription();
  const { data: invoices = [], isLoading: loadingInvoices } = useInvoices();
  const checkout = useCreateCheckout();
  const portal = useCreatePortal();

  // Sync subscription with Stripe on page load (especially after payment redirect)
  useEffect(() => {
    api.post("/billing/sync").then(() => {
      qc.invalidateQueries({ queryKey: ["subscription"] });
      qc.invalidateQueries({ queryKey: ["billing", "invoices"] });
    }).catch(() => {});
  }, []);

  const currentPlan = sub?.plan || "free";

  const handleUpgrade = async (plan: string) => {
    const { url } = await checkout.mutateAsync(plan);
    window.location.href = url;
  };

  const handleManage = async () => {
    try {
      const { url } = await portal.mutateAsync();
      window.location.href = url;
    } catch {
      // No Stripe customer yet
    }
  };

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
                <span className={currentPlan === "gold" ? "text-yellow-400" : currentPlan === "max" ? "text-violet-400" : ""}>{currentPlan.toUpperCase()}</span>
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

      {/* Plans */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {PLANS.map((plan) => {
          const isCurrent = currentPlan === plan.id;
          const Icon = plan.icon;
          return (
            <Card key={plan.id} className={isCurrent ? "border-primary" : ""}>
              <CardContent className="p-6 space-y-4">
                <div className="flex items-center gap-2">
                  {Icon && <Icon size={18} className={plan.id === "gold" ? "text-yellow-400" : "text-violet-400"} />}
                  <h3 className="font-bold text-lg">{plan.id.toUpperCase()}</h3>
                </div>
                <p className="text-2xl font-bold">
                  {plan.price || t("billing.free")}
                  {plan.price && <span className="text-sm font-normal text-muted-foreground"> / {t("billing.month")}</span>}
                </p>
                <ul className="space-y-2">
                  {plan.features.map((f) => (
                    <li key={f} className="flex items-center gap-2 text-sm">
                      <Check size={14} className="text-green-400 shrink-0" /> {f}
                    </li>
                  ))}
                </ul>
                {isCurrent ? (
                  <Button disabled className="w-full">{t("billing.current")}</Button>
                ) : plan.id === "free" ? null : (
                  <Button onClick={() => handleUpgrade(plan.id)} disabled={checkout.isPending} className="w-full">
                    {currentPlan === "free" ? t("billing.upgrade") : t("billing.switch")}
                  </Button>
                )}
              </CardContent>
            </Card>
          );
        })}
      </div>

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
