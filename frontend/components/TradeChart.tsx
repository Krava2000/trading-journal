"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  createChart,
  createSeriesMarkers,
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  IChartApi,
  ISeriesApi,
  IPriceLine,
  ISeriesMarkersPluginApi,
  LineStyle,
  Time,
  UTCTimestamp,
} from "lightweight-charts";

import { useThemeStore } from "@/store/theme";
import { Candle, TradeDirection } from "@/lib/types";
import { findEventCandleIndex } from "@/lib/simulator";

// Visual tuning for the trade zones. Outer = static target (TP/SL); inner =
// dynamic favorable/adverse excursion. Inner sits on top with a higher
// alpha so the contrast reads as "how far we got toward the goal".
const ZONE_OUTER_ALPHA = 0.10;
const ZONE_OUTER_BORDER_ALPHA = 0.45;
const ZONE_INNER_ALPHA = 0.30;
const ZONE_MIN_HEIGHT_PX = 0.5;  // anything thinner than this is visual noise
const ZONE_MIN_WIDTH_PX = 1;     // entry-only state still wants a 1px sliver

interface ZoneRect {
  left: number;
  top: number;
  width: number;
  height: number;
}

export interface TradeChartProps {
  /** OHLCV bars in chronological order. Time is UNIX seconds (UTC). */
  candles: Candle[];
  /** Number of candles to reveal from the start of the array. ``undefined``
   *  means "show all" (used outside replay/playback contexts). */
  visibleCount?: number;
  /** Trade overlays. All optional — we only draw what's provided. */
  entryPrice?: number | null;
  stopLoss?: number | null;
  takeProfit?: number | null;
  exitPrice?: number | null;
  entryTime?: number | null;     // UNIX seconds; arrow appears once playback reveals the entry candle
  exitTime?: number | null;      // UNIX seconds; arrow appears once playback reveals the exit candle
  direction?: TradeDirection;
  /** Pixel height. Pass ``"100%"`` to fill the parent (parent must have a
   *  bounded height — autoSize relies on a non-collapsing container). */
  height?: number | string;
}

/** Shared candlestick chart used by Trade Replay (Phase 1) and the Trade
 *  Simulator (Phase 2). Pure presentational: parent drives playback by
 *  bumping ``visibleCount``. The component creates the chart once and
 *  reuses it for subsequent updates, which keeps zoom/pan state stable. */
export default function TradeChart({
  candles,
  visibleCount,
  entryPrice,
  stopLoss,
  takeProfit,
  exitPrice,
  entryTime,
  exitTime,
  direction,
  height = "100%",
}: TradeChartProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const markersRef = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const linesRef = useRef<IPriceLine[]>([]);
  const theme = useThemeStore((s) => s.theme);
  const [zones, setZones] = useState<{
    profitOuter?: ZoneRect;   // entry → TP target (static, light fill)
    profitInner?: ZoneRect;   // entry → favorable extreme (dynamic, saturated)
    lossOuter?: ZoneRect;     // entry → SL target (static, light fill)
    lossInner?: ZoneRect;     // entry → adverse extreme (dynamic, saturated)
  }>({});

  // ── Chart lifecycle ───────────────────────────────────────────────────────
  // Create once on mount, dispose on unmount. Theme + size changes are handled
  // by separate effects so the underlying chart instance lives across them.
  useEffect(() => {
    if (!containerRef.current) return;
    const chart = createChart(containerRef.current, {
      autoSize: true,
      crosshair: { mode: CrosshairMode.Normal },
      timeScale: { timeVisible: true, secondsVisible: false, borderVisible: false },
      rightPriceScale: { borderVisible: false },
      grid: {
        vertLines: { color: "rgba(127,127,127,0.10)" },
        horzLines: { color: "rgba(127,127,127,0.10)" },
      },
    });
    const series = chart.addSeries(CandlestickSeries, {
      upColor: "#16a34a",
      downColor: "#dc2626",
      borderUpColor: "#16a34a",
      borderDownColor: "#dc2626",
      wickUpColor: "#16a34a",
      wickDownColor: "#dc2626",
    });
    chartRef.current = chart;
    seriesRef.current = series;

    return () => {
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
      markersRef.current = null;
      linesRef.current = [];
    };
  }, []);

  // Re-theme without recreating the chart — applyOptions does a shallow merge.
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    const isDark = theme === "dark";
    chart.applyOptions({
      layout: {
        background: { type: ColorType.Solid, color: isDark ? "#0a0a0a" : "#ffffff" },
        textColor: isDark ? "#d4d4d8" : "#27272a",
      },
    });
  }, [theme]);

  // ── Data ──────────────────────────────────────────────────────────────────
  // Slice the candle array up-front so React re-renders during playback are
  // proportional to ``visibleCount`` rather than the full window every tick.
  const visible = useMemo(() => {
    const n = visibleCount ?? candles.length;
    return candles.slice(0, Math.max(0, Math.min(n, candles.length)));
  }, [candles, visibleCount]);

  // Pin the y-axis to the full window's price range. Without this the price
  // scale rubber-bands as new highs/lows appear during playback, which feels
  // janky. Re-installs whenever the underlying candle window changes.
  useEffect(() => {
    const series = seriesRef.current;
    if (!series || candles.length === 0) return;
    let lo = Infinity;
    let hi = -Infinity;
    for (const c of candles) {
      if (c.low < lo) lo = c.low;
      if (c.high > hi) hi = c.high;
    }
    // Tiny vertical padding so the extreme candles aren't flush with the edge.
    const pad = (hi - lo) * 0.04 || 1;
    series.applyOptions({
      autoscaleInfoProvider: () => ({
        priceRange: { minValue: lo - pad, maxValue: hi + pad },
      }),
    });
  }, [candles]);

  useEffect(() => {
    const series = seriesRef.current;
    if (!series) return;
    series.setData(
      visible.map((c) => ({
        time: c.time as UTCTimestamp,
        open: c.open,
        high: c.high,
        low: c.low,
        close: c.close,
      })),
    );
  }, [visible]);

  // First-paint zoom: pin the time scale to the *full* window so playback
  // reveals candles into a fixed viewport rather than scrolling the chart
  // every tick. Re-pins whenever a new candle window arrives (e.g. when the
  // user switches timeframe).
  //
  // Bails when the series has no data yet — ``setVisibleRange`` throws
  // "Value is null" if called before ``setData`` lands its first non-empty
  // batch, which can happen on the initial render where ``revealed`` is 0.
  // ``fitContent`` is a safe fallback if lightweight-charts decides the
  // requested range is invalid for any other reason.
  const lastFittedKeyRef = useRef<string>("");
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || candles.length === 0 || visible.length === 0) return;
    const key = `${candles[0].time}-${candles[candles.length - 1].time}`;
    if (key === lastFittedKeyRef.current) return;
    try {
      chart.timeScale().setVisibleRange({
        from: candles[0].time as UTCTimestamp,
        to: candles[candles.length - 1].time as UTCTimestamp,
      });
      lastFittedKeyRef.current = key;
    } catch {
      chart.timeScale().fitContent();
    }
  }, [candles, visible.length]);

  // ── Price lines (entry / SL / TP / exit) ──────────────────────────────────
  useEffect(() => {
    const series = seriesRef.current;
    if (!series) return;
    // Wipe any previous lines before drawing the new set — re-using lines
    // across price changes is fiddlier than just rebuilding on every diff.
    for (const line of linesRef.current) series.removePriceLine(line);
    linesRef.current = [];

    const add = (price: number, color: string, title: string) => {
      const line = series.createPriceLine({
        price,
        color,
        lineWidth: 1,
        lineStyle: LineStyle.Solid,
        axisLabelVisible: true,
        title,
      });
      linesRef.current.push(line);
    };

    if (entryPrice != null) add(entryPrice, "#3b82f6", "Entry");
    if (stopLoss   != null) add(stopLoss,   "#dc2626", "SL");
    if (takeProfit != null) add(takeProfit, "#16a34a", "TP");
    if (exitPrice  != null) add(exitPrice,  "#a855f7", "Exit");
  }, [entryPrice, stopLoss, takeProfit, exitPrice]);

  // ── Entry / Exit markers ──────────────────────────────────────────────────
  // Each marker is pinned to the candle that contains the trade event (the
  // last candle whose timestamp is <= the event time). The marker only
  // appears once playback has actually revealed that candle — otherwise the
  // arrow would slide along the leading edge of playback and lie about when
  // the trade happened. Vertical position uses ``aboveBar`` / ``belowBar``;
  // the actual price level is shown via the entry/exit horizontal lines.
  useEffect(() => {
    const series = seriesRef.current;
    if (!series) return;

    const list: { time: UTCTimestamp; position: "belowBar" | "aboveBar"; color: string; shape: "arrowUp" | "arrowDown"; text: string }[] = [];

    const findEventCandleIdx = (t: number): number => {
      let idx = -1;
      for (let i = 0; i < candles.length; i++) {
        if (candles[i].time <= t) idx = i;
        else break;
      }
      return idx;
    };

    const isBuy = direction === "buy";

    if (entryTime != null) {
      const idx = findEventCandleIdx(entryTime);
      // Show only when playback has revealed the entry candle.
      if (idx >= 0 && visible.length > idx) {
        list.push({
          time: candles[idx].time as UTCTimestamp,
          position: isBuy ? "belowBar" : "aboveBar",
          color: "#3b82f6",
          shape: isBuy ? "arrowUp" : "arrowDown",
          text: "Entry",
        });
      }
    }

    if (exitTime != null) {
      const idx = findEventCandleIdx(exitTime);
      if (idx >= 0 && visible.length > idx) {
        // Exit closes the position — flip the arrow direction relative to entry.
        list.push({
          time: candles[idx].time as UTCTimestamp,
          position: isBuy ? "aboveBar" : "belowBar",
          color: "#a855f7",
          shape: isBuy ? "arrowDown" : "arrowUp",
          text: "Exit",
        });
      }
    }

    if (markersRef.current) {
      markersRef.current.setMarkers(list);
    } else {
      markersRef.current = createSeriesMarkers(series, list);
    }
  }, [candles, visible.length, entryTime, exitTime, direction]);

  // ── Nested trade zones ─────────────────────────────────────────────────────
  // Two pairs of overlapping rectangles, both spanning entry → exit (or
  // entry → playback cursor while the trade is still "running"):
  //   OUTER (light fill)  — entry → TP / entry → SL: static targets, the
  //     full theoretical range of the trade.
  //   INNER (saturated)   — entry → favorable / adverse extreme: how far
  //     the trade actually got. Grows as Play advances and the price
  //     stretches further toward the target (or retraces).
  // The contrast makes "in profit" and "in drawdown" obvious at a glance:
  // the more the inner zone fills the outer, the closer to TP / SL we are.
  // Implemented as HTML overlays via timeToCoordinate / priceToCoordinate
  // (lightweight-charts has no first-class rectangle primitive).
  useEffect(() => {
    const chart = chartRef.current;
    const series = seriesRef.current;
    if (!chart || !series) return;

    const compute = () => {
      if (entryPrice == null || entryTime == null || candles.length === 0 || visible.length === 0) {
        setZones({});
        return;
      }
      const entryIdx = findEventCandleIndex(candles, entryTime);
      if (entryIdx < 0 || entryIdx >= visible.length) {
        setZones({});
        return;
      }

      // End of zone: exit candle if revealed, else last revealed candle.
      let endIdx = visible.length - 1;
      if (exitTime != null) {
        const exitIdx = findEventCandleIndex(candles, exitTime);
        if (exitIdx >= 0 && exitIdx < visible.length) endIdx = exitIdx;
      }

      // Favorable / adverse extremes within [entry, end]. Bounded against
      // entry so the inner rectangle always contains the entry line.
      let minLow = entryPrice;
      let maxHigh = entryPrice;
      for (let i = entryIdx; i <= endIdx; i++) {
        if (candles[i].low < minLow) minLow = candles[i].low;
        if (candles[i].high > maxHigh) maxHigh = candles[i].high;
      }
      const isBuy = direction === "buy";
      let favorableExtreme = isBuy ? maxHigh : minLow;
      let adverseExtreme = isBuy ? minLow : maxHigh;

      // Clamp inner extremes to the corresponding outer target so the
      // saturated rectangle never sticks out past the light-fill outer.
      // Buy: favorable up, capped by TP; adverse down, floored by SL.
      // Sell: favorable down, floored by TP; adverse up, capped by SL.
      if (takeProfit != null) {
        favorableExtreme = isBuy
          ? Math.min(favorableExtreme, takeProfit)
          : Math.max(favorableExtreme, takeProfit);
      }
      if (stopLoss != null) {
        adverseExtreme = isBuy
          ? Math.max(adverseExtreme, stopLoss)
          : Math.min(adverseExtreme, stopLoss);
      }

      const ts = chart.timeScale();
      const x1 = ts.timeToCoordinate(candles[entryIdx].time as UTCTimestamp);
      const x2 = ts.timeToCoordinate(candles[endIdx].time as UTCTimestamp);
      if (x1 == null || x2 == null) {
        setZones({});
        return;
      }
      const left = Math.min(x1, x2);
      const width = Math.max(ZONE_MIN_WIDTH_PX, Math.abs(x2 - x1));

      const yEntry = series.priceToCoordinate(entryPrice);
      if (yEntry == null) {
        setZones({});
        return;
      }

      const rectBetween = (yA: number, yB: number): ZoneRect | undefined => {
        const top = Math.min(yA, yB);
        const bottom = Math.max(yA, yB);
        if (bottom - top <= ZONE_MIN_HEIGHT_PX) return undefined;
        return { left, top, width, height: bottom - top };
      };

      const next: typeof zones = {};

      if (takeProfit != null) {
        const yTP = series.priceToCoordinate(takeProfit);
        if (yTP != null) next.profitOuter = rectBetween(yEntry, yTP);
      }
      if (stopLoss != null) {
        const ySL = series.priceToCoordinate(stopLoss);
        if (ySL != null) next.lossOuter = rectBetween(yEntry, ySL);
      }
      const yFav = series.priceToCoordinate(favorableExtreme);
      if (yFav != null) next.profitInner = rectBetween(yEntry, yFav);
      const yAdv = series.priceToCoordinate(adverseExtreme);
      if (yAdv != null) next.lossInner = rectBetween(yEntry, yAdv);

      setZones(next);
    };

    // Defer compute to the next frame: ``timeToCoordinate`` returns null
    // until the chart has finished its layout, which doesn't happen until
    // after the React commit that ran ``setData`` / ``setVisibleRange``.
    // Without this defer, the *first* compute on mount would silently bail
    // and the zones would never appear until something else (resize, pan)
    // forced a recompute.
    let raf = 0;
    const schedule = () => {
      if (raf) cancelAnimationFrame(raf);
      raf = requestAnimationFrame(compute);
    };
    schedule();

    // Recompute on pan/zoom (logical fires more reliably on initial render
    // than time-range), on chart size changes, and on container resize.
    const ts = chart.timeScale();
    ts.subscribeVisibleTimeRangeChange(schedule);
    ts.subscribeVisibleLogicalRangeChange(schedule);
    const ro = containerRef.current ? new ResizeObserver(schedule) : null;
    if (ro && containerRef.current) ro.observe(containerRef.current);

    return () => {
      cancelAnimationFrame(raf);
      ts.unsubscribeVisibleTimeRangeChange(schedule);
      ts.unsubscribeVisibleLogicalRangeChange(schedule);
      ro?.disconnect();
    };
  }, [candles, visible, entryTime, exitTime, entryPrice, takeProfit, stopLoss, direction]);

  return (
    <div style={{ width: "100%", height, position: "relative" }}>
      <div ref={containerRef} style={{ width: "100%", height: "100%" }} />
      {/* Outer (TP/SL targets, light fill) painted first under the inner
          (favorable/adverse excursion, saturated). zIndex above the chart
          canvas so the candles aren't covering the fills. */}
      {zones.profitOuter && (
        <div
          style={{
            position: "absolute",
            left: zones.profitOuter.left,
            top: zones.profitOuter.top,
            width: zones.profitOuter.width,
            height: zones.profitOuter.height,
            backgroundColor: `rgba(22, 163, 74, ${ZONE_OUTER_ALPHA})`,
            border: `1px dashed rgba(22, 163, 74, ${ZONE_OUTER_BORDER_ALPHA})`,
            pointerEvents: "none",
            zIndex: 5,
          }}
        />
      )}
      {zones.lossOuter && (
        <div
          style={{
            position: "absolute",
            left: zones.lossOuter.left,
            top: zones.lossOuter.top,
            width: zones.lossOuter.width,
            height: zones.lossOuter.height,
            backgroundColor: `rgba(220, 38, 38, ${ZONE_OUTER_ALPHA})`,
            border: `1px dashed rgba(220, 38, 38, ${ZONE_OUTER_BORDER_ALPHA})`,
            pointerEvents: "none",
            zIndex: 5,
          }}
        />
      )}
      {zones.profitInner && (
        <div
          style={{
            position: "absolute",
            left: zones.profitInner.left,
            top: zones.profitInner.top,
            width: zones.profitInner.width,
            height: zones.profitInner.height,
            backgroundColor: `rgba(22, 163, 74, ${ZONE_INNER_ALPHA})`,
            pointerEvents: "none",
            zIndex: 6,
          }}
        />
      )}
      {zones.lossInner && (
        <div
          style={{
            position: "absolute",
            left: zones.lossInner.left,
            top: zones.lossInner.top,
            width: zones.lossInner.width,
            height: zones.lossInner.height,
            backgroundColor: `rgba(220, 38, 38, ${ZONE_INNER_ALPHA})`,
            pointerEvents: "none",
            zIndex: 6,
          }}
        />
      )}
    </div>
  );
}
