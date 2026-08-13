"use client";

import { useEffect, useState } from "react";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Input } from "@/components/ui/input";
import { useT } from "@/lib/useT";
import { useCurrency } from "@/lib/useCurrency";

export type PnlFilterMode = "off" | "be_band" | "min_winner" | "max_loser" | "range";

export type PnlFilterState = {
  mode: PnlFilterMode;
  beThreshold: number;
  minWinner: number;
  maxLoser: number;
  rangeMin: number;
  rangeMax: number;
};

// Range defaults are wide enough that switching into "range" mode shows
// every trade until the user actually narrows the band — avoids an
// "everything disappears" first impression.
export const DEFAULT_PNL_FILTER: PnlFilterState = {
  mode: "off",
  beThreshold: 0,
  minWinner: 0,
  maxLoser: 0,
  rangeMin: -99999,
  rangeMax: 99999,
};

type Props = {
  state: PnlFilterState;
  onChange: (next: PnlFilterState) => void;
};

function NumberField({
  value, onCommit, min,
}: { value: number; onCommit: (n: number) => void; min?: number }) {
  const [draft, setDraft] = useState(String(value));
  const [focused, setFocused] = useState(false);

  // Re-sync the draft when the committed value changes externally, but never
  // clobber what the user is currently typing ("adjust state during render").
  const [prevValue, setPrevValue] = useState(value);
  if (prevValue !== value) {
    setPrevValue(value);
    if (!focused) setDraft(String(value));
  }

  useEffect(() => {
    const handle = setTimeout(() => {
      const parsed = parseFloat(draft);
      if (!Number.isFinite(parsed)) return;
      if (parsed !== value) onCommit(parsed);
    }, 300);
    return () => clearTimeout(handle);
  }, [draft, value, onCommit]);

  return (
    <Input
      type="number"
      inputMode="decimal"
      step="0.01"
      min={min}
      value={draft}
      onChange={(e) => setDraft(e.target.value)}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
      className="w-24 h-9"
    />
  );
}

const MODE_LABEL_KEY: Record<PnlFilterMode, string> = {
  off: "trades.pnlFilterModeOff",
  be_band: "trades.pnlFilterModeBeBand",
  min_winner: "trades.pnlFilterModeMinWinner",
  max_loser: "trades.pnlFilterModeMaxLoser",
  range: "trades.pnlFilterModeRange",
};

export function PnlFilter({ state, onChange }: Props) {
  const t = useT();
  const { symbol } = useCurrency();

  const setMode = (m: PnlFilterMode) => onChange({ ...state, mode: m });
  const setField = <K extends keyof PnlFilterState>(k: K, v: PnlFilterState[K]) =>
    onChange({ ...state, [k]: v });

  return (
    <div className="flex items-center gap-2 flex-wrap">
      <span className="text-sm text-muted-foreground whitespace-nowrap">{t("trades.pnlFilter")}:</span>
      <Select value={state.mode} onValueChange={(v) => setMode((v ?? "off") as PnlFilterMode)}>
        <SelectTrigger className="w-[200px] h-9">
          <SelectValue>{() => t(MODE_LABEL_KEY[state.mode])}</SelectValue>
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="off" label={t("trades.pnlFilterModeOff")}>{t("trades.pnlFilterModeOff")}</SelectItem>
          <SelectItem value="be_band" label={t("trades.pnlFilterModeBeBand")}>{t("trades.pnlFilterModeBeBand")}</SelectItem>
          <SelectItem value="min_winner" label={t("trades.pnlFilterModeMinWinner")}>{t("trades.pnlFilterModeMinWinner")}</SelectItem>
          <SelectItem value="max_loser" label={t("trades.pnlFilterModeMaxLoser")}>{t("trades.pnlFilterModeMaxLoser")}</SelectItem>
          <SelectItem value="range" label={t("trades.pnlFilterModeRange")}>{t("trades.pnlFilterModeRange")}</SelectItem>
        </SelectContent>
      </Select>

      {state.mode === "be_band" && (
        <>
          <span className="text-sm text-muted-foreground">{symbol}</span>
          <NumberField value={state.beThreshold} min={0} onCommit={(v) => setField("beThreshold", v)} />
        </>
      )}
      {state.mode === "min_winner" && (
        <>
          <span className="text-sm text-muted-foreground">{symbol}</span>
          <NumberField value={state.minWinner} min={0} onCommit={(v) => setField("minWinner", v)} />
        </>
      )}
      {state.mode === "max_loser" && (
        <>
          <span className="text-sm text-muted-foreground">-{symbol}</span>
          <NumberField value={state.maxLoser} min={0} onCommit={(v) => setField("maxLoser", v)} />
        </>
      )}
      {state.mode === "range" && (
        <>
          <span className="text-sm text-muted-foreground">{symbol}</span>
          <NumberField value={state.rangeMin} onCommit={(v) => setField("rangeMin", v)} />
          <span className="text-sm text-muted-foreground">..</span>
          <NumberField value={state.rangeMax} onCommit={(v) => setField("rangeMax", v)} />
        </>
      )}
    </div>
  );
}

export function pnlFilterToParams(state: PnlFilterState): {
  breakevenThreshold?: number;
  minPnl?: number;
  maxPnl?: number;
} {
  switch (state.mode) {
    case "off":
      return {};
    case "be_band":
      return state.beThreshold > 0 ? { breakevenThreshold: state.beThreshold } : {};
    case "min_winner":
      return { minPnl: state.minWinner };
    case "max_loser":
      return { maxPnl: -state.maxLoser };
    case "range":
      return { minPnl: state.rangeMin, maxPnl: state.rangeMax };
  }
}
