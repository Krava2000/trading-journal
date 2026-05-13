"use client";

import { useEffect, useRef, useState } from "react";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useT } from "@/lib/useT";
import { useCurrency } from "@/lib/useCurrency";

type Props = {
  value: number;
  onChange: (n: number) => void;
  excludedCount: number;
};

export function BreakEvenFilter({ value, onChange, excludedCount }: Props) {
  const t = useT();
  const { symbol } = useCurrency();

  const [draft, setDraft] = useState<string>(String(value));
  const focusedRef = useRef(false);

  // Sync draft from parent only when the input isn't focused — avoids
  // clobbering in-progress input like "5.0" or "0." while the user is typing.
  useEffect(() => {
    if (!focusedRef.current) setDraft(String(value));
  }, [value]);

  useEffect(() => {
    const handle = setTimeout(() => {
      const parsed = parseFloat(draft);
      const next = Number.isFinite(parsed) && parsed >= 0 ? parsed : 0;
      if (next !== value) onChange(next);
    }, 300);
    return () => clearTimeout(handle);
  }, [draft, value, onChange]);

  return (
    <Card>
      <CardContent className="pt-6">
        <div className="flex flex-col gap-2">
          <Label className="text-sm font-semibold">{t("analytics.breakevenTitle")}</Label>
          <p className="text-xs text-muted-foreground">{t("analytics.breakevenHint")}</p>
          <div className="flex items-center gap-2">
            <span className="text-sm text-muted-foreground">{symbol}</span>
            <Input
              type="number"
              inputMode="decimal"
              min={0}
              step="0.01"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onFocus={() => { focusedRef.current = true; }}
              onBlur={() => { focusedRef.current = false; }}
              className="w-32"
            />
            <span className="text-xs text-muted-foreground">{t("analytics.breakevenDisabled")}</span>
          </div>
          {value > 0 && excludedCount > 0 && (
            <p className="text-xs text-amber-600 dark:text-amber-400 mt-1">
              {t("analytics.breakevenExcluded").replace("{count}", String(excludedCount))}
            </p>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
