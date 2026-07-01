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
