// frontend/__tests__/UpsellCard.test.tsx
import { render, screen, fireEvent } from "@testing-library/react";
import UpsellCard from "@/app/dashboard/analytics/UpsellCard";

it("renders the per-tab title/body for the active tab and fires onUpgrade", () => {
  const onUpgrade = jest.fn();
  // mock t echoes the key so we can assert the per-tab keys are used
  render(<UpsellCard tab="missed" onUpgrade={onUpgrade} t={(k) => k} />);
  expect(screen.getByText("analytics.upsell.missed.title")).toBeInTheDocument();
  expect(screen.getByText("analytics.upsell.missed.body")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button"));
  expect(onUpgrade).toHaveBeenCalled();
});
