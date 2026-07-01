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
