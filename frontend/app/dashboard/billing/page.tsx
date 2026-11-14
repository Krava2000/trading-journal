"use client";
import { useState, useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { CreditCard, Download, ExternalLink, Crown, Check, Copy, CheckCircle, X, AlertTriangle } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useT } from "@/lib/useT";
import { useMySubscription } from "@/lib/queries";
import { useInvoices, useCreateCheckout, useCreatePortal, useSubmitCryptoPayment } from "@/lib/queries";
import api from "@/lib/api";
import { getErrorMessage } from "@/lib/errors";
import { PURCHASES_DISABLED } from "@/lib/shutdown";
import { useDataExport } from "@/lib/useDataExport";

export default function BillingPage() {
  const t = useT();
  const qc = useQueryClient();
  const { data: sub } = useMySubscription();
  const { data: invoices = [], isLoading: loadingInvoices } = useInvoices();
  const checkout = useCreateCheckout();
  const portal = useCreatePortal();
  const [billingPeriod, setBillingPeriod] = useState<"month" | "6mo" | "12mo">("12mo");
  const [showPaymentModal, setShowPaymentModal] = useState(false);
  const [cryptoStep, setCryptoStep] = useState<"choose" | "pay">("choose");
  const [txHash, setTxHash] = useState("");
  const [txError, setTxError] = useState("");
  const [copied, setCopied] = useState(false);
  // Shown after a successful tx hash submission so the user knows we got it
  // and manual confirmation is pending — instead of silently closing the modal.
  const [cryptoSubmittedModal, setCryptoSubmittedModal] = useState(false);
  const [cryptoInfo, setCryptoInfo] = useState<{ wallet_address: string; amount: number } | null>(null);
  const [myPayments, setMyPayments] = useState<{ id: number; tx_hash: string; status: string; admin_note?: string; amount?: number; currency?: string; duration_label?: string }[]>([]);
  const submitCrypto = useSubmitCryptoPayment();
  const dataExport = useDataExport();

  // Fetch crypto info only when user clicks upgrade — returns true if crypto available.
  // The amount is period-specific, so pass the currently selected billing period.
  const loadCryptoInfo = async (): Promise<boolean> => {
    try {
      const res = await api.get("/crypto/info", { params: { period: billingPeriod } });
      setCryptoInfo(res.data);
      const payments = await api.get("/crypto/my-payments");
      setMyPayments(payments.data);
      return !!res.data?.wallet_address;
    } catch {
      setCryptoInfo(null);
      return false;
    }
  };

  // Human label for the selected period, used in the crypto pay step + confirmations
  // so the user (and the recorded payment) clearly reflect what was requested.
  const cryptoPeriodLabel = billingPeriod === "month"
    ? t("billing.cryptoPeriodMonth")
    : billingPeriod === "6mo"
    ? t("billing.cryptoPeriod6mo")
    : t("billing.cryptoPeriod12mo");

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

  const freeFeatures = [1,2,3,4,5,6,7].map((i) => t(`landing.pricingFeatFree${i}`));
  const proFeatures = [1,2,3,4,5,6,7].map((i) => t(`landing.pricingFeatPro${i}`));

  return (
    <div className="p-3 sm:p-6 max-w-4xl mx-auto space-y-6 sm:space-y-8">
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
              {currentPlan !== "free" && (
                <p className="text-xs text-muted-foreground mt-1">
                  {sub?.current_period_end
                    ? `${t("billing.expiresOn")} ${new Date(sub.current_period_end).toLocaleDateString()}`
                    : t("billing.unlimited")}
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

      {/* Service shutdown: no new purchases — the plan cards (and with them
          every checkout / crypto entry point) are replaced by the notice. */}
      {PURCHASES_DISABLED ? (
        <Card className="border-amber-500/30">
          <CardContent className="p-6 space-y-3">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-full bg-amber-500/10 flex items-center justify-center shrink-0">
                <AlertTriangle className="w-5 h-5 text-amber-500" />
              </div>
              <h3 className="font-semibold text-lg">{t("shutdown.purchasesClosedTitle")}</h3>
            </div>
            <p className="text-sm text-muted-foreground">{t("shutdown.purchasesClosedBody")}</p>
            <p className="text-sm text-muted-foreground">{t("shutdown.exportHint")}</p>
            <Button onClick={dataExport.download} disabled={dataExport.loading} className="gap-2">
              <Download size={14} />
              {dataExport.loading ? t("shutdown.exportLoading") : t("shutdown.exportButton")}
            </Button>
          </CardContent>
        </Card>
      ) : (<>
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
              <Button onClick={async () => {
                const hasCrypto = await loadCryptoInfo();
                if (hasCrypto) { setCryptoStep("choose"); setShowPaymentModal(true); }
                else { handleUpgrade(); }
              }} disabled={checkout.isPending} className="w-full mt-4">
                {t("billing.upgrade")}
              </Button>
            )}
          </CardContent>
        </Card>
      </div>

      <p className="text-xs text-muted-foreground text-center">{t("landing.paymentNote")}</p>
      </>)}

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
      {/* Payment method modal */}
      {showPaymentModal && (
        <div className="fixed inset-0 z-[200] flex items-center justify-center bg-black/50" onClick={() => { setShowPaymentModal(false); setCryptoStep("choose"); }}>
          <div className="w-[calc(100%-2rem)] max-w-md max-h-[90vh] overflow-y-auto rounded-xl border border-border bg-popover p-4 sm:p-6 shadow-2xl" onClick={(e) => e.stopPropagation()}>

            {cryptoStep === "choose" ? (
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <h3 className="font-semibold text-lg">{t("billing.chooseMethod")}</h3>
                  <button onClick={() => setShowPaymentModal(false)} className="text-muted-foreground hover:text-foreground p-1 rounded-lg hover:bg-muted transition-colors">
                    <X size={16} />
                  </button>
                </div>

                {/* Card option */}
                <button
                  onClick={() => { setShowPaymentModal(false); handleUpgrade(); }}
                  className="w-full text-left p-4 rounded-xl border border-border hover:border-primary/50 hover:bg-primary/5 transition-colors group"
                >
                  <div className="flex items-center gap-3">
                    <div className="w-10 h-10 rounded-lg bg-blue-500/10 flex items-center justify-center shrink-0">
                      <CreditCard size={20} className="text-blue-400" />
                    </div>
                    <div>
                      <p className="font-medium group-hover:text-primary transition-colors">{t("billing.payCard")}</p>
                      <p className="text-xs text-muted-foreground">{t("billing.payCardDesc")}</p>
                    </div>
                  </div>
                </button>

                {/* Crypto option — available for every billing period */}
                <button
                  onClick={() => setCryptoStep("pay")}
                  className="w-full text-left p-4 rounded-xl border border-border hover:border-violet-500/50 hover:bg-violet-500/5 transition-colors group"
                >
                  <div className="flex items-center gap-3">
                    <div className="w-10 h-10 rounded-lg bg-violet-500/10 flex items-center justify-center shrink-0">
                      <span className="text-violet-400 font-bold text-sm">₮</span>
                    </div>
                    <div>
                      <p className="font-medium group-hover:text-violet-400 transition-colors">{t("billing.payCrypto")}</p>
                      <p className="text-xs text-muted-foreground">{t("billing.payCryptoDesc")}</p>
                    </div>
                  </div>
                </button>
              </div>
            ) : (
              /* Crypto pay step */
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <h3 className="font-semibold text-lg">{t("billing.cryptoTitle")}</h3>
                  <button onClick={() => { setShowPaymentModal(false); setCryptoStep("choose"); }} className="text-muted-foreground hover:text-foreground p-1 rounded-lg hover:bg-muted transition-colors">
                    <X size={16} />
                  </button>
                </div>

                {/* Requested plan — kept explicit so the user pays the right amount for
                    the period they chose, and so the recorded payment matches it. */}
                <div className="rounded-lg border border-violet-500/30 bg-violet-500/5 px-3 py-2.5">
                  <p className="text-xs text-muted-foreground">{t("billing.cryptoRequested")}</p>
                  <p className="font-semibold mt-0.5">{t("landing.planPremium")} · {cryptoPeriodLabel} · <span className="text-violet-400">{cryptoInfo?.amount ?? 129} USDT</span></p>
                </div>

                <p className="text-sm text-muted-foreground">{t("billing.cryptoDesc", { amount: String(cryptoInfo?.amount ?? 129), period: cryptoPeriodLabel })}</p>

                <div>
                  <p className="text-xs text-muted-foreground mb-1">{t("billing.cryptoWallet")}</p>
                  <div className="flex gap-2">
                    <code className="flex-1 px-3 py-2 rounded-lg bg-muted text-sm font-mono break-all">{cryptoInfo?.wallet_address}</code>
                    <Button
                      variant="outline"
                      size="sm"
                      className="shrink-0"
                      onClick={() => { navigator.clipboard.writeText(cryptoInfo?.wallet_address ?? ""); setCopied(true); setTimeout(() => setCopied(false), 2000); }}
                    >
                      {copied ? <CheckCircle size={14} className="text-green-400" /> : <Copy size={14} />}
                    </Button>
                  </div>
                </div>

                <div>
                  <p className="text-xs text-muted-foreground mb-1">{t("billing.cryptoTxHash")}</p>
                  <div className="flex gap-2">
                    <Input
                      value={txHash}
                      onChange={(e) => { setTxHash(e.target.value); setTxError(""); }}
                      placeholder={t("billing.cryptoTxPlaceholder")}
                      className={`font-mono text-sm ${txError ? "border-red-500" : ""}`}
                    />
                    <Button
                      onClick={() => {
                        const hash = txHash.trim();
                        if (!/^[a-fA-F0-9]{64}$/.test(hash)) { setTxError(t("billing.cryptoInvalidHash")); return; }
                        setTxError("");
                        submitCrypto.mutate({ tx_hash: hash, period: billingPeriod }, {
                          onSuccess: () => {
                            setTxHash("");
                            setShowPaymentModal(false);
                            setCryptoStep("choose");
                            setCryptoSubmittedModal(true);
                          },
                          onError: (err) => { setTxError(getErrorMessage(err)); },
                        });
                      }}
                      disabled={!txHash.trim() || submitCrypto.isPending}
                      className="shrink-0"
                    >
                      {t("billing.cryptoSubmit")}
                    </Button>
                  </div>
                  {txError && <p className="text-xs text-red-400 mt-1">{txError}</p>}
                </div>

                {myPayments.length > 0 && (
                  <div className="space-y-2 pt-2 border-t border-border">
                    {myPayments.map((p) => (
                      <div key={p.id} className="flex items-center justify-between text-sm gap-2">
                        <div className="min-w-0">
                          <span className="font-mono text-xs text-muted-foreground">{p.tx_hash.slice(0, 12)}...{p.tx_hash.slice(-8)}</span>
                          {p.amount != null && (
                            <span className="block text-[11px] text-muted-foreground">{p.amount} {p.currency || "USDT"}{p.duration_label ? ` · ${p.duration_label}` : ""}</span>
                          )}
                        </div>
                        <span className={`shrink-0 text-xs font-bold px-1.5 py-0.5 rounded ${
                          p.status === "confirmed" ? "bg-green-500/20 text-green-400" :
                          p.status === "rejected" ? "bg-red-500/20 text-red-400" :
                          "bg-yellow-500/20 text-yellow-400"
                        }`}>
                          {p.status === "pending" ? t("billing.cryptoPending") : p.status === "confirmed" ? t("billing.cryptoConfirmed") : t("billing.cryptoRejected")}
                        </span>
                      </div>
                    ))}
                  </div>
                )}

                <button onClick={() => setCryptoStep("choose")} className="text-xs text-muted-foreground hover:text-foreground transition-colors underline underline-offset-2">
                  ← {t("billing.payCard")}
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Success confirmation after the user submits their TX hash. Manual
          review is required (admin gets email + has to confirm in panel),
          so tell the user plainly we received it and will check ASAP. */}
      {cryptoSubmittedModal && (
        <div className="fixed inset-0 z-[200] flex items-center justify-center bg-black/50" onClick={() => setCryptoSubmittedModal(false)}>
          <div className="w-[calc(100%-2rem)] max-w-md rounded-xl border border-border bg-popover p-6 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex flex-col items-center text-center space-y-3">
              <CheckCircle size={48} className="text-green-400" />
              <h3 className="font-semibold text-lg">{t("billing.cryptoSubmittedTitle")}</h3>
              <div className="rounded-lg border border-violet-500/30 bg-violet-500/5 px-3 py-1.5 text-sm font-medium">
                {t("landing.planPremium")} · {cryptoPeriodLabel} · <span className="text-violet-400">{cryptoInfo?.amount ?? 129} USDT</span>
              </div>
              <p className="text-sm text-muted-foreground">{t("billing.cryptoSubmittedDesc")}</p>
              <Button onClick={() => setCryptoSubmittedModal(false)} className="w-full mt-2">
                {t("billing.cryptoSubmittedClose")}
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
