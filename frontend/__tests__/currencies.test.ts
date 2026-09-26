import { CURRENCIES, currencyLabel, currencySymbol } from "@/lib/currencies";

describe("currency registry", () => {
  it("offers the yuan next to the existing currencies", () => {
    expect(CURRENCIES.map((c) => c.code)).toEqual(["USD", "EUR", "GBP", "CNY"]);
    expect(currencySymbol("CNY")).toBe("¥");
    expect(currencyLabel("CNY")).toBe("CNY (¥)");
    expect(currencyLabel("USD")).toBe("USD ($)");
  });

  it("never shows a dollar sign for a currency it does not know", () => {
    expect(currencySymbol("CHF")).toBe("CHF ");
    expect(currencySymbol(null)).toBe("$");
    expect(currencySymbol("usd")).toBe("$");
  });
});
