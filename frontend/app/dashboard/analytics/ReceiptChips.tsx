// frontend/app/dashboard/analytics/ReceiptChips.tsx
"use client";
import { Card } from "@/components/ui/card";
import type { VerdictCandidate, VerdictDim } from "@/lib/verdict";

const CHIP_TITLE: Record<VerdictDim, string> = {
  emotion: "analytics.verdict.chipEmotion",
  rule: "analytics.verdict.chipRule",
  session: "analytics.verdict.chipSession",
  setup: "analytics.verdict.chipSetup",
};

export interface ReceiptChipsProps {
  chips: VerdictCandidate[];
  labelFor: (dim: VerdictDim, raw: string) => string;
  fmt: (n: number) => string;
  t: (k: string, p?: Record<string, string | number>) => string;
  onDrill: (dim: VerdictDim) => void;
}

export default function ReceiptChips({ chips, labelFor, fmt, t, onDrill }: ReceiptChipsProps) {
  if (chips.length === 0) return null;
  return (
    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 mb-4">
      {chips.map((c) => {
        const drive = c.worst && c.worst.pnl < 0 ? c.worst : c.best;
        const pos = drive.pnl >= 0;
        return (
          <Card key={c.dim} className="p-3">
            <p className="text-[11px] uppercase tracking-wide text-muted-foreground/70">{t(CHIP_TITLE[c.dim])}</p>
            <p className="text-sm font-medium truncate">{labelFor(c.dim, drive.label)}</p>
            <p className={`text-lg font-semibold ${pos ? "text-green-400" : "text-red-400"}`}>{fmt(drive.pnl)}</p>
            <button type="button" onClick={() => onDrill(c.dim)}
              className="mt-1 text-xs text-primary hover:underline">{t("analytics.verdict.drill")}</button>
          </Card>
        );
      })}
    </div>
  );
}
