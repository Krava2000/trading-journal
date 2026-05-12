"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  Eraser,
  Loader2,
  MousePointer2,
  Trash2,
  Type,
} from "lucide-react";
import {
  createChart,
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  IChartApi,
  IPriceLine,
  ISeriesApi,
  LineStyle,
  UTCTimestamp,
} from "lightweight-charts";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import {
  FibIcon,
  HorizontalLineIcon,
  RectangleIcon,
  TrendlineIcon,
} from "./_icons";
import {
  DRAWING_DEFAULT_COLOR,
  DRAWING_SELECTED_COLOR,
  DrawingFloatingToolbar,
  DrawingLineSettingsDialog,
  FibSettingsDialog,
  IndicatorEditDialog,
  IndicatorsDialog,
  TextSettingsDialog,
  buildDefaultDrawingActions,
} from "./_drawing_ui";
import {
  DEFAULT_DRAWING_THICKNESS,
  DEFAULT_TEXT_FONT_SIZE,
  Drawing,
  DrawingPoint,
  FIB_LEVEL_DEFAULTS,
  Indicator,
  OpenPosition,
  PendingOrder,
  computeEMA,
  computeSMA,
} from "@/lib/backtest";
import type { Candle } from "@/lib/types";
import { useT } from "@/lib/useT";
import { useThemeStore } from "@/store/theme";

type DrawingTool = "cursor" | "trendline" | "horizontal" | "rectangle" | "fib" | "text";

// Renderer aliases — single source of truth lives in ``_drawing_ui.tsx``,
// keeping the dialog's swatch always identical to the rendered drawing.
const DRAWING_COLOR = DRAWING_DEFAULT_COLOR;

function uid(): string {
  return Math.random().toString(36).slice(2, 10);
}

// Off-screen extrapolation helpers live in a separate module so unit tests
// can import them without pulling in the lightweight-charts runtime.
import { extrapolateXForTime, extrapolateTimeForX } from "@/lib/backtest-chart-helpers";

// ── Main chart component ─────────────────────────────────────────────────────

export interface BacktestChartProps {
  candles: Candle[];
  visibleCount: number;
  // Optional partial bar appended after the fully-revealed slice. Its OHLC
  // is computed by the parent from finer-TF cached data and reflects the
  // intra-bar action the user has stepped through.
  partialBar: Candle | null;
  loading: boolean;
  openPositions: OpenPosition[];
  pendingOrders: PendingOrder[];
  // User drawings live in the workspace's session — chart just renders
  // and emits add/delete intents through these callbacks.
  drawings: Drawing[];
  onAddDrawing: (d: Drawing) => void;
  onDeleteDrawing: (id: string) => void;
  onClearDrawings: () => void;
  // Called continuously while the user drags an anchor handle on a
  // selected drawing — workspace updates the drawing's ``points[idx]``.
  onUpdateDrawingPoint: (id: string, pointIndex: number, point: DrawingPoint) => void;
  // Generic field update (e.g. fib levels, color) for the drawing's settings
  // dialog. The patch is shallow-merged into the drawing.
  onUpdateDrawing: (id: string, patch: Partial<Drawing>) => void;
  // EMA/SMA overlays. The chart recomputes them on every render against the
  // current candle slice (TF-switch → recompute against new bars).
  indicators: Indicator[];
  onAddIndicator: (ind: Indicator) => void;
  onUpdateIndicator: (id: string, patch: Partial<Indicator>) => void;
  onDeleteIndicator: (id: string) => void;
}

export default function BacktestChart({
  candles,
  visibleCount,
  partialBar,
  loading,
  openPositions,
  pendingOrders,
  drawings,
  onAddDrawing,
  onDeleteDrawing,
  onClearDrawings,
  onUpdateDrawingPoint,
  onUpdateDrawing,
  indicators,
  onAddIndicator,
  onUpdateIndicator,
  onDeleteIndicator,
}: BacktestChartProps) {
  const t = useT();
  const containerRef = useRef<HTMLDivElement | null>(null);
  // Parent of both the chart container AND the SVG overlay. We attach the
  // drawing click listener here so it catches clicks on either child —
  // attaching it directly to the chart container misses clicks that land on
  // SVG drawing elements (the SVG is a *sibling* of the chart container, not
  // a child, so events on the SVG don't propagate through the chart container).
  const chartAreaRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const linesRef = useRef<IPriceLine[]>([]);
  const theme = useThemeStore((s) => s.theme);

  // Drawing state. ``tool`` is the active drawing mode; ``draftPoint`` is
  // the first click of a two-point shape (trendline/rectangle/fib) — when
  // set, the next click commits the second point. ``hoverPoint`` drives
  // the ghost preview line that follows the cursor between clicks.
  // ``selectedId`` is the drawing the user has clicked while in cursor
  // mode — used for the Delete key and toolbar trash button.
  // ``paintTick`` is bumped on chart zoom/pan to force overlay re-render.
  const [tool, setTool] = useState<DrawingTool>("cursor");
  const [draftPoint, setDraftPoint] = useState<DrawingPoint | null>(null);
  const [hoverPoint, setHoverPoint] = useState<DrawingPoint | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [paintTick, setPaintTick] = useState(0);
  // Where the user clicked to place a text label; non-null means the modal
  // is open. Holds the chart-space point we'll attach the label to once the
  // user commits.
  const [pendingTextPoint, setPendingTextPoint] = useState<DrawingPoint | null>(null);
  const [textDraft, setTextDraft] = useState("");
  // ID of the drawing whose settings dialog is open. Drawing-specific
  // dialogs read this to gate their ``open`` prop; we keep it as a single
  // string rather than per-type flags so opening one closes the others.
  const [settingsDrawingId, setSettingsDrawingId] = useState<string | null>(null);
  // Indicators panel — main dialog (list + add) and the per-indicator
  // editor. ``editIndicatorId`` is independent so a click on a chart line
  // can pop the editor without first opening the list.
  // ``editReturnsToList`` tracks whether the editor was launched from the
  // list (so closing it should hand the user back to the list) vs from a
  // chart-line click (where the natural return is the chart itself).
  const [indicatorsDialogOpen, setIndicatorsDialogOpen] = useState(false);
  const [editIndicatorId, setEditIndicatorId] = useState<string | null>(null);
  const [editReturnsToList, setEditReturnsToList] = useState(false);

  // Active drag, if any. Two flavors:
  //  - ``point``: an anchor handle is being dragged → one point updates.
  //  - ``move``:  the body of a drawing is being dragged → all points
  //               translate together. ``offsets`` is each point's position
  //               relative to the cursor at mousedown; the move handler
  //               applies ``cursor + offset`` per point.
  // Using a ref (not state) avoids re-binding the listener on every frame.
  type DragState =
    | { kind: "point"; drawingId: string; pointIndex: number }
    | { kind: "move"; drawingId: string; offsets: DrawingPoint[] };
  const dragRef = useRef<DragState | null>(null);

  // Last cursor position in chart-space, updated on every mousemove over
  // the chart area. Used as the paste target for Ctrl+V — we drop the
  // duplicated drawing so the anchor of the original lands at the cursor.
  const mousePointRef = useRef<DrawingPoint | null>(null);
  // Clipboard for in-app copy/paste. Holds a frozen snapshot of the
  // selected drawing's payload; Ctrl+V creates a new drawing with a
  // fresh id and shifted points. Lives in a ref (not state) because no
  // UI needs to react to its contents.
  const clipboardRef = useRef<Drawing | null>(null);

  // Chart height is user-resizable via a drag handle at the bottom edge.
  // Persisted in localStorage so the next page load remembers it.
  // lightweight-charts ``autoSize: true`` makes the chart fill the container,
  // so we only need to change the wrapper's height and the chart follows.
  const [chartHeight, setChartHeight] = useState<number>(() => {
    if (typeof window === "undefined") return 480;
    const stored = window.localStorage.getItem("backtest:chartHeight");
    const n = stored ? Number(stored) : NaN;
    return Number.isFinite(n) ? Math.max(240, Math.min(1400, n)) : 480;
  });
  useEffect(() => {
    if (typeof window === "undefined") return;
    window.localStorage.setItem("backtest:chartHeight", String(chartHeight));
  }, [chartHeight]);

  // Drag-to-resize. Refs hold the gesture's starting point so the move
  // handler doesn't need to re-bind on every height tick.
  const resizeDragRef = useRef<{ startY: number; startHeight: number } | null>(null);
  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (!resizeDragRef.current) return;
      const delta = e.clientY - resizeDragRef.current.startY;
      setChartHeight(Math.max(240, Math.min(1400, resizeDragRef.current.startHeight + delta)));
    };
    const onUp = () => {
      if (!resizeDragRef.current) return;
      resizeDragRef.current = null;
      document.body.style.userSelect = "";
      document.body.style.cursor = "";
    };
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
    return () => {
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
    };
  }, []);
  const onResizeStart = (e: React.MouseEvent) => {
    resizeDragRef.current = { startY: e.clientY, startHeight: chartHeight };
    document.body.style.userSelect = "none";
    document.body.style.cursor = "ns-resize";
  };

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
      linesRef.current = [];
    };
  }, []);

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

  // Keep the SVG overlay's pixel positions in sync with the chart's visible
  // range — including price-axis (vertical) zoom, which lightweight-charts
  // doesn't expose a dedicated subscription for. ``subscribeVisibleTimeRange``
  // covers pan and horizontal wheel-zoom, but a drag on the Y-axis (or the
  // post-zoom auto-scale settle frame) goes unnoticed, leaving drawings at
  // their old screen position while the chart re-paints underneath.
  //
  // Solution: a requestAnimationFrame loop that fingerprints the visible
  // time range + a sample of ``priceToCoordinate`` and only bumps when the
  // fingerprint changes. All work is on the client (no network); the per-
  // frame cost is two cheap getter calls and one string compare while the
  // chart is idle. Re-renders only happen when something actually moved.
  useEffect(() => {
    let rafId = 0;
    let lastFp = "";
    const tick = () => {
      const chart = chartRef.current;
      const series = seriesRef.current;
      const container = containerRef.current;
      if (chart && series && container) {
        const range = chart.timeScale().getVisibleLogicalRange();
        // Probing priceToCoordinate at a fixed price gives a pixel that
        // shifts whenever the price scale changes (vertical zoom, autoscale
        // after horizontal zoom, etc). The exact probe value doesn't matter
        // — it just needs to be a stable input.
        const yProbe = series.priceToCoordinate(1);
        const fp = `${range?.from ?? 0}|${range?.to ?? 0}|${yProbe ?? 0}|${container.clientWidth}x${container.clientHeight}`;
        if (fp !== lastFp) {
          lastFp = fp;
          setPaintTick((p) => p + 1);
        }
      }
      rafId = requestAnimationFrame(tick);
    };
    rafId = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(rafId);
  }, []);

  // Native DOM listeners on the chart container in the *capture* phase.
  // We've tried:
  //  - ``chart.subscribeClick`` — skips empty-chart-area clicks (bars-only).
  //  - React ``onClick`` — fires inconsistently because lightweight-charts'
  //    canvas captures pointer events for its own pan/zoom and the React
  //    synthetic event sometimes doesn't bubble through.
  // Capture-phase native listeners run BEFORE any child element's handlers,
  // so the canvas can't suppress them. The listener attaches to the parent
  // of both the chart canvas AND the SVG overlay so clicks on either reach us.
  useEffect(() => {
    const area = chartAreaRef.current;
    if (!area) return;

    const computePoint = (clientX: number, clientY: number): DrawingPoint | null => {
      const chart = chartRef.current;
      const series = seriesRef.current;
      if (!chart || !series) return null;
      const rect = area.getBoundingClientRect();
      const time = extrapolateTimeForX(chart, clientX - rect.left);
      const price = series.coordinateToPrice(clientY - rect.top);
      if (time == null || price == null) return null;
      return { time, price };
    };

    const onClick = (e: MouseEvent) => {
      const target = e.target as Element | null;
      // The floating toolbar lives inside chartAreaRef, so this capture-phase
      // listener fires for its clicks too. We must not clear the selection
      // there: a click on the gear button is a "stay selected" interaction
      // (open the settings dialog), so calling ``setSelectedId(null)`` here
      // would race with the action — both updates would commit, the action
      // would still fire, but the toolbar would flicker out the moment the
      // dialog opens. Short-circuit on the data-attribute and let the
      // button's onClick run undisturbed.
      if (target?.closest("[data-drawing-toolbar]")) return;
      if (tool === "cursor") {
        // Clicks on drawing elements (or their drag handles) bubble through
        // the SVG, which has its own selection handlers. Clicks on the
        // chart canvas or empty area land on non-SVG targets — that's a
        // "click off" gesture, so we clear the current selection.
        const insideSvg = target?.closest("svg") != null;
        if (!insideSvg) setSelectedId(null);
        return;
      }
      const point = computePoint(e.clientX, e.clientY);
      if (!point) return;
      if (tool === "horizontal") {
        onAddDrawing({ id: uid(), type: "horizontal", points: [point] });
        setTool("cursor");
        return;
      }
      if (tool === "text") {
        setPendingTextPoint(point);
        setTextDraft("");
        return;
      }
      // Two-point tools (trendline, rectangle, fib).
      if (draftPoint == null) {
        setDraftPoint(point);
      } else {
        onAddDrawing({ id: uid(), type: tool, points: [draftPoint, point] });
        setDraftPoint(null);
        setHoverPoint(null);
        setTool("cursor");
      }
    };

    // Mousemove must live on ``document``, not ``area``: while a drag is
    // active the cursor can briefly leave the chart area (over the
    // toolbar, scrollbar, or off-window). A chart-area listener stops
    // firing then, the drawing freezes, and when the cursor re-enters the
    // shape snaps to the new position — exactly the "jumpy" behavior we
    // were seeing. Document-level coverage means the drag tracks the
    // cursor continuously regardless of where it goes.
    const onMove = (e: MouseEvent) => {
      const cursorChart = computePoint(e.clientX, e.clientY);
      // Track the latest cursor position in chart-space — but only when
      // the cursor is actually OVER the chart area. Linear interpolation
      // extrapolates past the visible range, so a cursor parked on the
      // toolbar or off-window would otherwise stash a "time" that's
      // before the first bar (paste lands at a non-rendered position).
      const rect = area.getBoundingClientRect();
      const insideArea = e.clientX >= rect.left && e.clientX <= rect.right
                       && e.clientY >= rect.top && e.clientY <= rect.bottom;
      if (cursorChart && insideArea) mousePointRef.current = cursorChart;

      const drag = dragRef.current;
      if (drag) {
        if (!cursorChart) return;
        if (drag.kind === "point") {
          onUpdateDrawingPoint(drag.drawingId, drag.pointIndex, cursorChart);
        } else {
          // Translate every anchor by cursor + per-point offset captured
          // at mousedown. One batched update so React doesn't re-render
          // N times for N anchors.
          const newPoints = drag.offsets.map((off) => ({
            time: cursorChart.time + off.time,
            price: cursorChart.price + off.price,
          }));
          onUpdateDrawing(drag.drawingId, { points: newPoints });
        }
        return;
      }
      if (draftPoint == null) return;
      // Same bounds check for the ghost preview during two-point
      // placement — outside the chart, hide the preview rather than
      // extrapolating it to nonsensical pixels.
      setHoverPoint(insideArea ? cursorChart : null);
    };

    area.addEventListener("click", onClick, true);
    document.addEventListener("mousemove", onMove);
    return () => {
      area.removeEventListener("click", onClick, true);
      document.removeEventListener("mousemove", onMove);
    };
  }, [tool, draftPoint, onAddDrawing, onUpdateDrawingPoint, onUpdateDrawing]);

  // Document-level mouseup ends any in-progress drag. Pinned to document
  // (not the chart area) so mouseup outside the chart still clears state —
  // otherwise the user could "lose" a drag if they release outside.
  useEffect(() => {
    const onUp = () => {
      dragRef.current = null;
    };
    document.addEventListener("mouseup", onUp);
    return () => document.removeEventListener("mouseup", onUp);
  }, []);

  // Keyboard shortcuts:
  //  - Delete / Backspace: remove the selected drawing
  //  - Escape: cancel in-progress two-point placement
  //  - Ctrl/Cmd + C: copy the selected drawing's payload into the in-app
  //    clipboard ref (separate from the system clipboard so we don't
  //    interfere with native copy when focus is in a text field)
  //  - Ctrl/Cmd + V: paste a duplicated drawing centered on the mouse —
  //    geometry preserved, just translated so the original first-anchor
  //    lands under the cursor
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      // Don't hijack keys when the user is typing in an input/textarea/
      // contenteditable — native copy/paste/select must still work.
      const target = e.target as HTMLElement | null;
      if (target) {
        const tag = target.tagName;
        if (tag === "INPUT" || tag === "TEXTAREA" || target.isContentEditable) return;
      }

      if ((e.key === "Delete" || e.key === "Backspace") && selectedId) {
        onDeleteDrawing(selectedId);
        setSelectedId(null);
        return;
      }
      if (e.key === "Escape") {
        setDraftPoint(null);
        setHoverPoint(null);
        if (tool !== "cursor") setTool("cursor");
        return;
      }
      // Use ``e.code`` (physical key) instead of ``e.key`` (character) so
      // a Cyrillic/non-Latin keyboard layout still triggers copy/paste —
      // on RU layout the C key reports e.key === "с" and never matches a
      // Latin "c" check.
      const mod = e.ctrlKey || e.metaKey;
      // If the user has highlighted text somewhere on the page (e.g.
      // selecting a label or info from the controls), Ctrl+C should let
      // the browser put that text on the system clipboard. We only
      // hijack the shortcut when there is no active selection.
      const hasTextSelection = (window.getSelection()?.toString().length ?? 0) > 0;
      if (mod && e.code === "KeyC" && !hasTextSelection) {
        const selected = drawings.find((d) => d.id === selectedId);
        if (selected) {
          // Snapshot now so later mutations to the source drawing don't
          // affect the clipboard payload. Spread + map covers all current
          // fields (points, fibLevels arrays included).
          clipboardRef.current = {
            ...selected,
            points: selected.points.map((p) => ({ ...p })),
            fibLevels: selected.fibLevels?.map((l) => ({ ...l })),
          };
          e.preventDefault();
        }
        return;
      }
      if (mod && e.code === "KeyV" && !hasTextSelection) {
        const src = clipboardRef.current;
        const mouse = mousePointRef.current;
        if (!src) return;
        e.preventDefault();
        // For horizontal lines time is meaningless — anchor on the mouse's
        // price. For text the first point IS the rendering anchor. For
        // two-point shapes (trendline / rect / fib) translate so the first
        // anchor lands at the cursor and the second preserves its relative
        // offset. If we have no recorded mouse position yet (cursor never
        // entered the chart area) we just clone in place — better than
        // silently dropping the paste.
        let newPoints: DrawingPoint[];
        if (mouse) {
          if (src.type === "horizontal") {
            newPoints = [{ time: mouse.time, price: mouse.price }];
          } else if (src.type === "text") {
            newPoints = [{ time: mouse.time, price: mouse.price }];
          } else {
            const dt = mouse.time - src.points[0].time;
            const dp = mouse.price - src.points[0].price;
            newPoints = src.points.map((p) => ({ time: p.time + dt, price: p.price + dp }));
          }
        } else {
          newPoints = src.points.map((p) => ({ ...p }));
        }
        onAddDrawing({ ...src, id: uid(), points: newPoints });
        return;
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selectedId, tool, drawings, onDeleteDrawing, onAddDrawing]);

  const visible = useMemo(() => {
    const full = candles.slice(0, Math.max(0, Math.min(visibleCount, candles.length)));
    if (partialBar) full.push(partialBar);
    return full;
  }, [candles, visibleCount, partialBar]);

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

  useEffect(() => {
    const series = seriesRef.current;
    if (!series || candles.length === 0) return;
    let lo = Infinity;
    let hi = -Infinity;
    for (const c of candles) {
      if (c.low < lo) lo = c.low;
      if (c.high > hi) hi = c.high;
    }
    const pad = (hi - lo) * 0.04 || 1;
    series.applyOptions({
      autoscaleInfoProvider: () => ({
        priceRange: { minValue: lo - pad, maxValue: hi + pad },
      }),
    });
  }, [candles]);

  // Re-create SL/TP/entry/trigger price lines for every active order whenever
  // the set or its prices change. Cheaper than diffing — handful of lines max.
  useEffect(() => {
    const series = seriesRef.current;
    if (!series) return;
    for (const line of linesRef.current) series.removePriceLine(line);
    linesRef.current = [];
    for (const pos of openPositions) {
      linesRef.current.push(
        series.createPriceLine({
          price: pos.entry_price,
          color: "#3b82f6",
          lineWidth: 1,
          lineStyle: LineStyle.Solid,
          axisLabelVisible: true,
          title: `${pos.direction === "buy" ? "B" : "S"} ${pos.lots}`,
        }),
      );
      if (pos.sl != null) {
        linesRef.current.push(series.createPriceLine({
          price: pos.sl, color: "#dc2626", lineWidth: 1,
          lineStyle: LineStyle.Dashed, axisLabelVisible: true, title: "SL",
        }));
      }
      if (pos.tp != null) {
        linesRef.current.push(series.createPriceLine({
          price: pos.tp, color: "#16a34a", lineWidth: 1,
          lineStyle: LineStyle.Dashed, axisLabelVisible: true, title: "TP",
        }));
      }
    }
    for (const ord of pendingOrders) {
      linesRef.current.push(
        series.createPriceLine({
          price: ord.trigger_price,
          color: ord.direction === "buy" ? "#16a34a" : "#dc2626",
          lineWidth: 1,
          lineStyle: LineStyle.Dotted,
          axisLabelVisible: true,
          title: `${ord.direction === "buy" ? "Buy" : "Sell"} Lim ${ord.lots}`,
        }),
      );
      if (ord.sl != null) {
        linesRef.current.push(series.createPriceLine({
          price: ord.sl, color: "#dc2626", lineWidth: 1,
          lineStyle: LineStyle.Dotted, axisLabelVisible: true, title: "SL (lim)",
        }));
      }
      if (ord.tp != null) {
        linesRef.current.push(series.createPriceLine({
          price: ord.tp, color: "#16a34a", lineWidth: 1,
          lineStyle: LineStyle.Dotted, axisLabelVisible: true, title: "TP (lim)",
        }));
      }
    }
  }, [openPositions, pendingOrders]);

  // Indicator series: compute over fully-closed bars only — the partial
  // bar (the in-progress candle at the playhead) is intentionally NOT
  // included. Its OHLC is aggregated from a finer-TF cache and represents
  // a snapshot of mid-bar action; feeding it into EMA/SMA introduces a
  // "phantom" data point whose close is rebuilt on every paint, shifting
  // recent indicator values around and visibly distorting the line.
  // TradingView behaves the same way: SMA/EMA recompute strictly on
  // closed bars; the live bar's contribution shows up only after it
  // closes.
  //
  // Memoized on ``candles`` + ``visibleCount`` (not ``visible``) because
  // ``visible`` re-allocates on every render (partial bar is a fresh
  // object) — depending on it would re-run the math each frame.
  const indicatorSeries = useMemo(() => {
    const closedCount = Math.max(0, Math.min(visibleCount, candles.length));
    if (closedCount === 0) {
      return [] as Array<{ id: string; values: Array<number | null>; times: number[] }>;
    }
    const closes = new Array<number>(closedCount);
    const times = new Array<number>(closedCount);
    for (let i = 0; i < closedCount; i++) {
      closes[i] = candles[i].close;
      times[i] = candles[i].time;
    }
    return indicators
      .filter((ind) => ind.enabled)
      .map((ind) => ({
        id: ind.id,
        values: ind.type === "ema"
          ? computeEMA(closes, ind.period)
          : computeSMA(closes, ind.period),
        times,
      }));
  }, [candles, visibleCount, indicators]);

  // ``paintTick`` participates so the overlay rebuilds on chart zoom/resize.
  // Refs are read here intentionally — overlay pixel positions depend on the
  // live chart instances and ``paintTick`` already gates re-renders.
  // TODO(charting-library): when we migrate to TradingView Charting Library,
  // this whole overlay + drawing logic gets replaced by their native tools.
  /* eslint-disable react-hooks/refs */
  const overlay = renderDrawingOverlay({
    drawings,
    draftPoint,
    hoverPoint,
    tool,
    selectedId,
    chart: chartRef.current,
    series: seriesRef.current,
    container: containerRef.current,
    onSelect: setSelectedId,
    onStartDrag: (drawingId, pointIndex) => {
      dragRef.current = { kind: "point", drawingId, pointIndex };
    },
    onStartMoveDrag: (drawingId, cursorPoint) => {
      const d = drawings.find((x) => x.id === drawingId);
      if (!d) return;
      // Capture per-point offsets relative to the cursor at mousedown.
      // Move handler later applies ``cursor + offset`` for each point —
      // so the drawing translates rigidly without any anchor "jumping".
      const offsets = d.points.map((p) => ({
        time: p.time - cursorPoint.time,
        price: p.price - cursorPoint.price,
      }));
      dragRef.current = { kind: "move", drawingId, offsets };
    },
    paintTick,
  });

  // Pixel-coord anchor for the floating toolbar above the selected drawing.
  // Computed inline (rather than inside renderDrawingOverlay) so it can use
  // the chart/series refs without polluting the overlay's return shape.
  // Lives in cursor mode only — while a drawing tool is active the user is
  // still placing, and the toolbar would be a distraction.
  const toolbarAnchor: { left: number; top: number } | null = (() => {
    if (tool !== "cursor" || !selectedId) return null;
    const chart = chartRef.current;
    const series = seriesRef.current;
    const container = containerRef.current;
    if (!chart || !series || !container) return null;
    const d = drawings.find((x) => x.id === selectedId);
    if (!d) return null;
    const xOf = (time: number) => extrapolateXForTime(chart, time);
    const yOf = (price: number) => series.priceToCoordinate(price);
    if (d.type === "horizontal") {
      const y = yOf(d.points[0].price);
      if (y == null) return null;
      return { left: container.clientWidth / 2, top: y };
    }
    if (d.type === "text") {
      const x = xOf(d.points[0].time);
      const y = yOf(d.points[0].price);
      if (x == null || y == null) return null;
      return { left: x, top: y };
    }
    if (d.points.length >= 2) {
      const x1 = xOf(d.points[0].time);
      const y1 = yOf(d.points[0].price);
      const x2 = xOf(d.points[1].time);
      const y2 = yOf(d.points[1].price);
      if (x1 == null || y1 == null || x2 == null || y2 == null) return null;
      return { left: (x1 + x2) / 2, top: Math.min(y1, y2) };
    }
    return null;
  })();
  /* eslint-enable react-hooks/refs */

  const selectedDrawing = selectedId ? drawings.find((d) => d.id === selectedId) ?? null : null;
  const settingsDrawing = settingsDrawingId
    ? drawings.find((d) => d.id === settingsDrawingId) ?? null
    : null;
  // Whitelist of drawing types whose settings dialog is wired up. Adding a
  // new drawing type that lacks a dialog must NOT show the gear — clicking
  // it would set ``settingsDrawingId`` but no dialog would open, leaving
  // the user confused. Adding a type here without also extending the
  // dialog routing below will flag the same bug on the next change.
  const hasSettings = selectedDrawing
    ? selectedDrawing.type === "fib"
      || selectedDrawing.type === "trendline"
      || selectedDrawing.type === "horizontal"
      || selectedDrawing.type === "rectangle"
      || selectedDrawing.type === "text"
    : false;
  const toolbarActions = selectedDrawing
    ? buildDefaultDrawingActions({
        t,
        onSettings: hasSettings
          ? () => setSettingsDrawingId(selectedDrawing.id)
          : null,
        onDelete: () => {
          onDeleteDrawing(selectedDrawing.id);
          setSelectedId(null);
        },
      })
    : [];

  return (
    <Card className="p-2 relative" style={{ height: chartHeight }}>
      <div className="flex h-full gap-1">
        <DrawingToolbar
          tool={tool}
          onToolChange={(next) => {
            setTool(next);
            setDraftPoint(null);
            setHoverPoint(null);
          }}
          onDeleteSelected={() => {
            if (selectedId) {
              onDeleteDrawing(selectedId);
              setSelectedId(null);
            }
          }}
          onClearAll={onClearDrawings}
          canDeleteSelected={selectedId != null}
          canClearAll={drawings.length > 0}
          onOpenIndicators={() => setIndicatorsDialogOpen(true)}
        />
        <div ref={chartAreaRef} className="relative flex-1 min-w-0 overflow-hidden">
          {loading && (
            <div className="absolute inset-0 flex items-center justify-center bg-background/70 z-10">
              <Loader2 className="animate-spin text-muted-foreground" />
            </div>
          )}
          {!loading && candles.length === 0 ? (
            <div className="absolute inset-0 flex items-center justify-center text-sm text-muted-foreground">
              {t("backtest.noCandles")}
            </div>
          ) : null}
          <div
            ref={containerRef}
            className="w-full h-full"
            style={{ cursor: tool === "cursor" ? "default" : "crosshair" }}
          />
          {/* Indicators overlay — z-9 so it sits below drawings (z-10) and
              the floating toolbar (z-20). Each polyline has a wide
              transparent hit-line under it so clicks within ~10 px of the
              line open the per-indicator edit dialog. Refs are read here
              directly because pixel positions depend on the live chart
              instance; paintTick already gates re-renders. */}
          {/* eslint-disable react-hooks/refs */}
          {renderIndicatorOverlay({
            indicators,
            series: indicatorSeries,
            chart: chartRef.current,
            seriesApi: seriesRef.current,
            container: containerRef.current,
            paintTick,
            onIndicatorClick: setEditIndicatorId,
          })}
          {/* eslint-enable react-hooks/refs */}
          {overlay}
          {selectedDrawing && toolbarAnchor && (
            <DrawingFloatingToolbar position={toolbarAnchor} actions={toolbarActions} />
          )}
        </div>
      </div>
      <div
        onMouseDown={onResizeStart}
        className="absolute left-0 right-0 bottom-0 h-2 cursor-ns-resize group flex items-center justify-center"
        title={t("backtest.resizeHandle")}
      >
        <div className="h-1 w-12 rounded-full bg-muted-foreground/30 group-hover:bg-muted-foreground/70 transition-colors" />
      </div>
      <TextLabelDialog
        open={pendingTextPoint != null}
        value={textDraft}
        onChange={setTextDraft}
        onClose={() => {
          setPendingTextPoint(null);
          setTextDraft("");
          setTool("cursor");
        }}
        onSubmit={() => {
          const point = pendingTextPoint;
          const text = textDraft.trim();
          if (point && text) {
            onAddDrawing({ id: uid(), type: "text", points: [point], text });
          }
          setPendingTextPoint(null);
          setTextDraft("");
          setTool("cursor");
        }}
      />
      <FibSettingsDialog
        open={settingsDrawing != null && settingsDrawing.type === "fib"}
        initialLevels={settingsDrawing?.fibLevels}
        initialThickness={settingsDrawing?.thickness}
        onSave={(patch) => {
          if (settingsDrawing) {
            onUpdateDrawing(settingsDrawing.id, {
              fibLevels: patch.levels,
              thickness: patch.thickness,
            });
          }
        }}
        onClose={() => setSettingsDrawingId(null)}
      />
      <DrawingLineSettingsDialog
        open={
          settingsDrawing != null
          && (settingsDrawing.type === "trendline"
              || settingsDrawing.type === "horizontal"
              || settingsDrawing.type === "rectangle")
        }
        title={
          settingsDrawing?.type === "trendline" ? t("backtest.draw.trendlineSettings")
          : settingsDrawing?.type === "horizontal" ? t("backtest.draw.horizontalSettings")
          : settingsDrawing?.type === "rectangle" ? t("backtest.draw.rectangleSettings")
          : ""
        }
        initialColor={settingsDrawing?.color}
        initialThickness={settingsDrawing?.thickness}
        onSave={(patch) => {
          if (settingsDrawing) onUpdateDrawing(settingsDrawing.id, patch);
        }}
        onClose={() => setSettingsDrawingId(null)}
      />
      <TextSettingsDialog
        open={settingsDrawing != null && settingsDrawing.type === "text"}
        initialText={settingsDrawing?.text}
        initialColor={settingsDrawing?.color}
        initialFontSize={settingsDrawing?.fontSize}
        onSave={(patch) => {
          if (settingsDrawing) onUpdateDrawing(settingsDrawing.id, patch);
        }}
        onClose={() => setSettingsDrawingId(null)}
      />
      <IndicatorsDialog
        open={indicatorsDialogOpen}
        indicators={indicators}
        onAdd={onAddIndicator}
        onUpdate={onUpdateIndicator}
        onDelete={onDeleteIndicator}
        onEdit={(id) => {
          setIndicatorsDialogOpen(false);
          setEditIndicatorId(id);
          setEditReturnsToList(true);
        }}
        onClose={() => setIndicatorsDialogOpen(false)}
      />
      <IndicatorEditDialog
        open={editIndicatorId != null}
        indicator={
          editIndicatorId ? indicators.find((i) => i.id === editIndicatorId) ?? null : null
        }
        onSave={(patch) => {
          if (editIndicatorId) onUpdateIndicator(editIndicatorId, patch);
        }}
        onClose={() => {
          setEditIndicatorId(null);
          // If the editor was launched from the list (Edit button), drop
          // the user back into the list so they can keep tweaking other
          // indicators. A chart-line click leaves them on the chart.
          if (editReturnsToList) {
            setEditReturnsToList(false);
            setIndicatorsDialogOpen(true);
          }
        }}
      />
    </Card>
  );
}

function TextLabelDialog({
  open,
  value,
  onChange,
  onClose,
  onSubmit,
}: {
  open: boolean;
  value: string;
  onChange: (v: string) => void;
  onClose: () => void;
  onSubmit: () => void;
}) {
  const t = useT();
  // base-ui's Dialog runs its own focus trap on open and, without an
  // explicit target, may park focus on the close button instead of the
  // input. Passing a ref to ``initialFocus`` pins focus on the text field
  // so the user can start typing immediately.
  const inputRef = useRef<HTMLInputElement>(null);
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-sm" initialFocus={inputRef}>
        <DialogHeader>
          <DialogTitle>{t("backtest.draw.textPrompt")}</DialogTitle>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            onSubmit();
          }}
          className="space-y-3"
        >
          <Input
            ref={inputRef}
            value={value}
            onChange={(e) => onChange(e.target.value)}
            placeholder={t("backtest.draw.textPlaceholder")}
          />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              {t("common.cancel")}
            </Button>
            <Button type="submit" disabled={value.trim().length === 0}>
              {t("common.save")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ── Drawing toolbar (vertical strip on the left of the chart) ────────────────

function DrawingToolbar({
  tool,
  onToolChange,
  onDeleteSelected,
  onClearAll,
  canDeleteSelected,
  canClearAll,
  onOpenIndicators,
}: {
  tool: DrawingTool;
  onToolChange: (t: DrawingTool) => void;
  onDeleteSelected: () => void;
  onClearAll: () => void;
  canDeleteSelected: boolean;
  canClearAll: boolean;
  onOpenIndicators: () => void;
}) {
  const t = useT();
  const tools: Array<{ id: DrawingTool; icon: React.ComponentType<{ size?: number }>; label: string }> = [
    { id: "cursor", icon: MousePointer2, label: t("backtest.draw.cursor") },
    { id: "trendline", icon: TrendlineIcon, label: t("backtest.draw.trendline") },
    { id: "horizontal", icon: HorizontalLineIcon, label: t("backtest.draw.horizontal") },
    { id: "rectangle", icon: RectangleIcon, label: t("backtest.draw.rectangle") },
    { id: "fib", icon: FibIcon, label: t("backtest.draw.fib") },
    { id: "text", icon: Type, label: t("backtest.draw.text") },
  ];
  return (
    <div className="flex flex-col gap-1 py-1 px-1 border-r border-border bg-card/50 rounded-md">
      {tools.map(({ id, icon: Icon, label }) => (
        <Button
          key={id}
          type="button"
          title={label}
          aria-label={label}
          size="icon"
          variant={tool === id ? "default" : "ghost"}
          onClick={() => onToolChange(id)}
        >
          <Icon size={16} />
        </Button>
      ))}
      <div className="h-px bg-border my-1" />
      <Button
        type="button"
        title={t("backtest.draw.deleteSelected")}
        aria-label={t("backtest.draw.deleteSelected")}
        size="icon"
        variant="ghost"
        onClick={onDeleteSelected}
        disabled={!canDeleteSelected}
      >
        <Trash2 size={16} />
      </Button>
      <Button
        type="button"
        title={t("backtest.draw.clearAll")}
        aria-label={t("backtest.draw.clearAll")}
        size="icon"
        variant="ghost"
        onClick={onClearAll}
        disabled={!canClearAll}
      >
        <Eraser size={16} />
      </Button>
      <div className="h-px bg-border my-1" />
      <Button
        type="button"
        title={t("backtest.indicators.title")}
        aria-label={t("backtest.indicators.title")}
        size="icon"
        variant="ghost"
        onClick={onOpenIndicators}
      >
        <Activity size={16} />
      </Button>
    </div>
  );
}

// ── Drawing overlay ──────────────────────────────────────────────────────────

// Renders SVG polylines for all enabled indicators. Lives next to the
// drawing overlay (z=9, below z=10 drawings) so drawings stay clickable
// above. Each line gets a wide-transparent hit-line for tolerant clicks
// (~10 px). Click on a line opens the per-indicator edit dialog.
//
// We deliberately clip the polyline to the visible time range (with a one-
// bar margin so edges don't truncate visibly). The 6-month pre-context
// pushes the indicator series into the tens of thousands of points on
// M1/M5; rendering all of them produces an SVG so heavy that React's diff
// + browser layout falls behind the user's pan gesture, and the indicator
// visually "lags" the chart. EMA/SMA math runs on the full series for
// correctness — the trimming is purely a render-side optimization.
function renderIndicatorOverlay({
  indicators,
  series,
  chart,
  seriesApi,
  container,
  paintTick,
  onIndicatorClick,
}: {
  indicators: Indicator[];
  series: Array<{ id: string; values: Array<number | null>; times: number[] }>;
  chart: IChartApi | null;
  seriesApi: ISeriesApi<"Candlestick"> | null;
  container: HTMLDivElement | null;
  paintTick: number;
  onIndicatorClick: (id: string) => void;
}) {
  void paintTick;
  if (!chart || !seriesApi || !container || series.length === 0) return null;
  // Visible time window. Fall back to "render everything" if the chart
  // hasn't sized yet — better a slow first paint than a missing line.
  const vRange = chart.timeScale().getVisibleRange();
  const tLo = vRange ? Number(vRange.from) : -Infinity;
  const tHi = vRange ? Number(vRange.to) : +Infinity;
  return (
    <svg
      className="absolute inset-0 w-full h-full"
      style={{ pointerEvents: "none", overflow: "visible", zIndex: 9 }}
    >
      {series.map((s) => {
        const ind = indicators.find((i) => i.id === s.id);
        if (!ind) return null;
        // Find the visible slice via two passes from each end. ``times`` is
        // monotonic so a linear scan is fine; for the per-render cost this
        // beats a binary search hand-rolled inline.
        let startIdx = 0;
        while (startIdx < s.times.length && s.times[startIdx] < tLo) startIdx++;
        // Step back one so the polyline enters the viewport from a real
        // anchor instead of clipping mid-segment at the left edge.
        if (startIdx > 0) startIdx--;
        let endIdx = s.times.length - 1;
        while (endIdx > startIdx && s.times[endIdx] > tHi) endIdx--;
        if (endIdx < s.times.length - 1) endIdx++;
        const pts: string[] = [];
        const ts = chart.timeScale();
        for (let i = startIdx; i <= endIdx; i++) {
          const v = s.values[i];
          if (v == null) continue;
          // Indicator times are exact candle timestamps, so the chart's own
          // ``timeToCoordinate`` returns the precise pixel — same x as the
          // candle directly below. The linear-interp fallback we use for
          // drawings would drift across weekend gaps (lightweight-charts
          // compresses those visually but linear-time interp doesn't),
          // making the indicator visibly desync from the candles.
          let x: number | null = ts.timeToCoordinate(s.times[i] as never) as number | null;
          if (x == null) x = extrapolateXForTime(chart, s.times[i]);
          const y = seriesApi.priceToCoordinate(v);
          if (x == null || y == null) continue;
          pts.push(`${x},${y}`);
        }
        if (pts.length < 2) return null;
        const sw = ind.thickness ?? DEFAULT_DRAWING_THICKNESS;
        return (
          <g
            key={s.id}
            style={{ pointerEvents: "auto", cursor: "pointer" }}
            onClick={(e) => {
              e.stopPropagation();
              onIndicatorClick(s.id);
            }}
          >
            <polyline points={pts.join(" ")} stroke="transparent" strokeWidth={10} fill="none" />
            <polyline points={pts.join(" ")} stroke={ind.color} strokeWidth={sw} fill="none" />
          </g>
        );
      })}
    </svg>
  );
}

function renderDrawingOverlay({
  drawings,
  draftPoint,
  hoverPoint,
  tool,
  selectedId,
  chart,
  series,
  container,
  onSelect,
  onStartDrag,
  onStartMoveDrag,
  paintTick,
}: {
  drawings: Drawing[];
  draftPoint: DrawingPoint | null;
  hoverPoint: DrawingPoint | null;
  tool: DrawingTool;
  selectedId: string | null;
  chart: IChartApi | null;
  series: ISeriesApi<"Candlestick"> | null;
  container: HTMLDivElement | null;
  onSelect: (id: string) => void;
  onStartDrag: (drawingId: string, pointIndex: number) => void;
  // Begin translating the entire drawing. The cursor point at mousedown is
  // captured here so the chart can compute per-anchor offsets for the move
  // handler. Only wired up for body-draggable types (trendline/rectangle).
  onStartMoveDrag: (drawingId: string, cursorPoint: DrawingPoint) => void;
  paintTick: number;
}) {
  void paintTick;
  if (!chart || !series || !container) return null;
  const width = container.clientWidth;
  const height = container.clientHeight;
  if (width <= 0 || height <= 0) return null;

  const xOf = (time: number): number | null => extrapolateXForTime(chart, time);
  const yOf = (price: number): number | null => series.priceToCoordinate(price);

  // Helper: convert a DOM mousedown's clientXY into chart-space (time, price)
  // so the move-drag callback can capture the cursor anchor. Returns null if
  // the chart hasn't sized yet — the caller silently skips in that case.
  const cursorPointFromEvent = (e: React.MouseEvent): DrawingPoint | null => {
    const rect = container.getBoundingClientRect();
    const time = extrapolateTimeForX(chart, e.clientX - rect.left);
    const price = series.coordinateToPrice(e.clientY - rect.top);
    if (time == null || price == null) return null;
    return { time, price };
  };

  const drawingNode = (d: Drawing) => {
    const selected = d.id === selectedId;
    const stroke = selected ? DRAWING_SELECTED_COLOR : (d.color ?? DRAWING_COLOR);
    // Base thickness from the drawing's setting, plus a small bump while
    // selected so the highlight is visible without changing the user's
    // configured weight permanently.
    const baseThickness = d.thickness ?? DEFAULT_DRAWING_THICKNESS;
    const sw = selected ? baseThickness + 0.5 : baseThickness;
    const select = (e: React.MouseEvent) => {
      if (tool !== "cursor") return;
      e.stopPropagation();
      onSelect(d.id);
    };
    if (d.type === "horizontal") {
      const y = yOf(d.points[0].price);
      if (y == null) return null;
      return (
        <g key={d.id} className="pointer-events-auto" style={{ cursor: "pointer" }} onClick={select}>
          <line x1={0} y1={y} x2={width} y2={y} stroke="transparent" strokeWidth={10} />
          <line x1={0} y1={y} x2={width} y2={y} stroke={stroke} strokeWidth={sw} />
          <text x={width - 4} y={y - 4} textAnchor="end" fontSize={10} fill={stroke}>
            {d.points[0].price.toFixed(5)}
          </text>
        </g>
      );
    }
    // Body-mousedown handler shared by trendline + rectangle. We promote
    // selection here rather than waiting for the synthetic ``click``
    // because browsers suppress the click event if mouseup lands even a
    // few pixels away from mousedown — so a slightly imprecise click
    // would never select the drawing. Selecting on mousedown is
    // robust to any drift.
    //
    // Two-step interaction (matching TradingView): the first mousedown on
    // an unselected drawing just selects it, no drag. A second mousedown
    // (now the drawing is selected) starts the move drag. We discriminate
    // on the pre-mousedown selection state — a snapshot captured before
    // we update it.
    const beginMove = (e: React.MouseEvent) => {
      if (tool !== "cursor") return;
      e.stopPropagation();
      const wasSelected = d.id === selectedId;
      if (!wasSelected) {
        // First mousedown: just promote selection. The browser may or may
        // not fire a subsequent ``click`` (depends on drift) — we no longer
        // need it for selection because we've already done that here.
        onSelect(d.id);
        return;
      }
      // Already selected → start the move drag.
      e.preventDefault();
      const cursor = cursorPointFromEvent(e);
      if (cursor) onStartMoveDrag(d.id, cursor);
    };
    if (d.type === "trendline") {
      const x1 = xOf(d.points[0].time);
      const y1 = yOf(d.points[0].price);
      const x2 = xOf(d.points[1].time);
      const y2 = yOf(d.points[1].price);
      if (x1 == null || y1 == null || x2 == null || y2 == null) return null;
      return (
        <g key={d.id} className="pointer-events-auto" style={{ cursor: selected ? "move" : "pointer" }} onMouseDown={beginMove}>
          <line x1={x1} y1={y1} x2={x2} y2={y2} stroke="transparent" strokeWidth={10} />
          <line x1={x1} y1={y1} x2={x2} y2={y2} stroke={stroke} strokeWidth={sw} />
        </g>
      );
    }
    if (d.type === "rectangle") {
      const x1 = xOf(d.points[0].time);
      const y1 = yOf(d.points[0].price);
      const x2 = xOf(d.points[1].time);
      const y2 = yOf(d.points[1].price);
      if (x1 == null || y1 == null || x2 == null || y2 == null) return null;
      const left = Math.min(x1, x2);
      const top = Math.min(y1, y2);
      const w = Math.abs(x2 - x1);
      const h = Math.abs(y2 - y1);
      return (
        <g key={d.id} className="pointer-events-auto" style={{ cursor: selected ? "move" : "pointer" }} onMouseDown={beginMove}>
          <rect x={left} y={top} width={w} height={h} fill={stroke} fillOpacity={0.1} stroke={stroke} strokeWidth={sw} />
        </g>
      );
    }
    if (d.type === "fib") {
      const x1 = xOf(d.points[0].time);
      const y1 = yOf(d.points[0].price);
      const x2 = xOf(d.points[1].time);
      if (x1 == null || y1 == null || x2 == null) return null;
      const left = Math.min(x1, x2);
      const right = Math.max(x1, x2);
      const p1 = d.points[0].price;
      const p2 = d.points[1].price;
      // Fib levels: use per-drawing override if set, otherwise app defaults.
      // When the drawing is selected we tint all levels the highlight color
      // (so the user can see the selection at a glance); otherwise each level
      // renders in its configured color.
      const fibLevels = d.fibLevels ?? FIB_LEVEL_DEFAULTS;
      // Click target: each visible level line gets a wider transparent line
      // behind it (same pattern as the horizontal-line drawing). The empty
      // space between levels stays non-interactive so users can still pan
      // the chart by dragging between the lines.
      return (
        <g key={d.id} className="pointer-events-auto" style={{ cursor: "pointer" }} onClick={select}>
          {fibLevels.map((level) => {
            if (!level.enabled) return null;
            const price = p1 + (p2 - p1) * level.value;
            const y = yOf(price);
            if (y == null) return null;
            const color = selected ? DRAWING_SELECTED_COLOR : level.color;
            return (
              <g key={level.value}>
                <line x1={left} y1={y} x2={right} y2={y} stroke="transparent" strokeWidth={10} />
                <line x1={left} y1={y} x2={right} y2={y} stroke={color}
                      strokeWidth={sw} />
                <text x={right + 4} y={y + 4} fontSize={10} fill={color}>
                  {`${(level.value * 100).toFixed(1)}% ${price.toFixed(5)}`}
                </text>
              </g>
            );
          })}
        </g>
      );
    }
    if (d.type === "text") {
      const x = xOf(d.points[0].time);
      const y = yOf(d.points[0].price);
      if (x == null || y == null) return null;
      return (
        <g key={d.id} className="pointer-events-auto" style={{ cursor: "pointer" }} onClick={select}>
          <text x={x} y={y} fontSize={d.fontSize ?? DEFAULT_TEXT_FONT_SIZE} fill={stroke}>{d.text ?? ""}</text>
        </g>
      );
    }
    return null;
  };

  const ghost = (() => {
    if (!draftPoint || !hoverPoint) return null;
    if (tool !== "trendline" && tool !== "rectangle" && tool !== "fib") return null;
    return drawingNode({
      id: "__ghost__",
      type: tool,
      points: [draftPoint, hoverPoint],
      color: DRAWING_COLOR,
    });
  })();

  const handles: React.ReactNode[] = [];
  if (selectedId && tool === "cursor") {
    const selectedDrawing = drawings.find((d) => d.id === selectedId);
    if (selectedDrawing) {
      const positions: Array<{ x: number; y: number; pointIndex: number }> = [];
      if (selectedDrawing.type === "horizontal") {
        const y = yOf(selectedDrawing.points[0].price);
        if (y != null) positions.push({ x: width - 16, y, pointIndex: 0 });
      } else {
        selectedDrawing.points.forEach((p, idx) => {
          const x = xOf(p.time);
          const y = yOf(p.price);
          if (x != null && y != null) positions.push({ x, y, pointIndex: idx });
        });
      }
      for (const pos of positions) {
        handles.push(
          <circle
            key={`${selectedDrawing.id}-h${pos.pointIndex}`}
            cx={pos.x}
            cy={pos.y}
            r={6}
            fill={DRAWING_SELECTED_COLOR}
            stroke="white"
            strokeWidth={1.5}
            className="pointer-events-auto"
            style={{ cursor: "grab" }}
            onMouseDown={(e) => {
              e.stopPropagation();
              e.preventDefault();
              onStartDrag(selectedDrawing.id, pos.pointIndex);
            }}
          />,
        );
      }
    }
  }

  return (
    <svg
      // CSS sizes the SVG to the chart container; we do NOT set width/height
      // attributes because if they ever fall out of sync with the CSS
      // dimensions (e.g. on first paint before clientWidth is known) the SVG
      // collapses its internal coord system and our pixel coords map into
      // an invisible region. With CSS-only sizing the coord system equals
      // the displayed pixel dimensions 1:1.
      className="absolute inset-0 w-full h-full"
      style={{ pointerEvents: "none", overflow: "visible", zIndex: 10 }}
    >
      {drawings.map(drawingNode)}
      {ghost && <g opacity={0.55}>{ghost}</g>}
      {handles}
    </svg>
  );
}
