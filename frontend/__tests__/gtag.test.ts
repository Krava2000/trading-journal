import { pageview } from "@/lib/gtag";

describe("pageview", () => {
  afterEach(() => {
    delete (window as unknown as { gtag?: unknown }).gtag;
  });

  it("sends a page_view event with the url to window.gtag", () => {
    const gtag = jest.fn();
    (window as unknown as { gtag: unknown }).gtag = gtag;

    pageview("/dashboard?tab=overview");

    expect(gtag).toHaveBeenCalledWith(
      "event",
      "page_view",
      expect.objectContaining({ page_path: "/dashboard?tab=overview" }),
    );
  });

  it("does not throw when window.gtag is absent", () => {
    expect(() => pageview("/anything")).not.toThrow();
  });
});
