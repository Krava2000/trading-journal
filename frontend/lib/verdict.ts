// frontend/lib/verdict.ts
import type { Analytics, EmotionStat, SessionStat, RuleStat, TradeGrade } from "@/lib/types";

export type VerdictDim = "emotion" | "rule" | "session" | "setup";
export interface DimSide { label: string; pnl: number; winRate: number; count: number; }
export interface VerdictCandidate { dim: VerdictDim; best: DimSide; worst: DimSide | null; impact: number; }
export interface VerdictResult { hero: VerdictCandidate | null; chips: VerdictCandidate[]; }

/** Minimum trades a signal needs before we make a dollar claim about it. */
export const MIN_SAMPLE = 5;

const side = (label: string, pnl: number, winRate: number, count: number): DimSide => ({ label, pnl, winRate, count });

/** Best-vs-worst contrast for a total_pnl/count/win_rate list (emotions, sessions). */
function contrastCandidate<T extends { total_pnl: number; count: number; win_rate: number }>(
  dim: VerdictDim, rows: T[], labelOf: (r: T) => string, minSample: number,
): VerdictCandidate | null {
  const ok = rows.filter((r) => r.count >= minSample);
  if (ok.length === 0) return null;
  const sorted = [...ok].sort((a, b) => b.total_pnl - a.total_pnl);
  const top = sorted[0];
  const bottom = sorted[sorted.length - 1];
  const best = side(labelOf(top), top.total_pnl, top.win_rate, top.count);
  const worst = bottom !== top && bottom.total_pnl < 0
    ? side(labelOf(bottom), bottom.total_pnl, bottom.win_rate, bottom.count) : null;
  const impact = Math.abs(best.pnl) + (worst ? Math.abs(worst.pnl) : 0);
  return { dim, best, worst, impact };
}

function ruleCandidate(rules: RuleStat[], minSample: number): VerdictCandidate | null {
  const ok = rules.filter((r) => r.followed.count >= minSample && r.broken.count >= minSample);
  if (ok.length === 0) return null;
  // The rule whose followed-vs-broken dollar swing is largest.
  const top = [...ok].sort((a, b) => (b.followed.pnl - b.broken.pnl) - (a.followed.pnl - a.broken.pnl))[0];
  const best = side(top.rule_name, top.followed.pnl, top.followed.win_rate, top.followed.count);
  const worst = side(top.rule_name, top.broken.pnl, top.broken.win_rate, top.broken.count);
  return { dim: "rule", best, worst, impact: top.followed.pnl - top.broken.pnl };
}

function setupCandidate(grades: TradeGrade[], minSample: number): VerdictCandidate | null {
  const aplus = grades
    .filter((g) => g.grade === "A+" && g.count >= minSample)
    .sort((a, b) => b.total_pnl - a.total_pnl)[0];
  if (!aplus) return null;
  return { dim: "setup", best: side(aplus.combo, aplus.total_pnl, aplus.win_rate, aplus.count), worst: null, impact: Math.abs(aplus.total_pnl) };
}

export function computeVerdict(
  a: Pick<Analytics, "discipline" | "trade_grades"> | null | undefined,
  minSample: number = MIN_SAMPLE,
): VerdictResult {
  if (!a) return { hero: null, chips: [] };
  const d = a.discipline;
  const candidates: VerdictCandidate[] = [
    d ? contrastCandidate<EmotionStat>("emotion", d.by_emotion ?? [], (r) => r.emotion, minSample) : null,
    d ? ruleCandidate(d.by_rule ?? [], minSample) : null,
    d ? contrastCandidate<SessionStat>("session", d.by_session ?? [], (r) => r.session, minSample) : null,
    setupCandidate(a.trade_grades ?? [], minSample),
  ].filter((c): c is VerdictCandidate => c !== null && c.impact > 0 && !(c.worst === null && c.best.pnl < 0));

  candidates.sort((x, y) => y.impact - x.impact);
  const chips = candidates.slice(0, 3);
  return { hero: chips[0] ?? null, chips };
}
