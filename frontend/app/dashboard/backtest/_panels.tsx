"use client";

import React, { useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Loader2, Pause, Play, Plus, Search, X } from "lucide-react";

import api from "@/lib/api";
import { getErrorMessage } from "@/lib/errors";
import { queryClient } from "@/lib/queryClient";
import { useDeleteTrade } from "@/lib/queries";
import { TF_ORDER } from "@/lib/simulator";
import { OpenPosition, OrderType, PendingOrder, computePnL } from "@/lib/backtest";
import { Account, SimulatorTimeframe, Trade } from "@/lib/types";
import { useT } from "@/lib/useT";
import { TZ_PRESETS, tzShortOffset, tzWallClock } from "@/lib/timezones";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Combobox,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxItem,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  ComboboxTrigger,
  ComboboxValue,
} from "@/components/ui/combobox";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useConfirm } from "@/components/ui/confirm-dialog";
import TradeModal from "@/components/TradeModal";

// ── Empty state shown when no backtest accounts exist yet ────────────────────

export function EmptyState({
  onCreate,
  canCreate = true,
}: {
  onCreate: () => void;
  // Demo accounts can't create — we show only the explainer text without the
  // CTA so they don't click and get a 403.
  canCreate?: boolean;
}) {
  const t = useT();
  return (
    <div className="flex flex-col items-center justify-center text-center py-16 gap-3">
      <h2 className="text-xl font-semibold">{t("backtest.empty.title")}</h2>
      <p className="text-sm text-muted-foreground max-w-md">
        {canCreate ? t("backtest.empty.desc") : t("backtest.demoReadOnly")}
      </p>
      {canCreate && (
        <Button onClick={onCreate}>
          <Plus size={16} className="mr-2" />
          {t("backtest.newAccount")}
        </Button>
      )}
    </div>
  );
}

// ── Modal for creating a new backtest account ────────────────────────────────

export function CreateAccountDialog({
  open,
  onClose,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  onCreated: (id: number) => void;
}) {
  const t = useT();
  const [name, setName] = useState("");
  const [balance, setBalance] = useState("10000");
  const [currency, setCurrency] = useState("USD");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setName(`Backtest ${new Date().toLocaleDateString()}`);
      setBalance("10000");
      setCurrency("USD");
      setError(null);
    }
  }, [open]);

  const submit = async () => {
    if (!name.trim() || !balance) return;
    setSubmitting(true);
    setError(null);
    try {
      const { data } = await api.post<Account>("/accounts/", {
        name: name.trim(),
        initial_balance: Number(balance),
        currency,
        is_backtest: true,
      });
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      onCreated(data.id);
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("backtest.newAccount")}</DialogTitle>
        </DialogHeader>
        <div className="space-y-3">
          <div className="space-y-1">
            <Label>{t("backtest.accountName")}</Label>
            <Input value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1">
              <Label>{t("backtest.initialBalance")}</Label>
              <Input
                type="number"
                step="0.01"
                value={balance}
                onChange={(e) => setBalance(e.target.value)}
              />
            </div>
            <div className="space-y-1">
              <Label>{t("settings.currency")}</Label>
              <Select value={currency} onValueChange={(v) => setCurrency(v ?? "USD")}>
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  {["USD", "EUR", "RUB"].map((c) => (
                    <SelectItem key={c} value={c} label={c}>{c}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>
          {error && <p className="text-sm text-red-500">{error}</p>}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>{t("modal.cancel")}</Button>
          <Button onClick={submit} disabled={submitting || !name.trim() || !balance}>
            {submitting ? <Loader2 className="animate-spin" size={14} /> : t("backtest.create")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// ── Searchable instrument picker ─────────────────────────────────────────────
// Uses our Combobox wrapper because the list is long (26+ symbols) and a
// plain Select with no search forces the user to scroll past forex pairs to
// find indices. Filtering is built into ComboboxList — the render-prop only
// emits items matching the typed query. We control ``inputValue`` so we can
// clear the search string whenever the popup closes; base-ui's default would
// otherwise leave the previous query in the input on the next open.

function InstrumentPicker({
  value,
  onChange,
  items,
  disabled,
}: {
  value: string;
  onChange: (v: string) => void;
  items: string[];
  disabled?: boolean;
}) {
  const t = useT();
  const [inputValue, setInputValue] = useState("");
  return (
    <Combobox
      items={items}
      value={value}
      onValueChange={(v) => v && onChange(v)}
      inputValue={inputValue}
      onInputValueChange={setInputValue}
      onOpenChange={(open) => { if (!open) setInputValue(""); }}
      autoHighlight
      disabled={disabled}
    >
      <ComboboxTrigger className="w-full sm:w-40" disabled={disabled}>
        <ComboboxValue />
      </ComboboxTrigger>
      <ComboboxPortal>
        <ComboboxPositioner>
          <ComboboxPopup>
            <div className="relative border-b border-border">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
              <ComboboxInput
                placeholder={t("backtest.searchInstrument")}
                className="pl-8"
              />
            </div>
            <ComboboxEmpty>{t("backtest.noMatches")}</ComboboxEmpty>
            <ComboboxList className="max-h-52 overflow-y-auto p-1">
              {(item: string) => (
                <ComboboxItem key={item} value={item}>
                  {item}
                </ComboboxItem>
              )}
            </ComboboxList>
          </ComboboxPopup>
        </ComboboxPositioner>
      </ComboboxPortal>
    </Combobox>
  );
}

// ── Pre-Start setup row: instrument + period dates + Start/Reset ─────────────

export function SetupRow({
  symbol,
  periodStart,
  periodEnd,
  instruments,
  started,
  error,
  onChangeSymbol,
  onChangePeriodStart,
  onChangePeriodEnd,
  onStart,
  onRandomPeriod,
  onReset,
  readOnly,
  displayTz,
  onChangeDisplayTz,
}: {
  symbol: string;
  periodStart: string;
  periodEnd: string;
  instruments: string[];
  started: boolean;
  // Inline validation message (e.g. "end date must be after start") shown
  // under the period inputs. Replaces the old ``window.alert`` flow.
  error: string | null;
  // Demo users see only the read-only viewer — Start still works (it just
  // flips client-side state), but Reset goes away (it deletes trades from
  // the DB, which 403s for demo anyway).
  readOnly?: boolean;
  onChangeSymbol: (v: string) => void;
  onChangePeriodStart: (v: string) => void;
  onChangePeriodEnd: (v: string) => void;
  onStart: () => void;
  onRandomPeriod: () => void;
  onReset: () => void;
  // Display timezone for on-page timestamps — a pure view preference, so the
  // picker stays enabled even in readOnly/demo mode.
  displayTz: string;
  onChangeDisplayTz: (v: string) => void;
}) {
  const t = useT();
  return (
    <Card className="p-3 flex-col sm:flex-row items-stretch sm:items-end sm:flex-wrap gap-3">
      {/* Each control's label owns the gap via `mb-1`, NOT the wrapper via
          `space-y-1`: base-ui Select/Combobox render a hidden trailing <input>,
          which makes the trigger a `:not(:last-child)` so `space-y-*` adds a
          phantom 4px margin-bottom to it — pushing it out of alignment with the
          native <input type="date"> fields (which have no trailing sibling).
          Mobile: column stack with `items-stretch` so each field (and the
          action buttons) becomes a full-width row — required for the
          `w-full sm:w-*` controls below to actually resolve to a real width;
          a row-direction flex-wrap parent leaves their wrapper `<div>`
          shrink-to-fit, which collapses a `width:100%` descendant back to
          its intrinsic content size instead of filling the row. */}
      <div>
        <Label className="text-xs mb-1">{t("backtest.instrument")}</Label>
        <InstrumentPicker
          value={symbol}
          onChange={onChangeSymbol}
          items={instruments}
          disabled={readOnly}
        />
      </div>
      <div>
        <Label className="text-xs mb-1">{t("backtest.periodStart")}</Label>
        <Input
          type="date"
          value={periodStart}
          onChange={(e) => onChangePeriodStart(e.target.value)}
          className="w-full sm:w-44"
          disabled={readOnly}
        />
      </div>
      <div>
        <Label className="text-xs mb-1">{t("backtest.periodEnd")}</Label>
        <Input
          type="date"
          value={periodEnd}
          onChange={(e) => onChangePeriodEnd(e.target.value)}
          className="w-full sm:w-44"
          disabled={readOnly}
        />
      </div>
      {/* Display timezone — pure view preference, so it stays enabled even in
          readOnly/demo mode (unlike the order controls). */}
      <div>
        <Label className="text-xs mb-1">{t("backtest.timezone")}</Label>
        <Select value={displayTz} onValueChange={(v) => v && onChangeDisplayTz(v)}>
          <SelectTrigger className="w-full sm:w-64">
            <SelectValue>
              {(v) => TZ_PRESETS.find((z) => z.v === v)?.label ?? v}
            </SelectValue>
          </SelectTrigger>
          <SelectContent>
            {TZ_PRESETS.map((z) => (
              <SelectItem key={z.v} value={z.v} label={z.label}>
                {z.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      {!readOnly && <Button onClick={onStart}>{t("backtest.start")}</Button>}
      {!started && !readOnly && (
        <Button variant="outline" onClick={onRandomPeriod}>
          {t("backtest.randomPeriod")}
        </Button>
      )}
      {started && !readOnly && (
        <Button variant="outline" onClick={onReset}>
          {t("backtest.reset")}
        </Button>
      )}
      {error && (
        <p className="basis-full text-sm text-red-500 mt-1">{error}</p>
      )}
    </Card>
  );
}

// ── In-backtest controls: TF, Prev/Next, current candle info ─────────────────

const PLAY_SPEEDS = [1, 2, 5, 10] as const;
type PlaySpeed = typeof PLAY_SPEEDS[number];

export function ControlsCard({
  visibleCount,
  total,
  hasPartial,
  currentTime,
  currentClose,
  onPrev,
  onNext,
  canPrev,
  canNext,
  timeframe,
  onChangeTimeframe,
  readOnly,
  displayTz,
}: {
  visibleCount: number;
  total: number;
  hasPartial: boolean;
  currentTime: number | null;
  currentClose: number | null;
  onPrev: () => void;
  // ``onNext`` is async in practice (advance() awaits trade saves). We type
  // it permissively so autoplay can ``await`` the promise and pace ticks
  // after the previous advance has fully committed.
  onNext: () => void | Promise<void>;
  canPrev: boolean;
  canNext: boolean;
  timeframe: SimulatorTimeframe;
  onChangeTimeframe: (v: SimulatorTimeframe) => void;
  // Demo: hide Prev/Next/Play/Speed (the chart is rendered with playhead
  // already at periodEnd, so navigation would just bump the user out of
  // the seeded scene). TF picker stays — switching aggregations is a
  // useful "look at the same data differently" affordance even for demo.
  readOnly?: boolean;
  displayTz: string;
}) {
  const t = useT();
  const [playing, setPlaying] = useState(false);
  // Persist the user's chosen speed so a page reload doesn't reset it.
  // Stored as a number string; validated against the allowed set on read so
  // garbage in localStorage falls back to the default.
  const [speed, setSpeed] = useState<PlaySpeed>(() => {
    if (typeof window === "undefined") return 2;
    const raw = window.localStorage.getItem("backtest:playSpeed");
    const n = raw ? Number(raw) : NaN;
    return (PLAY_SPEEDS as readonly number[]).includes(n) ? (n as PlaySpeed) : 2;
  });
  useEffect(() => {
    if (typeof window === "undefined") return;
    window.localStorage.setItem("backtest:playSpeed", String(speed));
  }, [speed]);

  // ``advance`` (passed in as ``onNext``) and ``canNext`` are re-created on
  // every parent render because they close over fast-changing state
  // (playhead, open positions). If the autoplay effect depended on them
  // directly, each render would tear the loop down and re-schedule it —
  // with the parent re-rendering after every advance, the loop would never
  // settle. Stash the latest values in refs and read them inside the loop
  // so the effect only re-runs when the user toggles play/pause or changes
  // speed.
  const onNextRef = useRef(onNext);
  const canNextRef = useRef(canNext);
  useEffect(() => { onNextRef.current = onNext; }, [onNext]);
  useEffect(() => { canNextRef.current = canNext; }, [canNext]);

  // Autoplay loop. Self-pacing via setTimeout (not setInterval) so we can
  // await the previous advance before scheduling the next tick — otherwise
  // a slow trade-save could let ticks pile up. The cancelled flag in the
  // returned state lets the cleanup short-circuit a tick that's mid-await.
  // When we hit the end of the data, the loop calls setPlaying(false) and
  // exits — flipping the play/pause button back to "play" without leaving
  // a stale timer behind.
  useEffect(() => {
    if (!playing) return;
    const state = { timer: null as number | null, cancelled: false };
    const delayMs = Math.max(50, Math.floor(1000 / speed));
    const loop = async () => {
      if (state.cancelled) return;
      if (!canNextRef.current) {
        setPlaying(false);
        return;
      }
      await onNextRef.current();
      if (state.cancelled) return;
      // We deliberately do NOT re-check ``canNextRef`` here: after the
      // await, the parent has called setState but React hasn't committed
      // yet, so the ref-sync effect hasn't fired and the ref still holds
      // the pre-advance value. Catching the end-of-data on the next tick's
      // opening check (cost: one harmless no-op tick) is reliable.
      state.timer = window.setTimeout(loop, delayMs);
    };
    loop();
    return () => {
      state.cancelled = true;
      if (state.timer != null) window.clearTimeout(state.timer);
    };
  }, [playing, speed]);

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2 flex-wrap">
        <Select value={timeframe} onValueChange={(v) => v && onChangeTimeframe(v as SimulatorTimeframe)}>
          <SelectTrigger className="w-20"><SelectValue /></SelectTrigger>
          <SelectContent>
            {TF_ORDER.map((tf) => (
              <SelectItem key={tf} value={tf} label={tf}>{tf}</SelectItem>
            ))}
          </SelectContent>
        </Select>
        {!readOnly && (
          <>
            <Button variant="outline" size="sm" onClick={() => { setPlaying(false); onPrev(); }} disabled={!canPrev}>
              <ChevronLeft size={14} className="mr-1" />
              {t("backtest.prevCandle")}
            </Button>
            <Button size="sm" onClick={() => { setPlaying(false); onNext(); }} disabled={!canNext}>
              {t("backtest.nextCandle")}
              <ChevronRight size={14} className="ml-1" />
            </Button>
            <Button
              variant={playing ? "default" : "outline"}
              size="sm"
              onClick={() => setPlaying((p) => !p)}
              disabled={!canNext && !playing}
              aria-label={playing ? t("backtest.pause") : t("backtest.play")}
              title={playing ? t("backtest.pause") : t("backtest.play")}
            >
              {playing ? <Pause size={14} /> : <Play size={14} />}
            </Button>
            <Select value={String(speed)} onValueChange={(v) => v && setSpeed(Number(v) as PlaySpeed)}>
              <SelectTrigger className="w-16" title={t("backtest.speed")}>
                <SelectValue>{(v) => `${v}×`}</SelectValue>
              </SelectTrigger>
              <SelectContent>
                {PLAY_SPEEDS.map((s) => (
                  <SelectItem key={s} value={String(s)} label={`${s}×`}>{s}×</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </>
        )}
      </div>
      <div className="text-xs text-muted-foreground">
        {t("backtest.revealed", {
          revealed: visibleCount + (hasPartial ? 1 : 0),
          total,
        })}
      </div>
      {currentTime != null && (
        <div className="text-xs">
          <span className="text-muted-foreground">{t("backtest.currentTime")}: </span>
          <span className="tabular-nums">
            {tzWallClock(currentTime * 1000, displayTz)} {tzShortOffset(currentTime * 1000, displayTz)}
          </span>
        </div>
      )}
      {currentClose != null && (
        <div className="text-xs">
          <span className="text-muted-foreground">{t("backtest.currentClose")}: </span>
          <span className="font-semibold tabular-nums">{currentClose.toFixed(5)}</span>
        </div>
      )}
    </div>
  );
}

// ── Order placement form: Market/Limit + lots/SL/TP/Buy/Sell ─────────────────

export function OrderForm({
  onMarket,
  onLimit,
  referenceClose,
  canPlaceMarket,
  canPlaceLimit,
}: {
  onMarket: (direction: "buy" | "sell", lots: number, sl?: number, tp?: number) => void;
  onLimit: (direction: "buy" | "sell", trigger: number, lots: number, sl?: number, tp?: number) => void;
  referenceClose: number | null;
  canPlaceMarket: boolean;
  canPlaceLimit: boolean;
}) {
  const t = useT();
  const [orderType, setOrderType] = useState<OrderType>("market");
  const [lots, setLots] = useState("0.1");
  const [price, setPrice] = useState("");
  const [sl, setSl] = useState("");
  const [tp, setTp] = useState("");

  const place = (direction: "buy" | "sell") => {
    const lotsNum = Number(lots);
    if (!Number.isFinite(lotsNum) || lotsNum <= 0) return;
    const slNum = sl ? Number(sl) : undefined;
    const tpNum = tp ? Number(tp) : undefined;
    if (orderType === "limit") {
      const priceNum = Number(price);
      if (!Number.isFinite(priceNum) || priceNum <= 0) return;
      onLimit(direction, priceNum, lotsNum, slNum, tpNum);
    } else {
      onMarket(direction, lotsNum, slNum, tpNum);
    }
    setPrice("");
    setSl("");
    setTp("");
  };

  const canPlace = orderType === "market" ? canPlaceMarket : canPlaceLimit;

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <div className="text-sm font-medium">{t("backtest.placeOrder")}</div>
        <div className="flex gap-1">
          <Button
            size="sm"
            variant={orderType === "market" ? "default" : "outline"}
            onClick={() => setOrderType("market")}
          >
            {t("backtest.orderType.market")}
          </Button>
          <Button
            size="sm"
            variant={orderType === "limit" ? "default" : "outline"}
            onClick={() => setOrderType("limit")}
          >
            {t("backtest.orderType.limit")}
          </Button>
        </div>
      </div>
      <div className={`grid ${orderType === "limit" ? "grid-cols-2 sm:grid-cols-4" : "grid-cols-2 sm:grid-cols-3"} gap-2`}>
        <div className="space-y-1">
          <Label className="text-xs">{t("backtest.lots")}</Label>
          <Input type="number" step="0.01" min="0.01" value={lots} onChange={(e) => setLots(e.target.value)} />
        </div>
        {orderType === "limit" && (
          <div className="space-y-1">
            <Label className="text-xs">{t("backtest.triggerPrice")}</Label>
            <Input
              type="number"
              step="0.00001"
              value={price}
              onChange={(e) => setPrice(e.target.value)}
              placeholder="—"
            />
          </div>
        )}
        <div className="space-y-1">
          <Label className="text-xs">{t("backtest.sl")}</Label>
          <Input type="number" step="0.00001" value={sl} onChange={(e) => setSl(e.target.value)} placeholder="—" />
        </div>
        <div className="space-y-1">
          <Label className="text-xs">{t("backtest.tp")}</Label>
          <Input type="number" step="0.00001" value={tp} onChange={(e) => setTp(e.target.value)} placeholder="—" />
        </div>
      </div>
      <div className="flex gap-2">
        <Button
          variant="default"
          className="flex-1 bg-green-600 hover:bg-green-700 text-white"
          onClick={() => place("buy")}
          disabled={!canPlace}
        >
          {t("backtest.buy")}
        </Button>
        <Button
          variant="default"
          className="flex-1 bg-red-600 hover:bg-red-700 text-white"
          onClick={() => place("sell")}
          disabled={!canPlace}
        >
          {t("backtest.sell")}
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">
        {orderType === "market" ? t("backtest.placeAtNextOpen") : t("backtest.limitHint")}
        {referenceClose != null && (
          <>
            {" · "}
            <span className="text-foreground tabular-nums">
              {referenceClose.toFixed(5)}
            </span>
          </>
        )}
      </p>
    </div>
  );
}

// ── Pending limit orders ─────────────────────────────────────────────────────

export function PendingOrdersCard({
  orders,
  onCancel,
  readOnly,
}: {
  orders: PendingOrder[];
  onCancel: (id: string) => void;
  // Demo: list rows still render (defense-in-depth against a stale
  // localStorage session), but the X (cancel) action is hidden — the
  // backend would 403 anyway via check_not_demo on related mutations.
  readOnly?: boolean;
}) {
  const t = useT();
  if (orders.length === 0) return null;
  return (
    <Card className="p-3">
      <div className="text-sm font-medium mb-2">{t("backtest.pendingOrders")}</div>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>{t("modal.direction")}</TableHead>
            <TableHead>{t("backtest.orderType.label")}</TableHead>
            <TableHead>{t("backtest.lots")}</TableHead>
            <TableHead>{t("backtest.triggerPrice")}</TableHead>
            <TableHead>{t("modal.sl")}</TableHead>
            <TableHead>{t("modal.tp")}</TableHead>
            {!readOnly && <TableHead></TableHead>}
          </TableRow>
        </TableHeader>
        <TableBody>
          {orders.map((o) => (
            <TableRow key={o.id}>
              <TableCell className={o.direction === "buy" ? "text-green-600" : "text-red-600"}>
                {o.direction === "buy" ? "↑ Buy" : "↓ Sell"}
              </TableCell>
              <TableCell>{t("backtest.orderType.limit")}</TableCell>
              <TableCell className="tabular-nums">{o.lots.toFixed(2)}</TableCell>
              <TableCell className="tabular-nums">{o.trigger_price.toFixed(5)}</TableCell>
              <TableCell className="tabular-nums">{o.sl != null ? o.sl.toFixed(5) : "—"}</TableCell>
              <TableCell className="tabular-nums">{o.tp != null ? o.tp.toFixed(5) : "—"}</TableCell>
              {!readOnly && (
                <TableCell className="text-right">
                  <Button size="sm" variant="ghost" onClick={() => onCancel(o.id)}>
                    <X size={14} />
                  </Button>
                </TableCell>
              )}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Card>
  );
}

// ── In-place editable SL/TP cell ─────────────────────────────────────────────

function EditablePriceCell({
  value,
  onCommit,
}: {
  value: number | undefined;
  onCommit: (next: number | undefined) => void;
}) {
  // Click the cell → input; Enter/blur commits, Esc discards.
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const start = () => {
    setDraft(value != null ? String(value) : "");
    setEditing(true);
  };
  const commit = () => {
    setEditing(false);
    const s = draft.trim();
    if (s === "") {
      onCommit(undefined);
      return;
    }
    const n = Number(s);
    if (Number.isFinite(n) && n > 0) onCommit(n);
  };
  if (editing) {
    return (
      <TableCell>
        <Input
          autoFocus
          type="number"
          step="0.00001"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter") commit();
            if (e.key === "Escape") setEditing(false);
          }}
          className="h-7 w-28 px-2 text-xs"
        />
      </TableCell>
    );
  }
  return (
    <TableCell
      className="tabular-nums cursor-pointer hover:underline decoration-dotted"
      onClick={start}
    >
      {value != null ? value.toFixed(5) : "—"}
    </TableCell>
  );
}

// ── Open positions with editable SL/TP ───────────────────────────────────────

export function OpenPositionsCard({
  positions,
  symbol,
  currentClose,
  fxRates,
  onClose,
  onUpdate,
  readOnly,
}: {
  positions: OpenPosition[];
  symbol: string;
  currentClose: number | null;
  // Live ``/exchange-rates`` payload (currency-per-USD). Falls back to a
  // static table inside ``computePnL`` when null. Passed in instead of
  // calling the hook here so this component stays presentational.
  fxRates: Record<string, number> | null;
  onClose: (pos: OpenPosition) => void;
  onUpdate: (id: string, patch: Partial<Pick<OpenPosition, "sl" | "tp">>) => void;
  // Demo: SL/TP cells render as plain values (no edit-on-click), X is
  // hidden. Defense-in-depth against a stale localStorage session — the
  // backend's check_not_demo blocks the underlying mutations anyway.
  readOnly?: boolean;
}) {
  const t = useT();
  if (positions.length === 0) {
    return (
      <Card className="p-3">
        <div className="text-sm font-medium mb-2">{t("backtest.openPositions")}</div>
        <p className="text-xs text-muted-foreground">{t("backtest.noOpenPositions")}</p>
      </Card>
    );
  }
  return (
    <Card className="p-3">
      <div className="text-sm font-medium mb-2">{t("backtest.openPositions")}</div>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>{t("modal.direction")}</TableHead>
            <TableHead>{t("modal.lots")}</TableHead>
            <TableHead>{t("modal.entryPrice")}</TableHead>
            <TableHead>{t("modal.sl")}</TableHead>
            <TableHead>{t("modal.tp")}</TableHead>
            <TableHead className="text-right">{t("backtest.unrealizedPnl")}</TableHead>
            {!readOnly && <TableHead></TableHead>}
          </TableRow>
        </TableHeader>
        <TableBody>
          {positions.map((p) => {
            const pnl = currentClose != null
              ? computePnL(symbol, p.direction, p.entry_price, currentClose, p.lots, fxRates)
              : 0;
            return (
              <TableRow key={p.id}>
                <TableCell className={p.direction === "buy" ? "text-green-600" : "text-red-600"}>
                  {p.direction === "buy" ? "↑ Buy" : "↓ Sell"}
                </TableCell>
                <TableCell className="tabular-nums">{p.lots.toFixed(2)}</TableCell>
                <TableCell className="tabular-nums">{p.entry_price.toFixed(5)}</TableCell>
                {readOnly ? (
                  <TableCell className="tabular-nums">{p.sl != null ? p.sl.toFixed(5) : "—"}</TableCell>
                ) : (
                  <EditablePriceCell value={p.sl} onCommit={(v) => onUpdate(p.id, { sl: v })} />
                )}
                {readOnly ? (
                  <TableCell className="tabular-nums">{p.tp != null ? p.tp.toFixed(5) : "—"}</TableCell>
                ) : (
                  <EditablePriceCell value={p.tp} onCommit={(v) => onUpdate(p.id, { tp: v })} />
                )}
                <TableCell className={`text-right tabular-nums ${pnl >= 0 ? "text-green-600" : "text-red-600"}`}>
                  {pnl >= 0 ? "+" : ""}{pnl.toFixed(2)}
                </TableCell>
                {!readOnly && (
                  <TableCell className="text-right">
                    <Button size="sm" variant="ghost" onClick={() => onClose(p)}>
                      <X size={14} />
                    </Button>
                  </TableCell>
                )}
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </Card>
  );
}

// ── Closed-trade history with click-to-open-modal + delete ───────────────────

export function HistoryCard({
  history,
  account,
  readOnly,
  rowsClickable = !readOnly,
  displayTz,
}: {
  history: Trade[];
  account: Account;
  // Hides the per-row delete (X) button. For locked-out backtest accounts
  // we want the delete gated (no mutations) but rows still clickable —
  // see ``rowsClickable``.
  readOnly?: boolean;
  // Whether table rows open the trade detail modal on click. Defaults to
  // ``!readOnly`` (legacy demo behavior: read-only ⇒ unclickable). Pass
  // ``true`` to keep click-to-view enabled even while ``readOnly`` is on
  // — used by the locked-account flow where the user kept trades but
  // can't mutate them.
  rowsClickable?: boolean;
  displayTz: string;
}) {
  const t = useT();
  const confirm = useConfirm();
  const [selected, setSelected] = useState<Trade | null>(null);
  const deleteMut = useDeleteTrade();

  const handleDelete = async (e: React.MouseEvent, trade: Trade) => {
    e.stopPropagation();
    const ok = await confirm({
      title: t("backtest.deleteTrade"),
      description: t("backtest.deleteConfirm"),
      variant: "destructive",
      confirmLabel: t("backtest.deleteTrade"),
    });
    if (!ok) return;
    deleteMut.mutate(trade.id);
  };
  return (
    <Card className="p-3">
      <div className="text-sm font-medium mb-2">{t("backtest.history")}</div>
      {history.length === 0 ? (
        <p className="text-xs text-muted-foreground">—</p>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{t("modal.openTime")}</TableHead>
              <TableHead>{t("modal.symbol")}</TableHead>
              <TableHead>{t("modal.direction")}</TableHead>
              <TableHead>{t("modal.lots")}</TableHead>
              <TableHead>{t("modal.entryPrice")}</TableHead>
              <TableHead>{t("modal.exitPrice")}</TableHead>
              <TableHead className="text-right">{t("modal.pnl")}</TableHead>
              {!readOnly && <TableHead></TableHead>}
            </TableRow>
          </TableHeader>
          <TableBody>
            {history.map((h) => (
              <TableRow
                key={h.id}
                className={rowsClickable ? "cursor-pointer hover:bg-muted/50" : ""}
                onClick={rowsClickable ? () => setSelected(h) : undefined}
              >
                <TableCell className="tabular-nums text-xs">
                  {tzWallClock(h.open_time, displayTz)}
                </TableCell>
                <TableCell>{h.symbol}</TableCell>
                <TableCell className={h.direction === "buy" ? "text-green-600" : "text-red-600"}>
                  {h.direction}
                </TableCell>
                <TableCell className="tabular-nums">{h.lots.toFixed(2)}</TableCell>
                <TableCell className="tabular-nums">{h.entry_price.toFixed(5)}</TableCell>
                <TableCell className="tabular-nums">
                  {h.exit_price != null ? h.exit_price.toFixed(5) : "—"}
                </TableCell>
                <TableCell
                  className={`text-right tabular-nums font-medium ${
                    (h.profit_loss ?? 0) >= 0 ? "text-green-600" : "text-red-600"
                  }`}
                >
                  {(h.profit_loss ?? 0) >= 0 ? "+" : ""}
                  {(h.profit_loss ?? 0).toFixed(2)} {account.currency}
                </TableCell>
                {!readOnly && (
                  <TableCell className="text-right">
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={(e) => handleDelete(e, h)}
                      disabled={deleteMut.isPending}
                      title={t("backtest.deleteTrade")}
                    >
                      <X size={14} />
                    </Button>
                  </TableCell>
                )}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {selected && (
        <TradeModal
          trade={selected}
          accounts={[account]}
          onClose={() => setSelected(null)}
          onSaved={() => setSelected(null)}
          // Locked-account history is sealed — the user opted to keep the
          // record of what happened, not edit it. Demo viewers (the
          // legacy ``readOnly`` source) also get the read-only modal so
          // they don't hit a 403 on save attempts.
          readOnly={readOnly}
        />
      )}
    </Card>
  );
}
