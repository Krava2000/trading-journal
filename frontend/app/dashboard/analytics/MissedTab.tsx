"use client";
import { useState, useMemo, useEffect } from "react";
import { format } from "date-fns";
import { fmtTradeTime } from "@/lib/tradeTime";
import type { Trade, Analytics } from "@/lib/types";
import { useT } from "@/lib/useT";
import { useMissedTrades } from "@/lib/queries";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

interface Props {
  analytics: Analytics | undefined;
  accountId?: string;
  fromDate?: string;
  toDate?: string;
  onTradeEdit: (trade: Trade) => void;
}

// Verdict gating: don't fire opinionated text until the user has enough data.
// Both numbers are user-adjustable inline (persisted in localStorage so the
// preference sticks across sessions and accounts).
const VERDICT_MIN_KEY = "missed_verdict_min_trades";
const VERDICT_THRESHOLD_KEY = "missed_verdict_threshold_pct";
const DEFAULT_MIN_TRADES = 5;
const DEFAULT_THRESHOLD_PCT = 60;

type OutcomeClass = "worked" | "lost" | "stalled" | "unspecified";
type DistanceValue = "close" | "normal" | "far";
type EntryZoneValue = "early" | "mid" | "end";
type OutcomeGroupValue = "stalled" | "worked" | "lost";
type ReactionValue = "small" | "to_tp" | "large";

export default function MissedTab({ analytics, accountId, fromDate, toDate, onTradeEdit }: Props) {
  const t = useT();
  const { data: missedTrades = [] } = useMissedTrades(accountId, fromDate, toDate);

  // ── Verdict thresholds (user-controlled) ───────────────────────────────
  const [minTrades, setMinTrades] = useState<number>(DEFAULT_MIN_TRADES);
  const [thresholdPct, setThresholdPct] = useState<number>(DEFAULT_THRESHOLD_PCT);
  useEffect(() => {
    try {
      const m = localStorage.getItem(VERDICT_MIN_KEY);
      const th = localStorage.getItem(VERDICT_THRESHOLD_KEY);
      if (m) setMinTrades(Math.max(1, parseInt(m, 10) || DEFAULT_MIN_TRADES));
      if (th) setThresholdPct(Math.max(0, Math.min(100, parseInt(th, 10) || DEFAULT_THRESHOLD_PCT)));
    } catch { /* SSR or storage disabled — fall back to defaults */ }
  }, []);
  useEffect(() => { try { localStorage.setItem(VERDICT_MIN_KEY, String(minTrades)); } catch {} }, [minTrades]);
  useEffect(() => { try { localStorage.setItem(VERDICT_THRESHOLD_KEY, String(thresholdPct)); } catch {} }, [thresholdPct]);

  // ── Combo filter state ─────────────────────────────────────────────────
  // All multi-select. Setup uses AND semantics — selecting 4H + Fib05 returns
  // trades that have BOTH confluences, not either.
  const [missedSetupFilter, setMissedSetupFilter] = useState<Set<string>>(new Set());
  const [missedDistanceFilter, setMissedDistanceFilter] = useState<Set<DistanceValue>>(new Set());
  const [missedEntryZoneFilter, setMissedEntryZoneFilter] = useState<Set<EntryZoneValue>>(new Set());
  const [missedOutcomeGroupFilter, setMissedOutcomeGroupFilter] = useState<Set<OutcomeGroupValue>>(new Set());
  const [missedReactionFilter, setMissedReactionFilter] = useState<Set<ReactionValue>>(new Set());

  const missedComboFilteredTrades = useMemo(() => {
    return missedTrades.filter((trade) => {
      const oc = trade.missed_outcome;
      // The trader's "setup" lives in confluences, not the `setup` string.
      const tradeConfNames = (trade.confluences ?? []).map((c) => c.name).filter(Boolean) as string[];
      const setupKeys = tradeConfNames.length ? tradeConfNames : [((trade.setup ?? "").trim() || "—")];
      // AND semantics: every selected setup must be present on the trade.
      if (missedSetupFilter.size > 0) {
        for (const required of missedSetupFilter) {
          if (!setupKeys.includes(required)) return false;
        }
      }
      if (missedDistanceFilter.size > 0 && (!trade.missed_distance || !missedDistanceFilter.has(trade.missed_distance as DistanceValue))) return false;
      if (missedEntryZoneFilter.size > 0 && (!trade.missed_entry_zone || !missedEntryZoneFilter.has(trade.missed_entry_zone as EntryZoneValue))) return false;
      if (missedOutcomeGroupFilter.size > 0) {
        const cls: OutcomeClass | null =
          oc === "a" ? "stalled"
          : oc === "b" || oc === "c" ? "lost"
          : oc === "d" || oc === "e" || oc === "f" ? "worked"
          : null;
        if (!cls || !missedOutcomeGroupFilter.has(cls as OutcomeGroupValue)) return false;
      }
      if (missedReactionFilter.size > 0) {
        const reaction: ReactionValue | null =
          oc === "c" || oc === "d" || oc === "f" ? "small"
          : oc === "b" || oc === "e" ? "to_tp"
          : oc === "a" ? "large"
          : null;
        if (!reaction || !missedReactionFilter.has(reaction)) return false;
      }
      return true;
    });
  }, [missedTrades, missedSetupFilter, missedDistanceFilter, missedEntryZoneFilter, missedOutcomeGroupFilter, missedReactionFilter]);

  const missedFilterActive =
    missedSetupFilter.size + missedDistanceFilter.size + missedEntryZoneFilter.size +
    missedOutcomeGroupFilter.size + missedReactionFilter.size > 0;

  const resetMissedFilters = () => {
    setMissedSetupFilter(new Set());
    setMissedDistanceFilter(new Set());
    setMissedEntryZoneFilter(new Set());
    setMissedOutcomeGroupFilter(new Set());
    setMissedReactionFilter(new Set());
  };

  const missedAvailableSetups = useMemo(() => {
    const set = new Set<string>();
    for (const trade of missedTrades) {
      const names = (trade.confluences ?? []).map((c) => c.name).filter(Boolean) as string[];
      if (names.length === 0) {
        set.add((trade.setup ?? "").trim() || "—");
      } else {
        for (const n of names) set.add(n);
      }
    }
    return [...set].sort();
  }, [missedTrades]);

  // ── Empty state ────────────────────────────────────────────────────────
  const m = analytics?.missed_stats;
  if (!m || m.total_missed === 0) {
    return (
      <div className="text-center py-16">
        <p className="font-medium text-foreground">{t("analytics.missedEmpty")}</p>
        <p className="text-sm mt-2 text-muted-foreground max-w-md mx-auto">{t("analytics.missedEmptyHint")}</p>
        <a href="/dashboard/trades?cancelled=1" className="inline-block mt-4 text-sm text-primary hover:underline">
          {t("analytics.missedEmptyCta")} →
        </a>
      </div>
    );
  }

  const pct = (n: number, total: number) => total > 0 ? Math.round(n / total * 100) : 0;
  const workedPct = pct(m.summary.worked, m.total_missed);
  const lostPct = pct(m.summary.lost, m.total_missed);
  const stalledPct = pct(m.summary.stalled, m.total_missed);
  const cancelledPct = pct(m.total_missed, m.total_cancelled);

  // ── Verdict ────────────────────────────────────────────────────────────
  // Don't fire opinionated text until enough trades to be statistically
  // meaningful (default 5, user-adjustable). Below that → neutral
  // "need more data" line.
  const enoughForVerdict = m.total_missed >= minTrades;
  let verdict: { tone: "warning" | "good" | "neutral"; text: string };
  if (!enoughForVerdict) {
    verdict = { tone: "neutral", text: t("analytics.missedVerdictInsufficient", { needed: String(minTrades) }) };
  } else if (workedPct >= thresholdPct) {
    verdict = { tone: "warning", text: t("analytics.missedVerdictTooEarly", { pct: String(workedPct) }) };
  } else if (lostPct >= thresholdPct) {
    verdict = { tone: "good", text: t("analytics.missedVerdictGood", { pct: String(lostPct) }) };
  } else {
    verdict = { tone: "neutral", text: t("analytics.missedVerdictMixed") };
  }
  const verdictBorder =
    verdict.tone === "warning" ? "border-amber-500/40 bg-amber-500/5"
    : verdict.tone === "good"  ? "border-green-500/40 bg-green-500/5"
    : "border-border";
  const verdictTextColor =
    verdict.tone === "warning" ? "text-amber-300"
    : verdict.tone === "good"  ? "text-green-300"
    : "text-foreground";

  // ── Combo filter helpers ───────────────────────────────────────────────
  const pillCls = (sel: boolean) =>
    `px-2 py-1 text-xs rounded transition-colors ${
      sel ? "bg-amber-500/15 text-amber-300 border border-amber-500/40"
          : "bg-background text-muted-foreground border border-border hover:border-amber-500/40 hover:text-foreground"
    }`;
  function toggleSet<T>(setter: React.Dispatch<React.SetStateAction<Set<T>>>, value: T) {
    setter((prev) => {
      const next = new Set(prev);
      if (next.has(value)) next.delete(value); else next.add(value);
      return next;
    });
  }

  const distanceValues: readonly DistanceValue[] = ["close", "normal", "far"];
  const entryZoneValues: readonly EntryZoneValue[] = ["early", "mid", "end"];
  const outcomeGroups: { v: OutcomeGroupValue; labelKey: string }[] = [
    { v: "stalled", labelKey: "trades.missedOutcomeStalledGroup" },
    { v: "worked",  labelKey: "trades.missedOutcomeProfitGroup"  },
    { v: "lost",    labelKey: "trades.missedOutcomeSlGroup"      },
  ];
  const reactionValues: { v: ReactionValue; labelKey: string }[] = [
    { v: "small", labelKey: "analytics.missedReactionSmall" },
    { v: "to_tp", labelKey: "analytics.missedReactionToTp" },
    { v: "large", labelKey: "analytics.missedReactionLarge" },
  ];

  const filteredCount = missedComboFilteredTrades.length;
  const totalMissedHere = missedTrades.length;
  const fmtDistance = (d: string | null) => d ? t(`trades.missedDistance.${d}`) : "—";
  const fmtEntryZone = (z: string | null) => z ? t(`trades.missedEntryZone.${z}`) : "—";

  return (
    <div className="space-y-4">
      {/* KPI + verdict + threshold settings in one card to save vertical space. */}
      <Card className={verdictBorder}>
        <CardContent className="py-3">
          <div className="flex items-center justify-between flex-wrap gap-3">
            <div className="flex items-baseline gap-2">
              <span className="text-2xl font-semibold">{m.total_missed}</span>
              <span className="text-xs text-muted-foreground">
                {t("analytics.missedTotal")} · {cancelledPct}% {t("analytics.missedOfCancelled")}
              </span>
            </div>
            <div className="flex items-center gap-x-4 gap-y-1 flex-wrap">
              <div className="flex items-center gap-1.5">
                <div className="w-2 h-2 rounded-full bg-amber-500/80" />
                <span className="text-sm font-medium">{m.summary.stalled}</span>
                <span className="text-xs text-muted-foreground">({stalledPct}%) {t("trades.missedOutcomeStalledGroup")}</span>
              </div>
              <div className="flex items-center gap-1.5">
                <div className="w-2 h-2 rounded-full bg-green-500/80" />
                <span className="text-sm font-medium">{m.summary.worked}</span>
                <span className="text-xs text-muted-foreground">({workedPct}%) {t("trades.missedOutcomeProfitGroup")}</span>
              </div>
              <div className="flex items-center gap-1.5">
                <div className="w-2 h-2 rounded-full bg-red-500/80" />
                <span className="text-sm font-medium">{m.summary.lost}</span>
                <span className="text-xs text-muted-foreground">({lostPct}%) {t("trades.missedOutcomeSlGroup")}</span>
              </div>
            </div>
          </div>
          <p className={`text-xs mt-2 pt-2 border-t border-border/50 ${verdictTextColor}`}>{verdict.text}</p>
          {/* Inline threshold controls — below verdict, dim, so they don't
              compete with the actual reading. */}
          <div className="flex items-center gap-x-4 gap-y-1 flex-wrap mt-1.5 text-[11px] text-muted-foreground">
            <label className="flex items-center gap-1.5">
              {t("analytics.missedVerdictMinTrades")}:
              <input
                type="number"
                min={1}
                value={minTrades}
                onChange={(e) => setMinTrades(Math.max(1, parseInt(e.target.value, 10) || 1))}
                className="w-12 bg-background border border-border rounded px-1 py-0.5 text-foreground"
              />
            </label>
            <label className="flex items-center gap-1.5">
              {t("analytics.missedVerdictThreshold")}:
              <input
                type="number"
                min={1}
                max={99}
                value={thresholdPct}
                onChange={(e) => setThresholdPct(Math.max(1, Math.min(99, parseInt(e.target.value, 10) || DEFAULT_THRESHOLD_PCT)))}
                className="w-12 bg-background border border-border rounded px-1 py-0.5 text-foreground"
              />
              %
            </label>
          </div>
        </CardContent>
      </Card>

      {/* Setup table + reaction breakdown sit side-by-side on wider screens.
          Setup table gets ~60% width — it carries 6 columns vs the reaction
          panel's 3 horizontal bars. */}
      <div className="grid gap-4 md:grid-cols-[3fr_2fr]">
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm">{t("analytics.missedBySetup")}</CardTitle>
          </CardHeader>
          <CardContent>
            {m.by_setup.length === 0 ? (
              <p className="text-xs text-muted-foreground py-2">{t("analytics.missedNoSetups")}</p>
            ) : (
              <Table className="text-xs [&_th]:px-2 [&_th]:h-8 [&_td]:px-2 [&_td]:py-1.5">
                <TableHeader>
                  <TableRow>
                    <TableHead>{t("trades.colSetup")}</TableHead>
                    <TableHead className="text-right">{t("analytics.missedColTotal")}</TableHead>
                    <TableHead className="text-right">{t("analytics.missedColWorked")}</TableHead>
                    <TableHead className="text-right">{t("analytics.missedColLost")}</TableHead>
                    <TableHead className="text-right">{t("analytics.missedColStalled")}</TableHead>
                    <TableHead>{t("analytics.missedColAdvice")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {m.by_setup.map((row) => {
                    const wp = pct(row.worked, row.total);
                    const lp = pct(row.lost, row.total);
                    const sp = pct(row.stalled, row.total);
                    // Same minTrades / thresholdPct as the top-level verdict.
                    // Setups with too few samples never trigger Keep/Cancel —
                    // a 100% rate on 1 trade is noise, not signal.
                    let advice: { color: string; text: string };
                    if (row.total < minTrades)        advice = { color: "text-muted-foreground", text: t("analytics.missedAdviceInsufficient") };
                    else if (wp >= thresholdPct)      advice = { color: "text-green-400", text: t("analytics.missedAdviceKeep") };
                    else if (lp >= thresholdPct)      advice = { color: "text-red-400",   text: t("analytics.missedAdviceCancel") };
                    else                              advice = { color: "text-muted-foreground", text: t("analytics.missedAdviceMixed") };
                    return (
                      <TableRow key={row.setup}>
                        <TableCell className="font-medium">{row.setup}</TableCell>
                        <TableCell className="text-right">{row.total}</TableCell>
                        <TableCell className="text-right text-green-400">{row.worked} <span className="text-muted-foreground">({wp}%)</span></TableCell>
                        <TableCell className="text-right text-red-400">{row.lost} <span className="text-muted-foreground">({lp}%)</span></TableCell>
                        <TableCell className="text-right text-amber-400">{row.stalled} <span className="text-muted-foreground">({sp}%)</span></TableCell>
                        <TableCell className={advice.color}>{advice.text}</TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>

        {/* Initial reaction breakdown — the killer view: when you see a small/normal/large initial reaction live, what does history say usually happens next? */}
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm">{t("analytics.missedByReaction")}</CardTitle>
            <p className="text-xs text-muted-foreground">{t("analytics.missedByReactionHint")}</p>
          </CardHeader>
          <CardContent>
            <div className="space-y-3">
              {(["small", "to_tp", "large"] as const).map((reaction) => {
                const r = m.by_initial_reaction[reaction];
                const total = r.worked + r.lost + r.stalled;
                if (total === 0) return null;
                const wp = pct(r.worked, total);
                const lp = pct(r.lost, total);
                const sp = pct(r.stalled, total);
                const labelKey = reaction === "small" ? "Small" : reaction === "to_tp" ? "ToTp" : "Large";
                return (
                  <div key={reaction}>
                    <div className="flex items-center justify-between text-xs mb-1">
                      <span className="uppercase text-muted-foreground">{t(`analytics.missedReaction${labelKey}`)}</span>
                      <span className="text-muted-foreground">{total}</span>
                    </div>
                    <div className="flex h-7 rounded overflow-hidden bg-muted/30 text-[11px]">
                      {wp > 0 && <div style={{ width: `${wp}%` }} className="bg-green-500/30 text-green-200 flex items-center justify-center px-1">{r.worked} ({wp}%)</div>}
                      {lp > 0 && <div style={{ width: `${lp}%` }} className="bg-red-500/30 text-red-200 flex items-center justify-center px-1">{r.lost} ({lp}%)</div>}
                      {sp > 0 && <div style={{ width: `${sp}%` }} className="bg-amber-500/30 text-amber-200 flex items-center justify-center px-1">{r.stalled} ({sp}%)</div>}
                    </div>
                    <div className="text-[11px] text-muted-foreground mt-1">{t(`analytics.missedReaction${labelKey}Hint`)}</div>
                  </div>
                );
              })}
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Combo filter — drill into specific parameter combinations.
          Local state, doesn't affect KPI/verdict/per-setup above. */}
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-sm">{t("analytics.missedCombo")}</CardTitle>
          <p className="text-xs text-muted-foreground">{t("analytics.missedComboHint")}</p>
        </CardHeader>
        <CardContent>
          <div className="space-y-3">
            {/* Setup row carries the result count + reset on the right
                to reclaim the empty space when there are few setups. */}
            {missedAvailableSetups.length > 0 && (
              <div className="flex items-start gap-3">
                <span className="text-xs text-muted-foreground shrink-0 w-24 mt-1.5">{t("trades.colSetup")}</span>
                <div className="flex flex-wrap gap-1.5 flex-1 min-w-0">
                  {/* Multi-select with AND semantics — selecting two pills filters to trades that contain BOTH. */}
                  {missedAvailableSetups.map((s) => (
                    <button key={s} type="button"
                      onClick={() => toggleSet(setMissedSetupFilter, s)}
                      className={pillCls(missedSetupFilter.has(s))}>{s}</button>
                  ))}
                </div>
                <div className="flex items-center gap-3 shrink-0 mt-1">
                  <span className="text-xs text-muted-foreground whitespace-nowrap">
                    {t("analytics.missedComboMatched", { n: String(filteredCount), total: String(totalMissedHere) })}
                  </span>
                  {missedFilterActive && (
                    <Button variant="ghost" size="sm" onClick={resetMissedFilters} className="h-6 text-xs px-2">
                      {t("analytics.missedComboReset")}
                    </Button>
                  )}
                </div>
              </div>
            )}

            {/* All four remaining filters in one wrap-flex row.
                Outcome + Reaction sit on the left (longer labels);
                Distance + EntryZone are pushed to the right via ml-auto so
                they reclaim what would otherwise be empty space. Wraps
                gracefully on narrow screens. */}
            <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
              <div className="flex items-center gap-2">
                <span className="text-xs text-muted-foreground shrink-0">{t("trades.missedOutcome")}</span>
                <div className="flex flex-wrap gap-1.5">
                  {outcomeGroups.map((g) => (
                    <button key={g.v} type="button" onClick={() => toggleSet(setMissedOutcomeGroupFilter, g.v)}
                      className={pillCls(missedOutcomeGroupFilter.has(g.v))}>{t(g.labelKey)}</button>
                  ))}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-xs text-muted-foreground shrink-0">{t("analytics.missedComboReaction")}</span>
                <div className="flex flex-wrap gap-1.5">
                  {reactionValues.map((r) => (
                    <button key={r.v} type="button" onClick={() => toggleSet(setMissedReactionFilter, r.v)}
                      className={pillCls(missedReactionFilter.has(r.v))}>{t(r.labelKey)}</button>
                  ))}
                </div>
              </div>
              <div className="flex items-center gap-2 ml-auto">
                <span className="text-xs text-muted-foreground shrink-0">{t("trades.missedDistance")}</span>
                <div className="flex flex-wrap gap-1.5">
                  {distanceValues.map((v) => (
                    <button key={v} type="button" onClick={() => toggleSet(setMissedDistanceFilter, v)}
                      className={pillCls(missedDistanceFilter.has(v))}>
                      {t(`trades.missedDistance.${v}`)}
                    </button>
                  ))}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-xs text-muted-foreground shrink-0">{t("trades.missedEntryZone")}</span>
                <div className="flex flex-wrap gap-1.5">
                  {entryZoneValues.map((v) => (
                    <button key={v} type="button" onClick={() => toggleSet(setMissedEntryZoneFilter, v)}
                      className={pillCls(missedEntryZoneFilter.has(v))}>
                      {t(`trades.missedEntryZone.${v}`)}
                    </button>
                  ))}
                </div>
              </div>
            </div>

            {/* Matched trades table */}
            {filteredCount === 0 ? (
              <p className="text-xs text-muted-foreground py-4 text-center">{t("analytics.missedComboNoMatches")}</p>
            ) : (
              <div className="border border-border rounded-md overflow-hidden max-h-[420px] overflow-y-auto">
                <Table>
                  <TableHeader className="sticky top-0 bg-background">
                    <TableRow>
                      <TableHead className="text-xs">{t("analytics.dateCol")}</TableHead>
                      <TableHead className="text-xs">{t("trades.symbol")}</TableHead>
                      <TableHead className="text-xs">{t("trades.direction")}</TableHead>
                      <TableHead className="text-xs">{t("trades.colSetup")}</TableHead>
                      <TableHead className="text-xs">{t("trades.missedDistance")}</TableHead>
                      <TableHead className="text-xs">{t("trades.missedEntryZone")}</TableHead>
                      <TableHead className="text-xs">{t("analytics.missedColScenario")}</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {missedComboFilteredTrades.map((trade) => {
                      const setupText = (trade.confluences ?? []).length > 0
                        ? (trade.confluences ?? []).map((c) => c.name).join(", ")
                        : (trade.setup ?? "—");
                      return (
                        <TableRow key={trade.id} className="cursor-pointer hover:bg-muted/30" onClick={() => onTradeEdit(trade)}>
                          <TableCell className="text-xs whitespace-nowrap">{fmtTradeTime(trade, "dd.MM.yy HH:mm")}</TableCell>
                          <TableCell className="text-xs font-medium">{trade.symbol}</TableCell>
                          <TableCell className="text-xs">
                            <span className={trade.direction === "buy" ? "text-green-400" : "text-red-400"}>
                              {trade.direction === "buy" ? t("trades.buy") : t("trades.sell")}
                            </span>
                          </TableCell>
                          <TableCell className="text-xs text-muted-foreground max-w-[200px] truncate" title={setupText}>
                            {setupText}
                          </TableCell>
                          <TableCell className="text-xs text-muted-foreground">{fmtDistance(trade.missed_distance)}</TableCell>
                          <TableCell className="text-xs text-muted-foreground">{fmtEntryZone(trade.missed_entry_zone)}</TableCell>
                          <TableCell className="text-xs">
                            {trade.missed_outcome ? (
                              <span className={
                                trade.missed_outcome === "a" ? "text-amber-400"
                                : ["d", "e", "f"].includes(trade.missed_outcome) ? "text-green-400"
                                : "text-red-400"
                              }>{trade.missed_outcome}</span>
                            ) : <span className="text-muted-foreground">—</span>}
                          </TableCell>
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              </div>
            )}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
