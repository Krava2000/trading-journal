import { render, screen, fireEvent } from "@testing-library/react";

const mockPathname = jest.fn(() => "/dashboard");
jest.mock("next/navigation", () => ({ usePathname: () => mockPathname() }));
jest.mock("next/link", () => {
  const Link = ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>{children}</a>
  );
  Link.displayName = "Link";
  return Link;
});

import BottomNav from "@/components/BottomNav";

test("renders 4 links + More button, marks active tab", () => {
  mockPathname.mockReturnValue("/dashboard/trades");
  render(<BottomNav onMore={() => {}} moreBadge={false} />);
  const links = screen.getAllByRole("link");
  expect(links.map((l) => l.getAttribute("href"))).toEqual([
    "/dashboard", "/dashboard/journal", "/dashboard/trades", "/dashboard/analytics",
  ]);
  expect(links[2].getAttribute("aria-current")).toBe("page");
  expect(links[0].getAttribute("aria-current")).toBeNull();
});

test("More button fires onMore", () => {
  mockPathname.mockReturnValue("/dashboard");
  const onMore = jest.fn();
  render(<BottomNav onMore={onMore} moreBadge={true} />);
  fireEvent.click(screen.getByRole("button"));
  expect(onMore).toHaveBeenCalledTimes(1);
});
