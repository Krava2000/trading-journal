"use client";
import { useState, useMemo, useEffect } from "react";
import { Trade, Account } from "@/lib/types";
import {
  format, startOfMonth, endOfMonth, startOfWeek, endOfWeek,
  eachDayOfInterval, isSameMonth, isSameDay, addMonths, subMonths,
} from "date-fns";
import { ru } from "date-fns/locale";
import { ChevronLeft, ChevronRight, X } from "lucide-react";
import TradeModal from "@/components/TradeModal";

interface DayStats {
  date: Date;
  trades: Trade[];
  pnl: number;
  winRate: number;
  tradeCount: number;
}

interface Props {
  trades: Trade[];
  accounts: Account[];
  onTradeUpdated: () => void;
}

const WEEKDAYS = ["Вс", "Пн", "Вт", "Ср", "Чт", "Пт", "Сб"];

export default function TradeCalendar({ trades, accounts, onTradeUpdated }: Props) {
  const [currentMonth, setCurrentMonth] = useState(new Date());
  const [selectedDay, setSelectedDay] = useState<DayStats | null>(null);
  const [editTrade, setEditTrade] = useState<Trade | null>(null);

  // Группируем трейды по дням
  const dayMap = useMemo(() => {
    const map = new Map<string, Trade[]>();
    trades.forEach((t) => {
      const date = t.close_time || t.open_time;
      const key = format(new Date(date), "yyyy-MM-dd");
      if (!map.has(key)) map.set(key, []);
      map.get(key)!.push(t);
    });
    return map;
  }, [trades]);

  // Обновляем selectedDay когда trades меняются (после сохранения)
  useEffect(() => {
    if (selectedDay) {
      setSelectedDay(getDayStats(selectedDay.date));
    }
  }, [dayMap]);

  function getDayStats(date: Date): DayStats {
    const key = format(date, "yyyy-MM-dd");
    const dayTrades = dayMap.get(key) || [];
    const closedTrades = dayTrades.filter((t) => t.profit_loss != null);
    const pnl = closedTrades.reduce((sum, t) => sum + (t.profit_loss ?? 0), 0);
    const wins = closedTrades.filter((t) => (t.profit_loss ?? 0) > 0).length;
    const winRate = closedTrades.length > 0 ? (wins / closedTrades.length) * 100 : 0;
    return { date, trades: dayTrades, pnl, winRate, tradeCount: dayTrades.length };
  }

  // Дни для отображения в сетке
  const days = useMemo(() => {
    const start = startOfWeek(startOfMonth(currentMonth), { weekStartsOn: 0 });
    const end = endOfWeek(endOfMonth(currentMonth), { weekStartsOn: 0 });
    return eachDayOfInterval({ start, end });
  }, [currentMonth]);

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
  }, [days, currentMonth, dayMap]);

  // Месячная статистика
  const monthStats = useMemo(() => {
    const monthDays = days.filter((d) => isSameMonth(d, currentMonth));
    const pnl = monthDays.reduce((sum, d) => sum + getDayStats(d).pnl, 0);
    const tradingDays = monthDays.filter((d) => getDayStats(d).tradeCount > 0).length;
    return { pnl, tradingDays };
  }, [days, currentMonth, dayMap]);

  function formatPnl(pnl: number) {
    if (Math.abs(pnl) >= 1000) return `${pnl >= 0 ? "" : "-"}$${(Math.abs(pnl) / 1000).toFixed(2)}K`;
    return `${pnl >= 0 ? "" : "-"}$${Math.abs(pnl).toFixed(1)}`;
  }

  return (
    <div className="w-full bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 overflow-hidden">
      {/* Header */}
      <div className="flex items-center justify-between px-5 py-3 border-b border-gray-200 dark:border-gray-800">
        <div className="flex items-center gap-2">
          <button onClick={() => setCurrentMonth(subMonths(currentMonth, 1))}
            className="p-1 rounded hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors">
            <ChevronLeft size={16} />
          </button>
          <span className="font-semibold text-sm w-36 text-center">
            {format(currentMonth, "MMMM yyyy", { locale: ru })}
          </span>
          <button onClick={() => setCurrentMonth(addMonths(currentMonth, 1))}
            className="p-1 rounded hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors">
            <ChevronRight size={16} />
          </button>
          <button onClick={() => setCurrentMonth(new Date())}
            className="ml-2 px-3 py-1 text-xs border border-gray-200 dark:border-gray-700 rounded-full hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors">
            Этот месяц
          </button>
        </div>

        <div className="flex items-center gap-4 text-sm">
          <span className="text-gray-500">Monthly stats:</span>
          <span className={`font-bold ${monthStats.pnl >= 0 ? "text-green-500" : "text-red-500"}`}>
            {formatPnl(monthStats.pnl)}
          </span>
          <span className="text-gray-500">{monthStats.tradingDays} days</span>
        </div>
      </div>

      <div className="flex">
        {/* Calendar grid */}
        <div className="flex-1">
          {/* Weekday headers */}
          <div className="grid grid-cols-7 border-b border-gray-200 dark:border-gray-800">
            {WEEKDAYS.map((d) => (
              <div key={d} className="text-center text-xs text-gray-400 py-2 font-medium">{d}</div>
            ))}
          </div>

          {/* Days grid */}
          <div className="grid grid-cols-7">
            {days.map((day, idx) => {
              const inMonth = isSameMonth(day, currentMonth);
              const stats = getDayStats(day);
              const isToday = isSameDay(day, new Date());
              const hasTrades = stats.tradeCount > 0;

              let bg = "";
              if (inMonth && hasTrades) {
                bg = stats.pnl >= 0
                  ? "bg-green-50 dark:bg-green-950/40"
                  : "bg-red-50 dark:bg-red-950/40";
              }

              const borderColor = hasTrades && inMonth
                ? stats.pnl >= 0 ? "border-green-200 dark:border-green-800" : "border-red-200 dark:border-red-800"
                : "border-gray-100 dark:border-gray-800";

              return (
                <div
                  key={idx}
                  onClick={() => hasTrades && inMonth && setSelectedDay(stats)}
                  className={`min-h-[90px] p-2 border-b border-r ${borderColor} ${bg} ${
                    !inMonth ? "opacity-30" : ""
                  } ${hasTrades && inMonth ? "cursor-pointer hover:brightness-95 dark:hover:brightness-110 transition-all" : ""}`}
                >
                  <div className={`text-xs mb-1 font-medium ${isToday ? "text-blue-500" : "text-gray-500 dark:text-gray-400"}`}>
                    {format(day, "d")}
                  </div>

                  {hasTrades && inMonth && (
                    <div className="space-y-0.5">
                      <div className={`text-sm font-bold ${stats.pnl >= 0 ? "text-green-600 dark:text-green-400" : "text-red-500"}`}>
                        {formatPnl(stats.pnl)}
                      </div>
                      <div className="text-xs text-gray-500">{stats.tradeCount} trades</div>
                      <div className={`text-xs ${stats.winRate >= 50 ? "text-green-500" : "text-red-400"}`}>
                        {stats.winRate.toFixed(0)}%
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* Weekly stats sidebar */}
        <div className="w-28 border-l border-gray-200 dark:border-gray-800 flex flex-col">
          <div className="text-xs text-gray-400 text-center py-2 border-b border-gray-200 dark:border-gray-800 font-medium">
            Неделя
          </div>
          {weeks.map((week, i) => (
            <div key={i} className="flex-1 flex flex-col items-center justify-center p-2 border-b border-gray-100 dark:border-gray-800">
              <div className="text-xs text-gray-400 mb-1">Week {i + 1}</div>
              <div className={`text-sm font-bold ${week.pnl >= 0 ? "text-green-500" : "text-red-500"}`}>
                {formatPnl(week.pnl)}
              </div>
              <div className="text-xs text-gray-400 mt-0.5">{week.tradingDays} days</div>
            </div>
          ))}
        </div>
      </div>

      {/* Trade edit modal */}
      {editTrade && (
        <TradeModal
          trade={editTrade}
          accounts={accounts}
          onClose={() => setEditTrade(null)}
          onSaved={() => {
            setEditTrade(null);
            onTradeUpdated();
          }}
        />
      )}

      {/* Day detail modal */}
      {selectedDay && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4">
          <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 w-full max-w-3xl max-h-[80vh] flex flex-col shadow-xl">
            <div className="flex items-center justify-between p-4 border-b border-gray-200 dark:border-gray-800">
              <div>
                <h3 className="font-semibold">
                  {format(selectedDay.date, "d MMMM yyyy", { locale: ru })}
                </h3>
                <p className="text-xs text-gray-500">
                  {selectedDay.tradeCount} сделок •{" "}
                  <span className={selectedDay.pnl >= 0 ? "text-green-500" : "text-red-500"}>
                    {selectedDay.pnl >= 0 ? "+" : ""}${selectedDay.pnl.toFixed(2)}
                  </span>
                  {" "}• {selectedDay.winRate.toFixed(0)}% винрейт
                </p>
              </div>
              <button onClick={() => setSelectedDay(null)}
                className="text-gray-400 hover:text-white p-1 rounded hover:bg-gray-800 transition-colors">
                <X size={18} />
              </button>
            </div>

            <div className="overflow-y-auto flex-1">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-white dark:bg-gray-900">
                  <tr className="border-b border-gray-200 dark:border-gray-800 text-xs text-gray-400 uppercase">
                    <th className="text-left px-4 py-2">Символ</th>
                    <th className="text-left px-4 py-2">Dir</th>
                    <th className="text-right px-4 py-2">Вход</th>
                    <th className="text-right px-4 py-2">Выход</th>
                    <th className="text-right px-4 py-2">Лоты</th>
                    <th className="text-right px-4 py-2">P&L</th>
                    <th className="px-4 py-2"></th>
                  </tr>
                </thead>
                <tbody>
                  {selectedDay.trades.map((t) => (
                    <tr
                      key={t.id}
                      onClick={() => setEditTrade(t)}
                      className="border-b border-gray-100 dark:border-gray-800/50 hover:bg-gray-50 dark:hover:bg-gray-800/30 cursor-pointer transition-colors"
                    >
                      <td className="px-4 py-2 font-medium">{t.symbol}</td>
                      <td className="px-4 py-2">
                        <span className={`text-xs px-1.5 py-0.5 rounded font-medium ${
                          t.direction === "buy" ? "bg-green-100 dark:bg-green-900 text-green-700 dark:text-green-300"
                            : "bg-red-100 dark:bg-red-900 text-red-700 dark:text-red-300"
                        }`}>
                          {t.direction.toUpperCase()}
                        </span>
                      </td>
                      <td className="px-4 py-2 text-right text-gray-500 dark:text-gray-400">{t.entry_price}</td>
                      <td className="px-4 py-2 text-right text-gray-500 dark:text-gray-400">{t.exit_price ?? "—"}</td>
                      <td className="px-4 py-2 text-right text-gray-500 dark:text-gray-400">{t.lots}</td>
                      <td className={`px-4 py-2 text-right font-semibold ${
                        t.profit_loss == null ? "text-gray-400"
                          : t.profit_loss >= 0 ? "text-green-500" : "text-red-500"
                      }`}>
                        {t.profit_loss != null ? `$${t.profit_loss.toFixed(2)}` : "—"}
                      </td>
                      <td className="px-4 py-2 text-right">
                        <span className="text-xs text-gray-500 dark:text-gray-600 group-hover:text-blue-400">✎</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
