import { render, screen, fireEvent } from "@testing-library/react";
import LeadsStrip, { type Lead } from "@/app/dashboard/analytics/LeadsStrip";
import { Layers, Target } from "lucide-react";

const leads: Lead[] = [
  { tab: "confluences", Icon: Layers, title: "Setups", value: "3 A+" },
  { tab: "missed", Icon: Target, title: "Missed", value: "12" },
];

it("renders a card per lead and fires onOpen with the tab", () => {
  const onOpen = jest.fn();
  render(<LeadsStrip header="Explore" leads={leads} onOpen={onOpen} />);
  expect(screen.getByText("Setups")).toBeInTheDocument();
  fireEvent.click(screen.getByText("Setups"));
  expect(onOpen).toHaveBeenCalledWith("confluences");
});

it("renders nothing when there are no leads", () => {
  const { container } = render(<LeadsStrip header="Explore" leads={[]} onOpen={() => {}} />);
  expect(container).toBeEmptyDOMElement();
});
