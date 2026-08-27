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
  Time,
  TickMarkType,
  UTCTimestamp,
  isBusinessDay,
  isUTCTimestamp,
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
import { useIsMobile } from "@/hooks/useIsMobile";
import {
  FibIcon,
  HorizontalLineIcon,
  LongIcon,
  RectangleIcon,
  ShortIcon,
  TrendlineIcon,
  VolumeProfileIcon,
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
  ClosedTradeMark,
  DEFAULT_DRAWING_THICKNESS,
  DEFAULT_TEXT_FONT_SIZE,
  Drawing,
  DrawingPoint,
  FIB_LEVEL_DEFAULTS,
  Indicator,
  OpenPosition,
  PendingOrder,
  VOLUME_PROFILE_DEFAULTS,
  computeEMA,
  computeSMA,
  computeVolumeProfile,
  priceFormatForSymbol,
} from "@/lib/backtest";
import { findEventCandleIndex } from "@/lib/simulator";
import type { Candle } from "@/lib/types";
import { useT } from "@/lib/useT";
import { useLangStore } from "@/store/lang";
import { useThemeStore } from "@/store/theme";

type DrawingTool = "cursor" | "trendline" | "horizontal" | "rectangle" | "fib" | "text" | "volumeProfile";

// Renderer aliases — single source of truth lives in ``_drawing_ui.tsx``,
// keeping the dialog's swatch always identical to the rendered drawing.
const DRAWING_COLOR = DRAWING_DEFAULT_COLOR;

// Trade-zone visual tuning. Mirrors TradeChart so backtest and replay read
// the same way at a glance. Outer rectangles = static TP/SL targets; inner
// = MFE/MAE excursion since the position opened, saturated on top of outer.
const ZONE_OUTER_ALPHA = 0.10;
const ZONE_OUTER_BORDER_ALPHA = 0.45;
const ZONE_INNER_ALPHA = 0.30;
const ZONE_MIN_HEIGHT_PX = 0.5;
const ZONE_MIN_WIDTH_PX = 1;

interface ZoneRect {
  left: number;
  top: number;
  width: number;
  height: number;
}

interface PositionZones {
  id: string;
  profitOuter?: ZoneRect;
  profitInner?: ZoneRect;
  lossOuter?: ZoneRect;
  lossInner?: ZoneRect;
}

/** Pixel-space layout for one trade (open or closed). Pre-computed once
 *  per chart paint so the arrow + connector + label renderers all read
 *  the same source-of-truth coords. ``exitX/Y`` are present only for
 *  closed trades. ``pnlSign`` drives the connector color: ``1`` = green
 *  win, ``-1`` = red loss, ``0`` = neutral grey (flat / commission-only). */
interface TradeRender {
  id: string;
  direction: "buy" | "sell";
  kind: "open" | "closed";
  entryX: number;
  entryY: number;
  exitX?: number;
  exitY?: number;
  pnlSign?: -1 | 0 | 1;
}


function uid(): string {
  return Math.random().toString(36).slice(2, 10);
}

// Off-screen extrapolation helpers live in a separate module so unit tests
// can import them without pulling in the lightweight-charts runtime.
import { extrapolateXForTime, extrapolateTimeForX } from "@/lib/backtest-chart-helpers";

// ── Main chart component ─────────────────────────────────────────────────────

export interface BacktestChartProps {
  candles: Candle[];
  /** Selected instrument symbol — drives the price-axis precision so forex
   * pairs show 5 digits, JPY pairs 3, metals/indices 2, etc. Without this,
   * lightweight-charts defaults to 2-digit prices and EURUSD looks like
   * "1.08" instead of "1.08234". */
  symbol: string;
  visibleCount: number;
  // Optional partial bar appended after the fully-revealed slice. Its OHLC
  // is computed by the parent from finer-TF cached data and reflects the
  // intra-bar action the user has stepped through.
  partialBar: Candle | null;
  loading: boolean;
  /** Optional text shown alongside the loading spinner. Backtest passes
   * "N / M months" while M1 chunks are streaming in so the user knows the
   * fetch is progressing, not frozen. */
  loadingLabel?: string;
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
  // Place a pending limit order at a chosen price. Wired up to the Long/Short
  // toolbar buttons — user clicks a button, then clicks the chart at the
  // intended entry, then confirms volume/SL/TP in a dialog. We reuse the
  // existing limit-order primitive so the simulator's fill logic (gap fills,
  // skip the placement bar) is shared with the OrderForm's limit flow.
  onPlaceLimit: (
    direction: "buy" | "sell",
    trigger: number,
    lots: number,
    sl?: number,
    tp?: number,
  ) => void;
  // Drag-to-update for order price lines. Pending orders expose entry/SL/TP;
  // open positions expose SL/TP only (entry is locked once filled — the
  // simulator has already committed to that price). Both callbacks accept
  // a partial patch so the same drag handler can write back any single field.
  onUpdatePendingOrder: (
    id: string,
    patch: Partial<Pick<PendingOrder, "trigger_price" | "sl" | "tp" | "lots">>,
  ) => void;
  onUpdateOpenPosition: (
    id: string,
    patch: Partial<Pick<OpenPosition, "sl" | "tp">>,
  ) => void;
  // Cancel a pending limit order (delete from the queue, no fill). Wired
  // to the floating toolbar's trash button.
  onCancelPending: (id: string) => void;
  // Close an open position at the current market price. Wired to the open
  // position's trash button — same path as the Open Positions table's
  // close button so behavior is consistent (FX-rate guard, persistClose,
  // pending-close retry on save failure).
  onCloseOpenPosition: (pos: OpenPosition) => void;
  // Closed trades for the current symbol (already saved to the trades DB).
  // Rendered as entry/exit arrows + dashed connector, MT5-style — survives
  // rewind and Reload, so the user always sees the history of decisions
  // they've made within this backtest window.
  closedTrades: ClosedTradeMark[];
  // Demo accounts: hide all order-mutation affordances. Chart + drawings
  // + indicators still work (purely client-side), but Long/Short toolbar,
  // order-line strips/handles, and edit dialogs go away. The backend would
  // 403 these anyway via check_not_demo; this just keeps users out of dead
  // ends.
  readOnly?: boolean;
  // Display timezone (IANA) for the time axis + crosshair. Candle times stay
  // UTC — only the rendered labels shift. Defaults handled by the parent.
  displayTz: string;
}

export default function BacktestChart({
  candles,
  symbol,
  visibleCount,
  partialBar,
  loading,
  loadingLabel,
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
  onPlaceLimit,
  onUpdatePendingOrder,
  onUpdateOpenPosition,
  onCancelPending,
  onCloseOpenPosition,
  closedTrades,
  readOnly = false,
  displayTz,
}: BacktestChartProps) {
  const t = useT();
  const isMobile = useIsMobile();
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
  // Incremental candle-feed tracking (consumed by the setData effect far
  // below). Declared up here, beside the chart refs, so the chart-creation
  // effect can reset them whenever it builds a fresh (empty) series. Without
  // that reset, a series recreated by React Strict Mode's mount double-invoke
  // would pair with stale "previous" data and the feed effect would append
  // only the last bar onto an empty chart — the "all candles vanish on
  // tab-return" bug. Tying these to the series lifecycle keeps them in sync.
  const prevVisibleRef = useRef<Candle[]>([]);
  const prevCandlesRef = useRef<Candle[] | null>(null);
  // ``visible`` is recomputed below per render — but closures captured by
  // the click/move useEffect down below need the freshest value without
  // re-installing the listeners. The ref is written right after the
  // ``visible`` useMemo and read by the effect's handlers.
  const visibleRef = useRef<Candle[]>([]);
  const [positionZones, setPositionZones] = useState<PositionZones[]>([]);
  // Unified per-trade render state. One entry per open position OR closed
  // trade, holding every pixel coordinate the SVG overlay needs:
  //  - entry arrow + label (always present when entryX/entryY resolved)
  //  - exit arrow + label (closed trades only)
  //  - dashed connector entry → exit (closed trades only)
  // Built in a single effect so the three visual layers always share the
  // same source-of-truth coords (no chance of arrows drifting out of sync
  // with the connector after a TF switch / zoom). Recomputed on
  // pan/zoom/resize via ``paintTick``.
  const [tradeRenders, setTradeRenders] = useState<TradeRender[]>([]);
  const theme = useThemeStore((s) => s.theme);
  const lang = useLangStore((s) => s.lang);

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

  // Quick-entry placement mode. When non-null, the chart is in a "click to
  // place an entry" state: the cursor shows a horizontal preview at the price
  // it would commit to, and the first click opens the order dialog
  // pre-filled with that price. Lives as a sibling state to ``tool`` (drawings)
  // because placement-mode is a separate kind of pointer interaction — we
  // don't want to overload the drawing-tool enum with non-drawing modes.
  const [placementMode, setPlacementMode] = useState<"long" | "short" | null>(null);
  // Live price under the cursor while placement mode is active — drives the
  // SVG horizontal preview line. Cleared when the cursor leaves the chart
  // area so the line doesn't ghost off-screen.
  const [placementHoverPrice, setPlacementHoverPrice] = useState<number | null>(null);
  // Order-entry dialog state. ``price`` is captured at click time; the dialog
  // pre-fills with it but the user can change it before submit.
  const [entryDialog, setEntryDialog] = useState<
    { direction: "buy" | "sell"; price: number } | null
  >(null);

  // Selected order line — drives the floating toolbar (Edit/Delete) and
  // gates the second-mousedown drag. The TradingView-style flow is:
  //  1. Click an order line → it becomes selected (toolbar appears).
  //  2. Click + hold → drag the entry/SL/TP across the chart.
  //  3. Click empty chart → deselect.
  // ``kind`` distinguishes pending limits from open positions because their
  // edit/delete actions take different code paths (cancel vs close).
  const [selectedOrderId, setSelectedOrderId] = useState<
    { kind: "pending" | "open"; id: string } | null
  >(null);
  // Pending limit being edited via the floating-toolbar Edit button. Stored
  // as a snapshot (not just an id) so the dialog stays usable even if the
  // underlying order disappears mid-edit — e.g. autoplay advances a bar and
  // the limit fills, moving the order from pendingOrders to openPositions.
  // Without the snapshot, a live-lookup-by-id ``find`` would return null,
  // the dialog would unmount with the user's typed changes silently lost.
  const [editPendingOrder, setEditPendingOrder] = useState<PendingOrder | null>(null);
  // Same idea for an open position — opens a similar dialog with entry/lots
  // locked (the simulator has committed to those) and SL/TP editable.
  const [editOpenPosition, setEditOpenPosition] = useState<OpenPosition | null>(null);

  // When a pending limit fills, the simulator promotes it to an open
  // position carrying the SAME id (see page.tsx advance()). The user's
  // selection would otherwise silently vanish — the floating toolbar
  // would disappear precisely when they were focused on that trade.
  // Auto-migrate the selection to ``kind: "open"`` so the toolbar tracks
  // the trade through fill, and prune stale ids when the order disappears
  // entirely (cancel from elsewhere / close from the table).
  useEffect(() => {
    if (!selectedOrderId) return;
    const { kind, id } = selectedOrderId;
    if (kind === "pending") {
      if (pendingOrders.some((o) => o.id === id)) return;
      if (openPositions.some((p) => p.id === id)) {
        setSelectedOrderId({ kind: "open", id });
      } else {
        setSelectedOrderId(null);
      }
    } else {
      if (openPositions.some((p) => p.id === id)) return;
      setSelectedOrderId(null);
    }
  }, [pendingOrders, openPositions, selectedOrderId]);

  // Active drag, if any. Two flavors:
  //  - ``point``: an anchor handle is being dragged → one point updates.
  //  - ``move``:  the body of a drawing is being dragged → all points
  //               translate together. ``offsets`` is each point's position
  //               relative to the cursor at mousedown; the move handler
  //               applies ``cursor + offset`` per point.
  // Using a ref (not state) avoids re-binding the listener on every frame.
  type DragState =
    | { kind: "point"; drawingId: string; pointIndex: number }
    | { kind: "move"; drawingId: string; offsets: DrawingPoint[] }
    // Dragging an order price line (entry / SL / TP). ``orderKind``
    // discriminates between a pending limit and an open position — the
    // chart calls a different update callback for each. ``field`` picks
    // which numeric value gets rewritten on every mousemove.
    | {
        kind: "orderLine";
        orderKind: "pending" | "open";
        orderId: string;
        field: "entry" | "sl" | "tp";
      };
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
    // Note: ``priceFormat`` is intentionally not set here. The dedicated
    // ``[symbol]`` effect below applies it (and re-applies on instrument
    // switch). Reading ``symbol`` here would force ``symbol`` into this
    // effect's deps, which would re-create the entire chart on every
    // symbol change — losing zoom level, scroll position, and drawings.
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
    // A freshly-created series is empty — reset the incremental-feed tracking
    // so the next data effect does a full ``setData`` rather than appending
    // onto nothing. This is what makes the chart survive a series re-creation
    // (Strict Mode double-invoke, remount) when candle data is already cached.
    prevVisibleRef.current = [];
    prevCandlesRef.current = null;
    return () => {
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
      linesRef.current = [];
      prevVisibleRef.current = [];
      prevCandlesRef.current = null;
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

  // Crosshair tooltip on the time axis — prepend the weekday so the user
  // can see "Mon · 07 Jan '22 · 02:00" instead of just the date. Locale
  // follows the app's lang setting (ru/en). The lightweight-charts ``Time``
  // is a union of UTCTimestamp (number) | BusinessDay ({year,month,day}) |
  // business-day string ("2022-01-07"); we dispatch via the package's
  // type guards so all three are handled. Backtest only feeds numeric
  // times, so the BusinessDay / string branches are defensive — they keep
  // the formatter safe if the data source ever changes.
  //
  // ``Intl.DateTimeFormat`` instances are built once per ``lang`` change
  // and closed over by the formatter, avoiding a fresh allocation on
  // every crosshair move.
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    const locale = lang === "ru" ? "ru-RU" : "en-US";
    const tz = displayTz || "UTC";
    // Built once per (lang, tz) change and closed over by the formatters —
    // lightweight-charts calls tickMarkFormatter for every tick on every
    // repaint, so per-call Intl allocation must be avoided.
    const weekdayFmt = new Intl.DateTimeFormat(locale, { weekday: "short", timeZone: tz });
    const dateFmt = new Intl.DateTimeFormat(locale, {
      day: "2-digit", month: "short", year: "2-digit", timeZone: tz,
    });
    const clockFmt = new Intl.DateTimeFormat(locale, {
      hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: tz,
    });
    const secFmt = new Intl.DateTimeFormat(locale, {
      hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23", timeZone: tz,
    });
    const yearFmt = new Intl.DateTimeFormat(locale, { year: "numeric", timeZone: tz });
    const monthFmt = new Intl.DateTimeFormat(locale, { month: "short", timeZone: tz });
    const dayFmt = new Intl.DateTimeFormat(locale, { day: "2-digit", month: "short", timeZone: tz });

    // lightweight-charts Time is UTCTimestamp (number) | BusinessDay | string.
    // Backtest only feeds numeric times; the other branches are defensive.
    const toMs = (time: Time): number | null => {
      if (isUTCTimestamp(time)) return (time as number) * 1000;
      if (isBusinessDay(time)) return Date.UTC(time.year, time.month - 1, time.day);
      const ms = Date.parse(time as string);
      return Number.isNaN(ms) ? null : ms;
    };

    // Crosshair tooltip: "Mon · 07 Jan 26 · 14:00" (clock only for intraday).
    const formatTime = (time: Time): string => {
      const ms = toMs(time);
      if (ms == null) return String(time);
      const base = `${weekdayFmt.format(ms)} · ${dateFmt.format(ms)}`;
      return isUTCTimestamp(time) ? `${base} · ${clockFmt.format(ms)}` : base;
    };

    // Axis tick labels: granularity is chosen by lightweight-charts via
    // tickMarkType; we just render the corresponding piece in `tz`.
    const tickMarkFormatter = (time: Time, tickMarkType: TickMarkType): string => {
      const ms = toMs(time);
      if (ms == null) return "";
      switch (tickMarkType) {
        case TickMarkType.Year: return yearFmt.format(ms);
        case TickMarkType.Month: return monthFmt.format(ms);
        case TickMarkType.DayOfMonth: return dayFmt.format(ms);
        case TickMarkType.TimeWithSeconds: return secFmt.format(ms);
        case TickMarkType.Time: return clockFmt.format(ms);
        default: return clockFmt.format(ms);
      }
    };

    chart.applyOptions({
      localization: { locale, timeFormatter: formatTime },
      timeScale: { tickMarkFormatter },
    });
  }, [lang, displayTz]);

  // Re-apply price-axis precision when the user switches instrument mid-session.
  // createChart() runs once with an empty deps array, so without this the axis
  // would stay frozen on whatever symbol was selected at mount.
  //
  // Also force the price scale back to autoScale mode and reset the time
  // scale: if the user manually zoomed/dragged the axes on the previous
  // symbol, lightweight-charts switches them to manual mode and ignores
  // ``autoscaleInfoProvider`` ranges. Switching XAUUSD (~4000) → EURUSD
  // (~1.08) would otherwise leave the viewport stuck at the old prices /
  // time range, making the user pan around to find the candles.
  //
  // First-mount run is effectively a no-op: the series has no data yet,
  // ``autoScale: true`` is the lightweight-charts default, and
  // ``fitContent()`` on an empty series does nothing. The viewport reset
  // only matters from the second invocation onward (user changes symbol).
  useEffect(() => {
    const series = seriesRef.current;
    const chart = chartRef.current;
    if (!series || !chart) return;
    series.applyOptions({ priceFormat: priceFormatForSymbol(symbol) });
    chart.priceScale("right").applyOptions({ autoScale: true });
    chart.timeScale().fitContent();
  }, [symbol]);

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
      // ``visible`` (not ``candles``) — these helpers must operate on the
      // exact data series the chart was last fed via ``setData(visible)``,
      // otherwise binary-search indices won't align with the chart's
      // logical scale (the bug that flung drawings to the far left on
      // TF switch). ``visible`` is hoisted in the component body and the
      // closure captures the latest value at effect-run time.
      const time = extrapolateTimeForX(chart, clientX - rect.left, visibleRef.current);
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
      // Placement mode (Long/Short toolbar entry) takes precedence over the
      // drawing tool, so a user with the cursor tool active can still place
      // an order. Compute the chart-space price and open the order dialog.
      if (placementMode) {
        const point = computePoint(e.clientX, e.clientY);
        if (!point) return;
        setEntryDialog({
          direction: placementMode === "long" ? "buy" : "sell",
          price: point.price,
        });
        setPlacementMode(null);
        setPlacementHoverPrice(null);
        return;
      }
      if (tool === "cursor") {
        // Clicks on drawing elements / order line strips / their handles
        // bubble through SVG, which has its own selection handlers. Clicks
        // on the chart canvas or empty area land on non-SVG targets —
        // that's a "click off" gesture, so we clear both the drawing
        // selection and the order-line selection.
        const insideSvg = target?.closest("svg") != null;
        if (!insideSvg) {
          setSelectedId(null);
          setSelectedOrderId(null);
        }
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
      // Two-point tools (trendline, rectangle, fib, volumeProfile).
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

      // Placement-mode preview: render a horizontal line at the cursor's
      // price. Clear when the cursor leaves the chart area so it doesn't
      // freeze on the last in-area value.
      if (placementMode) {
        setPlacementHoverPrice(insideArea && cursorChart ? cursorChart.price : null);
      }

      const drag = dragRef.current;
      if (drag) {
        if (!cursorChart) return;
        if (drag.kind === "point") {
          onUpdateDrawingPoint(drag.drawingId, drag.pointIndex, cursorChart);
        } else if (drag.kind === "move") {
          // Translate every anchor by cursor + per-point offset captured
          // at mousedown. One batched update so React doesn't re-render
          // N times for N anchors.
          const newPoints = drag.offsets.map((off) => ({
            time: cursorChart.time + off.time,
            price: cursorChart.price + off.price,
          }));
          onUpdateDrawing(drag.drawingId, { points: newPoints });
        } else {
          // Order-line drag: write the cursor's price into the chosen
          // field. We deliberately do NOT validate SL/TP side (e.g. "SL
          // must be below entry for buy") — the user may want to flip
          // sides intentionally; the simulator's own exit logic will
          // resolve the next bar's behavior. Validation lives in the
          // dialogs where the user types prices manually.
          //
          // Explicit switch on (orderKind, field) rather than a computed
          // object key — a computed key widens to ``{[k: string]: number}``
          // which slips past the typed patch and lets a typo in ``field``
          // through silently. Exhaustive switch makes typos a compile error.
          const price = cursorChart.price;
          if (drag.orderKind === "pending") {
            switch (drag.field) {
              case "entry": onUpdatePendingOrder(drag.orderId, { trigger_price: price }); break;
              case "sl":    onUpdatePendingOrder(drag.orderId, { sl: price }); break;
              case "tp":    onUpdatePendingOrder(drag.orderId, { tp: price }); break;
            }
          } else {
            // Open positions never drag entry (chart strips skip it).
            switch (drag.field) {
              case "sl": onUpdateOpenPosition(drag.orderId, { sl: price }); break;
              case "tp": onUpdateOpenPosition(drag.orderId, { tp: price }); break;
              case "entry": break; // unreachable; strips are non-draggable
            }
          }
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
  }, [tool, draftPoint, placementMode, onAddDrawing, onUpdateDrawingPoint, onUpdateDrawing, onUpdatePendingOrder, onUpdateOpenPosition]);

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
        if (placementMode) {
          setPlacementMode(null);
          setPlacementHoverPrice(null);
        }
        setSelectedOrderId(null);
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
  }, [selectedId, tool, placementMode, drawings, onDeleteDrawing, onAddDrawing]);

  const visible = useMemo(() => {
    const full = candles.slice(0, Math.max(0, Math.min(visibleCount, candles.length)));
    if (partialBar) full.push(partialBar);
    return full;
  }, [candles, visibleCount, partialBar]);
  // Mirror ``visible`` into a ref so the click+mousemove useEffect (which
  // is installed once and reads stale closure state) can grab the freshest
  // array without us having to add ``visible`` to its deps and reinstall
  // listeners on every partial-bar tick.
  useEffect(() => {
    visibleRef.current = visible;
  }, [visible]);

  // Incrementally feed the candle series. During replay the playhead advances
  // one bar (or just mutates the in-progress partial bar) per tick, so the
  // common case is "append one bar / update the last bar" — ``series.update``
  // is O(1), whereas ``setData`` re-indexes the whole revealed array (O(n) per
  // tick → O(n^2) over a run).
  //
  // Eligibility is gated on the SOURCE ``candles`` array being the same object
  // reference as last render, not on comparing bar timestamps. That's the only
  // reliable signal: a symbol switch keeps the same timeframe+window, so the
  // candle *timestamps* are identical and only the prices differ — a time-based
  // prefix check would wrongly accept it and leave stale bars on screen. Every
  // real data change (symbol switch, TF switch, fresh load, refetch) yields a
  // NEW ``candles`` array, forcing the safe ``setData`` path; advancing the
  // playhead reslices the SAME array, so prior bars are guaranteed unchanged.
  // (prevVisibleRef / prevCandlesRef are declared up with the chart refs so
  // the chart-creation effect can reset them when it builds a fresh series —
  // see the comment there.)
  useEffect(() => {
    const series = seriesRef.current;
    if (!series) return;
    const toBar = (c: Candle) => ({
      time: c.time as UTCTimestamp,
      open: c.open,
      high: c.high,
      low: c.low,
      close: c.close,
    });
    const prev = prevVisibleRef.current;
    // Same underlying fetch + the revealed slice grew by at most one bar ⇒ only
    // the trailing (possibly partial) bar can have changed. A shrink (rewind)
    // or a >1 jump (skip-to-entry/exit) falls through to setData.
    const sameSource = prevCandlesRef.current === candles;
    const incremental =
      sameSource &&
      prev.length > 0 &&
      visible.length >= prev.length &&
      visible.length - prev.length <= 1;
    if (incremental) {
      // Re-push from the previous last bar forward: that bar may have gone
      // partial → more-complete, and any newly appended bar follows it.
      // ``update`` must be called in ascending time order, which this is.
      for (let i = Math.max(0, prev.length - 1); i < visible.length; i++) {
        series.update(toBar(visible[i]));
      }
    } else {
      series.setData(visible.map(toBar));
    }
    prevVisibleRef.current = visible;
    prevCandlesRef.current = candles;
  }, [visible, candles]);

  // Price-axis range. Spans only the bars revealed so far, not the entire
  // historical period — otherwise opening a multi-year USDJPY session
  // (range ~100..162) squashes the current ~155 area into a thin band.
  // ``visible`` follows ``visibleCount`` as the user advances, so the
  // axis naturally widens with the bars they've stepped through.
  //
  // Bounds are memoized to scalars so the effect's deps are stable across
  // unrelated parent re-renders. ``partialBar`` is intentionally NOT
  // memoized upstream (it's a runtime ``qc.getQueryData`` lookup), so
  // ``visible`` re-memos every render whenever a partial bar exists.
  // Depending on ``visible`` directly would reinstall a fresh
  // ``autoscaleInfoProvider`` on every keystroke / hover / drag.
  const [visLo, visHi] = useMemo(() => {
    if (visible.length === 0) return [0, 0];
    let lo = Infinity;
    let hi = -Infinity;
    for (const c of visible) {
      if (c.low < lo) lo = c.low;
      if (c.high > hi) hi = c.high;
    }
    return [lo, hi];
  }, [visible]);

  useEffect(() => {
    const series = seriesRef.current;
    if (!series || visLo === visHi) return;
    const pad = (visHi - visLo) * 0.04 || 1;
    series.applyOptions({
      autoscaleInfoProvider: () => ({
        priceRange: { minValue: visLo - pad, maxValue: visHi + pad },
      }),
    });
  }, [visLo, visHi]);

  // Re-create SL/TP/entry/trigger price lines for every active order whenever
  // the set, its prices, or the selected order change. Cheaper than diffing —
  // handful of lines max. Selected orders get a brighter palette + double
  // width so the user can see at a glance which trade they're editing.
  useEffect(() => {
    const series = seriesRef.current;
    if (!series) return;
    for (const line of linesRef.current) series.removePriceLine(line);
    linesRef.current = [];
    // Brighten palette for the selected order. Unselected lines use the
    // muted Tailwind 600 shades (good signal/noise on the chart); selected
    // jump to the 400/500 brights and double their stroke width.
    const sel = (kind: "pending" | "open", id: string) =>
      selectedOrderId?.kind === kind && selectedOrderId.id === id;
    const palette = (selected: boolean) => ({
      entryBuy: selected ? "#60a5fa" : "#3b82f6",
      sl: selected ? "#ef4444" : "#dc2626",
      tp: selected ? "#22c55e" : "#16a34a",
      lineWidth: (selected ? 2 : 1) as 1 | 2,
    });
    for (const pos of openPositions) {
      const p = palette(sel("open", pos.id));
      linesRef.current.push(
        series.createPriceLine({
          price: pos.entry_price,
          color: p.entryBuy,
          lineWidth: p.lineWidth,
          lineStyle: LineStyle.Solid,
          axisLabelVisible: true,
          title: `${pos.direction === "buy" ? "B" : "S"} ${pos.lots}`,
        }),
      );
      if (pos.sl != null) {
        linesRef.current.push(series.createPriceLine({
          price: pos.sl, color: p.sl, lineWidth: p.lineWidth,
          lineStyle: LineStyle.Dashed, axisLabelVisible: true, title: "SL",
        }));
      }
      if (pos.tp != null) {
        linesRef.current.push(series.createPriceLine({
          price: pos.tp, color: p.tp, lineWidth: p.lineWidth,
          lineStyle: LineStyle.Dashed, axisLabelVisible: true, title: "TP",
        }));
      }
    }
    for (const ord of pendingOrders) {
      const p = palette(sel("pending", ord.id));
      linesRef.current.push(
        series.createPriceLine({
          price: ord.trigger_price,
          color: ord.direction === "buy" ? p.tp : p.sl,
          lineWidth: p.lineWidth,
          lineStyle: LineStyle.Dotted,
          axisLabelVisible: true,
          title: `${ord.direction === "buy" ? "Buy" : "Sell"} Lim ${ord.lots}`,
        }),
      );
      if (ord.sl != null) {
        linesRef.current.push(series.createPriceLine({
          price: ord.sl, color: p.sl, lineWidth: p.lineWidth,
          lineStyle: LineStyle.Dotted, axisLabelVisible: true, title: "SL (lim)",
        }));
      }
      if (ord.tp != null) {
        linesRef.current.push(series.createPriceLine({
          price: ord.tp, color: p.tp, lineWidth: p.lineWidth,
          lineStyle: LineStyle.Dotted, axisLabelVisible: true, title: "TP (lim)",
        }));
      }
    }
  }, [openPositions, pendingOrders, selectedOrderId]);

  // Unified trade-render computation — produces one ``TradeRender`` per
  // open position or closed trade, holding entry/exit pixel coords used
  // by the SVG overlay below (entry arrow, optional exit arrow + dashed
  // connector). Centralising the snap + coord lookups guarantees the
  // arrows and connector always land on the same bar; if one side hides
  // because timeToCoordinate returned null, the others hide with it.
  //
  // ``findEventCandleIndex`` snaps the event's wall-clock time to the
  // current TF's containing bar so an M15-opened trade still shows on H1
  // (the raw mid-bar timestamp would otherwise return null).
  useEffect(() => {
    const chart = chartRef.current;
    const series = seriesRef.current;
    if (!chart || !series) {
      setTradeRenders([]);
      return;
    }
    const ts = chart.timeScale();
    const xForTime = (t: number) => {
      const idx = findEventCandleIndex(candles, t);
      if (idx < 0 || idx >= visible.length) return null;
      return ts.timeToCoordinate(candles[idx].time as UTCTimestamp);
    };
    const out: TradeRender[] = [];
    for (const pos of openPositions) {
      const x = xForTime(pos.entry_time);
      const y = series.priceToCoordinate(pos.entry_price);
      if (x == null || y == null) continue;
      out.push({
        id: `open-${pos.id}`,
        kind: "open",
        direction: pos.direction,
        entryX: x,
        entryY: y,
      });
    }
    for (const tr of closedTrades) {
      const ex = xForTime(tr.entry_time);
      const ey = series.priceToCoordinate(tr.entry_price);
      if (ex == null || ey == null) continue;
      const xx = xForTime(tr.exit_time);
      const xy = series.priceToCoordinate(tr.exit_price);
      const entry: TradeRender = {
        id: `closed-${tr.id}`,
        kind: "closed",
        direction: tr.direction,
        entryX: ex,
        entryY: ey,
        pnlSign: tr.pnl > 0 ? 1 : tr.pnl < 0 ? -1 : 0,
      };
      if (xx != null && xy != null) {
        entry.exitX = xx;
        entry.exitY = xy;
      }
      out.push(entry);
    }
    setTradeRenders(out);
  }, [candles, visible.length, openPositions, closedTrades, paintTick]);

  // Trade zones — per open position, two nested rectangles per side:
  //   OUTER (dashed, light fill) — entry → TP / entry → SL: static targets.
  //   INNER (saturated, no border) — entry → favorable / adverse extreme:
  //     how far price has gotten since the position opened. Grows as the
  //     playhead advances. Clamped to its outer target so the saturated
  //     rectangle never sticks out past the dashed boundary.
  // Multiple open positions stack — each gets its own pair of zones.
  // paintTick re-fires on chart pan/zoom/resize so the HTML overlays track
  // the canvas.
  useEffect(() => {
    const chart = chartRef.current;
    const series = seriesRef.current;
    if (!chart || !series || visible.length === 0) {
      setPositionZones([]);
      return;
    }
    const ts = chart.timeScale();
    const next: PositionZones[] = [];

    // Per-position zone computation. Stretches from the entry candle to
    // the playhead (last revealed bar) and carries static TP/SL targets
    // as outer rectangles + favorable/adverse excursion as inner
    // rectangles. Only invoked for open positions — closed trades render
    // as bare arrows + dashed connector elsewhere, no zone needed.
    const pushZones = (
      id: string,
      entry_time: number,
      entry_price: number,
      direction: "buy" | "sell",
      tp: number | undefined,
      sl: number | undefined,
    ) => {
      const entryIdx = findEventCandleIndex(candles, entry_time);
      if (entryIdx < 0 || entryIdx >= visible.length) return;
      const endIdx = visible.length - 1;
      if (endIdx < entryIdx) return;
      let minLow = entry_price;
      let maxHigh = entry_price;
      for (let i = entryIdx; i <= endIdx; i++) {
        const c = visible[i];
        if (c.low < minLow) minLow = c.low;
        if (c.high > maxHigh) maxHigh = c.high;
      }
      const isBuy = direction === "buy";
      let favorableExtreme = isBuy ? maxHigh : minLow;
      let adverseExtreme = isBuy ? minLow : maxHigh;
      if (tp != null) {
        favorableExtreme = isBuy
          ? Math.min(favorableExtreme, tp)
          : Math.max(favorableExtreme, tp);
      }
      if (sl != null) {
        adverseExtreme = isBuy
          ? Math.max(adverseExtreme, sl)
          : Math.min(adverseExtreme, sl);
      }
      const x1 = ts.timeToCoordinate(candles[entryIdx].time as UTCTimestamp);
      const x2 = ts.timeToCoordinate(visible[endIdx].time as UTCTimestamp);
      const yEntry = series.priceToCoordinate(entry_price);
      if (x1 == null || x2 == null || yEntry == null) return;
      const left = Math.min(x1, x2);
      const width = Math.max(ZONE_MIN_WIDTH_PX, Math.abs(x2 - x1));
      const rectBetween = (yA: number, yB: number): ZoneRect | undefined => {
        const top = Math.min(yA, yB);
        const bottom = Math.max(yA, yB);
        if (bottom - top <= ZONE_MIN_HEIGHT_PX) return undefined;
        return { left, top, width, height: bottom - top };
      };
      const pz: PositionZones = { id };
      if (tp != null) {
        const yTP = series.priceToCoordinate(tp);
        if (yTP != null) pz.profitOuter = rectBetween(yEntry, yTP);
      }
      if (sl != null) {
        const ySL = series.priceToCoordinate(sl);
        if (ySL != null) pz.lossOuter = rectBetween(yEntry, ySL);
      }
      const yFav = series.priceToCoordinate(favorableExtreme);
      if (yFav != null) pz.profitInner = rectBetween(yEntry, yFav);
      const yAdv = series.priceToCoordinate(adverseExtreme);
      if (yAdv != null) pz.lossInner = rectBetween(yEntry, yAdv);
      next.push(pz);
    };

    for (const pos of openPositions) {
      pushZones(`open-${pos.id}`, pos.entry_time, pos.entry_price, pos.direction, pos.tp, pos.sl);
    }

    setPositionZones(next);
    // ``visible`` (not visible.length) — the inner-zone math reads
    // visible[i].low/high inside the loop, so partial-bar OHLC updates
    // mid-bar must trigger a recompute even when length is unchanged.
  }, [candles, visible, openPositions, paintTick]);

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
    // Visible candles (fully-revealed + partial). Volume-profile drawings
    // need this to slice OHLCV by time range. ``visible`` is the same array
    // the candlestick series renders, so the profile always matches what
    // the user actually sees.
    candles: visible,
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
    const xOf = (time: number) => extrapolateXForTime(chart, time, visible);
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
    if (d.type === "volumeProfile") {
      // For the volume profile, the user's click-Y on the chart is
      // typically mid-action, not above the histogram — anchoring the
      // floating toolbar to it lands the toolbar on top of the bars.
      // Anchor instead to the top of the histogram's natural price range
      // (yOf(priceHigh)) at the range's horizontal midpoint, so the
      // toolbar floats just above the bars where it's visible.
      const x1 = xOf(d.points[0].time);
      const x2 = xOf(d.points[1].time);
      if (x1 == null || x2 == null) return null;
      const tLo = Math.min(d.points[0].time, d.points[1].time);
      const tHi = Math.max(d.points[0].time, d.points[1].time);
      const cfg = { ...VOLUME_PROFILE_DEFAULTS, ...(d.volumeProfile ?? {}) };
      const prof = computeVolumeProfile(visible, tLo, tHi, cfg.rows, cfg.valueAreaPct);
      const yTop = prof.rows.length > 0 ? yOf(prof.priceHigh) : null;
      // Fallback to a fixed offset from the top when the range is empty —
      // still gives the user a reachable toolbar.
      return { left: (x1 + x2) / 2, top: yTop ?? 24 };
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

  // Floating toolbar for the selected order line. Pending orders expose
  // Edit (opens the limit dialog with current values) + Delete (cancels the
  // order); open positions expose only Delete (= close at market). Toolbar
  // anchors to the entry/trigger Y so it stays put as SL/TP get dragged.
  /* eslint-disable react-hooks/refs */
  const orderToolbar = (() => {
    if (!selectedOrderId) return null;
    const series = seriesRef.current;
    const container = containerRef.current;
    if (!series || !container) return null;
    let yAnchor: number | null = null;
    let actions: ReturnType<typeof buildDefaultDrawingActions> = [];
    if (selectedOrderId.kind === "pending") {
      const ord = pendingOrders.find((o) => o.id === selectedOrderId.id);
      if (!ord) return null;
      yAnchor = series.priceToCoordinate(ord.trigger_price);
      actions = buildDefaultDrawingActions({
        t,
        onSettings: () => setEditPendingOrder(ord),
        onDelete: () => {
          onCancelPending(ord.id);
          setSelectedOrderId(null);
        },
      });
    } else {
      const pos = openPositions.find((p) => p.id === selectedOrderId.id);
      if (!pos) return null;
      yAnchor = series.priceToCoordinate(pos.entry_price);
      // Gear opens a SL/TP edit dialog (entry + lots are locked — the
      // simulator already committed to them on fill). Trash closes the
      // position at market — same path as the table's X button.
      actions = buildDefaultDrawingActions({
        t,
        onSettings: () => setEditOpenPosition(pos),
        onDelete: () => {
          onCloseOpenPosition(pos);
          setSelectedOrderId(null);
        },
      });
    }
    if (yAnchor == null) return null;
    return {
      position: { left: container.clientWidth / 2, top: yAnchor },
      actions,
    };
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
    <Card className="p-2 relative" style={{ height: isMobile ? Math.min(chartHeight, 340) : chartHeight }}>
      <div className="flex h-full gap-1">
        {/* Entire drawing toolbar is hidden for demo viewers — no need for
            granular per-section flags since the whole component disappears.
            If we ever want a partial-permission middle state, reintroduce
            ``showPlacementButtons``/``showIndicators`` then. */}
        {!readOnly && <DrawingToolbar
          tool={tool}
          placementMode={placementMode}
          onToolChange={(next) => {
            setTool(next);
            setDraftPoint(null);
            setHoverPoint(null);
            // Activating a drawing tool exits placement mode — the two
            // pointer modes are mutually exclusive.
            setPlacementMode(null);
            setPlacementHoverPrice(null);
          }}
          onPlacementModeChange={(mode) => {
            // Toggling: clicking the same button cancels; clicking the other
            // switches direction. Either way drop any in-progress drawing.
            setPlacementMode((prev) => (prev === mode ? null : mode));
            setPlacementHoverPrice(null);
            setDraftPoint(null);
            setHoverPoint(null);
            if (tool !== "cursor") setTool("cursor");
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
        />}
        <div ref={chartAreaRef} className="relative flex-1 min-w-0 overflow-hidden">
          {loading && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-background/70 z-10">
              <Loader2 className="animate-spin text-muted-foreground" />
              {loadingLabel && (
                <div className="text-xs text-muted-foreground">{loadingLabel}</div>
              )}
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
            style={{
              cursor:
                placementMode != null
                  ? "crosshair"
                  : tool === "cursor"
                    ? "default"
                    : "crosshair",
            }}
          />
          {/* Trade zones — nested rectangles per open position, anchored to
              the entry candle and stretching to the playhead. zIndex 4 keeps
              them above the chart canvas but below indicators (9), drawings
              (10), and order-line handles (11) so trading affordances stay
              clickable. */}
          {positionZones.map((pz) => (
            <div key={pz.id}>
              {pz.profitOuter && (
                <div
                  style={{
                    position: "absolute",
                    left: pz.profitOuter.left,
                    top: pz.profitOuter.top,
                    width: pz.profitOuter.width,
                    height: pz.profitOuter.height,
                    backgroundColor: `rgba(22, 163, 74, ${ZONE_OUTER_ALPHA})`,
                    border: `1px dashed rgba(22, 163, 74, ${ZONE_OUTER_BORDER_ALPHA})`,
                    pointerEvents: "none",
                    zIndex: 4,
                  }}
                />
              )}
              {pz.lossOuter && (
                <div
                  style={{
                    position: "absolute",
                    left: pz.lossOuter.left,
                    top: pz.lossOuter.top,
                    width: pz.lossOuter.width,
                    height: pz.lossOuter.height,
                    backgroundColor: `rgba(220, 38, 38, ${ZONE_OUTER_ALPHA})`,
                    border: `1px dashed rgba(220, 38, 38, ${ZONE_OUTER_BORDER_ALPHA})`,
                    pointerEvents: "none",
                    zIndex: 4,
                  }}
                />
              )}
              {pz.profitInner && (
                <div
                  style={{
                    position: "absolute",
                    left: pz.profitInner.left,
                    top: pz.profitInner.top,
                    width: pz.profitInner.width,
                    height: pz.profitInner.height,
                    backgroundColor: `rgba(22, 163, 74, ${ZONE_INNER_ALPHA})`,
                    pointerEvents: "none",
                    zIndex: 5,
                  }}
                />
              )}
              {pz.lossInner && (
                <div
                  style={{
                    position: "absolute",
                    left: pz.lossInner.left,
                    top: pz.lossInner.top,
                    width: pz.lossInner.width,
                    height: pz.lossInner.height,
                    backgroundColor: `rgba(220, 38, 38, ${ZONE_INNER_ALPHA})`,
                    pointerEvents: "none",
                    zIndex: 5,
                  }}
                />
              )}
            </div>
          ))}
          {/* Trade overlay — entry/exit arrows + closed-trade dashed
              connector. zIndex 8: above the trade zones (4-5), below
              indicators (9) / drawings (10) / order handles (11). Arrows
              are SVG triangles with their *tip* at the exact entry/exit
              price + an "Entry" or "Exit" label — same visual language as
              Trade Replay, but pinned to price instead of candle
              high/low. Driven by the unified ``tradeRenders`` state so
              arrows, labels, and connectors share coords by construction
              (no chance of one drifting after a TF switch). */}
          {tradeRenders.length > 0 && (
            <svg
              style={{
                position: "absolute",
                inset: 0,
                pointerEvents: "none",
                overflow: "visible",
                zIndex: 8,
              }}
              width="100%"
              height="100%"
            >
              {/* Connectors first so arrows paint on top. Color: green for
                  a winning trade, red for a loss, neutral grey for an
                  exactly-zero PnL (commission-only flat trade). */}
              {tradeRenders.map((r) => {
                if (r.kind !== "closed" || r.exitX == null || r.exitY == null) return null;
                const stroke = r.pnlSign === 1 ? "#16a34a"
                  : r.pnlSign === -1 ? "#dc2626"
                  : "#9ca3af";
                return (
                  <line
                    key={`conn-${r.id}`}
                    x1={r.entryX}
                    y1={r.entryY}
                    x2={r.exitX}
                    y2={r.exitY}
                    stroke={stroke}
                    strokeWidth={1.2}
                    strokeDasharray="4 3"
                    opacity={0.85}
                  />
                );
              })}
              {/* Arrows. lightweight-charts' default marker proportions:
                  small filled triangle (~5px half-width × ~7px height),
                  no stroke, faint text label snug to the base. */}
              {tradeRenders.map((r) => {
                const renderArrow = (
                  key: string,
                  x: number,
                  y: number,
                  role: "entry" | "exit",
                ) => {
                  const W = 5;
                  const H = 7;
                  const color = role === "entry" ? "#3b82f6" : "#a855f7";
                  // ``pointsUp`` = triangle ▲ with TIP at (x, y), base
                  // below. Buy-entry and sell-exit point up (toward the
                  // price from below); sell-entry and buy-exit point
                  // down (from above).
                  const pointsUp = role === "entry"
                    ? r.direction === "buy"
                    : r.direction === "sell";
                  const points = pointsUp
                    ? `${x},${y} ${x - W},${y + H} ${x + W},${y + H}`
                    : `${x},${y} ${x - W},${y - H} ${x + W},${y - H}`;
                  const labelY = pointsUp ? y + H + 10 : y - H - 3;
                  const label = role === "entry" ? "Entry" : "Exit";
                  return (
                    <g key={key}>
                      <polygon points={points} fill={color} />
                      <text
                        x={x}
                        y={labelY}
                        textAnchor="middle"
                        fontSize={10}
                        fill={color}
                      >
                        {label}
                      </text>
                    </g>
                  );
                };
                const parts: React.ReactNode[] = [
                  renderArrow(`${r.id}-entry`, r.entryX, r.entryY, "entry"),
                ];
                if (r.kind === "closed" && r.exitX != null && r.exitY != null) {
                  parts.push(renderArrow(`${r.id}-exit`, r.exitX, r.exitY, "exit"));
                }
                return <g key={r.id}>{parts}</g>;
              })}
            </svg>
          )}
          {/* Placement-mode horizontal preview. Refs are read here directly
              because pixel positions depend on the live chart instance;
              paintTick already gates re-renders for chart-state changes,
              and placementHoverPrice triggers re-render for cursor moves. */}
          {/* eslint-disable react-hooks/refs */}
          {renderPlacementPreview({
            placementMode,
            placementHoverPrice,
            series: seriesRef.current,
            container: containerRef.current,
          })}
          {!readOnly && renderOrderLineHandles({
            pendingOrders,
            openPositions,
            selectedOrderId,
            series: seriesRef.current,
            container: containerRef.current,
            paintTick,
            onSelect: (kind, id) => setSelectedOrderId({ kind, id }),
            onStartDrag: (kind, id, field) => {
              dragRef.current = { kind: "orderLine", orderKind: kind, orderId: id, field };
            },
          })}
          {/* eslint-enable react-hooks/refs */}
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
            // Pass ``visible`` (what the chart actually rendered), not the
            // full ``candles`` — the binary-search inside extrapolateXForTime
            // must produce indices that match the chart's current logical
            // scale, which is set from ``visible`` via setData.
            candles: visible,
            paintTick,
            onIndicatorClick: setEditIndicatorId,
          })}
          {/* eslint-enable react-hooks/refs */}
          {overlay}
          {selectedDrawing && toolbarAnchor && (
            <DrawingFloatingToolbar position={toolbarAnchor} actions={toolbarActions} />
          )}
          {!readOnly && orderToolbar && (
            <DrawingFloatingToolbar
              position={orderToolbar.position}
              actions={orderToolbar.actions}
            />
          )}
        </div>
      </div>
      <div
        onMouseDown={onResizeStart}
        className="hidden md:flex absolute left-0 right-0 bottom-0 h-2 cursor-ns-resize group items-center justify-center"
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
      <EntryOrderDialog
        open={!readOnly && entryDialog != null}
        mode="place"
        direction={entryDialog?.direction ?? "buy"}
        initialPrice={entryDialog?.price ?? 0}
        onClose={() => setEntryDialog(null)}
        onSubmit={(entry, lots, sl, tp) => {
          if (entryDialog) {
            onPlaceLimit(entryDialog.direction, entry, lots, sl, tp);
          }
          setEntryDialog(null);
        }}
      />
      {/* Edit dialog for an open position. Entry + lots are disabled inputs
          (display-only); only SL + TP submit through onUpdateOpenPosition.
          Snapshot-backed: the dialog renders from ``editOpenPosition`` (set
          once on open) regardless of whether the underlying position gets
          closed mid-dialog. On submit we look the position up in live props
          — if it's gone (auto-closed by SL/TP, or manually closed from the
          table), the edits are silently dropped. */}
      <EntryOrderDialog
        open={!readOnly && editOpenPosition != null}
        mode="edit-position"
        direction={editOpenPosition?.direction ?? "buy"}
        initialPrice={editOpenPosition?.entry_price ?? 0}
        initialLots={editOpenPosition?.lots}
        initialSl={editOpenPosition?.sl}
        initialTp={editOpenPosition?.tp}
        onClose={() => setEditOpenPosition(null)}
        onSubmit={(_entry, _lots, sl, tp) => {
          if (editOpenPosition && openPositions.some((p) => p.id === editOpenPosition.id)) {
            // Only SL/TP submit — entry + lots are locked. ``undefined``
            // means "clear the field"; the patch shape supports that.
            onUpdateOpenPosition(editOpenPosition.id, { sl, tp });
          }
          setEditOpenPosition(null);
        }}
      />
      {/* Edit dialog for an existing pending limit. Snapshot-backed for the
          same reason as above — if the order fills while the dialog is open,
          the dialog stays mounted with the user's edits intact. On submit
          we check where the order lives now: still pending → write all four
          fields; already filled → write just SL/TP to the new open position
          (entry + lots are now locked by the fill). Gone → drop. */}
      <EntryOrderDialog
        open={!readOnly && editPendingOrder != null}
        mode="edit"
        direction={editPendingOrder?.direction ?? "buy"}
        initialPrice={editPendingOrder?.trigger_price ?? 0}
        initialLots={editPendingOrder?.lots}
        initialSl={editPendingOrder?.sl}
        initialTp={editPendingOrder?.tp}
        onClose={() => setEditPendingOrder(null)}
        onSubmit={(entry, lots, sl, tp) => {
          const snap = editPendingOrder;
          if (snap) {
            if (pendingOrders.some((o) => o.id === snap.id)) {
              onUpdatePendingOrder(snap.id, {
                trigger_price: entry,
                lots,
                sl,
                tp,
              });
            } else if (openPositions.some((p) => p.id === snap.id)) {
              // Filled mid-edit: salvage what's still mutable.
              onUpdateOpenPosition(snap.id, { sl, tp });
            }
          }
          setEditPendingOrder(null);
        }}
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
  placementMode,
  onToolChange,
  onPlacementModeChange,
  onDeleteSelected,
  onClearAll,
  canDeleteSelected,
  canClearAll,
  onOpenIndicators,
}: {
  tool: DrawingTool;
  // Active quick-entry placement, if any. Drives the highlight on the
  // Long/Short toolbar buttons so the user sees which mode they armed.
  placementMode: "long" | "short" | null;
  onToolChange: (t: DrawingTool) => void;
  onPlacementModeChange: (mode: "long" | "short") => void;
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
    { id: "volumeProfile", icon: VolumeProfileIcon, label: t("backtest.draw.volumeProfile") },
    { id: "text", icon: Type, label: t("backtest.draw.text") },
  ];
  return (
    // Drawing tools are mouse-only this pass (39 mouse handlers across this
    // file + _drawing_ui.tsx — converting them to pointer events is a
    // follow-up). Hiding the toolbar below `md` avoids advertising buttons
    // that can't actually draw on touch; everything else on this page works
    // on mobile.
    <div className="hidden md:flex flex-col gap-1 py-1 px-1 border-r border-border bg-card/50 rounded-md">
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
      <div className="h-px bg-border my-1" />
      <Button
        type="button"
        title={t("backtest.placeLong")}
        aria-label={t("backtest.placeLong")}
        size="icon"
        variant={placementMode === "long" ? "default" : "ghost"}
        onClick={() => onPlacementModeChange("long")}
        className={placementMode === "long" ? "" : "text-green-600 hover:text-green-700"}
      >
        <LongIcon size={16} />
      </Button>
      <Button
        type="button"
        title={t("backtest.placeShort")}
        aria-label={t("backtest.placeShort")}
        size="icon"
        variant={placementMode === "short" ? "default" : "ghost"}
        onClick={() => onPlacementModeChange("short")}
        className={placementMode === "short" ? "" : "text-red-600 hover:text-red-700"}
      >
        <ShortIcon size={16} />
      </Button>
    </div>
  );
}

// ── Entry-order dialog (opened by Long/Short toolbar placement) ──────────────
// Pre-fills the entry with the price the user clicked on the chart; all four
// fields are editable. Validation matches the OrderForm flow: lots > 0,
// SL on the correct side, TP on the correct side. The actual order is placed
// as a limit via the parent's ``onPlaceLimit`` — that keeps the simulator's
// fill semantics (skip-the-placement-bar, gap fills) consistent across both
// entry paths.
function EntryOrderDialog({
  open,
  mode,
  direction,
  initialPrice,
  initialLots,
  initialSl,
  initialTp,
  onClose,
  onSubmit,
}: {
  open: boolean;
  // ``place``         = creating a new limit order.
  // ``edit``          = modifying an existing pending limit; all four fields
  //                     pre-filled and editable.
  // ``edit-position`` = modifying an open position; entry + lots are locked
  //                     (the simulator has committed to those on fill), only
  //                     SL + TP can change.
  mode: "place" | "edit" | "edit-position";
  direction: "buy" | "sell";
  initialPrice: number;
  initialLots?: number;
  initialSl?: number;
  initialTp?: number;
  onClose: () => void;
  onSubmit: (entry: number, lots: number, sl?: number, tp?: number) => void;
}) {
  const t = useT();
  const [entry, setEntry] = useState("");
  const [lots, setLots] = useState("0.1");
  const [sl, setSl] = useState("");
  const [tp, setTp] = useState("");
  const [error, setError] = useState<string | null>(null);

  // Seed inputs when the dialog opens (open transition false → true). Same
  // pattern as the other dialogs in _drawing_ui.tsx — an inline guard avoids
  // a useEffect setState-cascade lint hit while still re-seeding only on
  // open, not on every ``initialPrice`` change.
  const [wasOpen, setWasOpen] = useState(false);
  if (open && !wasOpen) {
    setEntry(initialPrice ? initialPrice.toFixed(5) : "");
    setLots(initialLots != null ? String(initialLots) : "0.1");
    setSl(initialSl != null ? initialSl.toFixed(5) : "");
    setTp(initialTp != null ? initialTp.toFixed(5) : "");
    setError(null);
    setWasOpen(true);
  } else if (!open && wasOpen) {
    setWasOpen(false);
  }

  const submit = () => {
    const entryNum = Number(entry);
    const lotsNum = Number(lots);
    if (!Number.isFinite(entryNum) || entryNum <= 0) {
      setError(t("backtest.entryInvalid"));
      return;
    }
    if (!Number.isFinite(lotsNum) || lotsNum <= 0) {
      setError(t("backtest.lotsMin"));
      return;
    }
    const slNum = sl.trim() === "" ? undefined : Number(sl);
    const tpNum = tp.trim() === "" ? undefined : Number(tp);
    if (slNum != null) {
      // Buy SL must be below entry; Sell SL must be above.
      const wrong = direction === "buy" ? slNum >= entryNum : slNum <= entryNum;
      if (wrong) {
        setError(t("backtest.slInvalid", {
          side: direction === "buy" ? t("backtest.side.below") : t("backtest.side.above"),
        }));
        return;
      }
    }
    if (tpNum != null) {
      const wrong = direction === "buy" ? tpNum <= entryNum : tpNum >= entryNum;
      if (wrong) {
        setError(t("backtest.tpInvalid", {
          side: direction === "buy" ? t("backtest.side.above") : t("backtest.side.below"),
        }));
        return;
      }
    }
    onSubmit(entryNum, lotsNum, slNum, tpNum);
  };

  const title =
    mode === "edit" ? t("backtest.editLimit")
    : mode === "edit-position" ? t("backtest.editPosition")
    : direction === "buy" ? t("backtest.placeLong") : t("backtest.placeShort");
  const tone = direction === "buy" ? "text-green-600" : "text-red-600";
  const submitLabel =
    mode === "place"
      ? direction === "buy" ? t("backtest.buy") : t("backtest.sell")
      : t("common.save");
  const lockEntry = mode === "edit-position";
  const lockLots = mode === "edit-position";

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-sm">
        <DialogHeader>
          <DialogTitle className={tone}>{title}</DialogTitle>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            submit();
          }}
          className="space-y-3"
        >
          <div className="space-y-1">
            <label className="text-xs text-muted-foreground">{t("backtest.entryPrice")}</label>
            <Input
              type="number"
              step="0.00001"
              value={entry}
              onChange={(e) => setEntry(e.target.value)}
              disabled={lockEntry}
              autoFocus={!lockEntry}
            />
          </div>
          <div className="grid grid-cols-3 gap-2">
            <div className="space-y-1">
              <label className="text-xs text-muted-foreground">{t("backtest.lots")}</label>
              <Input
                type="number"
                step="0.01"
                min="0.01"
                value={lots}
                onChange={(e) => setLots(e.target.value)}
                disabled={lockLots}
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs text-muted-foreground">{t("backtest.sl")}</label>
              <Input
                type="number"
                step="0.00001"
                value={sl}
                onChange={(e) => setSl(e.target.value)}
                placeholder="—"
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs text-muted-foreground">{t("backtest.tp")}</label>
              <Input
                type="number"
                step="0.00001"
                value={tp}
                onChange={(e) => setTp(e.target.value)}
                placeholder="—"
              />
            </div>
          </div>
          {error && <p className="text-sm text-red-500">{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              {t("common.cancel")}
            </Button>
            <Button
              type="submit"
              className={
                direction === "buy"
                  ? "bg-green-600 hover:bg-green-700 text-white"
                  : "bg-red-600 hover:bg-red-700 text-white"
              }
            >
              {submitLabel}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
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
  candles,
  paintTick,
  onIndicatorClick,
}: {
  indicators: Indicator[];
  series: Array<{ id: string; values: Array<number | null>; times: number[] }>;
  chart: IChartApi | null;
  seriesApi: ISeriesApi<"Candlestick"> | null;
  container: HTMLDivElement | null;
  candles: Candle[];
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
          if (x == null) x = extrapolateXForTime(chart, s.times[i], candles);
          // ``candles`` here flows in via the function arg — passed by the
          // top-level chart component so logical-space interp can map an
          // indicator's exact-bar time even on the rare paint where the
          // chart's logical scale hasn't quite caught up to ``timeToCoordinate``.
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

// Horizontal preview line at the cursor's price while the user is in
// Long/Short placement mode. Pure render — refs are passed in so the host
// component keeps the eslint-disable noise contained to one call site.
function renderPlacementPreview({
  placementMode,
  placementHoverPrice,
  series,
  container,
}: {
  placementMode: "long" | "short" | null;
  placementHoverPrice: number | null;
  series: ISeriesApi<"Candlestick"> | null;
  container: HTMLDivElement | null;
}) {
  if (!placementMode || placementHoverPrice == null || !series || !container) return null;
  const y = series.priceToCoordinate(placementHoverPrice);
  if (y == null) return null;
  const color = placementMode === "long" ? "#16a34a" : "#dc2626";
  const label = placementMode === "long" ? "Buy" : "Sell";
  return (
    <svg
      className="absolute inset-0 w-full h-full"
      style={{ pointerEvents: "none", overflow: "visible", zIndex: 9 }}
    >
      <line
        x1={0}
        y1={y}
        x2={container.clientWidth}
        y2={y}
        stroke={color}
        strokeWidth={1}
        strokeDasharray="4 3"
      />
      <text x={6} y={y - 4} fontSize={11} fill={color} style={{ fontWeight: 600 }}>
        {label} @ {placementHoverPrice.toFixed(5)}
      </text>
    </svg>
  );
}

// Invisible drag-strips overlaying the order price lines. The visible
// lines + axis labels come from ``series.createPriceLine``; these strips
// are a thick transparent hit zone that captures mousedown for selection
// or drag depending on whether the order is already selected.
//
// Two-step interaction (matching the drawing UX + TradingView):
//  - mousedown on an unselected order → just selects it (toolbar appears,
//    visible drag handles render on each line).
//  - mousedown on the already-selected order → starts dragging that field.
//  - Click empty chart → deselect.
//
// Visibility rules:
//  - Pending limit orders → entry (trigger), SL, TP all draggable.
//  - Open positions → SL + TP only. Entry is locked: once a position is
//    filled, the simulator has committed to that price and changing it
//    retroactively would invalidate the P&L math.
function renderOrderLineHandles({
  pendingOrders,
  openPositions,
  selectedOrderId,
  series,
  container,
  paintTick,
  onSelect,
  onStartDrag,
}: {
  pendingOrders: PendingOrder[];
  openPositions: OpenPosition[];
  selectedOrderId: { kind: "pending" | "open"; id: string } | null;
  series: ISeriesApi<"Candlestick"> | null;
  container: HTMLDivElement | null;
  paintTick: number;
  onSelect: (kind: "pending" | "open", id: string) => void;
  onStartDrag: (
    kind: "pending" | "open",
    id: string,
    field: "entry" | "sl" | "tp",
  ) => void;
}) {
  void paintTick;
  if (!series || !container) return null;
  const width = container.clientWidth;
  const strips: React.ReactNode[] = [];
  const handles: React.ReactNode[] = [];

  // ``draggable`` lets the strip distinguish "selectable + draggable" lines
  // (pending entry/SL/TP, open SL/TP) from "selectable only" ones (open
  // position's entry — locked once filled). Non-draggable strips still need
  // a click target so the user can select the trade from the entry line.
  const begin = (
    kind: "pending" | "open",
    id: string,
    field: "entry" | "sl" | "tp",
    draggable: boolean,
  ) =>
    (e: React.MouseEvent) => {
      e.stopPropagation();
      e.preventDefault();
      const isSelected = selectedOrderId?.kind === kind && selectedOrderId.id === id;
      if (!isSelected) {
        onSelect(kind, id);
        return;
      }
      if (draggable) onStartDrag(kind, id, field);
    };

  const addLine = (
    key: string,
    y: number,
    kind: "pending" | "open",
    id: string,
    field: "entry" | "sl" | "tp",
    draggable: boolean,
  ) => {
    const isSelected = selectedOrderId?.kind === kind && selectedOrderId.id === id;
    strips.push(
      <line
        key={key}
        x1={0}
        y1={y}
        x2={width}
        y2={y}
        stroke="transparent"
        strokeWidth={10}
        style={{
          // Non-draggable strips use the regular pointer — visual cue that
          // the line is selectable but won't follow the cursor on drag.
          cursor: draggable ? "ns-resize" : "pointer",
          pointerEvents: "stroke",
        }}
        onMouseDown={begin(kind, id, field, draggable)}
      />,
    );
    if (isSelected && draggable) {
      // Visible drag handle on the right side once the order is selected.
      // Same visual idiom as drawing anchor handles — confirms the line is
      // grabbable and tells the user where to mousedown for the second step.
      handles.push(
        <circle
          key={`${key}-h`}
          cx={width - 16}
          cy={y}
          r={5}
          fill="#fbbf24"
          stroke="white"
          strokeWidth={1.5}
          style={{ cursor: "ns-resize", pointerEvents: "auto" }}
          onMouseDown={(e) => {
            e.stopPropagation();
            e.preventDefault();
            onStartDrag(kind, id, field);
          }}
        />,
      );
    }
  };

  for (const ord of pendingOrders) {
    const yTrig = series.priceToCoordinate(ord.trigger_price);
    if (yTrig != null) addLine(`p-${ord.id}-e`, yTrig, "pending", ord.id, "entry", true);
    if (ord.sl != null) {
      const y = series.priceToCoordinate(ord.sl);
      if (y != null) addLine(`p-${ord.id}-sl`, y, "pending", ord.id, "sl", true);
    }
    if (ord.tp != null) {
      const y = series.priceToCoordinate(ord.tp);
      if (y != null) addLine(`p-${ord.id}-tp`, y, "pending", ord.id, "tp", true);
    }
  }
  for (const pos of openPositions) {
    // Entry line is selectable but not draggable — the trade is filled,
    // the price is committed. Letting the user click here is essential
    // for positions whose SL/TP aren't set yet (no other line to grab).
    const yEntry = series.priceToCoordinate(pos.entry_price);
    if (yEntry != null) addLine(`o-${pos.id}-e`, yEntry, "open", pos.id, "entry", false);
    if (pos.sl != null) {
      const y = series.priceToCoordinate(pos.sl);
      if (y != null) addLine(`o-${pos.id}-sl`, y, "open", pos.id, "sl", true);
    }
    if (pos.tp != null) {
      const y = series.priceToCoordinate(pos.tp);
      if (y != null) addLine(`o-${pos.id}-tp`, y, "open", pos.id, "tp", true);
    }
  }

  if (strips.length === 0 && handles.length === 0) return null;
  return (
    <svg
      className="absolute inset-0 w-full h-full"
      // zIndex sits above drawings overlay so order-line drags take priority
      // over hitting a drawing that happens to cross the same Y. pointerEvents
      // = none on the SVG itself; only the individual strips/handles opt-in.
      style={{ pointerEvents: "none", overflow: "visible", zIndex: 11 }}
    >
      {strips}
      {handles}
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
  candles,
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
  candles: Candle[];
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

  const xOf = (time: number): number | null => extrapolateXForTime(chart, time, candles);
  const yOf = (price: number): number | null => series.priceToCoordinate(price);

  // Helper: convert a DOM mousedown's clientXY into chart-space (time, price)
  // so the move-drag callback can capture the cursor anchor. Returns null if
  // the chart hasn't sized yet — the caller silently skips in that case.
  const cursorPointFromEvent = (e: React.MouseEvent): DrawingPoint | null => {
    const rect = container.getBoundingClientRect();
    const time = extrapolateTimeForX(chart, e.clientX - rect.left, candles);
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
    if (d.type === "volumeProfile") {
      const x1 = xOf(d.points[0].time);
      const x2 = xOf(d.points[1].time);
      if (x1 == null || x2 == null) return null;
      const left = Math.min(x1, x2);
      const right = Math.max(x1, x2);
      const rangeWidth = right - left;
      if (rangeWidth < 2) return null;
      const cfg = { ...VOLUME_PROFILE_DEFAULTS, ...(d.volumeProfile ?? {}) };
      const tLo = Math.min(d.points[0].time, d.points[1].time);
      const tHi = Math.max(d.points[0].time, d.points[1].time);
      const profile = computeVolumeProfile(candles, tLo, tHi, cfg.rows, cfg.valueAreaPct);
      if (profile.rows.length === 0 || profile.maxRowVolume === 0) {
        // Empty range — render the bounding rect so the user can still see
        // what they drew (and drag it to a range that has candles).
        return (
          <g key={d.id} className="pointer-events-auto" style={{ cursor: selected ? "move" : "pointer" }} onMouseDown={beginMove}>
            <rect x={left} y={0} width={rangeWidth} height={height} fill={stroke} fillOpacity={0.04} stroke={stroke} strokeDasharray="2 4" strokeWidth={1} />
          </g>
        );
      }
      // Map each row's price bucket to chart-y coordinates. Top of the
      // bucket = priceHigh's y; bottom = priceLow's y. Skip rows whose
      // bucket falls off-screen (yOf returned null).
      const histWidth = Math.max(20, rangeWidth * cfg.widthPct);
      const COLOR_BUY = "#26a69a";   // teal, matches TradingView default
      const COLOR_SELL = "#ef5350";  // soft red
      const POC_HIGHLIGHT = "#ff9800"; // orange, distinct from buy/sell
      // Background tint over the whole range. Subtle — the chart still
      // dominates; the tint just signals "this region is selected".
      // ``pointerEvents: none`` so clicks inside the range but OUTSIDE
      // the histogram bars don't select/drag the drawing. Only the bars
      // themselves are interactive — matches the user's expectation of
      // "click the profile to grab the profile".
      const bg = (
        <rect
          x={left}
          y={0}
          width={rangeWidth}
          height={height}
          fill={stroke}
          fillOpacity={0.04}
          stroke={stroke}
          strokeOpacity={selected ? 0.5 : 0.2}
          strokeDasharray="2 4"
          strokeWidth={1}
          style={{ pointerEvents: "none" }}
        />
      );
      const bars: React.ReactNode[] = [];
      // Bars anchor to the LEFT edge of the range; they grow rightward.
      // That's the TradingView default for "FRVP" — bars sit at the start
      // of the selected range, leaving the price action to their right.
      for (let i = 0; i < profile.rows.length; i++) {
        const row = profile.rows[i];
        if (row.total === 0) continue;
        const yTop = yOf(row.priceHigh);
        const yBot = yOf(row.priceLow);
        if (yTop == null || yBot == null) continue;
        const top = Math.min(yTop, yBot);
        const barH = Math.max(1, Math.abs(yBot - yTop) - 0.5);
        const totalWidth = (row.total / profile.maxRowVolume) * histWidth;
        const insideVA = i >= profile.valLowIndex && i <= profile.valHighIndex;
        const isPoc = i === profile.pocIndex;
        // Opacity: POC full, inside VA medium, outside VA light. Matches
        // the screenshot's deeper-color-near-POC convention.
        const opacity = isPoc ? 0.95 : insideVA ? 0.7 : 0.35;
        // Selection visual: when the drawing is selected, brighten the
        // bars and add a thin outline in the selection color so the user
        // can clearly tell the drawing is active. Without this, the only
        // selection cue was the bg rect's outline, which is easy to miss.
        const barOpacity = selected ? Math.min(1, opacity + 0.15) : opacity;
        const barStroke = selected ? DRAWING_SELECTED_COLOR : "none";
        const barStrokeOpacity = selected ? 0.6 : 0;
        if (cfg.showBuySellSplit) {
          const buyWidth = (row.buy / profile.maxRowVolume) * histWidth;
          const sellWidth = (row.sell / profile.maxRowVolume) * histWidth;
          // Stack buy first (closest to anchor) then sell, like TradingView.
          bars.push(
            <g key={`${d.id}-r${i}`}>
              {buyWidth > 0 && (
                <rect x={left} y={top} width={buyWidth} height={barH}
                  fill={isPoc ? POC_HIGHLIGHT : COLOR_BUY} fillOpacity={barOpacity}
                  stroke={barStroke} strokeOpacity={barStrokeOpacity} strokeWidth={selected ? 0.5 : 0} />
              )}
              {sellWidth > 0 && (
                <rect x={left + buyWidth} y={top} width={sellWidth} height={barH}
                  fill={isPoc ? POC_HIGHLIGHT : COLOR_SELL} fillOpacity={barOpacity}
                  stroke={barStroke} strokeOpacity={barStrokeOpacity} strokeWidth={selected ? 0.5 : 0} />
              )}
            </g>,
          );
        } else {
          bars.push(
            <rect key={`${d.id}-r${i}`} x={left} y={top} width={totalWidth} height={barH}
              fill={isPoc ? POC_HIGHLIGHT : COLOR_BUY} fillOpacity={barOpacity}
              stroke={barStroke} strokeOpacity={barStrokeOpacity} strokeWidth={selected ? 0.5 : 0} />,
          );
        }
      }
      // POC horizontal line — anchored to the LEFT edge of the range (where
      // the histogram bars begin) and extended to the right edge of the
      // chart, matching the TradingView FRVP convention. Only the POC is
      // shown; VAH/VAL are conveyed via the histogram's row opacity (inside
      // VA = darker, outside = lighter), which keeps the chart from getting
      // cluttered with extra horizontal lines.
      const pocY = yOf(profile.rows[profile.pocIndex].price);
      const refLines: React.ReactNode[] = [];
      if (pocY != null) {
        // ``pointerEvents: none`` — the POC line extends from the
        // histogram all the way to the chart's right edge, well past the
        // drawing's "body". A user clicking somewhere on that extension
        // wouldn't expect it to select the histogram.
        refLines.push(
          <line key={`${d.id}-poc`} x1={left} y1={pocY} x2={width} y2={pocY}
            stroke={POC_HIGHLIGHT} strokeWidth={1.5}
            style={{ pointerEvents: "none" }} />,
        );
      }
      return (
        <g key={d.id} className="pointer-events-auto" style={{ cursor: selected ? "move" : "pointer" }} onMouseDown={beginMove}>
          {bg}
          {bars}
          {refLines}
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
    if (tool !== "trendline" && tool !== "rectangle" && tool !== "fib" && tool !== "volumeProfile") return null;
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
      } else if (selectedDrawing.type === "volumeProfile") {
        // Volume-profile points only carry time information — the price
        // is unused (priceLow/priceHigh are derived from the candle data).
        // Rendering handles at the point's raw Y would let the user drag
        // them vertically with no visible effect on the histogram, looking
        // broken. Snap each handle's Y to the histogram's natural corners
        // (priceHigh for one, priceLow for the other) so the handles read
        // as "drag the time edges of this range" and vertical drag motion
        // is visually absorbed back to the corner on next render.
        const tLo = Math.min(selectedDrawing.points[0].time, selectedDrawing.points[1].time);
        const tHi = Math.max(selectedDrawing.points[0].time, selectedDrawing.points[1].time);
        const cfg = { ...VOLUME_PROFILE_DEFAULTS, ...(selectedDrawing.volumeProfile ?? {}) };
        const prof = computeVolumeProfile(candles, tLo, tHi, cfg.rows, cfg.valueAreaPct);
        const yHi = prof.rows.length > 0 ? yOf(prof.priceHigh) : null;
        const yLo = prof.rows.length > 0 ? yOf(prof.priceLow) : null;
        // Fallback if range is empty (no candles): park handles a quarter
        // of the way down/up from the chart edges. Still draggable.
        const yTop = yHi ?? height * 0.2;
        const yBot = yLo ?? height * 0.8;
        // Map each point to its corresponding visual corner. Point[0] sits
        // on the left edge → top corner; point[1] on the right → bottom.
        // If the user drew right-to-left, swap so the visible handles still
        // line up with their underlying points.
        const drawnLtoR = selectedDrawing.points[0].time <= selectedDrawing.points[1].time;
        const x0 = xOf(selectedDrawing.points[0].time);
        const x1 = xOf(selectedDrawing.points[1].time);
        if (x0 != null) positions.push({ x: x0, y: drawnLtoR ? yTop : yBot, pointIndex: 0 });
        if (x1 != null) positions.push({ x: x1, y: drawnLtoR ? yBot : yTop, pointIndex: 1 });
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
