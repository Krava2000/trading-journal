"use client";
import { useState, useMemo, useEffect, useCallback } from "react";
import { Trade, Account } from "@/lib/types";
import { tradePnL } from "@/lib/pnl";
import {
  format, startOfMonth, endOfMonth, startOfWeek, endOfWeek,
  eachDayOfInterval, isSameMonth, isSameDay, addMonths, subMonths, addDays,
} from "date-fns";
import { ru, enUS } from "date-fns/locale";
import { ChevronLeft, ChevronRight, Lock, Megaphone } from "lucide-react";
import { fmtTradeTime } from "@/lib/tradeTime";
import { fmtPrice, fmtQty } from "@/lib/utils";
import TradeModal from "@/components/TradeModal";
import { useT } from "@/lib/useT";
import { useCurrency } from "@/lib/useCurrency";
import { useEconomicEvents } from "@/lib/queries";
import { bucketEventsByDay, tzTime } from "@/lib/economicCalendar";
import { Tooltip, TooltipTrigger, TooltipContent, TooltipProvider } from "@/components/ui/tooltip";
import { PnLBadge } from "@/components/PnLBadge";
import { useLangStore } from "@/store/lang";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";

interface DayStats {
  date: Date;
  trades: Trade[];
  pnl: number;
  winRate: number;
  tradeCount: number;
}

// Shared empty-day fallback array (stable identity, never mutated).
const NO_TRADES: Trade[] = [];

interface Props {
  trades: Trade[];
  accounts: Account[];
  onTradeUpdated: () => void;
  // Optional controlled-mode props. When omitted, the component manages the
  // current month internally and auto-jumps to the latest trade on load (the
  // original behavior, still used by the dashboard overview). The calendar
  // page passes them so it can scope the trades fetch to the visible month.
  currentMonth?: Date;
  onMonthChange?: (d: Date) => void;
}

export default function TradeCalendar({ trades, accounts, onTradeUpdated, currentMonth: controlledMonth, onMonthChange }: Props) {
  const t = useT();
  const { symbol: currSym, format: fmtCurrency, formatNoSign: fmtAbs, convert, currency: displayCurrency } = useCurrency();
  const lang = useLangStore((s) => s.lang);
  const dateLocale = lang === "ru" ? ru : enUS;
  const canClick = true;
  const weekdays = t("calendar.weekdaysSun").split(",");
  const [selectedDay, setSelectedDay] = useState<DayStats | null>(null);
  const [selectedWeek, setSelectedWeek] = useState<{ idx: number; days: Date[]; pnl: number; tradingDays: number; trades: Trade[] } | null>(null);
  const [editTrade, setEditTrade] = useState<Trade | null>(null);

  // Controlled/uncontrolled month. If the parent supplies `currentMonth`
  // we defer to it; otherwise maintain local state and run the legacy
  // auto-jump-to-latest-trade effect.
  const [internalMonth, setInternalMonth] = useState<Date>(new Date());
  const [initedMonth, setInitedMonth] = useState(false);
  const currentMonth = controlledMonth ?? internalMonth;
  const setCurrentMonth = useCallback((d: Date) => {
    if (onMonthChange) onMonthChange(d);
    else setInternalMonth(d);
  }, [onMonthChange]);

  useEffect(() => {
    if (controlledMonth) return;
    if (!initedMonth && trades.length > 0) {
      const latest = trades.reduce((a, b) => {
        const da = new Date(a.close_time || a.open_time).getTime();
        const db = new Date(b.close_time || b.open_time).getTime();
        return db > da ? b : a;
      });
      setInternalMonth(new Date(latest.close_time || latest.open_time));
      setInitedMonth(true);
    }
  }, [trades, initedMonth, controlledMonth]);

  // Группируем трейды по дням
  const dayMap = useMemo(() => {
    const map = new Map<string, Trade[]>();
    trades.forEach((t) => {
      const key = fmtTradeTime(t, "yyyy-MM-dd", t.close_time ? "close" : "open");
      if (!map.has(key)) map.set(key, []);
      map.get(key)!.push(t);
    });
    return map;
  }, [trades]);

  // Precompute per-day stats once per (trades, currency) change. getDayStats is
  // called 100+ times per render (grid + weeks×2 + month×2 + week detail);
  // without this each call re-ran filter+reduce over that day's trades.
  const dayStatsMap = useMemo(() => {
    const m = new Map<string, Omit<DayStats, "date">>();
    dayMap.forEach((dayTrades, key) => {
      const closedTrades = dayTrades.filter((t) => t.profit_loss != null);
      const pnl = closedTrades.reduce((sum, t) => sum + convert(tradePnL(t) ?? 0, t.currency), 0);
      const wins = closedTrades.filter((t) => (tradePnL(t) ?? 0) > 0).length;
      const winRate = closedTrades.length > 0 ? (wins / closedTrades.length) * 100 : 0;
      m.set(key, { trades: dayTrades, pnl, winRate, tradeCount: dayTrades.length });
    });
    return m;
  }, [dayMap, convert]);

  const getDayStats = useCallback((date: Date): DayStats => {
    const key = format(date, "yyyy-MM-dd");
    const s = dayStatsMap.get(key);
    if (s) return { date, ...s };
    return { date, trades: NO_TRADES, pnl: 0, winRate: 0, tradeCount: 0 };
  }, [dayStatsMap]);

  // Обновляем selectedDay когда trades меняются (после сохранения)
  useEffect(() => {
    if (selectedDay) {
      setSelectedDay(getDayStats(selectedDay.date));
    }
  }, [getDayStats]);

  // Дни для отображения в сетке
  const days = useMemo(() => {
    const start = startOfWeek(startOfMonth(currentMonth), { weekStartsOn: 0 });
    const end = endOfWeek(endOfMonth(currentMonth), { weekStartsOn: 0 });
    return eachDayOfInterval({ start, end });
  }, [currentMonth]);

  // High-impact economic news for the visible grid — a small red marker in the
  // day cells. The fetch window is padded ±1 day: grid bounds are browser-local
  // midnights while bucketing is account-tz, so an event within a few hours of
  // midnight could otherwise fall outside the window. 42+3 days stays well
  // under the endpoint's 70-day cap. Errors or an empty table ⇒ no icons.
  const { data: newsEvents = [] } = useEconomicEvents({
    from: addDays(days[0], -1).toISOString(),
    to: addDays(days[days.length - 1], 2).toISOString(),
    impact: "high",
  });

  // Same default-tz rule as the economic-calendar page: first account with a
  // timezone, else the browser zone. Used for day bucketing and tooltip times.
  const newsTz = useMemo(
    () =>
      accounts.find((a) => a.timezone)?.timezone ||
      Intl.DateTimeFormat().resolvedOptions().timeZone ||
      "UTC",
    [accounts],
  );

  const newsByDay = useMemo(
    () => bucketEventsByDay(newsEvents, newsTz),
    [newsEvents, newsTz],
  );

  // Недельная статистика
  const weeks = useMemo(() => {
    const result: { days: Date[]; pnl: number; tradingDays: number }[] = [];
    for (let i = 0; i < days.length; i += 7) {
      const weekDays = days.slice(i, i + 7).filter((d) => isSameMonth(d, currentMonth));
      const pnl = weekDays.reduce((sum, d) => sum + getDayStats(d).pnl, 0);
      const tradingDays = weekDays.filter((d) => getDayStats(d).tradeCount > 0).length;
      result.push({ days: weekDays, pnl, tradingDays });
    }
    return result;
  }, [days, currentMonth, getDayStats]);

  // Месячная статистика
  const monthStats = useMemo(() => {
    const monthDays = days.filter((d) => isSameMonth(d, currentMonth));
    const pnl = monthDays.reduce((sum, d) => sum + getDayStats(d).pnl, 0);
    const tradingDays = monthDays.filter((d) => getDayStats(d).tradeCount > 0).length;
    return { pnl, tradingDays };
  }, [days, currentMonth, getDayStats]);

  function formatPnl(pnl: number) {
    if (Math.abs(pnl) >= 1000) return `${pnl >= 0 ? "" : "-"}${currSym}${(Math.abs(pnl) / 1000).toFixed(2)}K`;
    return `${pnl >= 0 ? "" : "-"}${currSym}${Math.abs(pnl).toFixed(1)}`;
  }

  return (
    <Card className="w-full gap-0 py-0">
      {/* Header */}
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-2 px-3 sm:px-5 py-3 border-b border-border">
        <div className="flex items-center gap-1 sm:gap-2">
          <Button variant="ghost" size="icon-sm" onClick={() => setCurrentMonth(subMonths(currentMonth, 1))}>
            <ChevronLeft size={16} />
          </Button>
          <span className="font-semibold text-xs sm:text-sm w-28 sm:w-36 text-center">
            {format(currentMonth, "LLLL yyyy", { locale: dateLocale }).replace(/^./, c => c.toUpperCase())}
          </span>
          <Button variant="ghost" size="icon-sm" onClick={() => setCurrentMonth(addMonths(currentMonth, 1))}>
            <ChevronRight size={16} />
          </Button>
          <Button variant="outline" size="sm" className="ml-1 sm:ml-2 rounded-full text-xs" onClick={() => setCurrentMonth(new Date())}>
            {t("calendar.thisMonth")}
          </Button>
        </div>

        <div className="flex items-center gap-2 sm:gap-4 text-xs sm:text-sm">
          <span className="text-muted-foreground hidden sm:inline">{t("calendar.monthlyStats")}:</span>
          <span className={`font-bold ${monthStats.pnl >= 0 ? "text-green-500" : "text-red-500"}`}>
            {formatPnl(monthStats.pnl)}
          </span>
          <span className="text-muted-foreground">{monthStats.tradingDays} {t("calendar.days")}</span>
        </div>
      </CardHeader>

      <CardContent className="p-0">
        <div className="flex">
          {/* Calendar grid */}
          <div className="flex-1">
            {/* Weekday headers */}
            <div className="grid grid-cols-7 border-b border-border">
              {weekdays.map((d) => (
                <div key={d} className="text-center text-xs text-muted-foreground py-2 font-medium">{d}</div>
              ))}
            </div>

            {/* Days grid. Local TooltipProvider: the layout-level one has
                delay=0, which makes the news tooltips flicker while sweeping
                the mouse across cells — 120ms matches TradeModal. */}
            <TooltipProvider delay={120}>
            <div className="grid grid-cols-7">
              {days.map((day, idx) => {
                const inMonth = isSameMonth(day, currentMonth);
                const stats = getDayStats(day);
                const isToday = isSameDay(day, new Date());
                const hasTrades = stats.tradeCount > 0;
                const dayNews = inMonth ? newsByDay.get(format(day, "yyyy-MM-dd")) : undefined;

                let bg = "";
                if (inMonth && hasTrades) {
                  bg = stats.pnl >= 0
                    ? "bg-green-50 dark:bg-green-950/40"
                    : "bg-red-50 dark:bg-red-950/40";
                }

                const borderColor = hasTrades && inMonth
                  ? stats.pnl >= 0 ? "border-green-200 dark:border-green-800" : "border-red-200 dark:border-red-800"
                  : "border-border/50";

                return (
                  <div
                    key={idx}
                    onClick={() => canClick && hasTrades && inMonth && setSelectedDay(stats)}
                    className={`min-h-[60px] sm:min-h-[90px] p-1 sm:p-2 border-b border-r ${borderColor} ${bg} relative ${
                      !inMonth ? "opacity-30" : ""
                    } ${hasTrades && inMonth && canClick ? "cursor-pointer hover:brightness-95 dark:hover:brightness-110 transition-all" : ""}`}
                  >
                    {!canClick && hasTrades && inMonth && (
                      <div className="absolute top-0.5 right-0.5 sm:top-1 sm:right-1 group">
                        <Lock size={10} className="text-muted-foreground/50" />
                        <div className="hidden group-hover:block absolute right-0 top-full mt-1 z-50 px-2 py-1 rounded bg-popover border border-border text-[10px] text-muted-foreground whitespace-nowrap shadow-lg">
                          {t("plan.required", { plan: "PRO" })}
                        </div>
                      </div>
                    )}
                    <div className={`text-[10px] sm:text-xs mb-0.5 sm:mb-1 font-medium ${isToday ? "text-blue-500" : "text-muted-foreground"}`}>
                      {format(day, "d")}
                    </div>

                    {hasTrades && inMonth && (
                      <div className="space-y-0">
                        <div className={`text-[10px] sm:text-sm font-bold leading-tight ${stats.pnl >= 0 ? "text-green-600 dark:text-green-400" : "text-red-500"}`}>
                          {formatPnl(stats.pnl)}
                        </div>
                        <div className="text-[9px] sm:text-xs text-muted-foreground leading-tight">{stats.tradeCount} {t("overview.trades")}</div>
                        <div className={`text-[9px] sm:text-xs leading-tight ${stats.winRate >= 50 ? "text-green-500" : "text-red-400"}`}>
                          {stats.winRate.toFixed(0)}%
                        </div>
                      </div>
                    )}

                    {/* High-impact news marker. No stopPropagation: a click
                        must bubble to the cell and open the day dialog. */}
                    {dayNews && (
                      <Tooltip>
                        <TooltipTrigger
                          aria-label={t("calendar.newsHighImpact")}
                          className="absolute bottom-0.5 right-0.5 sm:bottom-1 sm:right-1 text-red-500"
                        >
                          <Megaphone size={11} />
                        </TooltipTrigger>
                        <TooltipContent side="top" className="flex-col items-start gap-0.5">
                          <span className="font-semibold">{t("calendar.newsHighImpact")}</span>
                          {dayNews.slice(0, 8).map((e) => (
                            <span key={e.id} className="tabular-nums">
                              {tzTime(e.event_time_utc, newsTz)} · {e.currency} · {e.title}
                            </span>
                          ))}
                          {dayNews.length > 8 && (
                            <span className="opacity-70">
                              {t("calendar.newsMore", { n: dayNews.length - 8 })}
                            </span>
                          )}
                        </TooltipContent>
                      </Tooltip>
                    )}
                  </div>
                );
              })}
            </div>
            </TooltipProvider>
          </div>

          {/* Weekly stats sidebar */}
          <div className="w-16 sm:w-28 border-l border-border flex flex-col shrink-0">
            <div className="text-[9px] sm:text-xs text-muted-foreground text-center py-2 border-b border-border font-medium">
              <span className="hidden sm:inline">{t("calendar.week")}</span>
              <span className="sm:hidden">Нед.</span>
            </div>
            {weeks.map((week, i) => {
              const weekTrades = week.days.flatMap((d) => getDayStats(d).trades);
              return (
                <div
                  key={i}
                  onClick={() => canClick && weekTrades.length > 0 && setSelectedWeek({ idx: i + 1, ...week, trades: weekTrades })}
                  className={`flex-1 flex flex-col items-center justify-center p-1 sm:p-2 border-b border-border transition-colors relative ${
                    weekTrades.length > 0 && canClick ? "cursor-pointer hover:bg-muted/50" : ""
                  }`}
                >
                  {!canClick && weekTrades.length > 0 && (
                    <div className="absolute top-0.5 right-0.5 sm:top-1 sm:right-1 group">
                      <Lock size={10} className="text-muted-foreground/50" />
                      <div className="hidden group-hover:block absolute right-0 top-full mt-1 z-50 px-2 py-1 rounded bg-popover border border-border text-[10px] text-muted-foreground whitespace-nowrap shadow-lg">
                        {t("plan.required", { plan: "PRO" })}
                      </div>
                    </div>
                  )}
                  <div className="text-[9px] sm:text-xs text-muted-foreground mb-0.5 sm:mb-1">
                    <span className="hidden sm:inline">{t("calendar.week")} {i + 1}</span>
                    <span className="sm:hidden">{i + 1}</span>
                  </div>
                  <div className={`text-[10px] sm:text-sm font-bold ${week.pnl >= 0 ? "text-green-500" : "text-red-500"}`}>
                    {formatPnl(week.pnl)}
                  </div>
                  <div className="text-[9px] sm:text-xs text-muted-foreground mt-0.5">{week.tradingDays} {t("calendar.days")}</div>
                </div>
              );
            })}
          </div>
        </div>
      </CardContent>

      {/* Trade edit modal */}
      {editTrade && (
        <TradeModal
          key={editTrade.id}
          trade={editTrade}
          accounts={accounts}
          onClose={() => setEditTrade(null)}
          onSaved={() => {
            setEditTrade(null);
            onTradeUpdated();
          }}
        />
      )}

      {/* Day detail dialog */}
      <Dialog open={!!selectedDay} onOpenChange={(open) => !open && setSelectedDay(null)}>
        <DialogContent className="sm:max-w-3xl max-h-[80vh] flex flex-col" showCloseButton>
          <DialogHeader>
            <DialogTitle>
              {selectedDay && format(selectedDay.date, "d MMMM yyyy", { locale: dateLocale })}
            </DialogTitle>
            {selectedDay && (
              <DialogDescription>
                {selectedDay.tradeCount} {t("overview.trades")}{" "}
                <PnLBadge value={selectedDay.pnl} sourceCurrency={displayCurrency} shade={500} />
                {" "}{selectedDay.winRate.toFixed(0)}% {t("overview.winRate").toLowerCase()}
              </DialogDescription>
            )}
          </DialogHeader>

          <div className="overflow-y-auto flex-1">
            <div className="md:hidden space-y-2">
              {selectedDay?.trades.map((t) => (
                <button key={t.id} type="button" onClick={() => setEditTrade(t)}
                  className="w-full text-left border border-border rounded-lg p-3 active:bg-muted/40">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-sm flex items-center gap-2">
                      {t.symbol}
                      <Badge variant={t.direction === "buy" ? "default" : "destructive"} className="text-[10px]">
                        {t.direction.toUpperCase()}
                      </Badge>
                    </span>
                    <span className={`font-semibold text-sm ${
                      t.net_pnl == null ? "text-muted-foreground" : t.net_pnl >= 0 ? "text-green-500" : "text-red-500"
                    }`}>{t.net_pnl != null ? fmtAbs(t.net_pnl, t.currency) : "—"}</span>
                  </div>
                  <div className="text-xs text-muted-foreground mt-1">
                    {fmtPrice(t.entry_price)} → {fmtPrice(t.exit_price)} · {fmtQty(t.lots)}
                  </div>
                </button>
              ))}
            </div>
            <table className="w-full text-sm hidden md:table">
              <thead className="sticky top-0 bg-popover">
                <tr className="border-b border-border text-xs text-muted-foreground uppercase">
                  <th className="text-left px-4 py-2">{t("cancelled.symbol")}</th>
                  <th className="text-left px-4 py-2">Dir</th>
                  <th className="text-right px-4 py-2">{t("trades.entry")}</th>
                  <th className="text-right px-4 py-2">{t("trades.exit")}</th>
                  <th className="text-right px-4 py-2">{t("trades.lots")}</th>
                  <th className="text-right px-4 py-2">P&L</th>
                  <th className="px-4 py-2"></th>
                </tr>
              </thead>
              <tbody>
                {selectedDay?.trades.map((t) => (
                  <tr
                    key={t.id}
                    onClick={() => setEditTrade(t)}
                    className="border-b border-border/50 hover:bg-muted/50 cursor-pointer transition-colors"
                  >
                    <td className="px-4 py-2 font-medium">{t.symbol}</td>
                    <td className="px-4 py-2">
                      <Badge
                        variant={t.direction === "buy" ? "default" : "destructive"}
                        className="text-xs"
                      >
                        {t.direction.toUpperCase()}
                      </Badge>
                    </td>
                    <td className="px-4 py-2 text-right text-muted-foreground">{fmtPrice(t.entry_price)}</td>
                    <td className="px-4 py-2 text-right text-muted-foreground">{fmtPrice(t.exit_price)}</td>
                    <td className="px-4 py-2 text-right text-muted-foreground">{fmtQty(t.lots)}</td>
                    <td className={`px-4 py-2 text-right font-semibold ${
                      t.net_pnl == null ? "text-muted-foreground"
                        : t.net_pnl >= 0 ? "text-green-500" : "text-red-500"
                    }`}>
                      {t.net_pnl != null ? fmtAbs(t.net_pnl, t.currency) : "—"}
                    </td>
                    <td className="px-4 py-2 text-right">
                      <span className="text-xs text-muted-foreground">✎</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </DialogContent>
      </Dialog>

      {/* Week detail dialog */}
      <Dialog open={!!selectedWeek} onOpenChange={(open) => !open && setSelectedWeek(null)}>
        <DialogContent className="sm:max-w-3xl max-h-[80vh] flex flex-col" showCloseButton>
          <DialogHeader>
            <DialogTitle>
              {t("calendar.week")} {selectedWeek?.idx} — {format(currentMonth, "LLLL yyyy", { locale: dateLocale }).replace(/^./, c => c.toUpperCase())}
            </DialogTitle>
            {selectedWeek && (
              <DialogDescription>
                {selectedWeek.trades.length} {t("overview.trades")}{" "}
                <PnLBadge value={selectedWeek.pnl} sourceCurrency={displayCurrency} shade={500} />
                {" "}{selectedWeek.tradingDays} {t("calendar.days")}
              </DialogDescription>
            )}
          </DialogHeader>

          <div className="overflow-y-auto flex-1">
            <div className="md:hidden space-y-2">
              {selectedWeek?.trades.map((t) => (
                <button key={t.id} type="button" onClick={() => setEditTrade(t)}
                  className="w-full text-left border border-border rounded-lg p-3 active:bg-muted/40">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-sm flex items-center gap-2">
                      {t.symbol}
                      <Badge variant={t.direction === "buy" ? "default" : "destructive"} className="text-[10px]">
                        {t.direction.toUpperCase()}
                      </Badge>
                    </span>
                    <span className={`font-semibold text-sm ${
                      t.net_pnl == null ? "text-muted-foreground" : t.net_pnl >= 0 ? "text-green-500" : "text-red-500"
                    }`}>{t.net_pnl != null ? fmtAbs(t.net_pnl, t.currency) : "—"}</span>
                  </div>
                  <div className="text-xs text-muted-foreground mt-1">
                    {fmtTradeTime(t, "dd.MM", t.close_time ? "close" : "open")} · {fmtPrice(t.entry_price)} → {fmtPrice(t.exit_price)} · {fmtQty(t.lots)}
                  </div>
                </button>
              ))}
            </div>
            <table className="w-full text-sm hidden md:table">
              <thead className="sticky top-0 bg-popover">
                <tr className="border-b border-border text-xs text-muted-foreground uppercase">
                  <th className="text-left px-4 py-2">{t("trades.date")}</th>
                  <th className="text-left px-4 py-2">{t("cancelled.symbol")}</th>
                  <th className="text-left px-4 py-2">Dir</th>
                  <th className="text-right px-4 py-2">{t("trades.entry")}</th>
                  <th className="text-right px-4 py-2">{t("trades.exit")}</th>
                  <th className="text-right px-4 py-2">{t("trades.lots")}</th>
                  <th className="text-right px-4 py-2">P&L</th>
                  <th className="px-4 py-2"></th>
                </tr>
              </thead>
              <tbody>
                {selectedWeek?.trades.map((t) => (
                  <tr
                    key={t.id}
                    onClick={() => setEditTrade(t)}
                    className="border-b border-border/50 hover:bg-muted/50 cursor-pointer transition-colors"
                  >
                    <td className="px-4 py-2 text-muted-foreground text-xs">
                      {fmtTradeTime(t, "dd.MM", t.close_time ? "close" : "open")}
                    </td>
                    <td className="px-4 py-2 font-medium">{t.symbol}</td>
                    <td className="px-4 py-2">
                      <Badge
                        variant={t.direction === "buy" ? "default" : "destructive"}
                        className="text-xs"
                      >
                        {t.direction.toUpperCase()}
                      </Badge>
                    </td>
                    <td className="px-4 py-2 text-right text-muted-foreground">{fmtPrice(t.entry_price)}</td>
                    <td className="px-4 py-2 text-right text-muted-foreground">{fmtPrice(t.exit_price)}</td>
                    <td className="px-4 py-2 text-right text-muted-foreground">{fmtQty(t.lots)}</td>
                    <td className={`px-4 py-2 text-right font-semibold ${
                      t.net_pnl == null ? "text-muted-foreground"
                        : t.net_pnl >= 0 ? "text-green-500" : "text-red-500"
                    }`}>
                      {t.net_pnl != null ? fmtAbs(t.net_pnl, t.currency) : "—"}
                    </td>
                    <td className="px-4 py-2 text-right">
                      <span className="text-xs text-muted-foreground">✎</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </DialogContent>
      </Dialog>
    </Card>
  );
}
