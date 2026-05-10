"use client";

import { useEffect, useMemo, useRef } from "react";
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
  const lastFittedKeyRef = useRef<string>("");
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || candles.length === 0) return;
    const key = `${candles[0].time}-${candles[candles.length - 1].time}`;
    if (key === lastFittedKeyRef.current) return;
    lastFittedKeyRef.current = key;
    chart.timeScale().setVisibleRange({
      from: candles[0].time as UTCTimestamp,
      to: candles[candles.length - 1].time as UTCTimestamp,
    });
  }, [candles]);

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

  return <div ref={containerRef} style={{ width: "100%", height }} />;
}
