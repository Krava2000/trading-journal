"use client";

import { useEffect, useRef, useState } from "react";
import { Check, Settings, Trash2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { useT } from "@/lib/useT";
import {
  DEFAULT_DRAWING_THICKNESS,
  DEFAULT_INDICATOR_PERIOD,
  DEFAULT_TEXT_FONT_SIZE,
  DRAWING_THICKNESS_OPTIONS,
  FIB_LEVEL_DEFAULTS,
  FibLevelConfig,
  INDICATOR_DEFAULT_COLORS,
  INDICATOR_PERIOD_MAX,
  INDICATOR_PERIOD_MIN,
  Indicator,
  IndicatorType,
  TEXT_FONT_SIZE_OPTIONS,
} from "@/lib/backtest";

// ── Generic floating toolbar shown above a selected drawing ──────────────────
// Kept agnostic of drawing type so future shapes (rectangle styles, trendline
// thickness, text font, etc) can reuse the same chrome. Caller positions us
// via absolute ``style={{ left, top }}`` and passes the action set via the
// ``actions`` prop — drawings without configurable visuals (e.g. plain
// text) simply omit the gear by leaving it out of the action list.

export interface DrawingToolbarAction {
  id: string;
  icon: React.ComponentType<{ size?: number }>;
  label: string;
  onClick: () => void;
  variant?: "default" | "destructive";
}

export function DrawingFloatingToolbar({
  position,
  actions,
}: {
  // Absolute pixel coords inside the chart area where the toolbar should
  // hover (typically the top-center of the selected drawing). Null hides it.
  position: { left: number; top: number } | null;
  actions: DrawingToolbarAction[];
}) {
  if (!position) return null;
  return (
    <div
      data-drawing-toolbar=""
      // ``-translate-x-1/2`` centers the bar on the anchor's x; the y is
      // raised slightly so it sits above the drawing instead of on top of
      // it. ``pointer-events-auto`` because the chart-area parent suppresses
      // pointer events for the SVG overlay. ``data-drawing-toolbar`` lets
      // the chart-area's native capture-phase click listener detect that
      // the click is on the toolbar and skip the "click off" handling.
      className="absolute z-20 -translate-x-1/2 -translate-y-full pointer-events-auto flex items-center gap-1 rounded-md border border-border bg-card/95 px-1 py-1 shadow-md backdrop-blur-sm"
      style={{ left: position.left, top: position.top - 8 }}
      onClick={(e) => e.stopPropagation()}
      onMouseDown={(e) => e.stopPropagation()}
    >
      {actions.map((a) => (
        <Button
          key={a.id}
          type="button"
          size="icon-sm"
          variant="ghost"
          aria-label={a.label}
          title={a.label}
          onClick={a.onClick}
          className={a.variant === "destructive" ? "hover:bg-destructive/15 hover:text-destructive" : ""}
        >
          <a.icon size={14} />
        </Button>
      ))}
    </div>
  );
}

// Convenience preset for the two actions every drawing currently exposes.
// Tools that don't yet have settings pass ``onSettings: null`` and the gear
// is omitted.
export function buildDefaultDrawingActions({
  t,
  onSettings,
  onDelete,
}: {
  t: (k: string) => string;
  onSettings: (() => void) | null;
  onDelete: () => void;
}): DrawingToolbarAction[] {
  const out: DrawingToolbarAction[] = [];
  if (onSettings) {
    out.push({
      id: "settings",
      icon: Settings,
      label: t("backtest.draw.settings"),
      onClick: onSettings,
    });
  }
  out.push({
    id: "delete",
    icon: Trash2,
    label: t("backtest.draw.deleteSelected"),
    onClick: onDelete,
    variant: "destructive",
  });
  return out;
}

// ── Fib retracement settings dialog ──────────────────────────────────────────
// Per-drawing config: which levels render, what color each one uses.
// Working copy is kept in local state and committed via ``onSave`` only when
// the user clicks Save — Cancel/Esc discards.

// Shared color palette — used by both the fib level picker and the single
// color picker for trendline/horizontal/rectangle. 11 colors cover the
// usual chart-annotation needs without overwhelming the user.
const DRAWING_PALETTE = [
  "#787b86", // gray
  "#f23645", // red
  "#ff9800", // orange
  "#ffc107", // amber
  "#4caf50", // green
  "#089981", // teal
  "#00bcd4", // cyan
  "#2962ff", // blue
  "#9c27b0", // purple
  "#e91e63", // pink
  "#795548", // brown
] as const;

// Default for a brand-new drawing — the SVG renderer in _chart.tsx imports
// this directly so there's a single source of truth (previously the chart
// kept its own ``DRAWING_COLOR`` constant that drifted out of sync).
export const DRAWING_DEFAULT_COLOR = "#2962ff";
// The highlight tint applied to a selected drawing's lines/text.
export const DRAWING_SELECTED_COLOR = "#fbbf24";

// A swatch button + dropdown palette. Stateless aside from the open/close
// of the dropdown — the chosen color is fully controlled by the caller via
// ``value``/``onChange``. Reused by FibLevelRow and the single-color
// settings dialog. The popup dismisses on outside-click and Escape; the
// previous mouse-only ``onMouseLeave`` left the popup stuck if the user
// clicked elsewhere in the dialog without hovering over the panel first.
function ColorSwatchPicker({
  value,
  onChange,
  swatchClassName = "h-8 w-8",
}: {
  value: string;
  onChange: (color: string) => void;
  swatchClassName?: string;
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: PointerEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);
  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className={`rounded-md border border-border ${swatchClassName}`}
        style={{ backgroundColor: value }}
        aria-label="color"
      />
      {open && (
        <div className="absolute z-30 mt-1 flex flex-nowrap gap-1.5 rounded-md border border-border bg-popover p-2 shadow-md">
          {DRAWING_PALETTE.map((c) => {
            const isSelected = c.toLowerCase() === value.toLowerCase();
            return (
              <button
                key={c}
                type="button"
                onClick={() => {
                  onChange(c);
                  setOpen(false);
                }}
                className={`relative h-6 w-6 shrink-0 rounded border transition-transform hover:scale-110 ${
                  isSelected ? "border-foreground ring-2 ring-foreground/30" : "border-border"
                }`}
                style={{ backgroundColor: c }}
                aria-label={c}
                aria-pressed={isSelected}
              >
                {isSelected && (
                  <Check
                    size={12}
                    className="absolute inset-0 m-auto text-white drop-shadow-[0_1px_1px_rgba(0,0,0,0.6)]"
                  />
                )}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

export function FibSettingsDialog({
  open,
  initialLevels,
  initialThickness,
  onSave,
  onClose,
}: {
  open: boolean;
  initialLevels: FibLevelConfig[] | undefined;
  initialThickness: number | undefined;
  onSave: (patch: { levels: FibLevelConfig[]; thickness: number }) => void;
  onClose: () => void;
}) {
  const t = useT();
  // Working copy: seeded from the drawing's current levels (or defaults).
  // We re-seed every time the dialog opens so previous unsaved edits don't
  // leak between opens.
  const [draft, setDraft] = useState<FibLevelConfig[]>(
    () => (initialLevels ?? FIB_LEVEL_DEFAULTS).map((l) => ({ ...l })),
  );
  const [thickness, setThickness] = useState<number>(initialThickness ?? DEFAULT_DRAWING_THICKNESS);
  // ``key`` derived from open+initialLevels would be nice, but re-seeding via
  // an effect on open is simpler and matches the existing dialog patterns.
  // Done inline via a separate effect-less guard: reset only when open
  // transitions false → true.
  const [wasOpen, setWasOpen] = useState(false);
  if (open && !wasOpen) {
    setDraft((initialLevels ?? FIB_LEVEL_DEFAULTS).map((l) => ({ ...l })));
    setThickness(initialThickness ?? DEFAULT_DRAWING_THICKNESS);
    setWasOpen(true);
  } else if (!open && wasOpen) {
    setWasOpen(false);
  }

  const toggle = (idx: number) =>
    setDraft((prev) =>
      prev.map((l, i) => (i === idx ? { ...l, enabled: !l.enabled } : l)),
    );
  const setColor = (idx: number, color: string) =>
    setDraft((prev) =>
      prev.map((l, i) => (i === idx ? { ...l, color } : l)),
    );

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("backtest.draw.fibSettings")}</DialogTitle>
        </DialogHeader>
        <div className="space-y-3">
          <div className="flex items-center gap-3">
            <span className="text-sm text-muted-foreground w-24">{t("backtest.draw.thickness")}</span>
            <NumberButtonRow
              options={DRAWING_THICKNESS_OPTIONS}
              value={thickness as typeof DRAWING_THICKNESS_OPTIONS[number]}
              onChange={(v) => setThickness(v)}
              unit="px"
            />
          </div>
          <div className="grid grid-cols-2 gap-x-4 gap-y-2 max-h-[55vh] overflow-y-auto pr-1">
            {draft.map((level, idx) => (
              <FibLevelRow
                key={level.value}
                level={level}
                onToggle={() => toggle(idx)}
                onColorChange={(c) => setColor(idx, c)}
              />
            ))}
          </div>
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button
            type="button"
            onClick={() => {
              onSave({ levels: draft, thickness });
              onClose();
            }}
          >
            {t("common.save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function FibLevelRow({
  level,
  onToggle,
  onColorChange,
}: {
  level: FibLevelConfig;
  onToggle: () => void;
  onColorChange: (color: string) => void;
}) {
  return (
    <div className="flex items-center gap-2">
      <input
        type="checkbox"
        checked={level.enabled}
        onChange={onToggle}
        className="h-4 w-4 cursor-pointer accent-primary"
      />
      <Input
        readOnly
        value={level.value}
        // Disabled-looking but selectable. Read-only because allowing custom
        // values means we have to validate + dedupe — out of scope for v1.
        className="h-8 w-20 text-center bg-muted/50"
      />
      <ColorSwatchPicker value={level.color} onChange={onColorChange} />
    </div>
  );
}

// Generic number-choice control rendered as a horizontal button row.
// Used for both thickness (1/1.5/2/3/4 px) and text size (10/12/14/...).
// Compact and consistent across dialogs.
function NumberButtonRow<T extends number>({
  options,
  value,
  onChange,
  unit = "",
}: {
  options: ReadonlyArray<T>;
  value: T;
  onChange: (next: T) => void;
  unit?: string;
}) {
  return (
    <div className="flex flex-wrap gap-1">
      {options.map((opt) => {
        const active = opt === value;
        return (
          <button
            key={opt}
            type="button"
            onClick={() => onChange(opt)}
            className={`h-8 min-w-[2.5rem] rounded-md border px-2 text-sm transition-colors ${
              active
                ? "border-foreground bg-foreground/10 text-foreground"
                : "border-border text-muted-foreground hover:text-foreground hover:bg-muted"
            }`}
          >
            {opt}{unit}
          </button>
        );
      })}
    </div>
  );
}

// ── Line / shape settings: color + thickness ─────────────────────────────────
// Used for trendline, horizontal, rectangle — anything that's a single line
// or stroked shape. Working copy in local state; Save/Cancel semantics.

export function DrawingLineSettingsDialog({
  open,
  title,
  initialColor,
  initialThickness,
  onSave,
  onClose,
}: {
  open: boolean;
  title: string;
  initialColor: string | undefined;
  initialThickness: number | undefined;
  onSave: (patch: { color: string; thickness: number }) => void;
  onClose: () => void;
}) {
  const t = useT();
  const [color, setColor] = useState<string>(initialColor ?? DRAWING_DEFAULT_COLOR);
  const [thickness, setThickness] = useState<number>(initialThickness ?? DEFAULT_DRAWING_THICKNESS);
  const [wasOpen, setWasOpen] = useState(false);
  if (open && !wasOpen) {
    setColor(initialColor ?? DRAWING_DEFAULT_COLOR);
    setThickness(initialThickness ?? DEFAULT_DRAWING_THICKNESS);
    setWasOpen(true);
  } else if (!open && wasOpen) {
    setWasOpen(false);
  }

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-sm">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
        </DialogHeader>
        <div className="space-y-3 py-1">
          <div className="flex items-center gap-3">
            <span className="text-sm text-muted-foreground w-20">{t("backtest.draw.color")}</span>
            <ColorSwatchPicker value={color} onChange={setColor} />
          </div>
          <div className="flex items-center gap-3">
            <span className="text-sm text-muted-foreground w-20">{t("backtest.draw.thickness")}</span>
            <NumberButtonRow
              options={DRAWING_THICKNESS_OPTIONS}
              value={thickness as typeof DRAWING_THICKNESS_OPTIONS[number]}
              onChange={(v) => setThickness(v)}
              unit="px"
            />
          </div>
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button
            type="button"
            onClick={() => {
              onSave({ color, thickness });
              onClose();
            }}
          >
            {t("common.save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// ── Text settings: color + font size ─────────────────────────────────────────

export function TextSettingsDialog({
  open,
  initialText,
  initialColor,
  initialFontSize,
  onSave,
  onClose,
}: {
  open: boolean;
  initialText: string | undefined;
  initialColor: string | undefined;
  initialFontSize: number | undefined;
  onSave: (patch: { text: string; color: string; fontSize: number }) => void;
  onClose: () => void;
}) {
  const t = useT();
  const [text, setText] = useState<string>(initialText ?? "");
  const [color, setColor] = useState<string>(initialColor ?? DRAWING_DEFAULT_COLOR);
  const [fontSize, setFontSize] = useState<number>(initialFontSize ?? DEFAULT_TEXT_FONT_SIZE);
  const [wasOpen, setWasOpen] = useState(false);
  if (open && !wasOpen) {
    setText(initialText ?? "");
    setColor(initialColor ?? DRAWING_DEFAULT_COLOR);
    setFontSize(initialFontSize ?? DEFAULT_TEXT_FONT_SIZE);
    setWasOpen(true);
  } else if (!open && wasOpen) {
    setWasOpen(false);
  }

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("backtest.draw.textSettings")}</DialogTitle>
        </DialogHeader>
        <div className="space-y-3 py-1">
          <div className="flex items-center gap-3">
            <span className="text-sm text-muted-foreground w-20">{t("backtest.draw.textContent")}</span>
            <Input
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder={t("backtest.draw.textPlaceholder")}
              className="flex-1"
            />
          </div>
          <div className="flex items-center gap-3">
            <span className="text-sm text-muted-foreground w-20">{t("backtest.draw.color")}</span>
            <ColorSwatchPicker value={color} onChange={setColor} />
          </div>
          <div className="flex items-center gap-3">
            <span className="text-sm text-muted-foreground w-20">{t("backtest.draw.fontSize")}</span>
            <NumberButtonRow
              options={TEXT_FONT_SIZE_OPTIONS}
              value={fontSize as typeof TEXT_FONT_SIZE_OPTIONS[number]}
              onChange={(v) => setFontSize(v)}
            />
          </div>
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button
            type="button"
            disabled={text.trim().length === 0}
            onClick={() => {
              onSave({ text: text.trim(), color, fontSize });
              onClose();
            }}
          >
            {t("common.save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// ── Indicators dialog ────────────────────────────────────────────────────────
// Lists existing indicators (toggle/edit/delete) and lets the user add new
// ones inline. The list re-renders from props each open — no internal copy,
// so a parallel edit (e.g. clicking an indicator line on the chart) stays
// in sync. Per-indicator editing happens in IndicatorEditDialog (a separate
// component, opened either from this list or from a chart-line click).

function indicatorLabel(ind: { type: IndicatorType; period: number }): string {
  return `${ind.type.toUpperCase()} ${ind.period}`;
}

function indicatorUid(): string {
  return Math.random().toString(36).slice(2, 10);
}

function clampIndicatorPeriod(n: number): number {
  if (!Number.isFinite(n)) return DEFAULT_INDICATOR_PERIOD;
  return Math.min(INDICATOR_PERIOD_MAX, Math.max(INDICATOR_PERIOD_MIN, Math.round(n)));
}

export function IndicatorsDialog({
  open,
  indicators,
  onAdd,
  onUpdate,
  onDelete,
  onEdit,
  onClose,
}: {
  open: boolean;
  indicators: Indicator[];
  onAdd: (ind: Indicator) => void;
  onUpdate: (id: string, patch: Partial<Indicator>) => void;
  onDelete: (id: string) => void;
  onEdit: (id: string) => void;
  onClose: () => void;
}) {
  const t = useT();
  const [addType, setAddType] = useState<IndicatorType>("ema");
  const [addPeriodInput, setAddPeriodInput] = useState<string>(String(DEFAULT_INDICATOR_PERIOD));
  const [addColor, setAddColor] = useState<string>(
    INDICATOR_DEFAULT_COLORS[indicators.length % INDICATOR_DEFAULT_COLORS.length],
  );
  const submitAdd = () => {
    const period = clampIndicatorPeriod(Number(addPeriodInput));
    onAdd({
      id: indicatorUid(),
      type: addType,
      period,
      color: addColor,
      enabled: true,
      thickness: DEFAULT_DRAWING_THICKNESS,
    });
    setAddPeriodInput(String(DEFAULT_INDICATOR_PERIOD));
    setAddColor(
      INDICATOR_DEFAULT_COLORS[
        (indicators.length + 1) % INDICATOR_DEFAULT_COLORS.length
      ],
    );
  };

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("backtest.indicators.title")}</DialogTitle>
        </DialogHeader>
        <div className="space-y-4">
          <form
            onSubmit={(e) => { e.preventDefault(); submitAdd(); }}
            className="rounded-md border border-border p-3 space-y-2"
          >
            <div className="text-sm font-medium">{t("backtest.indicators.add")}</div>
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={addType}
                onChange={(e) => setAddType(e.target.value as IndicatorType)}
                className="h-8 rounded-md border border-input bg-transparent px-2 text-sm dark:bg-input/30"
              >
                <option value="ema">EMA</option>
                <option value="sma">SMA</option>
              </select>
              <Input
                type="number"
                min={INDICATOR_PERIOD_MIN}
                max={INDICATOR_PERIOD_MAX}
                value={addPeriodInput}
                onChange={(e) => setAddPeriodInput(e.target.value)}
                className="w-24"
                placeholder={t("backtest.indicators.period")}
              />
              <ColorSwatchPicker value={addColor} onChange={setAddColor} />
              <Button type="submit" size="sm">
                {t("backtest.indicators.add")}
              </Button>
            </div>
          </form>
          <div className="space-y-1">
            <div className="text-sm font-medium">{t("backtest.indicators.active")}</div>
            {indicators.length === 0 ? (
              <div className="text-sm text-muted-foreground py-4 text-center">
                {t("backtest.indicators.empty")}
              </div>
            ) : (
              <div className="divide-y divide-border rounded-md border border-border">
                {indicators.map((ind) => (
                  <div key={ind.id} className="flex items-center gap-3 p-2">
                    <input
                      type="checkbox"
                      checked={ind.enabled}
                      onChange={() => onUpdate(ind.id, { enabled: !ind.enabled })}
                      className="h-4 w-4 cursor-pointer accent-primary"
                    />
                    <div
                      className="h-3 w-6 rounded-sm shrink-0"
                      style={{ backgroundColor: ind.color }}
                    />
                    <span className="flex-1 text-sm">{indicatorLabel(ind)}</span>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      onClick={() => onEdit(ind.id)}
                    >
                      {t("common.edit")}
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      className="hover:bg-destructive/15 hover:text-destructive"
                      onClick={() => onDelete(ind.id)}
                    >
                      {t("common.delete")}
                    </Button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            {t("common.close")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// Per-indicator settings: type / period / color / thickness. Used both
// from the indicators-list "Edit" button AND from clicking an indicator's
// line on the chart.
export function IndicatorEditDialog({
  open,
  indicator,
  onSave,
  onClose,
}: {
  open: boolean;
  indicator: Indicator | null;
  onSave: (patch: Partial<Indicator>) => void;
  onClose: () => void;
}) {
  const t = useT();
  const [type, setType] = useState<IndicatorType>(indicator?.type ?? "ema");
  const [periodInput, setPeriodInput] = useState<string>(String(indicator?.period ?? DEFAULT_INDICATOR_PERIOD));
  const [color, setColor] = useState<string>(indicator?.color ?? INDICATOR_DEFAULT_COLORS[0]);
  const [thickness, setThickness] = useState<number>(indicator?.thickness ?? DEFAULT_DRAWING_THICKNESS);
  const [wasOpen, setWasOpen] = useState(false);
  if (open && !wasOpen && indicator) {
    setType(indicator.type);
    setPeriodInput(String(indicator.period));
    setColor(indicator.color);
    setThickness(indicator.thickness ?? DEFAULT_DRAWING_THICKNESS);
    setWasOpen(true);
  } else if (!open && wasOpen) {
    setWasOpen(false);
  }

  return (
    <Dialog open={open && indicator != null} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("backtest.indicators.editTitle")}</DialogTitle>
        </DialogHeader>
        <div className="space-y-3 py-1">
          <div className="flex items-center gap-3">
            <span className="text-sm text-muted-foreground w-24">{t("backtest.indicators.type")}</span>
            <select
              value={type}
              onChange={(e) => setType(e.target.value as IndicatorType)}
              className="h-8 rounded-md border border-input bg-transparent px-2 text-sm dark:bg-input/30"
            >
              <option value="ema">EMA</option>
              <option value="sma">SMA</option>
            </select>
          </div>
          <div className="flex items-center gap-3">
            <span className="text-sm text-muted-foreground w-24">{t("backtest.indicators.period")}</span>
            <Input
              type="number"
              min={INDICATOR_PERIOD_MIN}
              max={INDICATOR_PERIOD_MAX}
              value={periodInput}
              onChange={(e) => setPeriodInput(e.target.value)}
              className="w-32"
            />
          </div>
          <div className="flex items-center gap-3">
            <span className="text-sm text-muted-foreground w-24">{t("backtest.draw.color")}</span>
            <ColorSwatchPicker value={color} onChange={setColor} />
          </div>
          <div className="flex items-center gap-3">
            <span className="text-sm text-muted-foreground w-24">{t("backtest.draw.thickness")}</span>
            <NumberButtonRow
              options={DRAWING_THICKNESS_OPTIONS}
              value={thickness as typeof DRAWING_THICKNESS_OPTIONS[number]}
              onChange={(v) => setThickness(v)}
              unit="px"
            />
          </div>
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button
            type="button"
            onClick={() => {
              onSave({
                type,
                period: clampIndicatorPeriod(Number(periodInput)),
                color,
                thickness,
              });
              onClose();
            }}
          >
            {t("common.save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
