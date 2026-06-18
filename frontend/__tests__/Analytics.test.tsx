import React from "react";
import { render } from "@testing-library/react";

// next/script: render a plain <script> so we can assert on src/children.
jest.mock("next/script", () => ({
  __esModule: true,
  default: (props: Record<string, unknown>) => {
    const { children, strategy, ...rest } = props;
    void strategy;
    return <script {...rest}>{children as React.ReactNode}</script>;
  },
}));

// Route hooks are deterministic for the test.
jest.mock("next/navigation", () => ({
  usePathname: () => "/dashboard",
  useSearchParams: () => new URLSearchParams("tab=overview"),
}));

// GA configured + spy on pageview.
const pageview = jest.fn();
jest.mock("@/lib/gtag", () => ({
  GA_ID: "G-TEST123",
  pageview: (u: string) => pageview(u),
}));

import Analytics from "@/components/Analytics";

describe("Analytics", () => {
  beforeEach(() => pageview.mockClear());

  it("renders the gtag.js loader script with the measurement id", () => {
    const { container } = render(<Analytics />);
    const loader = Array.from(container.querySelectorAll("script")).find((s) =>
      (s.getAttribute("src") || "").includes("googletagmanager.com/gtag/js"),
    );
    expect(loader).toBeTruthy();
    expect(loader!.getAttribute("src")).toContain("G-TEST123");
  });

  it("fires a page_view for the current path+query on mount", () => {
    render(<Analytics />);
    expect(pageview).toHaveBeenCalledWith("/dashboard?tab=overview");
  });
});
