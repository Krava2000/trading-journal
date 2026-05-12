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
  FIB_LEVEL_DEFAULTS,
  FibLevelConfig,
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

// Default for a brand-new drawing — kept in sync with ``DRAWING_COLOR`` in
// ``_chart.tsx`` and explicitly named (not ``DRAWING_DEFAULT_COLOR``) so a
// future palette reorder can't silently shift the default.
export const DRAWING_DEFAULT_COLOR = "#2962ff";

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
  onSave,
  onClose,
}: {
  open: boolean;
  initialLevels: FibLevelConfig[] | undefined;
  onSave: (levels: FibLevelConfig[]) => void;
  onClose: () => void;
}) {
  const t = useT();
  // Working copy: seeded from the drawing's current levels (or defaults).
  // We re-seed every time the dialog opens so previous unsaved edits don't
  // leak between opens.
  const [draft, setDraft] = useState<FibLevelConfig[]>(
    () => (initialLevels ?? FIB_LEVEL_DEFAULTS).map((l) => ({ ...l })),
  );
  // ``key`` derived from open+initialLevels would be nice, but re-seeding via
  // an effect on open is simpler and matches the existing dialog patterns.
  // Done inline via a separate effect-less guard: reset only when open
  // transitions false → true.
  const [wasOpen, setWasOpen] = useState(false);
  if (open && !wasOpen) {
    setDraft((initialLevels ?? FIB_LEVEL_DEFAULTS).map((l) => ({ ...l })));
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
        <div className="grid grid-cols-2 gap-x-4 gap-y-2 max-h-[60vh] overflow-y-auto pr-1">
          {draft.map((level, idx) => (
            <FibLevelRow
              key={level.value}
              level={level}
              onToggle={() => toggle(idx)}
              onColorChange={(c) => setColor(idx, c)}
            />
          ))}
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button
            type="button"
            onClick={() => {
              onSave(draft);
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

// ── Color-only settings dialog for trendline / horizontal / rectangle ────────
// Lives next to the fib dialog so the same toolbar gear button can route to
// the right dialog based on drawing type. We keep a working copy of the
// color so Cancel discards. Save commits via ``onSave(color)``.

export function DrawingColorDialog({
  open,
  title,
  initialColor,
  onSave,
  onClose,
}: {
  open: boolean;
  title: string;
  initialColor: string | undefined;
  onSave: (color: string) => void;
  onClose: () => void;
}) {
  const t = useT();
  const [draft, setDraft] = useState<string>(initialColor ?? DRAWING_DEFAULT_COLOR);
  // Re-seed the draft each time the dialog opens so previous unsaved edits
  // don't leak between opens.
  const [wasOpen, setWasOpen] = useState(false);
  if (open && !wasOpen) {
    setDraft(initialColor ?? DRAWING_DEFAULT_COLOR);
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
        <div className="flex items-center gap-3 py-2">
          <span className="text-sm text-muted-foreground">{t("backtest.draw.color")}</span>
          <ColorSwatchPicker value={draft} onChange={setDraft} />
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button
            type="button"
            onClick={() => {
              onSave(draft);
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
