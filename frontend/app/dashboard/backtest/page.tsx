"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowRight, Loader2, Lock, Plus } from "lucide-react";

import BacktestChart from "./_chart";
import {
  ControlsCard,
  CreateAccountDialog,
  EmptyState,
  HistoryCard,
  OpenPositionsCard,
  OrderForm,
  PendingOrdersCard,
  SetupRow,
} from "./_panels";

import PlanGate from "@/components/PlanGate";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useConfirm } from "@/components/ui/confirm-dialog";

import api from "@/lib/api";
import { queryClient } from "@/lib/queryClient";
import { PaginatedTrades, isTradesQueryForAccount, useAccounts, useTrades } from "@/lib/queries";
import { useAuthStore, isDemoUser } from "@/store/auth";
import { useExchangeRates } from "@/lib/useCurrency";
import { useQueryClient } from "@tanstack/react-query";
import {
  BacktestChunkProgress,
  SIM_KEYS,
  TF_ORDER,
  useBacktestCandles,
  useSimulatorInstruments,
} from "@/lib/simulator";
import {
  BacktestSession,
  Drawing,
  Indicator,
  OpenPosition,
  PendingOrder,
  TF_INTERVAL_SEC,
  aggregatePartialBar,
  checkExit,
  checkLimitFill,
  clearSession,
  ClosedTradeMark,
  computePnL,
  loadSession,
  saveSession,
} from "@/lib/backtest";
import type { Candle, CandlesResponse } from "@/lib/types";
import { useT } from "@/lib/useT";
import { notifyError, notifyInfo } from "@/lib/errors";
import { Account, SimulatorTimeframe, Trade } from "@/lib/types";

const DEFAULT_TF: SimulatorTimeframe = "H1";

function todayIso(offsetDays = 0): string {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + offsetDays);
  return d.toISOString().slice(0, 10);
}

function toIsoZ(date: string): string {
  // Treat the bare date as midnight UTC — backend tolerates naive datetimes.
  return `${date}T00:00:00Z`;
}

/** Build the partial bar from a finer cached TF, if any has data covering the
 * partial range. Lives outside the component because it touches the React
 * Query cache directly — keeping it module-scoped makes the function pure
 * (modulo the qc snapshot at call time). */
function computePartialBar(
  candles: ReadonlyArray<Candle>,
  visibleCount: number,
  playhead: number | null,
  timeframe: SimulatorTimeframe,
  symbol: string,
  dataStart: string,
  periodEnd: string,
  qc: ReturnType<typeof useQueryClient>,
): Candle | null {
  if (playhead == null || candles.length === 0) return null;
  const next = candles[visibleCount];
  if (!next) return null;
  if (next.time >= playhead) return null;
  const tfIdx = TF_ORDER.indexOf(timeframe);
  for (let i = 0; i < tfIdx; i++) {
    const finerTf = TF_ORDER[i];
    const cached = qc.getQueryData<CandlesResponse>(
      // Cache key must match what useBacktestCandles uses — fetch window
      // starts at ``dataStart`` (period_start - context_days), not at the
      // raw period_start the user picked.
      SIM_KEYS.backtestCandles(symbol, finerTf, toIsoZ(dataStart), toIsoZ(periodEnd)),
    );
    if (!cached?.candles?.length) continue;
    const ohlc = aggregatePartialBar(cached.candles, next.time, playhead);
    if (ohlc) {
      return {
        time: next.time,
        open: ohlc.open,
        high: ohlc.high,
        low: ohlc.low,
        close: ohlc.close,
        volume: 0,
      };
    }
  }
  return null;
}

function uid(): string {
  return Math.random().toString(36).slice(2, 10);
}

export default function BacktestPage() {
  return (
    <PlanGate requiredPlan="pro">
      <BacktestInner />
    </PlanGate>
  );
}

function BacktestInner() {
  const t = useT();
  // Demo accounts are server-side read-only (check_not_demo on every
  // mutation). We disable the UI affordances upfront so the user doesn't
  // hit 403s mid-action — they can still view chart + history, just no
  // placing/dragging/editing/cancelling trades.
  const isDemo = useAuthStore((s) => isDemoUser(s.user));
  const { data: allAccounts = [], isLoading: accountsLoading } = useAccounts();
  const backtestAccounts = useMemo(
    () => allAccounts.filter((a) => a.is_backtest),
    [allAccounts],
  );

  const [accountId, setAccountId] = useState<number | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  // Live equity reported by the workspace child. Tracked here so the header
  // can sit balance + equity side-by-side. ``null`` when the workspace
  // hasn't reported yet (account switch, before first price loads).
  const [equity, setEquity] = useState<number | null>(null);
  const handleEquityChange = useCallback((next: number | null) => {
    setEquity(next);
  }, []);
  // Latest reset() pointer published by the active workspace. Stored in a
  // ref (not state) because re-rendering on every reset-fn change would
  // be wasteful — the parent only calls it imperatively from a click handler.
  const resetFnRef = useRef<(() => Promise<void>) | null>(null);
  const handleRegisterReset = useCallback((fn: () => Promise<void>) => {
    resetFnRef.current = fn;
  }, []);
  const triggerHeaderReset = useCallback(async () => {
    // Workspace's reset() already shows a confirm dialog and handles the
    // DELETE /accounts/{id}/trades + cache invalidation. Header button just
    // forwards through.
    await resetFnRef.current?.();
  }, []);
  // Derive active account: explicit selection wins, else first backtest account.
  // Done at render time so we don't need an effect to initialize state.
  const activeAccountId = accountId ?? backtestAccounts[0]?.id ?? null;
  // Account switch remounts the workspace (keyed by id) but the parent's
  // ``equity`` state would still hold the previous account's value until
  // the new workspace's first effect-flush. That'd flash a stale number
  // in the header for one frame. Clear *during render* on id change — this
  // is the React-recommended pattern for derived-from-props resets (see
  // "You Might Not Need an Effect"). Sidesteps the set-state-in-effect
  // lint and avoids the extra render an effect would add.
  const lastEquityAccountIdRef = useRef(activeAccountId);
  if (lastEquityAccountIdRef.current !== activeAccountId) {
    lastEquityAccountIdRef.current = activeAccountId;
    setEquity(null);
  }

  if (accountsLoading) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 className="animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (backtestAccounts.length === 0) {
    return (
      <>
        <EmptyState onCreate={() => setCreateOpen(true)} canCreate={!isDemo} />
        <CreateAccountDialog
          open={createOpen}
          onClose={() => setCreateOpen(false)}
          onCreated={(id) => {
            setAccountId(id);
            setCreateOpen(false);
          }}
        />
      </>
    );
  }

  const activeAccount = backtestAccounts.find((a) => a.id === activeAccountId) ?? backtestAccounts[0];

  return (
    <div className="space-y-4 pt-4">
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex items-center gap-2 w-full sm:w-auto">
          <Label className="text-sm text-muted-foreground">
            {t("backtest.account")}
          </Label>
          <Select
            value={String(activeAccount.id)}
            onValueChange={(v) => setAccountId(Number(v))}
          >
            <SelectTrigger className="w-full sm:w-56">
              <SelectValue>
                {(v) => backtestAccounts.find((a) => String(a.id) === v)?.name ?? ""}
              </SelectValue>
            </SelectTrigger>
            <SelectContent>
              {backtestAccounts.map((a) => (
                <SelectItem key={a.id} value={String(a.id)} label={a.name}>
                  {a.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        {!isDemo && (
          <Button variant="outline" size="sm" onClick={() => setCreateOpen(true)}>
            <Plus size={14} className="mr-1" />
            {t("backtest.newAccount")}
          </Button>
        )}
        <div className="ml-auto flex items-center gap-4 text-sm">
          {/* Header-level Reset — convenience duplicate of SetupRow's Reset.
              The user wanted it near Balance/Equity so it's reachable while
              they're focused on the running session, not just before/after
              Start. Hidden for demo (DB mutation, 403s). The underlying
              reset() call shows its own confirm dialog. */}
          {!isDemo && (
            <Button size="sm" variant="outline" onClick={triggerHeaderReset}>
              {t("backtest.reset")}
            </Button>
          )}
          <div>
            <span className="text-muted-foreground">{t("backtest.balance")}: </span>
            <span className="font-semibold tabular-nums">
              {(activeAccount.current_balance ?? activeAccount.initial_balance).toFixed(2)}{" "}
              {activeAccount.currency}
            </span>
          </div>
          {/* Equity = balance + unrealized PnL of open positions, computed
              live by the workspace as the chart advances or SL/TP move.
              Colored green/red relative to balance so the user gets a
              quick "am I in profit on open positions?" read. */}
          <div>
            <span className="text-muted-foreground">{t("backtest.equity")}: </span>
            {(() => {
              const balance = activeAccount.current_balance ?? activeAccount.initial_balance;
              const eq = equity ?? balance;
              // Tolerance: a position at break-even still has tiny non-zero
              // PnL (fx round-trip, contract-size math) — rendering that as
              // green/red is noise. Stay neutral within half a cent.
              const delta = eq - balance;
              const tone = delta > 0.005 ? "text-green-600" : delta < -0.005 ? "text-red-600" : "";
              return (
                <span className={`font-semibold tabular-nums ${tone}`}>
                  {eq.toFixed(2)} {activeAccount.currency}
                </span>
              );
            })()}
          </div>
        </div>
      </div>

      {/* Remount the workspace when switching accounts so internal state
          re-initializes from the new account's localStorage session. */}
      <BacktestWorkspace
        key={activeAccount.id}
        account={activeAccount}
        readOnly={isDemo}
        onEquityChange={handleEquityChange}
        onRegisterReset={handleRegisterReset}
      />

      <CreateAccountDialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={(id) => {
          setAccountId(id);
          setCreateOpen(false);
        }}
      />
    </div>
  );
}


// How much pre-period history we fetch and reveal as context. The backtest
// period is what the user *trades through*; the context is what they see
// leading up to it (trend, levels, structure). 180 days matches a typical
// "6 months of context" mental model that traders use for swing replay.
const CONTEXT_DAYS_BEFORE_START = 180;

function shiftDateBack(dateIso: string, days: number): string {
  // Input/output are bare ISO dates (YYYY-MM-DD). UTC-anchored shift.
  const d = new Date(`${dateIso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() - days);
  return d.toISOString().slice(0, 10);
}

function BacktestWorkspace({ account, readOnly, onEquityChange, onRegisterReset }: {
  account: Account;
  readOnly: boolean;
  // Reports live equity (balance + unrealized PnL of open positions) up to
  // the parent so the header can show it side-by-side with the static
  // balance. Fires on every position/price change. ``null`` means we
  // don't have enough data to compute yet (no price loaded).
  onEquityChange: (equity: number | null) => void;
  // Hands the workspace's ``reset`` function up to the parent so the
  // header-area Reset button can invoke it without lifting all of the
  // workspace's local state (started/openPositions/etc) up too. The
  // parent stashes the latest pointer in a ref and the button calls
  // through that. The reset has its own confirm dialog built-in.
  onRegisterReset: (resetFn: () => Promise<void>) => void;
}) {
  // Demo defaults — auto-start with a 30-day window ending today (covers
  // the seeded ~2-week trade range with margin), playhead at periodEnd so
  // every candle is revealed. Effectively "look at the finished backtest"
  // rather than "step through it".
  // Computed once per workspace mount; if the user (impossibly, for demo)
  // changed periodEnd later, the playhead would still be in the right
  // place because demo periodEnd state never changes (inputs are disabled).
  const t = useT();
  const qc = useQueryClient();
  const confirm = useConfirm();
  const { data: instruments = [] } = useSimulatorInstruments();
  const stored = useMemo(() => loadSession(account.id), [account.id]);

  const [symbol, setSymbol] = useState<string>(stored?.symbol ?? "XAUUSD");
  const [timeframe, setTimeframe] = useState<SimulatorTimeframe>(stored?.timeframe ?? DEFAULT_TF);
  // Demo default of -60 days comfortably covers the seeded backtest trades
  // (window: 6–17 days before "now", established by demo_seed.py's ``_SHIFT``)
  // even if the daily reseed daemon is briefly delayed. Regular users get
  // 180 days of leeway as before.
  const [periodStart, setPeriodStart] = useState<string>(
    stored ? stored.periodStart.slice(0, 10) : readOnly ? todayIso(-60) : todayIso(-180),
  );
  const [periodEnd, setPeriodEnd] = useState<string>(
    stored ? stored.periodEnd.slice(0, 10) : todayIso(0),
  );
  const [started, setStarted] = useState<boolean>(stored != null || readOnly);
  // Playhead = right edge of the revealed timeline in UNIX seconds. A candle
  // c is "fully revealed" iff c.time + interval ≤ currentTime, and "partial"
  // iff c.time < currentTime < c.time + interval. ``null`` = "haven't moved
  // yet, snap to INITIAL_CONTEXT_CANDLES on first paint". Storing the right
  // edge (not an index) makes TF switches preserve the time anchor across
  // different candle granularities.
  const [currentTime, setCurrentTime] = useState<number | null>(() => {
    if (stored?.currentTime != null) return stored.currentTime;
    if (readOnly) {
      // Demo: snap playhead to the period's end so all candles render in
      // one go. No useEffect needed — this only runs on mount.
      const endIso = stored ? stored.periodEnd : toIsoZ(todayIso(0));
      return Math.floor(new Date(endIso).getTime() / 1000);
    }
    return null;
  });
  const [openPositions, setOpenPositions] = useState<OpenPosition[]>(stored?.openPositions ?? []);
  const [pendingOrders, setPendingOrders] = useState<PendingOrder[]>(stored?.pendingOrders ?? []);
  const [drawings, setDrawings] = useState<Drawing[]>(stored?.drawings ?? []);
  const [indicators, setIndicators] = useState<Indicator[]>(stored?.indicators ?? []);
  // Locked = account hit balance/equity ≤ 0 and the user picked "Cancel" in
  // the game-over dialog. Trades stay in the DB, the chart and history stay
  // visible, but no further trading is allowed until Reset. Same UI gating
  // path as ``readOnly`` (demo), via ``effectiveReadOnly`` below.
  const [locked, setLocked] = useState<boolean>(stored?.locked ?? false);
  // Display timezone for every on-page timestamp (chart axis, crosshair,
  // current-time readout, history table). Pure view preference — deliberately
  // NOT part of BacktestSession, so a Reset keeps the user's chosen zone.
  // Persisted per account. Default UTC (matches the raw candle time base).
  const [displayTz, setDisplayTz] = useState<string>(() => {
    if (typeof window === "undefined") return "UTC";
    return window.localStorage.getItem(`backtest:tz:${account.id}`) || "UTC";
  });
  useEffect(() => {
    if (typeof window === "undefined") return;
    window.localStorage.setItem(`backtest:tz:${account.id}`, displayTz);
  }, [account.id, displayTz]);
  // Combined read-only: demo users OR a locked-out account. Children only
  // see this — they don't distinguish between the two reasons.
  const effectiveReadOnly = readOnly || locked;

  // Stable callbacks for the chart. The chart's capture-phase listener
  // ``useEffect`` lists these in its deps — without ``useCallback`` they'd
  // re-bind on every workspace render (drag, type, hover), churning a few
  // hundred ``addEventListener``/``removeEventListener`` per second.
  const handleAddDrawing = useCallback(
    (d: Drawing) => setDrawings((prev) => [...prev, d]),
    [],
  );
  const handleDeleteDrawing = useCallback(
    (id: string) => setDrawings((prev) => prev.filter((x) => x.id !== id)),
    [],
  );
  const handleClearDrawings = useCallback(() => setDrawings([]), []);
  const handleUpdateDrawingPoint = useCallback(
    (id: string, pointIndex: number, point: { time: number; price: number }) =>
      setDrawings((prev) =>
        prev.map((d) =>
          d.id === id
            ? { ...d, points: d.points.map((p, i) => (i === pointIndex ? point : p)) }
            : d,
        ),
      ),
    [],
  );
  // Generic field update for a drawing — used by the per-drawing settings
  // dialogs (e.g. the fib-levels picker writes ``fibLevels`` here).
  const handleUpdateDrawing = useCallback(
    (id: string, patch: Partial<Drawing>) =>
      setDrawings((prev) =>
        prev.map((d) => (d.id === id ? { ...d, ...patch } : d)),
      ),
    [],
  );
  // Indicator CRUD (EMA/SMA overlays). Same useCallback pattern as drawings
  // so the chart's effects don't re-bind every render.
  const handleAddIndicator = useCallback(
    (ind: Indicator) => setIndicators((prev) => [...prev, ind]),
    [],
  );
  const handleUpdateIndicator = useCallback(
    (id: string, patch: Partial<Indicator>) =>
      setIndicators((prev) =>
        prev.map((ind) => (ind.id === id ? { ...ind, ...patch } : ind)),
      ),
    [],
  );
  const handleDeleteIndicator = useCallback(
    (id: string) => setIndicators((prev) => prev.filter((x) => x.id !== id)),
    [],
  );
  // Live FX rates for quote-currency P&L conversion. Falls back to a static
  // table inside ``computePnL`` when this is still loading.
  const { data: fxRates } = useExchangeRates();

  // Fetch window extends ``CONTEXT_DAYS_BEFORE_START`` past the period start
  // so the chart has real history to read leading up to the backtest. The
  // playhead lands at the period boundary, so everything left of that is
  // pre-revealed and the user's first Next click reveals their first bar.
  const dataStart = shiftDateBack(periodStart, CONTEXT_DAYS_BEFORE_START);
  // Chunked-load progress (only meaningful when M1 windows > 1 calendar
  // month split into multiple sub-fetches; single-chunk fetches still fire
  // the callback once on completion so the overlay can clear itself).
  const [chunkProgress, setChunkProgress] = useState<BacktestChunkProgress | null>(null);
  const handleChunkProgress = useCallback((p: BacktestChunkProgress) => {
    setChunkProgress(p);
  }, []);
  const candlesQuery = useBacktestCandles({
    symbol: started ? symbol : null,
    timeframe,
    from: started ? toIsoZ(dataStart) : null,
    to: started ? toIsoZ(periodEnd) : null,
    enabled: started,
    onChunkProgress: handleChunkProgress,
  });
  // Reset progress when query identity changes (TF/symbol/period switch).
  // Without this, switching from a finished M1 fetch to M5 would briefly
  // show stale "12/12 loaded" on the new pending query.
  useEffect(() => {
    setChunkProgress(null);
  }, [symbol, timeframe, periodStart, periodEnd, started]);

  // Memoize so the empty-fallback array isn't a new reference each render —
  // visibleCount useMemo below would otherwise re-run on every render.
  const candles = useMemo(() => candlesQuery.data?.candles ?? [], [candlesQuery.data]);
  const interval = TF_INTERVAL_SEC[timeframe];

  // Initial playhead = the period's start timestamp. Everything before is
  // pre-fetched context (see ``CONTEXT_DAYS_BEFORE_START``), so it's fully
  // revealed; the first Next click reveals the first bar of the user's
  // backtest window. Once the user navigates ``currentTime`` becomes
  // non-null and this fallback is bypassed.
  const effectiveCurrentTime = useMemo<number | null>(() => {
    if (currentTime != null) return currentTime;
    if (candles.length === 0) return null;
    return Math.floor(new Date(toIsoZ(periodStart)).getTime() / 1000);
  }, [candles, currentTime, periodStart]);

  // Number of fully-revealed candles on the current TF. We use the next
  // candle's open time as this candle's close — that's exact, including
  // for variable-length bars like MN1 (Feb has 28 days, Jul has 31). The
  // fixed ``interval`` constant is only used for the trailing edge where
  // there's no "next candle" to anchor against.
  const visibleCount = useMemo(() => {
    if (effectiveCurrentTime == null || candles.length === 0) return 0;
    let count = 0;
    for (let i = 0; i < candles.length; i++) {
      const closeTime = i + 1 < candles.length
        ? candles[i + 1].time
        : candles[i].time + interval;
      if (closeTime <= effectiveCurrentTime) count++;
      else break;
    }
    return count;
  }, [candles, effectiveCurrentTime, interval]);

  // The partial bar (if any) is the candle that contains the playhead. Its
  // body is rendered from a *finer* cached TF — that's the whole point of
  // tracking time, not an index: the H1 13:00 bar shows only the M15 13:00
  // worth of action when the user has stepped through M15 to 13:15.
  //
  // Not memoized: `qc.getQueryData` is a runtime cache lookup that React
  // Compiler can't model as a pure dependency. Recomputing every render is
  // cheap (one array find + a handful of cache pulls).
  const partialBar = computePartialBar(
    candles, visibleCount, effectiveCurrentTime, timeframe, symbol, dataStart, periodEnd, qc,
  );

  // Persist session whenever anything material changes.
  useEffect(() => {
    if (!started) return;
    const session: BacktestSession = {
      accountId: account.id,
      symbol,
      timeframe,
      periodStart: toIsoZ(periodStart),
      periodEnd: toIsoZ(periodEnd),
      currentTime,
      openPositions,
      pendingOrders,
      drawings,
      indicators,
      locked,
    };
    saveSession(session);
  }, [account.id, started, symbol, timeframe, periodStart, periodEnd, currentTime, openPositions, pendingOrders, drawings, indicators, locked]);

  // Pull closed-trade history for this account so it survives reloads.
  // ``page_size=2000`` — a long backtest session can produce many sessions'
  // worth of trades; we want them all in the table without pagination UI.
  // Scoped to a single account so this never grows beyond what one backtest
  // account holds.
  const { data: historyData } = useTrades({
    accountId: String(account.id),
    pageSize: 2000,
  });
  const history: Trade[] = useMemo(
    () => historyData?.items ?? [],
    [historyData],
  );

  // Trades closed inside this backtest window, normalised for the chart's
  // entry/exit-arrow renderer. Filtered to the current symbol so flipping
  // from XAUUSD to EURUSD doesn't drag gold trades onto the FX chart.
  // ``Date.parse / 1000`` is intentional: the chart's time scale runs in
  // UTC unix seconds (matches ``candle.time``), and ``Trade.open_time`` is
  // already an ISO-UTC string.
  const closedTrades: ClosedTradeMark[] = useMemo(() => {
    const out: ClosedTradeMark[] = [];
    for (const tr of history) {
      if (tr.symbol !== symbol) continue;
      if (tr.status !== "closed") continue;
      if (tr.exit_price == null || tr.close_time == null) continue;
      out.push({
        id: String(tr.id),
        direction: tr.direction,
        entry_time: Math.floor(new Date(tr.open_time).getTime() / 1000),
        entry_price: tr.entry_price,
        exit_time: Math.floor(new Date(tr.close_time).getTime() / 1000),
        exit_price: tr.exit_price,
        pnl: tr.net_pnl ?? tr.profit_loss ?? 0,
      });
    }
    return out;
  }, [history, symbol]);

  const [periodError, setPeriodError] = useState<string | null>(null);

  const start = () => {
    if (new Date(periodStart) >= new Date(periodEnd)) {
      setPeriodError(t("backtest.periodInvalid"));
      return;
    }
    setPeriodError(null);
    setCurrentTime(null);
    setOpenPositions([]);
    setPendingOrders([]);
    setDrawings([]);
    // Indicators are intentionally preserved on Start. They're a workspace
    // setup choice (like the TF or symbol pick), not annotations attached
    // to the previous period — a user re-running a backtest typically
    // wants the same EMA/SMA overlays on the new candles. ``Reset`` (the
    // explicit "burn it all down" button) clears them.
    setStarted(true);
  };

  const randomPeriod = () => {
    // Historical M1 data is loaded from 2018-01-01; anything earlier has no candles.
    const min = new Date("2018-01-01T00:00:00Z").getTime();
    // Cap the random start at 30 days before today so the picked window has
    // room to actually be backtested.
    const minOffsetMs = 30 * 24 * 60 * 60 * 1000;
    const max = Date.now() - minOffsetMs;
    const startMs = min + Math.random() * (max - min);
    const startIso = new Date(startMs).toISOString().slice(0, 10);
    setPeriodStart(startIso);
    setPeriodEnd(todayIso(0));
    setPeriodError(null);
    setCurrentTime(null);
    setOpenPositions([]);
    setPendingOrders([]);
    setDrawings([]);
    setStarted(true);
  };

  const reset = useCallback(async () => {
    const ok = await confirm({
      title: t("backtest.reset"),
      description: t("backtest.resetConfirm"),
      variant: "destructive",
      confirmLabel: t("backtest.reset"),
    });
    if (!ok) return;
    // Single bulk-delete endpoint (one DB transaction on the backend) instead
    // of one DELETE per trade — a long backtest session may have hundreds.
    // ``await`` matters: if we proceed to setStarted(false) before the DB
    // catches up, useAccounts() could still see the pre-reset balance and
    // a chained game-over check (e.g. user clicks Start immediately) would
    // re-fire against stale data.
    try {
      await api.delete(`/accounts/${account.id}/trades`);
    } catch (e) {
      console.error("[backtest] reset DELETE failed", e);
      // Surface so the user knows the DB still has trades — local state
      // below would otherwise quietly diverge.
      notifyError(e, "backtest.saveTradeFailed");
      return;
    }
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["trades"] }),
      queryClient.invalidateQueries({ queryKey: ["accounts"] }),
    ]);
    clearSession(account.id);
    setStarted(false);
    setCurrentTime(null);
    setOpenPositions([]);
    setPendingOrders([]);
    setDrawings([]);
    setIndicators([]);
    setLocked(false);
    setGameOverShown(false);
    setGameOverOpen(false);
  }, [confirm, t, account.id]);

  // Publish the latest ``reset`` reference up to the parent. With reset now
  // stable via useCallback, the effect re-runs only when its identity
  // genuinely changes (account switch), not on every render tick.
  useEffect(() => {
    onRegisterReset(reset);
  }, [reset, onRegisterReset]);

  // Close a position via POST /trades/ with source="backtest".
  const persistClose = async (
    pos: OpenPosition,
    exitPrice: number,
    closeTime: number,
    exitReason: "hit_tp" | "hit_sl" | "manual_other",
    // ``skipInvalidation`` lets bulk callers (e.g. the game-over Cancel
    // flow closing N positions in a row) suppress per-call cache busts
    // and batch a single invalidate at the end. Default false preserves
    // per-call behavior for the single-close callers (manual close,
    // advance's SL/TP exit).
    opts: { skipInvalidation?: boolean } = {},
  ): Promise<boolean> => {
    // Return value: true = trade was saved to the DB, callers should drop
    // the position from local state; false = save failed, callers must
    // keep the position open so the user doesn't silently lose data.
    const pnl = computePnL(symbol, pos.direction, pos.entry_price, exitPrice, pos.lots, fxRates);
    try {
      const { data: created } = await api.post<Trade>("/trades/", {
        account_id: account.id,
        symbol,
        direction: pos.direction,
        status: "closed",
        entry_price: pos.entry_price,
        exit_price: exitPrice,
        stop_loss: pos.sl ?? null,
        take_profit: pos.tp ?? null,
        lots: pos.lots,
        profit_loss: Number(pnl.toFixed(2)),
        commission: 0,
        swap: 0,
        // computePnL returns USD whatever the backtest account's currency is.
        // Say so: a NULL trade currency now means "the account's currency".
        currency: "USD",
        open_time: new Date(pos.entry_time * 1000).toISOString(),
        close_time: new Date(closeTime * 1000).toISOString(),
        timeframe,
        source: "backtest",
        exit_reason: exitReason,
        // Idempotency key — POST /trades/ dedupes by (user_id, external_id),
        // so a Cloudflare 504 that hides the success from us can be safely
        // retried by ``advance`` without producing a duplicate trade row.
        // ``bt-`` prefix keeps the namespace clear of broker IDs from CSV
        // imports (which are typically numeric / UUID-like).
        external_id: `bt-${pos.id}`,
      });
      if (!opts.skipInvalidation) {
        // Optimistically splice the new trade into this account's cached
        // history instead of refetching the whole list. During autoplay many
        // trades close in quick succession; the old invalidateQueries(["trades"])
        // re-fetched the *active* backtest history query (page_size=2000) on
        // every single close — a real server hit per trade. ``isTradesQueryForAccount``
        // centralizes the trades query-key shape (see lib/queries.ts).
        queryClient.setQueriesData<PaginatedTrades>(
          { predicate: (q) => isTradesQueryForAccount(q.queryKey, account.id) },
          (old) => {
            if (!old || !Array.isArray(old.items)) return old;
            if (old.items.some((tr) => tr.id === created.id)) return old;
            // Prepend: the on-page table self-heals to exact server sort on the
            // next genuine refetch (the refetchType:"none" invalidation below
            // marks it stale). Good enough for live backtest UX.
            return { ...old, items: [created, ...old.items], total: old.total + 1 };
          },
        );
        // Mark all trades queries stale WITHOUT refetching now. This preserves
        // the old cross-view freshness (dashboard / calendar / trades page
        // reconcile on their next mount/focus) while skipping the expensive
        // immediate refetch of the active backtest history query.
        queryClient.invalidateQueries({ queryKey: ["trades"], refetchType: "none" });
        queryClient.invalidateQueries({ queryKey: ["accounts"] });
      }
      return true;
    } catch (e) {
      console.error("[backtest] persistClose failed; keeping position open", e);
      // Surface the failure so the user notices and can retry manually.
      notifyError(e, "backtest.saveTradeFailed");
      return false;
    }
  };
  // Convenience alias for bulk callers — same as persistClose but with
  // cache invalidation suppressed. Caller is responsible for invalidating
  // after the batch.
  const persistCloseQuiet = (
    pos: OpenPosition,
    exitPrice: number,
    closeTime: number,
    exitReason: "hit_tp" | "hit_sl" | "manual_other",
  ) => persistClose(pos, exitPrice, closeTime, exitReason, { skipInvalidation: true });

  // Guard against re-entrant advances. ``advance`` is async and awaits
  // ``persistClose`` (a POST). With autoplay running and the user clicking
  // "Вперёд" mid-tick, two advances could overlap — both would see the
  // same ``openPositions`` snapshot, and an SL/TP exit could be persisted
  // twice (duplicate POST /trades/). The ref short-circuits a second call
  // while a previous one is still in flight.
  const advancingRef = useRef(false);
  // Same idea for the game-over Cancel flow — it persists every open
  // position before locking, and the dialog stays mounted during the
  // awaits. A user double-clicking Cancel would otherwise spawn two
  // close chains and create duplicate trade rows. ``isClosingOut`` is
  // state (not just a ref) so the dialog can disable its buttons and
  // surface a "Saving..." label.
  const cancelingRef = useRef(false);
  const [isClosingOut, setIsClosingOut] = useState(false);

  // Advance: complete the candle that currently contains the playhead (if a
  // partial exists), else reveal the next candle. Either way, currentTime
  // snaps to the close of that bar. Pending limits fill against this bar's
  // OHLC; open positions get SL/TP exit checks.
  const advance = async () => {
    if (advancingRef.current) return;
    if (effectiveCurrentTime == null || candles.length === 0) return;
    advancingRef.current = true;
    try {
      await advanceImpl();
    } finally {
      advancingRef.current = false;
    }
  };

  const advanceImpl = async () => {
    if (effectiveCurrentTime == null) return;
    // Find the bar that contains (or starts at) the playhead. Use the next
    // bar's open as the close — handles variable-length bars (MN1).
    let completingIdx = -1;
    for (let i = 0; i < candles.length; i++) {
      const closeTime = i + 1 < candles.length
        ? candles[i + 1].time
        : candles[i].time + interval;
      if (closeTime > effectiveCurrentTime) { completingIdx = i; break; }
    }
    if (completingIdx < 0) return;
    const completingCandle = candles[completingIdx];
    const newPlayhead = completingIdx + 1 < candles.length
      ? candles[completingIdx + 1].time
      : completingCandle.time + interval;
    setCurrentTime(newPlayhead);

    // 1. Fill pending limit orders against the bar being completed.
    const stillPending: PendingOrder[] = [];
    const freshlyOpened: OpenPosition[] = [];
    for (const ord of pendingOrders) {
      // Don't fill an order on the very bar it was placed on — fills start
      // on the next bar so the order can't reach back in time.
      if (ord.placed_at_time >= completingCandle.time + interval) {
        stillPending.push(ord);
        continue;
      }
      const fillPrice = checkLimitFill(ord.direction, completingCandle, ord.trigger_price);
      if (fillPrice != null) {
        freshlyOpened.push({
          id: ord.id,
          direction: ord.direction,
          entry_time: completingCandle.time,
          entry_price: fillPrice,
          lots: ord.lots,
          sl: ord.sl,
          tp: ord.tp,
          placed_at_time: ord.placed_at_time,
        });
      } else {
        stillPending.push(ord);
      }
    }
    if (stillPending.length !== pendingOrders.length) setPendingOrders(stillPending);

    // 2. Check SL/TP exits for all positions (existing + freshly filled).
    const allPositions = [...openPositions, ...freshlyOpened];
    if (allPositions.length === 0) return;
    const survivors: OpenPosition[] = [];
    for (const pos of allPositions) {
      // (a) Retry a pending close left behind by a previous failed save.
      // The original exit price/time are preserved — we don't re-check
      // SL/TP against the new bar, because the bar that actually breached
      // them has already passed.
      if (pos.pending_close) {
        const saved = await persistClose(
          pos,
          pos.pending_close.exit_price,
          pos.pending_close.close_time,
          pos.pending_close.reason,
        );
        if (!saved) survivors.push(pos);
        continue;
      }
      // Skip positions whose entry bar is in the future of the bar we're
      // completing — that's only reachable via rewind paths, but the guard
      // is cheap and avoids weird negative-time checks downstream.
      if (completingCandle.time < pos.entry_time) {
        survivors.push(pos);
        continue;
      }
      // Same-bar exit handling: when a position was filled on this bar
      // (market fill at the partial's close, or limit fill against this
      // bar's OHLC), the rest of the bar's action still plays out. If the
      // bar's range sweeps SL or TP, the exit fires. Without intra-bar
      // precision we can't tell whether the sweep happened before or
      // after entry — backtest convention is to count SL (worst case for
      // the trader, matches TradingView replay + backtesting.py + most
      // tools).
      //
      // TP on the entry bar is gated by the candle's close direction: a
      // buy TP only counts if close ≥ entry (the bar's net move was up,
      // making a TP-side sweep plausible after fill), a sell TP only if
      // close ≤ entry. Without this gate, a bar that spiked up BEFORE the
      // entry would credit the trader for a TP that price physically
      // couldn't reach from the fill. SL stays unconditional — penalising
      // the trader is the conservative choice on ambiguity.
      let exit = checkExit(pos.direction, completingCandle, pos.sl, pos.tp);
      if (pos.entry_time === completingCandle.time && exit.hit === "tp") {
        const closeSupportsTp = pos.direction === "buy"
          ? completingCandle.close >= pos.entry_price
          : completingCandle.close <= pos.entry_price;
        if (!closeSupportsTp) {
          // Suppress the TP. SL was checked first inside checkExit; if it
          // had also hit, we'd be on the SL branch already. Safe to clear.
          exit = { hit: null, price: 0 };
        }
      }
      if (exit.hit) {
        const reason: "hit_tp" | "hit_sl" = exit.hit === "tp" ? "hit_tp" : "hit_sl";
        const saved = await persistClose(pos, exit.price, newPlayhead, reason);
        if (!saved) {
          // Stash the exit info so the next ``advance`` retries the SAME
          // save, not a fresh check against a different bar.
          survivors.push({
            ...pos,
            pending_close: { exit_price: exit.price, close_time: newPlayhead, reason },
          });
        }
      } else {
        survivors.push(pos);
      }
    }
    setOpenPositions(survivors);
  };

  // Rewind: snap the playhead back to the open of the last fully-revealed bar
  // (or the partial's open, whichever sits earlier). One Prev click undoes
  // one Next click on the current TF.
  const rewind = () => {
    if (effectiveCurrentTime == null || candles.length === 0) return;
    // Find the latest candle whose open is < currentTime — that's either the
    // partial bar (snap to its open) or the last full bar (snap to its open).
    let lastIdx = -1;
    for (let i = candles.length - 1; i >= 0; i--) {
      if (candles[i].time < effectiveCurrentTime) { lastIdx = i; break; }
    }
    if (lastIdx <= 0) return;
    const newPlayhead = candles[lastIdx].time;
    setCurrentTime(newPlayhead);
    setOpenPositions((prev) => prev.filter((p) => p.placed_at_time <= newPlayhead));
    setPendingOrders((prev) => prev.filter((p) => p.placed_at_time <= newPlayhead));
  };

  // Best estimate of "current price" — the close of the most recently
  // revealed candle segment. Falls back through partial → last full bar.
  const currentPrice = partialBar
    ? partialBar.close
    : visibleCount > 0
      ? candles[visibleCount - 1].close
      : null;

  // Live equity = balance committed to DB + unrealized PnL on open
  // positions at currentPrice. Updates as the chart advances or the user
  // drags SL/TP. Reported up to the header via onEquityChange so balance
  // and equity sit next to each other.
  const baseBalance = account.current_balance ?? account.initial_balance;
  const equity = useMemo(() => {
    if (openPositions.length === 0) return baseBalance;
    if (currentPrice == null) return baseBalance;
    let unrealized = 0;
    for (const pos of openPositions) {
      unrealized += computePnL(symbol, pos.direction, pos.entry_price, currentPrice, pos.lots, fxRates);
    }
    return baseBalance + unrealized;
  }, [openPositions, currentPrice, baseBalance, symbol, fxRates]);
  useEffect(() => {
    onEquityChange(equity);
  }, [equity, onEquityChange]);

  // Game-over detection: triggers when balance OR live equity drops to ≤ 0.
  // Modal pops up once per "fall" — dismissing it sets ``gameOverShown`` so
  // the user can keep tweaking (e.g. closing positions to recover) without
  // the dialog re-firing on every tick. Reset clears the flag.
  //
  // Gated on ``currentPrice != null`` so it doesn't fire while candles are
  // still loading (equity would be ``baseBalance`` then, but if baseBalance
  // happens to be 0 because TanStack hasn't refetched after a Reset yet,
  // we'd pop the modal during a stale-data window). The currentPrice check
  // is a proxy for "we have a real session running".
  const [gameOverOpen, setGameOverOpen] = useState(false);
  const [gameOverShown, setGameOverShown] = useState(false);
  useEffect(() => {
    if (!started || readOnly) return;
    // ``locked`` means the user already saw the dialog and picked Cancel —
    // don't re-pop it on every render or on page reload (locked is persisted).
    if (locked) return;
    if (gameOverShown) return;
    if (currentPrice == null) return;
    const isOver = baseBalance <= 0 || equity <= 0;
    if (isOver) {
      setGameOverOpen(true);
      setGameOverShown(true);
    }
  }, [baseBalance, equity, started, readOnly, locked, gameOverShown, currentPrice]);

  // Market order = fill instantly at current price. (Real brokers fill on
  // the next tick; without sub-bar data, "close of the current segment" is
  // the closest analog.) Entry time pins to the playhead's bar.
  const placeMarket = (direction: "buy" | "sell", lots: number, sl?: number, tp?: number) => {
    if (effectiveCurrentTime == null || currentPrice == null) return;
    // entry_time: bar the playhead is currently inside (partial's open or
    // next-to-reveal bar's open). We use it for SL/TP "skip the entry bar"
    // logic so the order can't trigger its own SL/TP on this bar.
    const entryBarTime = partialBar
      ? partialBar.time
      : (candles[visibleCount]?.time ?? null);
    if (entryBarTime == null) return;
    setOpenPositions((prev) => [
      ...prev,
      {
        id: uid(),
        direction,
        entry_time: entryBarTime,
        entry_price: currentPrice,
        lots,
        sl,
        tp,
        placed_at_time: effectiveCurrentTime,
      },
    ]);
  };

  const placeLimit = (
    direction: "buy" | "sell",
    trigger: number,
    lots: number,
    sl?: number,
    tp?: number,
  ) => {
    if (effectiveCurrentTime == null) return;
    setPendingOrders((prev) => [
      ...prev,
      {
        id: uid(),
        direction,
        type: "limit",
        trigger_price: trigger,
        lots,
        sl,
        tp,
        placed_at_time: effectiveCurrentTime,
      },
    ]);
  };

  const cancelPending = (id: string) => {
    setPendingOrders((prev) => prev.filter((o) => o.id !== id));
  };

  const closeManually = async (pos: OpenPosition) => {
    if (effectiveCurrentTime == null || currentPrice == null) return;
    // Gate manual close on rates having loaded — otherwise P&L gets saved
    // using the static fallback table and never reconciled. For automatic
    // SL/TP exits during ``advance`` we accept the fallback (the user has
    // chosen to step through bars; pausing playback on a rates round-trip
    // would be worse UX).
    if (!fxRates) {
      notifyInfo("backtest.ratesLoading");
      return;
    }
    const saved = await persistClose(pos, currentPrice, effectiveCurrentTime, "manual_other");
    if (saved) {
      setOpenPositions((prev) => prev.filter((p) => p.id !== pos.id));
    } else {
      // Stash the manual-close intent so the next ``advance`` retries
      // (using these exact prices, not whatever bar is current then).
      setOpenPositions((prev) =>
        prev.map((p) =>
          p.id === pos.id
            ? {
                ...p,
                pending_close: {
                  exit_price: currentPrice,
                  close_time: effectiveCurrentTime,
                  reason: "manual_other" as const,
                },
              }
            : p,
        ),
      );
    }
  };

  // Can advance if any bar's close time is still ahead of the playhead.
  // Uses next-bar.open as exact close (matches visibleCount / advance logic).
  const canAdvance = effectiveCurrentTime != null && (() => {
    for (let i = 0; i < candles.length; i++) {
      const closeTime = i + 1 < candles.length
        ? candles[i + 1].time
        : candles[i].time + interval;
      if (closeTime > effectiveCurrentTime) return true;
    }
    return false;
  })();
  // Linear scan from index 1: rewind is possible iff any non-first candle
  // sits before the playhead. The earlier ``.some`` + ``indexOf`` was
  // O(n²) per render — M1 over a long backtest re-ran tens of thousands
  // of ``indexOf`` calls on every state change.
  const canRewind = (() => {
    if (effectiveCurrentTime == null) return false;
    for (let i = 1; i < candles.length; i++) {
      if (candles[i].time < effectiveCurrentTime) return true;
    }
    return false;
  })();

  return (
    <div className="space-y-3">
      <SetupRow
        symbol={symbol}
        periodStart={periodStart}
        periodEnd={periodEnd}
        instruments={instruments.map((i) => i.symbol)}
        started={started}
        error={periodError}
        readOnly={effectiveReadOnly}
        onChangeSymbol={setSymbol}
        onChangePeriodStart={(v) => { setPeriodError(null); setPeriodStart(v); }}
        onChangePeriodEnd={(v) => { setPeriodError(null); setPeriodEnd(v); }}
        onStart={start}
        onRandomPeriod={randomPeriod}
        onReset={reset}
        displayTz={displayTz}
        onChangeDisplayTz={setDisplayTz}
      />

      {started && (
        <BacktestChart
          candles={candles}
          symbol={symbol}
          displayTz={displayTz}
          visibleCount={visibleCount}
          partialBar={partialBar}
          loading={candlesQuery.isLoading}
          loadingLabel={
            // No `> 1` gate: a single-chunk M1/M5/M15 window can still mean
            // ~120k bars and a multi-second wait, so the user benefits from
            // seeing "0 / 1 → 1 / 1" rather than a silent spinner.
            candlesQuery.isLoading && chunkProgress
              ? t("backtest.loadingChunks", {
                  loaded: String(chunkProgress.loaded),
                  total: String(chunkProgress.total),
                })
              : undefined
          }
          openPositions={openPositions}
          pendingOrders={pendingOrders}
          drawings={drawings}
          readOnly={effectiveReadOnly}
          onAddDrawing={handleAddDrawing}
          onDeleteDrawing={handleDeleteDrawing}
          onClearDrawings={handleClearDrawings}
          onUpdateDrawingPoint={handleUpdateDrawingPoint}
          onUpdateDrawing={handleUpdateDrawing}
          indicators={indicators}
          onAddIndicator={handleAddIndicator}
          onUpdateIndicator={handleUpdateIndicator}
          onDeleteIndicator={handleDeleteIndicator}
          onPlaceLimit={placeLimit}
          onUpdatePendingOrder={(id, patch) =>
            setPendingOrders((prev) => prev.map((o) => (o.id === id ? { ...o, ...patch } : o)))
          }
          onUpdateOpenPosition={(id, patch) =>
            setOpenPositions((prev) => prev.map((p) => (p.id === id ? { ...p, ...patch } : p)))
          }
          onCancelPending={cancelPending}
          onCloseOpenPosition={closeManually}
          closedTrades={closedTrades}
        />
      )}

      {started && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <Card className="p-3 space-y-2 md:col-span-1">
            <ControlsCard
              visibleCount={visibleCount}
              total={candles.length}
              hasPartial={partialBar != null}
              currentTime={effectiveCurrentTime}
              currentClose={currentPrice}
              onPrev={rewind}
              onNext={advance}
              canPrev={canRewind}
              canNext={canAdvance}
              timeframe={timeframe}
              onChangeTimeframe={setTimeframe}
              readOnly={effectiveReadOnly}
              displayTz={displayTz}
            />
          </Card>
          {!effectiveReadOnly && (
            <Card className="p-3 md:col-span-2">
              <OrderForm
                onMarket={placeMarket}
                onLimit={placeLimit}
                referenceClose={currentPrice}
                canPlaceMarket={currentPrice != null}
                canPlaceLimit={effectiveCurrentTime != null}
              />
            </Card>
          )}
          {effectiveReadOnly && (
            readOnly ? (
              // Demo user: a loud register CTA sitting exactly where the trade
              // panel would be — this is where they try (and fail) to place a
              // trade, so it's the highest-intent spot to prompt sign-up. The
              // small muted "read-only" line here was easy to miss entirely.
              <Card className="p-6 md:col-span-2 flex flex-col items-center justify-center gap-3 border-primary/40 bg-primary/5 text-center">
                <div className="flex size-11 items-center justify-center rounded-full bg-primary/10">
                  <Lock className="size-5 text-primary" />
                </div>
                <div className="space-y-1">
                  <h3 className="text-base font-semibold">{t("backtest.demoRegisterTitle")}</h3>
                  <p className="text-sm text-muted-foreground max-w-sm">{t("backtest.demoRegisterBody")}</p>
                </div>
                <a href="/register" className={`${buttonVariants({ size: "lg" })} mt-1`}>
                  {t("backtest.demoRegisterBtn")}
                  <ArrowRight className="ml-1 size-4" />
                </a>
                {/* Returning users who are just poking around the demo need a
                    way back to their own account — not everyone here is new. */}
                <p className="text-xs text-muted-foreground">
                  {t("backtest.demoHaveAccount")}{" "}
                  <a href="/login" className="font-medium text-primary hover:underline">
                    {t("demo.signIn")}
                  </a>
                </p>
              </Card>
            ) : (
              // Locked (a real user hit game-over): keep the quiet "Reset" hint.
              <Card className="p-3 md:col-span-2 flex items-center justify-center text-sm text-muted-foreground">
                {t("backtest.locked")}
              </Card>
            )
          )}
        </div>
      )}

      {started && (
        <PendingOrdersCard
          orders={pendingOrders}
          onCancel={cancelPending}
          readOnly={effectiveReadOnly}
        />
      )}

      {started && (
        <OpenPositionsCard
          positions={openPositions}
          symbol={symbol}
          currentClose={currentPrice}
          fxRates={fxRates ?? null}
          onClose={closeManually}
          onUpdate={(id, patch) =>
            setOpenPositions((prev) => prev.map((p) => (p.id === id ? { ...p, ...patch } : p)))
          }
          readOnly={effectiveReadOnly}
        />
      )}

      <HistoryCard
        history={history}
        account={account}
        readOnly={effectiveReadOnly}
        // Row clicks should remain available when the account is locked —
        // users explicitly chose to stop trading but still want to inspect
        // their trade history. Only true demo users get fully un-clickable
        // rows (they'd hit 403s on any modal save attempt anyway).
        rowsClickable={!readOnly}
        displayTz={displayTz}
      />

      <GameOverDialog
        open={gameOverOpen}
        balance={baseBalance}
        equity={equity}
        currency={account.currency}
        onResetAndRestart={async () => {
          // Reset already wipes trades, clears session, and re-shows SetupRow.
          // The confirm dialog inside reset() doubles as the user's chance to
          // back out, so we don't need an extra one here.
          setGameOverOpen(false);
          await reset();
        }}
        onCancel={async () => {
          // "Отмена": persist any open positions as closed trades at the
          // current price BEFORE locking. The trade(s) that drove equity
          // to zero would otherwise be silently discarded — the user
          // would see balance hit zero in history with no corresponding
          // losing trade.
          //
          // ``cancelingRef`` short-circuits re-entry: the dialog stays
          // mounted during the awaits and POST /trades/ has no
          // idempotency key, so a double-click on Cancel would otherwise
          // create duplicate Trade rows.
          //
          // ``persistCloseQuiet`` skips the per-call cache invalidation;
          // we batch a single invalidate at the end after all POSTs land.
          // Saves a handful of redundant refetches.
          //
          // If any save fails, we abort the lock and leave the modal
          // open. The user already saw the alert from persistCloseQuiet;
          // closing the dialog while their data is unsaved would be a
          // silent data loss.
          if (cancelingRef.current) return;
          cancelingRef.current = true;
          setIsClosingOut(true);
          try {
            if (currentPrice != null && effectiveCurrentTime != null) {
              for (const pos of openPositions) {
                const ok = await persistCloseQuiet(pos, currentPrice, effectiveCurrentTime, "manual_other");
                if (!ok) {
                  // Bail out — don't clear positions or lock. The user can
                  // retry Cancel, or hit Restart (which DELETE-bulk-wipes
                  // the account anyway). The alert has already surfaced
                  // the failure.
                  return;
                }
              }
              // Single batched cache invalidation after the whole loop.
              await Promise.all([
                queryClient.invalidateQueries({ queryKey: ["trades"] }),
                queryClient.invalidateQueries({ queryKey: ["accounts"] }),
              ]);
            }
            // Pending orders never filled — drop them. They're not "trades"
            // in any sense (no entry, no exit, no P&L) so nothing to persist.
            setOpenPositions([]);
            setPendingOrders([]);
            setLocked(true);
            setGameOverOpen(false);
          } finally {
            cancelingRef.current = false;
            setIsClosingOut(false);
          }
        }}
        isClosingOut={isClosingOut}
      />
    </div>
  );
}

// ── Game-over modal shown when balance or live equity hits ≤ 0 ───────────────

function GameOverDialog({
  open,
  balance,
  equity,
  currency,
  onResetAndRestart,
  onCancel,
  isClosingOut,
}: {
  open: boolean;
  balance: number;
  equity: number;
  currency: string;
  // ``async () => { await reset(); }`` flows in from the parent, so accept
  // Promise-returning callers — typing as ``() => void`` silently widens
  // Promise rejections into unhandled errors.
  onResetAndRestart: () => void | Promise<void>;
  // Locks the workspace (no further trading) but preserves all closed trades
  // and the current chart state. Async because it persists open positions
  // as closed trades before locking.
  onCancel: () => void | Promise<void>;
  // True while ``onCancel`` is mid-flight (persisting open positions).
  // Disables both buttons so a double-click can't spawn parallel close
  // chains, and surfaces a "saving..." label so the user knows the
  // dialog is busy rather than frozen.
  isClosingOut: boolean;
}) {
  const t = useT();
  // Drives the title — "balance hit zero" vs "equity (mark-to-market) hit
  // zero" feels different to the user. Equity dropping while balance is
  // still positive means open positions can recover; balance dropping
  // means closed P&L has wiped them.
  const triggeredBy: "balance" | "equity" = balance <= 0 ? "balance" : "equity";
  return (
    // No-op onOpenChange + showCloseButton=false force the user to pick one
    // of the two buttons. base-ui Dialog is fully controlled here, so ESC
    // and click-outside attempts just trigger this handler — which does
    // nothing — leaving ``open`` truthy.
    <Dialog open={open} onOpenChange={() => { /* forced choice */ }}>
      <DialogContent className="sm:max-w-md" showCloseButton={false}>
        <DialogHeader>
          <DialogTitle>
            {triggeredBy === "balance"
              ? t("backtest.gameOver.balanceTitle")
              : t("backtest.gameOver.equityTitle")}
          </DialogTitle>
        </DialogHeader>
        <div className="space-y-2 text-sm">
          <p className="text-muted-foreground">
            {t("backtest.gameOver.body")}
          </p>
          <div className="grid grid-cols-2 gap-2 pt-2">
            <div>
              <div className="text-xs text-muted-foreground">{t("backtest.balance")}</div>
              <div className={`tabular-nums font-semibold ${balance < 0 ? "text-red-600" : ""}`}>
                {balance.toFixed(2)} {currency}
              </div>
            </div>
            <div>
              <div className="text-xs text-muted-foreground">{t("backtest.equity")}</div>
              <div className={`tabular-nums font-semibold ${equity < 0 ? "text-red-600" : ""}`}>
                {equity.toFixed(2)} {currency}
              </div>
            </div>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onCancel} disabled={isClosingOut}>
            {isClosingOut ? t("backtest.gameOver.saving") : t("common.cancel")}
          </Button>
          <Button onClick={onResetAndRestart} disabled={isClosingOut}>
            {t("backtest.gameOver.restart")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

