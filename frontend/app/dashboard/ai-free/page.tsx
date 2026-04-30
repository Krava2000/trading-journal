"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { Sparkles, Lock } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { useT } from "@/lib/useT";
import { useLangStore } from "@/store/lang";
import { useAuthStore } from "@/store/auth";
import {
  useMySubscription,
  useAIAnalysis,
  useGenerateAIAnalysis,
  useSymbols,
} from "@/lib/queries";
import { useAIFilter, AIFilterPanel } from "../analytics/AIFilterPanel";

function renderStatsInsights(insights: string[]) {
  return (
    <div className="space-y-3">
      {insights.map((insight, i) => (
        <div key={i} className="flex gap-3 p-4 rounded-xl bg-violet-500/5 border border-violet-500/10">
          <Sparkles size={16} className="text-violet-400 shrink-0 mt-0.5" />
          <p className="text-sm leading-relaxed">{insight}</p>
        </div>
      ))}
    </div>
  );
}

export default function AIFreePage() {
  const t = useT();
  const router = useRouter();
  const lang = useLangStore((s) => s.lang);
  const { data: sub } = useMySubscription();
  const isPro = (sub?.plan || "free") !== "free";
  const { user } = useAuthStore();
  const isDemo = user?.username?.startsWith("demo") ?? false;

  const { data: ai, isLoading } = useAIAnalysis();
  const generate = useGenerateAIAnalysis();
  const { data: symbols = [] } = useSymbols();
  const filter = useAIFilter();

  // Pro users should not be on this page — redirect to analytics
  useEffect(() => {
    if (isPro) router.replace("/dashboard/analytics");
  }, [isPro, router]);

  const used = ai?.used_this_week ?? 0;
  const max = ai?.max_per_week ?? 1;
  const remaining = max - used;
  const limitReached = remaining <= 0;

  const handleGenerate = () => {
    generate.mutate({ lang, ...filter.buildParams() });
  };

  if (isPro) return null;

  return (
    <div className="max-w-3xl mx-auto py-8 px-4 space-y-6">
      {/* Hero */}
      <div className="space-y-2">
        <h1 className="text-2xl font-bold flex items-center gap-2">
          <Sparkles size={24} className="text-violet-400" />
          {t("aiFree.title")} <span aria-hidden>🎁</span>
        </h1>
        <p className="text-foreground/60">{t("aiFree.subtitle")}</p>
      </div>

      {/* Main card */}
      <Card className="p-6">
        {isLoading ? (
          <div className="text-center py-8 text-muted-foreground animate-pulse">Loading...</div>
        ) : (
          <>
            {ai?.insights && ai.insights.length > 0 && (
              <div className="mb-6">
                {renderStatsInsights(ai.insights)}
                {ai.generated_at && (
                  <p className="text-xs text-muted-foreground text-right mt-2">
                    {t("analytics.aiGeneratedAt")}: {new Date(ai.generated_at).toLocaleString()}
                  </p>
                )}
                <p className="text-[11px] text-muted-foreground/50 mt-2">{t("analytics.aiDisclaimer")}</p>
              </div>
            )}

            {isDemo ? null : limitReached ? (
              <div className="space-y-3">
                <p className="text-sm text-muted-foreground text-center py-2">{t("aiFree.limitReached")}</p>
                <Link href="/dashboard/billing" className="block">
                  <Button variant="outline" className="w-full gap-2">
                    <Lock size={14} /> {t("aiFree.upgradeForMore")}
                  </Button>
                </Link>
              </div>
            ) : (
              <div className="space-y-4">
                <AIFilterPanel filter={filter} symbols={symbols} />

                <Button
                  onClick={handleGenerate}
                  disabled={generate.isPending}
                  className="w-full gap-2"
                >
                  <Sparkles size={16} />
                  {generate.isPending ? t("analytics.aiGenerating") : t("analytics.aiGenerate")}
                </Button>
                <p className="text-xs text-muted-foreground text-center">
                  {t("aiFree.usedLimit").replace("{used}", String(used)).replace("{max}", String(max))}
                </p>
              </div>
            )}

            {generate.isError && (() => {
              const detail = (generate.error as { response?: { data?: { detail?: string } } })?.response?.data?.detail || "Error";
              const localized = detail.includes("Not enough trades")
                ? t("analytics.aiEmpty")
                : detail;
              return <p className="text-sm text-red-400 text-center mt-2">{localized}</p>;
            })()}
          </>
        )}
      </Card>

      {/* Upgrade CTA */}
      <Card className="p-5 border-violet-500/20 bg-violet-500/5">
        <CardContent className="p-0 flex items-start gap-4">
          <div className="p-2 rounded-xl bg-violet-500/10 shrink-0">
            <Sparkles size={20} className="text-violet-400" />
          </div>
          <div className="flex-1 space-y-2">
            <p className="font-semibold">{t("aiFree.proCtaTitle")}</p>
            <p className="text-sm text-muted-foreground">{t("aiFree.proCtaText")}</p>
            <Link href="/dashboard/billing" className="inline-block pt-1">
              <Button size="sm" className="gap-1.5">
                {t("aiFree.proCtaButton")}
              </Button>
            </Link>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
