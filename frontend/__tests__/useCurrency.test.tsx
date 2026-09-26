import React from "react";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import api from "@/lib/api";
import { useCurrency } from "@/lib/useCurrency";
import { useAuthStore } from "@/store/auth";

jest.mock("@/lib/api", () => ({
  __esModule: true,
  default: { get: jest.fn() },
}));

const mockedGet = api.get as jest.Mock;
const RATES = { USD: 1, EUR: 0.9, GBP: 0.8, CNY: 7.2 };
const USER = {
  id: 1, email: "t@t.t", username: "trader", is_verified: true, is_admin: false,
  base_currency: "CNY", has_viewed_tutorial: true,
};

function makeWrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return function Wrapper({ children }: { children: React.ReactNode }) {
    return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
  };
}

beforeEach(() => {
  mockedGet.mockReset();
  mockedGet.mockResolvedValue({ data: RATES });
  useAuthStore.setState({ user: USER });
});

describe("useCurrency with the yuan", () => {
  it("shows yuan with ¥ and converts into it", async () => {
    const { result } = renderHook(() => useCurrency(), { wrapper: makeWrapper() });
    await waitFor(() => expect(result.current.rates).toEqual(RATES));
    expect(result.current.symbol).toBe("¥");
    expect(result.current.convert(10, "USD")).toBeCloseTo(72);
    expect(result.current.convert(72, "CNY")).toBe(72);        // already the display currency
    expect(result.current.convert(9, "EUR")).toBeCloseTo(72);  // EUR → USD → CNY
    expect(result.current.convert(10, "USDT")).toBeCloseTo(72); // stablecoin converts as USD
    expect(result.current.format(-72, "CNY")).toBe("-¥72.00");
  });

  it("converts a yuan amount into another display currency", async () => {
    useAuthStore.setState({ user: { ...USER, base_currency: "EUR" } });
    const { result } = renderHook(() => useCurrency(), { wrapper: makeWrapper() });
    await waitFor(() => expect(result.current.rates).toEqual(RATES));
    expect(result.current.symbol).toBe("€");
    expect(result.current.convert(72, "CNY")).toBeCloseTo(9);
  });
});
