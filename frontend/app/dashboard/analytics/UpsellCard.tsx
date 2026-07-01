"use client";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Sparkles } from "lucide-react";

export interface UpsellCardProps {
  leakText: string | null;
  onUpgrade: () => void;
  t: (k: string, p?: Record<string, string | number>) => string;
}

export default function UpsellCard({ leakText, onUpgrade, t }: UpsellCardProps) {
  return (
    <Card className="p-6 mt-4 flex flex-col items-start gap-3">
      <Sparkles className="text-violet-400" size={20} />
      <h3 className="text-lg font-semibold">
        {leakText ? t("analytics.upsell.titleLeak", { leak: leakText }) : t("analytics.upsell.title")}
      </h3>
      <p className="text-sm text-muted-foreground">{t("analytics.upsell.body")}</p>
      <Button onClick={onUpgrade}>{t("analytics.upsell.cta")}</Button>
    </Card>
  );
}
