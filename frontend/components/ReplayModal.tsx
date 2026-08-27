"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Loader2, Pause, Play, SkipBack, SkipForward } from "lucide-react";
import dynamic from "next/dynamic";

import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { findEventCandleIndex, minTimeframe, tfIndex, useReplayResolve, useSimulatorCandles } from "@/lib/simulator";
import { Trade, SimulatorTimeframe } from "@/lib/types";
import { useT } from "@/lib/useT";
import { useCurrency } from "@/lib/useCurrency";

// TradeChart pulls in lightweight-charts (~150KB). Loading it only when the
// modal renders keeps the trades-list bundle slim for users who never use
// Replay. ssr:false avoids a needless server render of a chart.
const TradeChart = dynamic(() => import("./TradeChart"), { ssr: false });

interface Props {
  trade: Trade;
  open: boolean;
  onClose: () => void;
}

const TIMEFRAMES: SimulatorTimeframe[] = ["M1", "M5", "M15", "H1", "H4", "D1"];
const TIMEFRAME_MS: Record<SimulatorTimeframe, number> = {
  M1: 60_000,
  M5: 5 * 60_000,
  M15: 15 * 60_000,
  H1: 60 * 60_000,
  H4: 4 * 60 * 60_000,
  D1: 24 * 60 * 60_000,
  // Weekly/Monthly are visible in the picker but not realistically useful
  // for trade replay (the bar usually contains the whole trade); included
  // here purely to satisfy the exhaustive Record<SimulatorTimeframe>.
  W1: 7 * 24 * 60 * 60_000,
  MN1: 30 * 24 * 60 * 60_000,
};

const SPEEDS = [1, 2, 5, 10] as const;
type Speed = (typeof SPEEDS)[number];

// Broker server timezones. Trade timestamps stored in the journal are in the
// broker's server time, which we subtract here to recover UTC for the
// Dukascopy fetch. Listed in numeric order west → east; the parenthetical
// hints flag the brokers most likely to use each offset so the user can
// recognize their setup at a glance. Half-hour zones (India 5:30,
// Newfoundland -3:30) are intentionally omitted — no major FX/crypto broker
// settles bars on them; if it ever matters, add them later.
const BROKER_TZS: { value: number; label: string }[] = [
  { value: -480, label: "GMT-8 (US Pacific)" },
  { value: -420, label: "GMT-7 (US Mountain)" },
  { value: -360, label: "GMT-6 (US Central)" },
  { value: -300, label: "GMT-5 (NY winter / EST)" },
  { value: -240, label: "GMT-4 (NY summer / EDT — OANDA)" },
  { value: -180, label: "GMT-3 (Brazil / Argentina)" },
  { value: -120, label: "GMT-2 (Mid-Atlantic)" },
  { value: -60,  label: "GMT-1 (Azores / Cape Verde)" },
  { value: 0,    label: "UTC (crypto / Binance / Bybit)" },
  { value: 60,   label: "GMT+1 (Central Europe winter)" },
  { value: 120,  label: "GMT+2 (MT5 winter / EET)" },
  { value: 180,  label: "GMT+3 (MT5 summer / Moscow)" },
  { value: 240,  label: "GMT+4 (Dubai)" },
  { value: 300,  label: "GMT+5 (Pakistan)" },
  { value: 420,  label: "GMT+7 (Bangkok / Jakarta)" },
  { value: 480,  label: "GMT+8 (HK / Singapore / China / Perth)" },
  { value: 540,  label: "GMT+9 (Tokyo / Seoul)" },
  { value: 600,  label: "GMT+10 (Sydney AEST / Brisbane)" },
  { value: 660,  label: "GMT+11 (Sydney AEDT)" },
  { value: 720,  label: "GMT+12 (Auckland)" },
];

function brokerTzKey(accountId: number) {
  return `replay-broker-tz-${accountId}`;
}

// Returns null when the user has never picked a timezone for this account —
// distinct from a deliberate UTC (0) choice. Null drives the "pick a timezone"
// banner + highlighted selector; the chart still renders provisionally at UTC.
function loadBrokerTz(accountId: number): number | null {
  if (typeof window === "undefined") return null;
  const raw = window.localStorage.getItem(brokerTzKey(accountId));
  if (raw == null) return null;
  const n = Number(raw);
  return Number.isFinite(n) ? n : null;
}

// Per-tick base interval. At 1× speed we reveal one new candle every 700ms;
// 10× brings that down to 70ms. Tweaked to feel like a fast scroll, not a
// stop-motion film.
const BASE_TICK_MS = 700;

// Window split into three regions, all in candles of the active timeframe:
//   [ ──── CONTEXT_PRELOADED ──── │ ── CONTEXT_BEFORE ── │ trade │ CONTEXT_AFTER ]
//                visible at open               animated from Play
// PRELOADED gives the user enough chart history to read the market context
// without watching it tick by; BEFORE+trade+AFTER is the actual replay.
const CONTEXT_PRELOADED = 200;
const CONTEXT_BEFORE = 50;
const CONTEXT_AFTER = 20;

/** ISO 8601 in UTC for the candles API. ``toISOString`` always emits a
 *  trailing ``Z`` — keeping it makes the timezone unambiguous on the wire
 *  and matches what FastAPI parses cleanly. */
function isoUtc(d: Date): string {
  return d.toISOString();
}

export default function ReplayModal({ trade, open, onClose }: Props) {
  const t = useT();
  const { format } = useCurrency();
  const resolve = useReplayResolve(open ? trade.symbol : null);

  const [brokerTzMin, setBrokerTzMin] = useState<number | null>(() => loadBrokerTz(trade.account_id));
  const tzChosen = brokerTzMin != null;
  // While unset, render provisionally at UTC (0) and warn via the banner.
  const effTz = brokerTzMin ?? 0;

  // Stored trade times are in the broker's server timezone. Subtract the
  // chosen offset to get true UTC, then anchor the candle window off that.
  // Both open and close shift together — the duration stays unchanged.
  const openMs = useMemo(
    () => new Date(trade.open_time).getTime() - effTz * 60_000,
    [trade.open_time, effTz],
  );
  const closeMs = useMemo(
    () => (trade.close_time
      ? new Date(trade.close_time).getTime() - effTz * 60_000
      : openMs + 60 * 60_000),
    [trade.close_time, openMs, effTz],
  );
  const durationMs = Math.max(closeMs - openMs, 60_000);
  const minTf = useMemo(() => minTimeframe(durationMs), [durationMs]);
  const allowedTimeframes = useMemo(
    () => TIMEFRAMES.filter((x) => tfIndex(x) >= tfIndex(minTf)),
    [minTf],
  );

  const [tf, setTf] = useState<SimulatorTimeframe>(() => minTimeframe(durationMs));
  const [speed, setSpeed] = useState<Speed>(2);
  const [playing, setPlaying] = useState(false);
  const [revealed, setRevealed] = useState(0);

  // Clamp ``tf`` up to the minimum allowed for the current trade. Needed
  // because ReplayModal stays mounted across trade prop changes (parent
  // doesn't key it), so a TF picked for a 3-hour scalp can outlive a switch
  // to a 2-week swing where that TF is no longer in the dropdown. Done as
  // derived-state during render — the lower-down "snapshot" effect catches
  // the resulting tf change and resets playback accordingly.
  const [prevDurationMs, setPrevDurationMs] = useState(durationMs);
  if (prevDurationMs !== durationMs) {
    setPrevDurationMs(durationMs);
    if (tfIndex(tf) < tfIndex(minTf)) setTf(minTf);
  }

  // Reset playback whenever the timeframe or modal-open changes. Done with a
  // "previous-prop" snapshot during render rather than an effect — keeps the
  // reset synchronous so the chart never paints a stale revealed count.
  const [snapshot, setSnapshot] = useState({ tf, open });
  if (snapshot.tf !== tf || snapshot.open !== open) {
    setSnapshot({ tf, open });
    setRevealed(0);
    setPlaying(false);
  }

  const tfMs = TIMEFRAME_MS[tf];
  const fromMs = openMs - (CONTEXT_PRELOADED + CONTEXT_BEFORE) * tfMs;
  const toMs = closeMs + CONTEXT_AFTER * tfMs;

  const candlesQuery = useSimulatorCandles({
    symbol: resolve.data?.canonical ?? null,
    timeframe: tf,
    from: isoUtc(new Date(fromMs)),
    to: isoUtc(new Date(toMs)),
    enabled: open && resolve.data?.supported === true,
  });

  // Stable empty-array reference so dependent effects/renders don't re-run
  // on every render while data is loading.
  const candles = useMemo(() => candlesQuery.data?.candles ?? [], [candlesQuery.data]);

  // Index where the animated zone begins. Computed off the actual entry
  // candle so the "50 bars before entry" leadup stays correct even when
  // Dukascopy returned fewer pre-trade candles than we asked for (weekend
  // gaps, end-of-history). Uses the same containing-candle convention as
  // TradeChart so the slider and entry arrow line up to the same bar.
  const playbackStart = useMemo(() => {
    if (candles.length === 0) return 0;
    const entryIdx = findEventCandleIndex(candles, Math.floor(openMs / 1000));
    if (entryIdx < 0) return Math.min(CONTEXT_PRELOADED, candles.length);
    return Math.max(0, entryIdx - CONTEXT_BEFORE);
  }, [candles, openMs]);

  // Auto-advance on play. Reveals one candle per tick; pauses automatically
  // when the end of the window is reached so the user doesn't have to hit
  // pause themselves. Speed change re-arms the interval at the new cadence.
  const tickRef = useRef<ReturnType<typeof setInterval> | null>(null);
  useEffect(() => {
    if (tickRef.current) clearInterval(tickRef.current);
    if (!playing || candles.length === 0) return;
    const intervalMs = Math.max(40, BASE_TICK_MS / speed);
    tickRef.current = setInterval(() => {
      setRevealed((r) => {
        const next = r + 1;
        if (next >= candles.length) {
          setPlaying(false);
          return candles.length;
        }
        return next;
      });
    }, intervalMs);
    return () => {
      if (tickRef.current) clearInterval(tickRef.current);
    };
  }, [playing, speed, candles.length]);

  // Seed the playhead at the start of the animated zone (50 candles before
  // entry). Re-seeds whenever the loaded window changes — modal open, TF
  // switch, broker-tz change all flip the candle data.
  const [seedKey, setSeedKey] = useState<{ open: boolean; first: number | null }>({ open, first: null });
  const firstCandleTime = candles[0]?.time ?? null;
  if (open && (seedKey.open !== open || seedKey.first !== firstCandleTime) && candles.length > 0) {
    setSeedKey({ open, first: firstCandleTime });
    setRevealed(playbackStart);
  } else if (!open && seedKey.open) {
    setSeedKey({ open: false, first: null });
  }

  const skipToEntry = () => {
    const entrySec = Math.floor(openMs / 1000);
    const idx = candles.findIndex((c) => c.time >= entrySec);
    setRevealed(idx >= 0 ? idx + 1 : 1);
  };
  const skipToExit = () => {
    const exitSec = Math.floor(closeMs / 1000);
    const idx = candles.findIndex((c) => c.time >= exitSec);
    setRevealed(idx >= 0 ? idx + 1 : candles.length);
  };

  const supported = resolve.data?.supported === true;
  const canonical = resolve.data?.canonical ?? null;

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      {/* Match TradeModal sizing (95vw / 90vh) so the page behind is covered
          and the chart has room to breathe. The thin global Dialog overlay
          (bg-black/10) doesn't dim much on its own. */}
      <DialogContent className="w-[95vw] max-w-[95vw] sm:max-w-6xl h-[90vh] max-h-[90vh] flex flex-col overflow-hidden">
        <DialogHeader className="shrink-0">
          <DialogTitle>
            {t("replay.title")}{canonical ? ` — ${canonical}` : ""}
          </DialogTitle>
        </DialogHeader>

        {!supported && resolve.isFetched && (
          <div className="text-sm text-muted-foreground py-8 text-center">
            {/* 403 = backend rejected because the user's plan doesn't include
                Replay. Anything else (including a 200 with supported=false)
                means we just don't have data for that symbol. */}
            {(resolve.error as { response?: { status?: number } } | null)?.response?.status === 403
              ? t("replay.proRequired")
              : t("replay.symbolNotSupported", { symbol: trade.symbol })}
          </div>
        )}

        {supported && (
          <>
            {/* Two columns: badges wrap freely on the left; the timezone/TF/
                speed controls stay pinned top-right (shrink-0) so a long list of
                confluences can't push them onto their own ragged line. */}
            <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-3 text-sm">
              <div className="flex flex-wrap items-center gap-2 min-w-0">
                <Badge label={trade.symbol} />
              <Badge label={trade.direction.toUpperCase()} tone={trade.direction === "buy" ? "green" : "red"} />
              {trade.profit_loss != null && (
                <Badge
                  label={format(trade.profit_loss, trade.currency || undefined)}
                  tone={trade.profit_loss >= 0 ? "green" : "red"}
                />
              )}

              {/* Trade confluences with their stored colors — same chips as
                  the trades table so users instantly recognise the setup. */}
              {trade.confluences.map((c) => (
                <ConfluenceBadge key={c.id} name={c.name} color={c.color} />
              ))}
              </div>

              <div className="flex flex-wrap items-center gap-2 sm:shrink-0">
                <Select
                  value={brokerTzMin == null ? "" : String(brokerTzMin)}
                  onValueChange={(v) => {
                    if (v == null || v === "") return;
                    const n = Number(v);
                    setBrokerTzMin(n);
                    // Remember per account so the user only sets it once.
                    if (typeof window !== "undefined") {
                      window.localStorage.setItem(brokerTzKey(trade.account_id), String(n));
                    }
                  }}
                >
                  {/* Until a timezone is chosen, ring + pulse the trigger so the
                      eye is drawn here (paired with the banner above the chart). */}
                  <SelectTrigger
                    className={`w-full sm:w-56 ${tzChosen ? "" : "ring-2 ring-amber-500 motion-safe:animate-pulse"}`}
                    title={t("replay.brokerTz")}
                  >
                    {/* @base-ui/react Select.Value accepts a render fn that
                        gets the currently selected value — needed because
                        the bare ``<SelectValue />`` would just print "180"
                        instead of the human label. Falsy value → placeholder. */}
                    <SelectValue placeholder={t("replay.tzSelectPlaceholder")}>
                      {(v) => (v ? (BROKER_TZS.find((x) => String(x.value) === v)?.label ?? v) : t("replay.tzSelectPlaceholder"))}
                    </SelectValue>
                  </SelectTrigger>
                  <SelectContent>
                    {BROKER_TZS.map((x) => (
                      <SelectItem key={x.value} value={String(x.value)} label={x.label}>
                        {x.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>

                <Select value={tf} onValueChange={(v) => setTf(v as SimulatorTimeframe)}>
                  <SelectTrigger className="w-24"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {allowedTimeframes.map((x) => (
                      <SelectItem key={x} value={x} label={x}>{x}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>

                <Select value={String(speed)} onValueChange={(v) => setSpeed(Number(v) as Speed)}>
                  <SelectTrigger className="w-20">
                    {/* @base-ui Select.Value would print bare "2" without
                        the render fn — show "2×" so the trigger matches the
                        items. */}
                    <SelectValue>{(v) => `${v}×`}</SelectValue>
                  </SelectTrigger>
                  <SelectContent>
                    {SPEEDS.map((x) => (
                      <SelectItem key={x} value={String(x)} label={`${x}×`}>{x}×</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>

            {/* Prominent, dismissed-by-action banner: stays until the user
                actually picks a timezone (no "got it" — selecting IS the ack).
                w-fit so it hugs its text instead of stretching into a half-empty
                bar; single compact line. */}
            {!tzChosen && (
              <div className="mt-3 flex w-fit max-w-full items-center gap-2 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-amber-600 dark:text-amber-400">
                <AlertTriangle size={15} className="shrink-0" />
                <p className="text-xs sm:text-sm">
                  <span className="font-medium">{t("replay.tzWarning")}</span>
                  <span className="opacity-90"> — {t("replay.tzBanner")}</span>
                </p>
              </div>
            )}

            <div className="mt-3 flex-1 min-h-0 rounded-md overflow-hidden border border-border bg-card">
              {candlesQuery.isLoading ? (
                <div className="h-full flex items-center justify-center">
                  <Loader2 className="animate-spin text-muted-foreground" />
                </div>
              ) : candles.length === 0 ? (
                <div className="h-full flex items-center justify-center text-sm text-muted-foreground">
                  {t("replay.noData")}
                </div>
              ) : (
                <ChartLazy
                  candles={candles}
                  visible={revealed}
                  trade={trade}
                  openMs={openMs}
                  closeMs={trade.close_time ? closeMs : null}
                />
              )}
            </div>

            <div className="mt-3 flex items-center gap-2">
              <Button variant="ghost" size="sm" onClick={skipToEntry} disabled={candles.length === 0}>
                <SkipBack size={16} />
              </Button>
              <Button
                variant="default"
                size="sm"
                onClick={() => setPlaying((p) => !p)}
                disabled={candles.length === 0 || revealed >= candles.length}
              >
                {playing ? <Pause size={16} /> : <Play size={16} />}
                <span className="ml-1.5">{playing ? t("replay.pause") : t("replay.play")}</span>
              </Button>
              <Button variant="ghost" size="sm" onClick={skipToExit} disabled={candles.length === 0}>
                <SkipForward size={16} />
              </Button>

              {/* Slider spans only the animated tail (CONTEXT_BEFORE + trade
                  + CONTEXT_AFTER). The preloaded context is always visible
                  and not part of playback progress. Range starts at the
                  computed ``playbackStart`` so the slider lines up with
                  the actual entry candle no matter how many bars Dukascopy
                  returned for the lead-up. */}
              <input
                type="range"
                min={playbackStart}
                max={candles.length}
                value={Math.max(revealed, playbackStart)}
                onChange={(e) => {
                  setPlaying(false);
                  setRevealed(Number(e.target.value));
                }}
                className="flex-1 accent-blue-500"
              />

              <span className="text-xs text-muted-foreground w-20 text-right tabular-nums">
                {Math.max(0, revealed - playbackStart)}
                {" / "}
                {Math.max(0, candles.length - playbackStart)}
              </span>
            </div>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

function Badge({ label, tone }: { label: string; tone?: "green" | "red" | "neutral" }) {
  const cls =
    tone === "green" ? "bg-green-500/15 text-green-500 border-green-500/30" :
    tone === "red"   ? "bg-red-500/15 text-red-500 border-red-500/30" :
                       "bg-muted text-muted-foreground border-border";
  return (
    <span className={`px-2 py-0.5 rounded border text-xs font-medium ${cls}`}>{label}</span>
  );
}

/** Confluence chip in the trade's stored color. Matches the chip style used
 *  in the trades table and TradeModal (same alpha steps, same dot prefix)
 *  so the same setup looks identical wherever it surfaces. */
function ConfluenceBadge({ name, color }: { name: string; color: string }) {
  return (
    <span
      className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded border text-xs font-medium"
      style={{
        backgroundColor: color + "33",
        borderColor: color + "55",
        color: color,
      }}
    >
      <span className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: color }} />
      {name}
    </span>
  );
}

function ChartLazy({
  candles,
  visible,
  trade,
  openMs,
  closeMs,
}: {
  candles: { time: number; open: number; high: number; low: number; close: number; volume: number }[];
  visible: number;
  trade: Trade;
  openMs: number;
  closeMs: number | null;
}) {
  return (
    <TradeChart
      candles={candles}
      visibleCount={visible}
      entryPrice={trade.entry_price}
      stopLoss={trade.stop_loss}
      takeProfit={trade.take_profit}
      exitPrice={trade.exit_price}
      entryTime={Math.floor(openMs / 1000)}
      exitTime={closeMs != null ? Math.floor(closeMs / 1000) : null}
      direction={trade.direction}
    />
  );
}
