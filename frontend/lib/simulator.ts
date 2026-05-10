import { useQuery } from "@tanstack/react-query";
import api from "./api";
import {
  CandlesResponse,
  ReplayResolveResult,
  SimulatorInstrument,
  SimulatorTimeframe,
} from "./types";

// Simulator/Replay data is global to all users (same Dukascopy cache),
// so we don't prefix cache keys with student_id like other resources.
export const SIM_KEYS = {
  instruments: () => ["simulator", "instruments"],
  resolve: (symbol: string) => ["simulator", "resolve", symbol],
  candles: (symbol: string, tf: SimulatorTimeframe, from: string, to: string) => [
    "simulator",
    "candles",
    symbol,
    tf,
    from,
    to,
  ],
};

export function useSimulatorInstruments(enabled = true) {
  return useQuery({
    queryKey: SIM_KEYS.instruments(),
    queryFn: () =>
      api.get<SimulatorInstrument[]>("/simulator/instruments").then((r) => r.data),
    staleTime: 1000 * 60 * 60, // hour — list is hard-coded server-side
    enabled,
  });
}

/** Ask the backend whether a given broker-side symbol can be replayed.
 * Frontend uses this to decide whether to render the Replay button at all,
 * so the call short-circuits with `enabled=false` when no symbol is supplied. */
export function useReplayResolve(symbol: string | null | undefined) {
  return useQuery({
    queryKey: SIM_KEYS.resolve(symbol ?? ""),
    queryFn: () =>
      api
        .get<ReplayResolveResult>("/simulator/resolve", { params: { symbol } })
        .then((r) => r.data),
    enabled: !!symbol,
    staleTime: Infinity, // mapping is deterministic and never changes
    retry: false,        // a 403 just means "no Pro" — don't burn retries on it
  });
}

/** ISO-8601 strings keep the cache key human-readable in devtools. The
 * backend tolerates timezone-naive datetimes (treats them as UTC). */
export function useSimulatorCandles(params: {
  symbol: string | null;
  timeframe: SimulatorTimeframe;
  from: string | null;
  to: string | null;
  enabled?: boolean;
}) {
  const { symbol, timeframe, from, to, enabled = true } = params;
  return useQuery({
    queryKey: SIM_KEYS.candles(symbol ?? "", timeframe, from ?? "", to ?? ""),
    queryFn: () =>
      api
        .get<CandlesResponse>("/simulator/candles", {
          params: { symbol, timeframe, from, to },
        })
        .then((r) => r.data),
    enabled: enabled && !!symbol && !!from && !!to,
    staleTime: 1000 * 60 * 5,
  });
}
