# Analytics "Verdict" Discoverability — Implementation Plan (Phases 1–3)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the analytics page open on one deterministic, dollar-denominated *verdict* about the user's real account — with the 8 tabs reframed as the receipts behind it — so first-time/demo visitors immediately grasp the depth instead of seeing "just a dashboard."

**Architecture:** A pure, unit-tested ranking module (`lib/verdict.ts`) consumes the already-fetched `/analytics` payload (no backend change) and returns a ranked verdict + receipt candidates. A persistent `VerdictHero` band + `ReceiptChips` render above the existing tab bar. Tab state moves into a `?tab=` URL param (deep-linkable for YouTube). The page-level PRO gate is inverted so the deterministic verdict/analysis is free and only the 3 AI tabs are paid. The flat tab bar is re-skinned into 8 legible "products" with icons, live count badges, tooltips, AI-to-front, and a static-SVG "leads" strip.

**Tech Stack:** Next.js 16 App Router, React, TanStack Query, `motion` (motion.dev), Tailwind, shadcn/@base-ui/react (`Badge`, `Tooltip`, `Card`, `Separator`), Jest + React Testing Library.

## Global Constraints

- **No backend work.** The verdict engine is 100% client-side over the existing `Analytics` payload (`frontend/lib/types.ts:175-238`). Do not add endpoints or schema fields.
- **RU + EN parity for every new i18n key.** `__tests__/i18n.test.ts` fails if a key exists in one language but not the other. Add each new key to BOTH `ru` and `en` blocks in `frontend/lib/i18n.ts`.
- **All money via `useCurrency().format()` / `.formatNoSign()`.** Never hardcode `$`. Hook already destructured in `AnalyticsContent.tsx:1081` as `fmtCurrency` / `fmtAbs`.
- **Preserve existing behavior:** the 26 memos in `AnalyticsPageContent`, `isMentorView` hiding of AI tabs (`AnalyticsContent.tsx:1080,1189-1191`), demo-user branches, and the `.tabs-scrollbar` mobile overflow must keep working.
- **Feature-flag the hero.** New env `NEXT_PUBLIC_VERDICT_HERO` (default on) gates the VerdictHero+ReceiptChips band so it can be killed instantly.
- **Follow existing patterns.** Split new UI into focused files (the codebase already splits tabs: `MissedTab.tsx`, `AIFilterPanel.tsx`). Do NOT restructure the 2,314-line `AnalyticsContent.tsx` beyond the specific edits below.
- **Every task ends green:** `npm test`, `npx tsc --noEmit`, and `npm run lint` must pass before commit.

## Decisions (recommended defaults — override any before/at execution)

1. **Ranking = magnitude with a hard confidence gate.** A candidate qualifies only if its driving sample `count >= MIN_SAMPLE` (5, matching `MissedTab`'s `DEFAULT_MIN_TRADES`). Among qualifying candidates, rank by dollar magnitude (`impact`). Below the gate → no verdict (show the "not enough trades yet" state, not a shaky claim).
2. **RU/EN headline templates are drafted below** (Task 2) in a plain, terse trader register. Treat them as first-draft copy for the founder to tune; the *structure* (which numbers go where) is fixed by the engine.
3. **Paywall: only Overview + the Verdict band are free; every other tab is paid** (Setups, Missed, Discipline, Combo, and the 3 AI tabs). The Verdict hero + receipt chips render above the tab bar for **everyone** (the free hook); a chip's "Разобрать →" deep-links a free user into a paid tab, which shows the upsell — that IS the conversion trigger. Overview stays free as the familiar landing surface. (Decided with the founder 2026-07-01, overriding the earlier "AI-only gate" draft.)

## Sequencing note (why Phase 1 works on the demo before Phase 2)

The demo user is seeded `plan="pro"` (`backend/demo_seed.py:783`), so it passes the current page-level `PlanGate`. Phase 1's hero is therefore **visible on the demo and to all pro users immediately**. Phase 2 inverts the gate so **cold free visitors** also see it. Ship order: 1 → 2 → 3.

---

## File Structure

**Create:**
- `frontend/lib/verdict.ts` — pure ranking engine. `computeVerdict(analytics, minSample)` → `{ hero, chips }`. No React, no i18n, no currency.
- `frontend/__tests__/verdict.test.ts` — unit tests for the engine.
- `frontend/app/dashboard/analytics/VerdictHero.tsx` — the hero band (ribbon + headline + count-up numbers + equity sparkline).
- `frontend/app/dashboard/analytics/ReceiptChips.tsx` — up to 3 receipt chips with "Разобрать →" deep-link callbacks.
- `frontend/app/dashboard/analytics/LeadsStrip.tsx` — Phase 3 static-SVG "leads" strip.
- `frontend/app/dashboard/analytics/UpsellCard.tsx` — Phase 2 dollar-anchored upgrade card shown in every paid tab for free users.

**Modify:**
- `frontend/lib/i18n.ts` — new `analytics.verdict.*` / `analytics.leads.*` / `analytics.aiUpsell.*` keys (RU+EN).
- `frontend/app/dashboard/analytics/AnalyticsContent.tsx` — URL tab state, mount hero+chips band, gate inversion, tab-bar re-skin, leads strip.
- `frontend/app/dashboard/analytics/page.tsx` (or the default export in `AnalyticsContent.tsx`) — add `Suspense` boundary.
- `frontend/app/globals.css` — right-edge scroll fade + scroll-snap on the tab strip.
- `frontend/.env.local` / `.env.example` — `NEXT_PUBLIC_VERDICT_HERO`.

---

# PHASE 1 — Verdict hero + URL tabs

Delivers: a demo/pro/first-view visitor sees one dollar verdict about the real account in ~3s, receipt chips deep-link into the proving tab, and every tab is bookmarkable via `?tab=`. No backend.

### Task 1: Verdict ranking engine (pure, TDD)

**Files:**
- Create: `frontend/lib/verdict.ts`
- Test: `frontend/__tests__/verdict.test.ts`

**Interfaces:**
- Consumes: `Analytics` from `frontend/lib/types.ts` (fields `discipline.by_emotion`, `discipline.by_rule`, `discipline.by_session`, `trade_grades`).
- Produces:
  ```ts
  export type VerdictDim = "emotion" | "rule" | "session" | "setup";
  export interface DimSide { label: string; pnl: number; winRate: number; count: number; }
  export interface VerdictCandidate { dim: VerdictDim; best: DimSide; worst: DimSide | null; impact: number; }
  export interface VerdictResult { hero: VerdictCandidate | null; chips: VerdictCandidate[]; }
  export const MIN_SAMPLE = 5;
  export function computeVerdict(a: Pick<Analytics, "discipline" | "trade_grades"> | null | undefined, minSample?: number): VerdictResult;
  ```
  - `label` is the RAW backend token (e.g. emotion `"calm"`, session `"morning"`, user rule name, or setup combo). The component translates known vocabularies; the engine never touches i18n.
  - `chips` = candidates sorted by `impact` desc, one per dim, top 3. `hero` = `chips[0] ?? null`.

- [ ] **Step 1: Write the failing tests**

```ts
// frontend/__tests__/verdict.test.ts
import { computeVerdict, MIN_SAMPLE } from "@/lib/verdict";
import type { Analytics } from "@/lib/types";

const emo = (emotion: string, total_pnl: number, count: number, win_rate = 50) =>
  ({ emotion, total_pnl, count, wins: Math.round((win_rate / 100) * count), win_rate, avg_pnl: total_pnl / count });

const base = (over: Partial<Analytics>): Pick<Analytics, "discipline" | "trade_grades"> => ({
  discipline: { by_rule: [], by_emotion: [], by_entry_quality: [], by_session: [] },
  trade_grades: [],
  ...over,
} as any);

describe("computeVerdict", () => {
  it("returns no hero when there is no data", () => {
    expect(computeVerdict(null).hero).toBeNull();
    expect(computeVerdict(base({})).hero).toBeNull();
  });

  it("ignores emotion candidates below the sample gate", () => {
    const a = base({ discipline: { by_rule: [], by_entry_quality: [], by_session: [],
      by_emotion: [emo("calm", 9999, MIN_SAMPLE - 1)] } as any });
    expect(computeVerdict(a).hero).toBeNull();
  });

  it("builds an emotion contrast candidate from best vs worst qualifying emotion", () => {
    const a = base({ discipline: { by_rule: [], by_entry_quality: [], by_session: [],
      by_emotion: [emo("calm", 8400, 24, 70), emo("frustrated", -2100, 6, 30)] } as any });
    const { hero } = computeVerdict(a);
    expect(hero?.dim).toBe("emotion");
    expect(hero?.best.label).toBe("calm");
    expect(hero?.best.pnl).toBe(8400);
    expect(hero?.worst?.label).toBe("frustrated");
    expect(hero?.worst?.pnl).toBe(-2100);
    expect(hero?.impact).toBe(8400 + 2100);
  });

  it("builds a rule candidate as followed vs broken swing", () => {
    const a = base({ discipline: { by_emotion: [], by_entry_quality: [], by_session: [], by_rule: [
      { rule_id: 1, rule_name: "No trading news", rule_color: "#fff",
        followed: { count: 40, wins: 25, win_rate: 62, pnl: 5000, avg_pnl: 125 },
        broken:   { count: 12, wins: 4,  win_rate: 33, pnl: -3100, avg_pnl: -258 } },
    ] } as any });
    const { hero } = computeVerdict(a);
    expect(hero?.dim).toBe("rule");
    expect(hero?.best.label).toBe("No trading news");
    expect(hero?.best.pnl).toBe(5000);
    expect(hero?.worst?.pnl).toBe(-3100);
    expect(hero?.impact).toBe(5000 - (-3100)); // swing = 8100
  });

  it("adds the top A+ setup as a single (no worst) candidate", () => {
    const a = base({ trade_grades: [
      { combo: "OB + FVG", count: 18, wins: 13, losses: 5, win_rate: 72, total_pnl: 6200, avg_pnl: 344, profit_factor: 3.1, grade: "A+" },
      { combo: "MA cross", count: 9, wins: 3, losses: 6, win_rate: 33, total_pnl: -400, avg_pnl: -44, profit_factor: 0.6, grade: "C" },
    ] as any });
    const { chips } = computeVerdict(a);
    const setup = chips.find((c) => c.dim === "setup");
    expect(setup?.best.label).toBe("OB + FVG");
    expect(setup?.worst).toBeNull();
    expect(setup?.impact).toBe(6200);
  });

  it("ranks the largest-impact dim first and dedupes to one chip per dim, max 3", () => {
    const a = base({
      discipline: { by_entry_quality: [], by_rule: [
        { rule_id: 1, rule_name: "R", rule_color: "#fff",
          followed: { count: 40, wins: 25, win_rate: 62, pnl: 5000, avg_pnl: 125 },
          broken:   { count: 12, wins: 4, win_rate: 33, pnl: -3100, avg_pnl: -258 } }],
        by_emotion: [emo("calm", 8400, 24, 70), emo("frustrated", -2100, 6, 30)],
        by_session: [ { session: "morning", total_pnl: 900, count: 30, wins: 18, win_rate: 60, avg_pnl: 30 },
                      { session: "night", total_pnl: -600, count: 8, wins: 2, win_rate: 25, avg_pnl: -75 } ] as any },
      trade_grades: [{ combo: "OB + FVG", count: 18, wins: 13, losses: 5, win_rate: 72, total_pnl: 6200, avg_pnl: 344, profit_factor: 3.1, grade: "A+" }] as any,
    });
    const { hero, chips } = computeVerdict(a);
    expect(hero?.dim).toBe("emotion"); // impact 10500 > rule 8100 > setup 6200 > session 1500
    expect(chips).toHaveLength(3);
    expect(chips.map((c) => c.dim)).toEqual(["emotion", "rule", "setup"]);
    expect(new Set(chips.map((c) => c.dim)).size).toBe(3); // no dim repeats
  });
});
```

- [ ] **Step 2: Run the tests, verify they fail**

Run: `cd frontend && npm test -- verdict`
Expected: FAIL — `Cannot find module '@/lib/verdict'`.

- [ ] **Step 3: Implement `frontend/lib/verdict.ts`**

```ts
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
  const aplus = grades.find((g) => g.grade === "A+" && g.count >= minSample);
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
  ].filter((c): c is VerdictCandidate => c !== null && c.impact > 0);

  candidates.sort((x, y) => y.impact - x.impact);
  const chips = candidates.slice(0, 3);
  return { hero: chips[0] ?? null, chips };
}
```

- [ ] **Step 4: Run the tests, verify they pass**

Run: `cd frontend && npm test -- verdict`
Expected: PASS (6 tests).

- [ ] **Step 5: Typecheck + commit**

```bash
cd frontend && npx tsc --noEmit
git add frontend/lib/verdict.ts frontend/__tests__/verdict.test.ts
git commit -m "feat(analytics): pure verdict ranking engine over analytics payload"
```

---

### Task 2: i18n keys + verdict copy templates

**Files:**
- Modify: `frontend/lib/i18n.ts` (add to BOTH `ru` and `en`)
- Test: `frontend/__tests__/i18n.test.ts` (existing parity test must still pass)

**Interfaces:**
- Produces translation keys consumed by `VerdictHero` / `ReceiptChips` (Tasks 3-4). Params use the existing `{placeholder}` interpolation (`t("key", { best: "...", pnl: "..." })`).

- [ ] **Step 1: Add the keys to the `ru` block** (near the other `analytics.*` keys)

```ts
// analytics verdict — RU (first-draft copy; founder to tune voice)
"analytics.verdict.ribbon": "Составлено из {n} ваших сделок — это ВАШИ цифры, не общие советы",
"analytics.verdict.emotion": "«{best}» приносит тебе {bestPnl}. «{worst}» стоит {worstPnl}. Это твоя самая дорогая привычка.",
"analytics.verdict.emotionSingle": "«{best}» приносит тебе {bestPnl} — твоё лучшее состояние за столом.",
"analytics.verdict.rule": "Соблюдая «{best}» — {bestPnl}. Нарушая — {worstPnl}. Правило работает.",
"analytics.verdict.session": "Лучшая сессия — «{best}» ({bestPnl}). Худшая — «{worst}» ({worstPnl}).",
"analytics.verdict.sessionSingle": "Твоя сессия — «{best}»: {bestPnl}.",
"analytics.verdict.setup": "Твой сетап A+ — «{best}»: {bestPnl}, винрейт {wr}%.",
"analytics.verdict.none": "Ещё мало сделок для вердикта — добавь ещё немного, и мы назовём твою самую дорогую привычку.",
"analytics.verdict.drill": "Разобрать →",
"analytics.verdict.chipEmotion": "Эмоции",
"analytics.verdict.chipRule": "Правила",
"analytics.verdict.chipSession": "Сессии",
"analytics.verdict.chipSetup": "Сетап A+",
```

- [ ] **Step 2: Add the mirrored keys to the `en` block**

```ts
// analytics verdict — EN
"analytics.verdict.ribbon": "Built from {n} of your trades — these are YOUR numbers, not generic advice",
"analytics.verdict.emotion": "“{best}” makes you {bestPnl}. “{worst}” costs you {worstPnl}. That's your most expensive habit.",
"analytics.verdict.emotionSingle": "“{best}” makes you {bestPnl} — your best state at the desk.",
"analytics.verdict.rule": "Following “{best}”: {bestPnl}. Breaking it: {worstPnl}. The rule pays.",
"analytics.verdict.session": "Best session — “{best}” ({bestPnl}). Worst — “{worst}” ({worstPnl}).",
"analytics.verdict.sessionSingle": "Your session — “{best}”: {bestPnl}.",
"analytics.verdict.setup": "Your A+ setup — “{best}”: {bestPnl}, {wr}% win rate.",
"analytics.verdict.none": "Not enough trades for a verdict yet — add a few more and we'll name your most expensive habit.",
"analytics.verdict.drill": "Break it down →",
"analytics.verdict.chipEmotion": "Emotions",
"analytics.verdict.chipRule": "Rules",
"analytics.verdict.chipSession": "Sessions",
"analytics.verdict.chipSetup": "A+ setup",
```

- [ ] **Step 3: Run the i18n parity test + full suite**

Run: `cd frontend && npm test -- i18n`
Expected: PASS (no missing RU/EN counterpart).

- [ ] **Step 4: Commit**

```bash
git add frontend/lib/i18n.ts
git commit -m "i18n(analytics): verdict hero + receipt chip strings (RU/EN)"
```

---

### Task 3: VerdictHero component

**Files:**
- Create: `frontend/app/dashboard/analytics/VerdictHero.tsx`
- Test: `frontend/__tests__/VerdictHero.test.tsx`

**Interfaces:**
- Consumes: `VerdictResult` (Task 1), a `labelFor(dim, raw)` mapper + `t` + currency formatters passed as props (so the component owns no data fetching and stays testable).
- Produces:
  ```ts
  export interface VerdictHeroProps {
    hero: VerdictCandidate | null;
    totalTrades: number;
    equityCurve: { equity: number }[] | null;
    labelFor: (dim: VerdictDim, raw: string) => string; // translate emotion/session tokens; pass-through rule/setup
    fmt: (n: number) => string;        // useCurrency().format  → "+$8,400.00"
    t: (k: string, p?: Record<string, string | number>) => string;
  }
  export default function VerdictHero(props: VerdictHeroProps): JSX.Element | null;
  ```

- [ ] **Step 1: Write the failing test**

```tsx
// frontend/__tests__/VerdictHero.test.tsx
import { render, screen } from "@testing-library/react";
import VerdictHero from "@/app/dashboard/analytics/VerdictHero";
import type { VerdictCandidate } from "@/lib/verdict";

const t = (k: string, p?: Record<string, string | number>) =>
  k === "analytics.verdict.emotion"
    ? `${p!.best} makes ${p!.bestPnl}; ${p!.worst} costs ${p!.worstPnl}`
    : k === "analytics.verdict.ribbon" ? `built from ${p!.n}` : k === "analytics.verdict.none" ? "none" : k;

const hero: VerdictCandidate = {
  dim: "emotion",
  best: { label: "calm", pnl: 8400, winRate: 70, count: 24 },
  worst: { label: "frustrated", pnl: -2100, winRate: 30, count: 6 },
  impact: 10500,
};

it("renders the dollar verdict headline and the anti-skepticism ribbon", () => {
  render(<VerdictHero hero={hero} totalTrades={44} equityCurve={null}
    labelFor={(_d, raw) => raw} fmt={(n) => (n >= 0 ? `+$${n}` : `-$${Math.abs(n)}`)} t={t} />);
  expect(screen.getByText(/calm makes \+\$8400/)).toBeInTheDocument();
  expect(screen.getByText(/built from 44/)).toBeInTheDocument();
});

it("renders the empty verdict state when hero is null", () => {
  render(<VerdictHero hero={null} totalTrades={2} equityCurve={null} labelFor={(_d, r) => r} fmt={(n) => `${n}`} t={t} />);
  expect(screen.getByText("none")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run the test, verify it fails**

Run: `cd frontend && npm test -- VerdictHero`
Expected: FAIL — module not found.

- [ ] **Step 3: Implement `VerdictHero.tsx`**

```tsx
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
```

> Count-up numbers: the headline embeds pre-formatted currency strings, so the count-up is applied to the receipt-chip numbers (Task 4) where the number stands alone. Keeping the hero headline as static formatted text avoids interleaving `motion` counters inside a translated sentence.

- [ ] **Step 4: Run the test, verify it passes**

Run: `cd frontend && npm test -- VerdictHero`
Expected: PASS (2 tests).

- [ ] **Step 5: Typecheck, lint, commit**

```bash
cd frontend && npx tsc --noEmit && npm run lint
git add frontend/app/dashboard/analytics/VerdictHero.tsx frontend/__tests__/VerdictHero.test.tsx
git commit -m "feat(analytics): VerdictHero band (ribbon + dollar headline + equity sparkline)"
```

---

### Task 4: ReceiptChips component

**Files:**
- Create: `frontend/app/dashboard/analytics/ReceiptChips.tsx`
- Test: `frontend/__tests__/ReceiptChips.test.tsx`

**Interfaces:**
- Consumes: `VerdictCandidate[]` (the `chips` from Task 1) + `labelFor` + `fmt` + `t` + an `onDrill(dim)` callback.
- Produces:
  ```ts
  export interface ReceiptChipsProps {
    chips: VerdictCandidate[];
    labelFor: (dim: VerdictDim, raw: string) => string;
    fmt: (n: number) => string;
    t: (k: string, p?: Record<string, string | number>) => string;
    onDrill: (dim: VerdictDim) => void; // parent maps dim → tab (Task 6)
  }
  export default function ReceiptChips(props: ReceiptChipsProps): JSX.Element | null;
  ```

- [ ] **Step 1: Write the failing test**

```tsx
// frontend/__tests__/ReceiptChips.test.tsx
import { render, screen, fireEvent } from "@testing-library/react";
import ReceiptChips from "@/app/dashboard/analytics/ReceiptChips";
import type { VerdictCandidate } from "@/lib/verdict";

const chips: VerdictCandidate[] = [
  { dim: "emotion", best: { label: "calm", pnl: 8400, winRate: 70, count: 24 },
    worst: { label: "frustrated", pnl: -2100, winRate: 30, count: 6 }, impact: 10500 },
  { dim: "setup", best: { label: "OB + FVG", pnl: 6200, winRate: 72, count: 18 }, worst: null, impact: 6200 },
];

it("renders a chip per candidate and fires onDrill with the dim", () => {
  const onDrill = jest.fn();
  render(<ReceiptChips chips={chips} labelFor={(_d, r) => r} fmt={(n) => `${n}`}
    t={(k) => k} onDrill={onDrill} />);
  fireEvent.click(screen.getAllByText("analytics.verdict.drill")[0]);
  expect(onDrill).toHaveBeenCalledWith("emotion");
});
```

- [ ] **Step 2: Run the test, verify it fails**

Run: `cd frontend && npm test -- ReceiptChips`
Expected: FAIL — module not found.

- [ ] **Step 3: Implement `ReceiptChips.tsx`** (uses the existing `NumberTicker` count-up from `components/landing/NumberTicker.tsx`; if its API differs, render plain `fmt(pnl)`)

```tsx
// frontend/app/dashboard/analytics/ReceiptChips.tsx
"use client";
import { Card } from "@/components/ui/card";
import type { VerdictCandidate, VerdictDim } from "@/lib/verdict";

const CHIP_TITLE: Record<VerdictDim, string> = {
  emotion: "analytics.verdict.chipEmotion", rule: "analytics.verdict.chipRule",
  session: "analytics.verdict.chipSession", setup: "analytics.verdict.chipSetup",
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
```

- [ ] **Step 4: Run the test, verify it passes**

Run: `cd frontend && npm test -- ReceiptChips`
Expected: PASS.

- [ ] **Step 5: Typecheck, lint, commit**

```bash
cd frontend && npx tsc --noEmit && npm run lint
git add frontend/app/dashboard/analytics/ReceiptChips.tsx frontend/__tests__/ReceiptChips.test.tsx
git commit -m "feat(analytics): ReceiptChips with drill-down callbacks"
```

---

### Task 5: URL-synced tab state + Suspense boundary

**Files:**
- Modify: `frontend/app/dashboard/analytics/AnalyticsContent.tsx` (tab state at `:1083`, default export at `:2308-2313`, imports)

**Interfaces:**
- Produces: `tab` / `setTab` now read from and write to `?tab=`. `setTab(next: Tab)` updates state AND URL. Existing `Tab` union (`AnalyticsContent.tsx:41`) is reused; add `TAB_VALUES` array for validation.

- [ ] **Step 1: Add imports + a validated tab list** (top of `AnalyticsContent.tsx`, near the `Tab` type at line 41)

```ts
import { useRouter, usePathname, useSearchParams } from "next/navigation";
import { Suspense } from "react";
// after the `type Tab = ...` line:
const TAB_VALUES: Tab[] = ["overview","confluences","missed","streaks","time","discipline","combo","ai","ai-diary","ai-mentor"];
```

- [ ] **Step 2: Replace the local tab `useState` (line 1083) with URL-synced state**

```ts
// was: const [tab, setTab] = useState<Tab>("overview");
const router = useRouter();
const pathname = usePathname();
const searchParams = useSearchParams();
const urlTab = searchParams.get("tab") as Tab | null;
const [tab, setTabState] = useState<Tab>(() => (urlTab && TAB_VALUES.includes(urlTab) ? urlTab : "overview"));
const setTab = useCallback((next: Tab) => {
  setTabState(next);
  const params = new URLSearchParams(Array.from(searchParams.entries()));
  params.set("tab", next);
  router.replace(`${pathname}?${params.toString()}`, { scroll: false });
}, [router, pathname, searchParams]);
```

> Note: this coexists with `useDateAccountFilter()` (line 1084), which manages its own `from`/`to`/`account` params — `setTab` preserves them by cloning existing `searchParams` before setting `tab`.

- [ ] **Step 3: Add a `Suspense` boundary in the default export** (`useSearchParams` requires one)

```tsx
// AnalyticsContent.tsx default export (currently lines 2308-2313)
export default function AnalyticsPage() {
  return (
    <Suspense fallback={null}>
      <PlanGate requiredPlan="pro">
        <AnalyticsPageContent />
      </PlanGate>
    </Suspense>
  );
}
```

- [ ] **Step 4: Verify build + manual round-trip**

Run: `cd frontend && npx tsc --noEmit && npm run build`
Expected: build succeeds. Then `npm run dev`, open `/dashboard/analytics?tab=discipline` → Discipline tab is active on load; clicking another tab updates the URL; browser back returns to Discipline.

- [ ] **Step 5: Commit**

```bash
git add frontend/app/dashboard/analytics/AnalyticsContent.tsx
git commit -m "feat(analytics): deep-linkable ?tab= state via useSearchParams + Suspense"
```

---

### Task 6: Mount the verdict band + wire deep-links + feature flag

**Files:**
- Modify: `frontend/app/dashboard/analytics/AnalyticsContent.tsx` (imports; render above `<Tabs>` ~line 1180; `labelFor` helper reusing existing emotion/session translations)
- Modify: `frontend/.env.example` and `frontend/.env.local`

**Interfaces:**
- Consumes: `computeVerdict` (Task 1), `VerdictHero` (Task 3), `ReceiptChips` (Task 4), `setTab` (Task 5).

- [ ] **Step 1: Add the flag to env files**

```
# frontend/.env.example  and  frontend/.env.local
NEXT_PUBLIC_VERDICT_HERO=1
```

- [ ] **Step 2: Import the engine + components and compute the verdict** (inside `AnalyticsPageContent`, near the other memos ~line 1126)

```ts
import { computeVerdict, type VerdictDim } from "@/lib/verdict";
import VerdictHero from "./VerdictHero";
import ReceiptChips from "./ReceiptChips";

const verdict = useMemo(() => computeVerdict(a), [a]);
const verdictOn = process.env.NEXT_PUBLIC_VERDICT_HERO !== "0";

// dim → Tab for the "Разобрать →" deep-link
const dimToTab: Record<VerdictDim, Tab> = { emotion: "discipline", rule: "discipline", session: "discipline", setup: "confluences" };

// Reuse whatever emotion/session label translation the Discipline tab already uses.
// (Search this file for how `by_emotion`/`by_session` rows render their label — call the same
//  translator here. Rule/setup labels are user strings → pass through.)
const labelFor = useCallback((dim: VerdictDim, raw: string): string => {
  if (dim === "emotion") return t(`emotions.${raw}`, undefined) || raw; // adjust key to the existing emotion i18n namespace
  if (dim === "session") return t(`sessions.${raw}`, undefined) || raw;  // adjust key to the existing session i18n namespace
  return raw;
}, [t]);
```

> **Execution note:** confirm the real emotion/session i18n key namespace by finding the Discipline tab's `by_emotion` render; substitute the correct keys in `labelFor`. Do not invent keys — reuse the existing ones so the labels match the rest of the page.

- [ ] **Step 3: Render the band above the tab bar** (immediately before the `<Tabs ...>` / `<TabsList>` block ~line 1180)

```tsx
{verdictOn && !isMentorView && (
  <>
    <VerdictHero hero={verdict.hero} totalTrades={a?.total_trades ?? 0}
      equityCurve={a?.equity_curve ?? null} labelFor={labelFor} fmt={fmt} t={t} />
    <ReceiptChips chips={verdict.chips} labelFor={labelFor} fmt={fmt} t={t}
      onDrill={(dim) => setTab(dimToTab[dim])} />
  </>
)}
```

- [ ] **Step 4: Manual verification against the demo (pro) + a low-trade account**

Run backend + `npm run dev`; log in as the demo user (`demo@dnevnik.trade`, pro) → the hero shows a real dollar verdict from the 44 trades; clicking a chip's "Разобрать →" switches to the proving tab and updates `?tab=`. Then view an account with < 5 tagged trades → the "not enough trades" state shows, no shaky claim.

- [ ] **Step 5: Full suite + commit**

```bash
cd frontend && npm test && npx tsc --noEmit && npm run lint
git add frontend/app/dashboard/analytics/AnalyticsContent.tsx frontend/.env.example frontend/.env.local
git commit -m "feat(analytics): mount verdict band above tabs with deep-link drill-down (flagged)"
```

---

### Task 7: Phase 1 verification pass

- [ ] **Step 1:** `cd frontend && npm test && npx tsc --noEmit && npm run lint && npm run build` — all green.
- [ ] **Step 2:** Manual matrix: demo user (hero visible), a pro account with rich data (correct hero dim + 3 chips), a pro account with < 5 trades (empty state), mentor view (hero hidden, no regressions), `?tab=missed` deep-link lands correctly, browser back/forward works.
- [ ] **Step 3:** Set `NEXT_PUBLIC_VERDICT_HERO=0`, reload → band disappears, page behaves exactly as before. Restore to `1`.
- [ ] **Step 4:** Commit any fixes. Phase 1 done — shippable to pro + demo behind the flag.

---

# PHASE 2 — PlanGate inversion + dollar-anchored CTA

Delivers: cold **free** visitors see the Verdict band + Overview for free; **every other tab** is gated behind a CTA labeled with the user's own biggest leak. The verdict is the free hook; the depth is the paid product.

### Task 8: Invert the gate — Overview + Verdict band free, every other tab paid

**Files:**
- Modify: `frontend/app/dashboard/analytics/AnalyticsContent.tsx` (default export `:2308`; all `TabsTrigger`s `:1183-1192`; all non-overview `TabsContent` blocks — confluences/missed/streaks/time/discipline/combo `~:1210-1832` and ai/ai-diary/ai-mentor `:1833-1845`)

**Interfaces:**
- Consumes: `useMySubscription()` to derive `isPro`; `isMentorView`.
- Produces: `isPro` boolean + a `gate(node)` helper in `AnalyticsPageContent`; every non-overview tab gated; the Verdict band (Task 6) stays ungated above the tabs.

- [ ] **Step 1: Remove the page-level `PlanGate` wrapper** (keep the Suspense from Task 5)

```tsx
export default function AnalyticsPage() {
  return (
    <Suspense fallback={null}>
      <AnalyticsPageContent />
    </Suspense>
  );
}
```

- [ ] **Step 2: Derive access + a gate helper inside `AnalyticsPageContent`** (near line 1080)

```ts
import { useMySubscription } from "@/lib/queries"; // if not already imported
import UpsellCard from "./UpsellCard";
const { data: sub } = useMySubscription();
const isPro = ["pro", "gold", "max"].includes(sub?.plan ?? "free") || isMentorView;
// Show real content to pro/mentor; show the leak-anchored upsell to free users.
const gate = (node: React.ReactNode) => (isPro ? node : <UpsellCard leakText={leakText} onUpgrade={goUpgrade} t={t} />);
```

> `leakText` and `goUpgrade` come from Task 9 Step 4 — implement them first (or land Task 9 before this step's manual check).

- [ ] **Step 3: Wrap the CHILDREN of every NON-overview `<TabsContent>` in `gate(...)`.** Leave `value="overview"` untouched (free). The base-ui Tabs only mounts the active panel, so wrapping each keeps the tab BAR visible while the content area shows the upsell for the active locked tab. Example for confluences:

```tsx
<TabsContent value="confluences">{gate(<>{/* existing confluences content, unchanged */}</>)}</TabsContent>
```

Apply the identical `gate(<>…</>)` wrap to: `missed`, `streaks`, `time`, `discipline`, `combo`, `ai`, `ai-diary`, `ai-mentor`. For the AI tabs the wrapped child is the existing component, e.g. `<TabsContent value="ai">{gate(<AIAnalysisTab accountId={accountId} />)}</TabsContent>`.

- [ ] **Step 3b: Add a PRO badge to every PAID `TabsTrigger` for free users** so the lock is legible in the bar. For each non-overview trigger, append `{!isPro && <Badge variant="secondary" className="ml-1 text-violet-300">PRO</Badge>}` (Badge already imported at line 31). Overview gets no badge.

- [ ] **Step 4: Verify the state matrix manually** (backend + `npm run dev`):
  - **Free** user with data → sees the Verdict band + chips (free) + the Overview tab; every other tab shows the upsell card and a PRO badge; clicking a chip's "Разобрать →" jumps to the (locked) proving tab and shows the upsell. No blur over the whole page.
  - **Pro** user → sees the Verdict band + every tab live.
  - **Demo** (pro) → unchanged from Phase 1 (full access).
  - **Mentor view** → AI tabs still hidden (triggers guarded by `!isMentorView`), student's deterministic tabs render live (mentor counts as `isPro`).

- [ ] **Step 5: Typecheck, lint, commit**

```bash
cd frontend && npx tsc --noEmit && npm run lint
git add frontend/app/dashboard/analytics/AnalyticsContent.tsx
git commit -m "feat(analytics): invert gate — Overview + Verdict free, all other tabs paid"
```

---

### Task 9: Dollar-anchored upsell card (all paid tabs)

**Files:**
- Create: `frontend/app/dashboard/analytics/UpsellCard.tsx`
- Modify: `frontend/lib/i18n.ts` (`analytics.upsell.*`, RU+EN)
- Modify: `frontend/app/dashboard/analytics/AnalyticsContent.tsx` (compute `leakText`, `goUpgrade`)
- Test: `frontend/__tests__/UpsellCard.test.tsx`

**Interfaces:**
- Consumes: `leakText: string | null` (the user's biggest negative-dollar leak, pre-formatted), `onUpgrade: () => void`, `t`.
- Produces: `export default function UpsellCard(props: UpsellCardProps): JSX.Element`. This ONE card is shown in every paid tab (Setups/Missed/Discipline/Combo/AI) for free users — copy is generic, not AI-specific.

- [ ] **Step 1: Add i18n keys** (RU+EN)

```ts
// RU
"analytics.upsell.titleLeak": "Открыть полный анализ — вернуть {leak}/мес",
"analytics.upsell.title": "Открыть полный анализ",
"analytics.upsell.body": "Вердикт называет ЧТО. Разборы — сетапы, промахи, дисциплина и ИИ — объясняют ПОЧЕМУ, по твоим сделкам.",
"analytics.upsell.cta": "Открыть Pro",
// EN
"analytics.upsell.titleLeak": "Unlock full analysis — win back {leak}/mo",
"analytics.upsell.title": "Unlock full analysis",
"analytics.upsell.body": "The verdict names WHAT. The breakdowns — setups, misses, discipline and AI — explain WHY, from your own trades.",
"analytics.upsell.cta": "Get Pro",
```

- [ ] **Step 2: Write the failing test**

```tsx
// frontend/__tests__/UpsellCard.test.tsx
import { render, screen, fireEvent } from "@testing-library/react";
import UpsellCard from "@/app/dashboard/analytics/UpsellCard";

it("shows the leak-anchored title and fires onUpgrade", () => {
  const onUpgrade = jest.fn();
  render(<UpsellCard leakText="-$3,100" onUpgrade={onUpgrade}
    t={(k, p) => (k === "analytics.upsell.titleLeak" ? `win back ${p!.leak}/mo` : k)} />);
  expect(screen.getByText("win back -$3,100/mo")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button"));
  expect(onUpgrade).toHaveBeenCalled();
});
```

- [ ] **Step 3: Implement `UpsellCard.tsx`**

```tsx
// frontend/app/dashboard/analytics/UpsellCard.tsx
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
```

- [ ] **Step 4: Compute `leakText` + `goUpgrade` in `AnalyticsContent.tsx`**

```ts
// leakText = the most negative driving number across the verdict chips, formatted; null if none negative
const leakText = useMemo(() => {
  const negs = verdict.chips.map((c) => (c.worst && c.worst.pnl < 0 ? c.worst.pnl : c.best.pnl)).filter((n) => n < 0);
  return negs.length ? fmt(Math.min(...negs)) : null;
}, [verdict, fmt]);
const goUpgrade = useCallback(() => router.push("/dashboard/billing"), [router]);
```

- [ ] **Step 5: Run tests, typecheck, lint, commit**

```bash
cd frontend && npm test -- UpsellCard && npx tsc --noEmit && npm run lint
git add frontend/app/dashboard/analytics/UpsellCard.tsx frontend/app/dashboard/analytics/AnalyticsContent.tsx frontend/lib/i18n.ts frontend/__tests__/UpsellCard.test.tsx
git commit -m "feat(analytics): dollar-anchored upsell card for free users (all paid tabs)"
```

---

### Task 10: Phase 2 verification pass

- [ ] **Step 1:** `cd frontend && npm test && npx tsc --noEmit && npm run lint && npm run build` — all green.
- [ ] **Step 2:** Manual matrix (free / pro / demo / mentor) from Task 8 Step 4 + confirm the upsell title shows the free user's own leak and the CTA routes to billing.
- [ ] **Step 3:** Commit fixes. Phase 2 done — cold free visitors now get the full hook.

---

# PHASE 3 — Tab bar as products + leads strip

Delivers: the flat tab bar reads as 8 named products (icons + live count badges + tooltips), AI tabs move to the front and stop being clipped, and a "leads" strip previews the other engines without a chart wall.

### Task 11: Icons + live count badges on every tab

**Files:**
- Modify: `frontend/app/dashboard/analytics/AnalyticsContent.tsx` (`TabsList` block `:1183-1192`; imports)

- [ ] **Step 1: Import icons for the 5 bare tabs**

```ts
import { LayoutDashboard, Layers, Target, ShieldCheck, SlidersHorizontal } from "lucide-react";
```

- [ ] **Step 2: Compute badge counts near the memos** (reuse already-computed data)

```ts
const aplusCount = useMemo(() => (a?.trade_grades ?? []).filter((g) => g.grade === "A+").length, [a]);
const missedCount = a?.missed_stats?.total_missed ?? 0;
```

- [ ] **Step 3: Add icon + `Badge` children to each `TabsTrigger`** (Badge already imported at line 31)

```tsx
<TabsTrigger value="overview" className="gap-1.5"><LayoutDashboard size={14} />{t("analytics.overview")}</TabsTrigger>
<TabsTrigger value="confluences" className="gap-1.5"><Layers size={14} />{t("analytics.confluences")}
  {aplusCount > 0 && <Badge variant="secondary" className="ml-1">{aplusCount} A+</Badge>}</TabsTrigger>
<TabsTrigger value="missed" className="gap-1.5"><Target size={14} />{t("analytics.missed")}
  {missedCount > 0 && <Badge variant="secondary" className="ml-1">{missedCount}</Badge>}</TabsTrigger>
<TabsTrigger value="discipline" className="gap-1.5"><ShieldCheck size={14} />{t("analytics.discipline")}</TabsTrigger>
<TabsTrigger value="combo" className="gap-1.5"><SlidersHorizontal size={14} />{t("analytics.combo")}</TabsTrigger>
```

- [ ] **Step 4:** `npx tsc --noEmit && npm run lint`; `npm run dev` → tabs show icons; Setups shows its A+ count, Missed its count; badges hidden at 0.
- [ ] **Step 5: Commit**

```bash
git add frontend/app/dashboard/analytics/AnalyticsContent.tsx
git commit -m "feat(analytics): tab icons + live count badges"
```

---

### Task 12: AI-to-front + PRO badge + mobile scroll polish

**Files:**
- Modify: `frontend/app/dashboard/analytics/AnalyticsContent.tsx` (`TabsList` block)
- Modify: `frontend/app/globals.css` (`.tabs-scrollbar` ~line 126)

- [ ] **Step 1: Move the 3 AI `TabsTrigger`s to the front of `TabsList`** (before Overview), keeping the `{!isMentorView && ...}` guard and the Sparkles/BookOpen/MessageCircle icons. The PRO badge for free users is already added to every paid trigger by Task 8 Step 3b — do NOT add it again here; just reorder:

```tsx
{!isMentorView && <TabsTrigger value="ai" className="gap-1.5"><Sparkles size={14} />{t("analytics.ai")}{!isPro && <Badge variant="secondary" className="ml-1 text-violet-300">PRO</Badge>}</TabsTrigger>}
{!isMentorView && <TabsTrigger value="ai-diary" className="gap-1.5"><BookOpen size={14} />{t("analytics.aiDiary")}{!isPro && <Badge variant="secondary" className="ml-1 text-violet-300">PRO</Badge>}</TabsTrigger>}
{!isMentorView && <TabsTrigger value="ai-mentor" className="gap-1.5"><MessageCircle size={14} />{t("analytics.aiMentor")}{!isPro && <Badge variant="secondary" className="ml-1 text-violet-300">PRO</Badge>}</TabsTrigger>}
```

> These are the SAME triggers Task 8 Step 3b already gave a PRO badge — moving them here is a cut/paste of the existing (already-badged) JSX to the front of the list, not a re-add.

- [ ] **Step 2: Add a right-edge fade + scroll-snap to `.tabs-scrollbar`** so the strip visibly continues

```css
/* frontend/app/globals.css — extend the existing .tabs-scrollbar rule */
.tabs-scrollbar { scroll-snap-type: x proximity; -webkit-mask-image: linear-gradient(to right, #000 92%, transparent); mask-image: linear-gradient(to right, #000 92%, transparent); }
.tabs-scrollbar > * { scroll-snap-align: start; }
```

- [ ] **Step 3:** `npm run dev`, narrow the viewport → AI tabs are now first/visible, a fade signals more tabs to the right, PRO badge shows for free users.
- [ ] **Step 4: Commit**

```bash
git add frontend/app/dashboard/analytics/AnalyticsContent.tsx frontend/app/globals.css
git commit -m "feat(analytics): AI tabs to front + PRO badge + scroll fade/snap"
```

---

### Task 13: Tab tooltips + per-tab intro lines

**Files:**
- Modify: `frontend/lib/i18n.ts` (`analytics.tip.*` + `analytics.intro.*`, RU+EN)
- Modify: `frontend/app/dashboard/analytics/AnalyticsContent.tsx` (wrap triggers in `Tooltip`; add a muted intro `<p>` at the top of Overview/Setups/Missed/Discipline `TabsContent`, mirroring the existing `comboHint` pattern)

- [ ] **Step 1: Add tooltip + intro strings** (RU+EN) — one line each naming the payoff, e.g. `analytics.tip.confluences` = "Авто-оценка твоих комбинаций сетапов A+→C" / "Auto-grades your setup combos A+→C". Add all 8 tips + 4 intros to both languages.
- [ ] **Step 2: Wrap each `TabsTrigger` in `Tooltip`/`TooltipTrigger`/`TooltipContent`** (primitives already available). Keep the `asChild` pattern so the trigger stays a tab.
- [ ] **Step 3: Add a muted intro `<p className="text-sm text-muted-foreground mb-3">{t("analytics.intro.confluences")}</p>`** at the top of the Overview/Setups/Missed/Discipline panels (Combo/AI already have subtitle lines).
- [ ] **Step 4:** `npm test -- i18n && npx tsc --noEmit && npm run lint`; `npm run dev` → hover a tab shows its payoff; each panel opens with a one-line framing.
- [ ] **Step 5: Commit**

```bash
git add frontend/lib/i18n.ts frontend/app/dashboard/analytics/AnalyticsContent.tsx
git commit -m "feat(analytics): per-tab tooltips + intro lines"
```

---

### Task 14: "Leads" strip (static-SVG previews)

**Files:**
- Create: `frontend/app/dashboard/analytics/LeadsStrip.tsx`
- Modify: `frontend/lib/i18n.ts` (`analytics.leads.*`, RU+EN)
- Modify: `frontend/app/dashboard/analytics/AnalyticsContent.tsx` (render under the receipt chips)
- Test: `frontend/__tests__/LeadsStrip.test.tsx`

**Interfaces:**
- Consumes: the `Analytics` payload (top finding per engine — reuse already-computed fields; NO new fetch, NO live recharts — static SVG sparklines only) + `onOpen(tab: Tab)`.
- Produces: `export default function LeadsStrip(props): JSX.Element | null`.

- [ ] **Step 1: Write the failing test** — assert one lead card per engine with data renders and clicking it calls `onOpen` with the right tab value.
- [ ] **Step 2: Run it, verify it fails.**
- [ ] **Step 3: Implement `LeadsStrip.tsx`** — a horizontally scrollable row of `Card`s, each = engine icon + `t("analytics.leads.<key>")` + one real headline value (e.g. best day-of-week win rate from `time_stats.by_day`, top instrument from `by_symbol`) + a tiny static `<svg>` polyline (reuse the `Sparkline` approach from `VerdictHero`, extracted to a shared helper if convenient). Each card `onClick={() => onOpen(tab)}`.
- [ ] **Step 4: Wire it under `ReceiptChips`** in `AnalyticsContent.tsx`, guarded by `verdictOn && !isMentorView`.
- [ ] **Step 5:** Run tests, typecheck, lint; `npm run dev` → the strip previews other engines and clicking a card jumps to that tab (`?tab=` updates).
- [ ] **Step 6: Commit**

```bash
git add frontend/app/dashboard/analytics/LeadsStrip.tsx frontend/lib/i18n.ts frontend/app/dashboard/analytics/AnalyticsContent.tsx frontend/__tests__/LeadsStrip.test.tsx
git commit -m "feat(analytics): leads strip previewing other engines (static SVG)"
```

---

### Task 15: Phase 3 + full-feature verification

- [ ] **Step 1:** `cd frontend && npm test && npx tsc --noEmit && npm run lint && npm run build` — all green.
- [ ] **Step 2:** Full manual matrix in RU **and** EN: demo, free-with-data, pro-with-data, low-trade, mentor. Check: hero + chips + leads render; tab icons/badges/tooltips; AI-to-front + PRO badge + scroll fade; deep-links + browser back; upsell CTA shows the leak and routes to billing.
- [ ] **Step 3:** Mobile viewport pass (tab overflow, hero wrap, chips stack).
- [ ] **Step 4:** Toggle `NEXT_PUBLIC_VERDICT_HERO=0` → hero/chips/leads gone, tabs/gating still correct.
- [ ] **Step 5:** Commit fixes. Feature complete.

---

## Self-Review (author checklist — completed)

- **Spec coverage:** Phase 1 (verdict engine T1, copy T2, hero T3, chips T4, URL tabs T5, mount+deep-link T6), Phase 2 (gate inversion T8, dollar CTA T9), Phase 3 (badges T11, AI-to-front T12, tooltips/intros T13, leads strip T14) — every north-star pillar maps to a task. Ghost empty-state and the "what changed this week" retention line are **explicitly out of scope** (north-star Phase 4) and noted here as deferred.
- **Placeholder scan:** the pure engine and its tests, the two hero/chip components, the URL-tab edit, the gate inversion, and the upsell card carry full verbatim code. Tasks 13 & 14 give exact files/interfaces/steps but summarize repetitive i18n string bodies and the leads-card JSX at a slightly higher altitude — the executing agent writes the mirrored RU/EN strings and reuses the `Sparkline`/`Card` patterns already shown verbatim in Tasks 3–4. Two integration points require a one-line in-repo confirmation before coding: (a) the exact emotion/session i18n namespace for `labelFor` (Task 6 Step 2), and (b) that `useMySubscription` returns `{ plan }` as assumed (Task 8 Step 2) — both flagged inline.
- **Type consistency:** `computeVerdict` → `{ hero, chips }` of `VerdictCandidate` is consumed unchanged by `VerdictHero` (`hero`) and `ReceiptChips` (`chips`); `VerdictDim` drives `dimToTab`, `labelFor`, and `onDrill`; `Tab`/`TAB_VALUES`/`setTab` are consistent across Tasks 5, 6, 11–14.
