import React from "react";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import api from "@/lib/api";
import { useEconomicEvents } from "@/lib/queries";
import type { EconomicEvent } from "@/lib/types";

jest.mock("@/lib/api", () => ({
  __esModule: true,
  default: { get: jest.fn() },
}));

const mockedGet = api.get as jest.Mock;

const SAMPLE: EconomicEvent[] = [{
  id: 1, title: "RBA Gov Bullock Speaks", currency: "AUD", impact: "medium",
  event_time_utc: "2026-06-28T12:15:00Z", actual: null, forecast: null, previous: null,
}];

const PARAMS = { from: "2026-06-15T00:00:00Z", to: "2026-07-05T00:00:00Z" };

function makeWrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return function Wrapper({ children }: { children: React.ReactNode }) {
    return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
  };
}

beforeEach(() => {
  mockedGet.mockReset();
  mockedGet.mockResolvedValue({ data: SAMPLE });
});

describe("useEconomicEvents — empty SSR seed must not blank the page", () => {
  // Regression: prod's public /calendar SSR fetch loops back through the CDN and
  // returns [] — passing that [] straight into `initialData` (with staleTime) used
  // to mark the query fresh, so the client never refetched and the page stayed
  // blank while the dashboard (no seed) worked.
  it("fetches client-side when the SSR seed is an empty array", async () => {
    const { result } = renderHook(() => useEconomicEvents(PARAMS, []), { wrapper: makeWrapper() });
    await waitFor(() => expect(result.current.data).toEqual(SAMPLE));
    expect(mockedGet).toHaveBeenCalledTimes(1);
  });

  it("keeps a non-empty SSR seed and does NOT refetch on mount (SEO/first paint)", async () => {
    const { result } = renderHook(() => useEconomicEvents(PARAMS, SAMPLE), { wrapper: makeWrapper() });
    expect(result.current.data).toEqual(SAMPLE);
    await Promise.resolve(); // flush microtasks — a mount refetch would land here
    expect(mockedGet).not.toHaveBeenCalled();
  });

  it("fetches client-side when no seed is provided (dashboard path)", async () => {
    const { result } = renderHook(() => useEconomicEvents(PARAMS, undefined), { wrapper: makeWrapper() });
    await waitFor(() => expect(result.current.data).toEqual(SAMPLE));
    expect(mockedGet).toHaveBeenCalledTimes(1);
  });
});
