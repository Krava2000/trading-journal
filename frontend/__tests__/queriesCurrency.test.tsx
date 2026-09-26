import React from "react";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import api from "@/lib/api";
import { useAnalytics, useTrades } from "@/lib/queries";
import { useAuthStore } from "@/store/auth";

jest.mock("@/lib/api", () => ({
  __esModule: true,
  default: { get: jest.fn() },
}));

const mockedGet = api.get as jest.Mock;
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
  mockedGet.mockResolvedValue({ data: { items: [], total: 0, page: 1, pages: 1, pnl_filter_excluded_count: 0 } });
  useAuthStore.setState({ user: USER });
});

describe("money requests carry the display currency", () => {
  it("useAnalytics asks the server for the user's currency", async () => {
    renderHook(() => useAnalytics(), { wrapper: makeWrapper() });
    await waitFor(() => expect(mockedGet).toHaveBeenCalled());
    expect(mockedGet.mock.calls[0][0]).toContain("currency=CNY");
  });

  it("useTrades asks the server for the user's currency", async () => {
    renderHook(() => useTrades({ sortBy: "profit_loss" }), { wrapper: makeWrapper() });
    await waitFor(() => expect(mockedGet).toHaveBeenCalled());
    expect(mockedGet.mock.calls[0][0]).toContain("currency=CNY");
  });

  it("falls back to USD before the user is loaded", async () => {
    useAuthStore.setState({ user: null });
    renderHook(() => useAnalytics(), { wrapper: makeWrapper() });
    await waitFor(() => expect(mockedGet).toHaveBeenCalled());
    expect(mockedGet.mock.calls[0][0]).toContain("currency=USD");
  });
});
