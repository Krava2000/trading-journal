"use client";
import { useState, useEffect } from "react";
import { useJournal, useUpsertNote, useTrades } from "@/lib/queries";
import { format, startOfMonth, endOfMonth, eachDayOfInterval, getDay, addMonths, subMonths } from "date-fns";
import { ru } from "date-fns/locale";
import { ChevronLeft, ChevronRight, Save } from "lucide-react";

const MOODS = [
  { val: 1, emoji: "😣", label: "Плохо" },
  { val: 2, emoji: "😕", label: "Так себе" },
  { val: 3, emoji: "😐", label: "Нейтрально" },
  { val: 4, emoji: "🙂", label: "Хорошо" },
  { val: 5, emoji: "😄", label: "Отлично" },
];

export default function JournalPage() {
  const [currentMonth, setCurrentMonth] = useState(new Date());
  const [selectedDate, setSelectedDate] = useState(format(new Date(), "yyyy-MM-dd"));
  const [content, setContent] = useState("");
  const [mood, setMood] = useState<number | undefined>(undefined);
  const [saved, setSaved] = useState(false);

  const month = format(currentMonth, "yyyy-MM");
  const { data: notes = [] } = useJournal(month);
  const upsert = useUpsertNote();

  // Also load trades for the selected date to show summary
  const { data: tradesData } = useTrades(undefined, undefined, 1, 1000, "open_time", "asc");
  const allTrades = tradesData?.items ?? [];

  const notesByDate = Object.fromEntries(notes.map((n) => [n.date, n]));

  // When date changes, load that day's note
  useEffect(() => {
    const note = notesByDate[selectedDate];
    setContent(note?.content ?? "");
    setMood(note?.mood ?? undefined);
    setSaved(false);
  }, [selectedDate, notes]);

  async function handleSave() {
    await upsert.mutateAsync({ date: selectedDate, content, mood });
    setSaved(true);
    setTimeout(() => setSaved(false), 2000);
  }

  // Trades for selected date
  const dayTrades = allTrades.filter((t) => {
    const tradeDate = t.open_time.slice(0, 10);
    const closeDate = t.close_time?.slice(0, 10);
    return tradeDate === selectedDate || closeDate === selectedDate;
  });

  const dayPnl = dayTrades.filter((t) => t.profit_loss != null && t.close_time?.slice(0, 10) === selectedDate)
    .reduce((s, t) => s + t.profit_loss!, 0);
  const dayWins = dayTrades.filter((t) => t.profit_loss != null && t.profit_loss > 0 && t.close_time?.slice(0, 10) === selectedDate).length;
  const dayLosses = dayTrades.filter((t) => t.profit_loss != null && t.profit_loss < 0 && t.close_time?.slice(0, 10) === selectedDate).length;

  // Calendar days
  const days = eachDayOfInterval({ start: startOfMonth(currentMonth), end: endOfMonth(currentMonth) });
  const firstDayOfWeek = (getDay(days[0]) + 6) % 7; // Monday = 0

  return (
    <div className="p-6 flex gap-6 h-[calc(100vh-0px)] overflow-hidden">
      {/* Left: calendar */}
      <div className="w-72 flex-shrink-0 flex flex-col gap-4">
        {/* Month nav */}
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
          <div className="flex items-center justify-between mb-4">
            <button onClick={() => setCurrentMonth((m) => subMonths(m, 1))}
              className="p-1 text-gray-400 hover:text-white"
            ><ChevronLeft size={16} /></button>
            <span className="text-sm font-medium capitalize">
              {format(currentMonth, "LLLL yyyy", { locale: ru })}
            </span>
            <button onClick={() => setCurrentMonth((m) => addMonths(m, 1))}
              className="p-1 text-gray-400 hover:text-white"
            ><ChevronRight size={16} /></button>
          </div>

          {/* Day headers */}
          <div className="grid grid-cols-7 mb-1">
            {["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"].map((d) => (
              <div key={d} className="text-center text-xs text-gray-600 py-1">{d}</div>
            ))}
          </div>

          {/* Days */}
          <div className="grid grid-cols-7 gap-1">
            {Array.from({ length: firstDayOfWeek }).map((_, i) => (
              <div key={`empty-${i}`} />
            ))}
            {days.map((day) => {
              const dateStr = format(day, "yyyy-MM-dd");
              const note = notesByDate[dateStr];
              const isSelected = dateStr === selectedDate;
              const isToday = dateStr === format(new Date(), "yyyy-MM-dd");
              const hasNote = !!note?.content;
              const hasMood = note?.mood != null;
              const moodEmoji = hasMood ? MOODS.find((m) => m.val === note.mood)?.emoji : null;

              return (
                <button
                  key={dateStr}
                  onClick={() => setSelectedDate(dateStr)}
                  className={`relative aspect-square rounded-lg flex flex-col items-center justify-center text-xs transition-colors ${
                    isSelected
                      ? "bg-blue-600 text-white"
                      : isToday
                      ? "bg-blue-900/40 text-blue-300 hover:bg-blue-900/60"
                      : "hover:bg-gray-800 text-gray-300"
                  }`}
                >
                  <span>{format(day, "d")}</span>
                  {moodEmoji && <span className="text-[10px] leading-none">{moodEmoji}</span>}
                  {hasNote && !moodEmoji && (
                    <span className="absolute bottom-0.5 left-1/2 -translate-x-1/2 w-1 h-1 bg-blue-400 rounded-full" />
                  )}
                </button>
              );
            })}
          </div>
        </div>

        {/* Stats for selected day */}
        {dayTrades.length > 0 && (
          <div className="bg-gray-900 border border-gray-800 rounded-xl p-4 space-y-2">
            <h4 className="text-xs text-gray-500 uppercase tracking-wide">Трейды {selectedDate}</h4>
            <div className="flex gap-4 text-sm">
              <span className="text-green-400">{dayWins}W</span>
              <span className="text-red-400">{dayLosses}L</span>
              <span className={dayPnl >= 0 ? "text-green-400" : "text-red-400"}>
                {dayPnl >= 0 ? "+" : ""}${dayPnl.toFixed(2)}
              </span>
            </div>
            <div className="space-y-1">
              {dayTrades.slice(0, 5).map((t) => (
                <div key={t.id} className="flex items-center justify-between text-xs text-gray-400">
                  <span>{t.symbol} {t.direction.toUpperCase()}</span>
                  {t.profit_loss != null && (
                    <span className={t.profit_loss >= 0 ? "text-green-400" : "text-red-400"}>
                      {t.profit_loss >= 0 ? "+" : ""}${t.profit_loss.toFixed(2)}
                    </span>
                  )}
                </div>
              ))}
              {dayTrades.length > 5 && <p className="text-xs text-gray-600">+{dayTrades.length - 5} ещё</p>}
            </div>
          </div>
        )}
      </div>

      {/* Right: editor */}
      <div className="flex-1 flex flex-col gap-4 overflow-auto">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-xl font-bold">Дневник</h2>
            <p className="text-sm text-gray-400">
              {format(new Date(selectedDate + "T12:00:00"), "d MMMM yyyy", { locale: ru })}
            </p>
          </div>
          <button
            onClick={handleSave}
            disabled={upsert.isPending}
            className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 disabled:opacity-50 rounded-lg text-sm font-medium transition-colors"
          >
            <Save size={14} />
            {saved ? "Сохранено!" : upsert.isPending ? "..." : "Сохранить"}
          </button>
        </div>

        {/* Mood selector */}
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
          <p className="text-xs text-gray-500 mb-3">Настроение дня</p>
          <div className="flex gap-2">
            {MOODS.map(({ val, emoji, label }) => (
              <button
                key={val}
                onClick={() => setMood((m) => (m === val ? undefined : val))}
                className={`flex-1 py-2 rounded-lg text-center transition-colors border ${
                  mood === val
                    ? "border-blue-500 bg-blue-900/30"
                    : "border-gray-700 hover:border-gray-600 bg-gray-800"
                }`}
              >
                <div className="text-xl">{emoji}</div>
                <div className="text-xs text-gray-400 mt-0.5">{label}</div>
              </button>
            ))}
          </div>
        </div>

        {/* Text editor */}
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-4 flex-1 flex flex-col">
          <p className="text-xs text-gray-500 mb-2">Заметки дня — план, итоги, мысли о рынке</p>
          <textarea
            value={content}
            onChange={(e) => { setContent(e.target.value); setSaved(false); }}
            placeholder={`${format(new Date(selectedDate + "T12:00:00"), "d MMMM", { locale: ru })} — что планировал, что произошло, какие выводы...`}
            className="flex-1 w-full bg-transparent text-sm text-gray-200 placeholder-gray-600 resize-none focus:outline-none min-h-[300px]"
          />
        </div>
      </div>
    </div>
  );
}
