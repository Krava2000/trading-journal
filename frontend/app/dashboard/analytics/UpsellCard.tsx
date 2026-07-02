"use client";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Sparkles } from "lucide-react";

export interface UpsellCardProps {
  /** The active paid tab — drives the per-tab copy via `analytics.upsell.<tab>.*`. */
  tab: string;
  onUpgrade: () => void;
  t: (k: string, p?: Record<string, string | number>) => string;
}

export default function UpsellCard({ tab, onUpgrade, t }: UpsellCardProps) {
  return (
    <Card className="p-6 mt-4 flex flex-col items-start gap-3">
      <Sparkles className="text-violet-400" size={20} />
      <h3 className="text-lg font-semibold">{t(`analytics.upsell.${tab}.title`)}</h3>
      <p className="text-sm text-muted-foreground">{t(`analytics.upsell.${tab}.body`)}</p>
      <Button onClick={onUpgrade}>{t("analytics.upsell.cta")}</Button>
    </Card>
  );
}
