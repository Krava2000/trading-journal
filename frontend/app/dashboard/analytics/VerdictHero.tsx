// frontend/app/dashboard/analytics/VerdictHero.tsx
"use client";
import { motion, useReducedMotion } from "motion/react";
import type { VerdictCandidate, VerdictDim } from "@/lib/verdict";

export interface VerdictHeroProps {
  hero: VerdictCandidate | null;
  totalTrades: number;
  equityCurve: { equity: number }[] | null;
  labelFor: (dim: VerdictDim, raw: string) => string;
  fmt: (n: number) => string;
  t: (k: string, p?: Record<string, string | number>) => string;
}

function headline(c: VerdictCandidate, p: VerdictHeroProps): string {
  const best = p.labelFor(c.dim, c.best.label);
  const bestPnl = p.fmt(c.best.pnl);
  if (c.dim === "setup") return p.t("analytics.verdict.setup", { best, bestPnl, wr: c.best.winRate });
  if (!c.worst) {
    const single = c.dim === "session" ? "analytics.verdict.sessionSingle" : "analytics.verdict.emotionSingle";
    return p.t(single, { best, bestPnl });
  }
  const worst = p.labelFor(c.dim, c.worst.label);
  const worstPnl = p.fmt(c.worst.pnl);
  const key = c.dim === "rule" ? "analytics.verdict.rule" : c.dim === "session" ? "analytics.verdict.session" : "analytics.verdict.emotion";
  return p.t(key, { best, bestPnl, worst, worstPnl });
}

function Sparkline({ points }: { points: { equity: number }[] }) {
  const reduce = useReducedMotion(); // hook first — never after a conditional return
  if (points.length < 2) return null;
  const ys = points.map((p) => p.equity);
  const min = Math.min(...ys), max = Math.max(...ys), span = max - min || 1;
  const path = points.map((p, i) => {
    const x = (i / (points.length - 1)) * 100;
    const y = 40 - ((p.equity - min) / span) * 40;
    return `${i === 0 ? "M" : "L"}${x.toFixed(2)},${y.toFixed(2)}`;
  }).join(" ");
  return (
    <svg viewBox="0 0 100 40" preserveAspectRatio="none" className="absolute inset-0 h-full w-full opacity-[0.12]" aria-hidden>
      <motion.path d={path} fill="none" stroke="currentColor" strokeWidth={0.8}
        initial={reduce ? false : { pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.9, ease: [0.16, 1, 0.3, 1] }} />
    </svg>
  );
}

export default function VerdictHero(props: VerdictHeroProps) {
  const { hero, totalTrades, equityCurve, t } = props;
  return (
    <div className="relative overflow-hidden rounded-xl border border-border/60 bg-card/60 px-5 py-4 mb-4">
      {equityCurve && equityCurve.length > 1 && <Sparkline points={equityCurve} />}
      <div className="relative">
        <p className="text-[11px] uppercase tracking-wide text-muted-foreground/70 mb-1">
          {t("analytics.verdict.ribbon", { n: totalTrades })}
        </p>
        <p className="text-lg md:text-xl font-semibold leading-snug">
          {hero ? headline(hero, props) : t("analytics.verdict.none")}
        </p>
      </div>
    </div>
  );
}
