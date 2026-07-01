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
