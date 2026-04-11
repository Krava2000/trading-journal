"use client";
import { useState, useEffect, useCallback, useRef } from "react";
import { useJournal, useUpsertNote, useTrades, useMySubscription, useLatestJournalDate } from "@/lib/queries";
import { format, startOfMonth, endOfMonth, eachDayOfInterval, getDay, addMonths, subMonths } from "date-fns";
import { ru, enUS } from "date-fns/locale";
import { ChevronLeft, ChevronRight, Save, Bold, Italic, Underline as UnderlineIcon, List, ListOrdered, Image as ImageIcon, Heading1, Heading2, Undo, Redo, Strikethrough, X } from "lucide-react";
import { useT } from "@/lib/useT";
import { useLangStore } from "@/store/lang";
import { useEditor, EditorContent, type Editor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import Placeholder from "@tiptap/extension-placeholder";
import UnderlineExt from "@tiptap/extension-underline";
import ResizableImage from "@/components/ResizableImage";
import api from "@/lib/api";
import { useAuthStore } from "@/store/auth";
import { Trade, Account, DailyNote } from "@/lib/types";
import TradeModal from "@/components/TradeModal";
import { useAccounts } from "@/lib/queries";
import { useQueryClient } from "@tanstack/react-query";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";
import { useCurrency } from "@/lib/useCurrency";
import { useMentorStore } from "@/store/mentor";
import { usePaywallStore } from "@/store/paywall";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

const MOOD_KEYS = [
  { val: 1, emoji: "\u{1F623}", key: "journal.moodBad" },
  { val: 2, emoji: "\u{1F615}", key: "journal.moodMeh" },
  { val: 3, emoji: "\u{1F610}", key: "journal.moodNeutral" },
  { val: 4, emoji: "\u{1F642}", key: "journal.moodGood" },
  { val: 5, emoji: "\u{1F604}", key: "journal.moodGreat" },
];

// ── TipTap Toolbar ─────────────────────────────────────────────────────────────
function Toolbar({ editor, onImageUpload, showImageBtn = true }: { editor: Editor | null; onImageUpload: () => void; showImageBtn?: boolean }) {
  if (!editor) return null;
  const btn = (active: boolean) =>
    `p-1.5 rounded transition-colors ${active ? "bg-blue-600 text-white" : "text-muted-foreground hover:bg-muted hover:text-foreground"}`;

  return (
    <div className="flex items-center gap-0.5 flex-wrap border-b border-border pb-2 mb-2">
      <button type="button" onClick={() => editor.chain().focus().toggleHeading({ level: 1 }).run()} className={btn(editor.isActive("heading", { level: 1 }))}><Heading1 size={14} /></button>
      <button type="button" onClick={() => editor.chain().focus().toggleHeading({ level: 2 }).run()} className={btn(editor.isActive("heading", { level: 2 }))}><Heading2 size={14} /></button>
      <Separator orientation="vertical" className="h-4 mx-0.5" />
      <button type="button" onClick={() => editor.chain().focus().toggleBold().run()} className={btn(editor.isActive("bold"))}><Bold size={14} /></button>
      <button type="button" onClick={() => editor.chain().focus().toggleItalic().run()} className={btn(editor.isActive("italic"))}><Italic size={14} /></button>
      <button type="button" onClick={() => editor.chain().focus().toggleUnderline().run()} className={btn(editor.isActive("underline"))}><UnderlineIcon size={14} /></button>
      <button type="button" onClick={() => editor.chain().focus().toggleStrike().run()} className={btn(editor.isActive("strike"))}><Strikethrough size={14} /></button>
      <Separator orientation="vertical" className="h-4 mx-0.5" />
      <button type="button" onClick={() => editor.chain().focus().toggleBulletList().run()} className={btn(editor.isActive("bulletList"))}><List size={14} /></button>
      <button type="button" onClick={() => editor.chain().focus().toggleOrderedList().run()} className={btn(editor.isActive("orderedList"))}><ListOrdered size={14} /></button>
      <Separator orientation="vertical" className="h-4 mx-0.5" />
      {showImageBtn && <button type="button" onClick={onImageUpload} className={btn(false)} title="Insert photo"><ImageIcon size={14} /></button>}
      <Separator orientation="vertical" className="h-4 mx-0.5" />
      <button type="button" onClick={() => editor.chain().focus().undo().run()} disabled={!editor.can().undo()} className={`${btn(false)} disabled:opacity-30`}><Undo size={14} /></button>
      <button type="button" onClick={() => editor.chain().focus().redo().run()} disabled={!editor.can().redo()} className={`${btn(false)} disabled:opacity-30`}><Redo size={14} /></button>
    </div>
  );
}

// ── Day Editor Panel ──────────────────────────────────────────────────────────
function DayEditor({
  date,
  notesByDate,
  notes,
  allTrades,
  onClose,
  showClose,
}: {
  date: string;
  notesByDate: Record<string, DailyNote>;
  notes: DailyNote[];
  allTrades: Trade[];
  onClose?: () => void;
  showClose: boolean;
}) {
  const t = useT();
  const isMentorView = !!useMentorStore((s) => s.viewingStudentId);
  const { symbol: currSym, format: fmtCurrency, convert } = useCurrency();
  const lang = useLangStore((s) => s.lang);
  const [mood, setMood] = useState<number | undefined>(undefined);
  const [saved, setSaved] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const upsert = useUpsertNote();
  const { data: _sub } = useMySubscription();
  const isPremium = (_sub?.plan || "free") !== "free";

  const editor = useEditor({
    immediatelyRender: false,
    editable: !isMentorView,
    extensions: [
      StarterKit,
      UnderlineExt,
      ResizableImage,
      Placeholder.configure({ placeholder: t("journal.placeholder") }),
    ],
    content: "",
    editorProps: {
      attributes: {
        class: "prose prose-invert prose-sm max-w-none focus:outline-none min-h-[200px] text-gray-200",
      },
      handleDrop: (view, event, _slice, moved) => {
        if (moved || !event.dataTransfer?.files?.length) return false;
        const files = Array.from(event.dataTransfer.files).filter((f) => f.type.startsWith("image/"));
        if (!files.length) return false;
        event.preventDefault();
        if (!isPremium) { usePaywallStore.getState().show("screenshots"); return true; }
        files.forEach((file) => doUpload(file));
        return true;
      },
      handlePaste: (view, event) => {
        const items = event.clipboardData?.items;
        if (!items) return false;
        for (const item of Array.from(items)) {
          if (item.type.startsWith("image/")) {
            event.preventDefault();
            if (!isPremium) { usePaywallStore.getState().show("screenshots"); return true; }
            const file = item.getAsFile();
            if (file) doUpload(file);
            return true;
          }
        }
        return false;
      },
    },
    onUpdate: () => { if (skipAutosave.current) return; setSaved(false); triggerAutosave(); },
  });

  // Debounced autosave — 2s after last change
  const autosaveTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const triggerAutosave = useCallback(() => {
    if (autosaveTimer.current) clearTimeout(autosaveTimer.current);
    autosaveTimer.current = setTimeout(() => {
      autoSaveRef.current();
    }, 2000);
  }, []);

  const autoSaveRef = useRef(() => {});
  autoSaveRef.current = () => {
    if (!editor || upsert.isPending) return;
    const html = editor.getHTML();
    const content = html === "<p></p>" ? "" : html;
    upsert.mutateAsync({ date, content, mood }).then(() => {
      setSaved(true);
      setTimeout(() => setSaved(false), 2000);
    });
  };

  // Autosave on mood change
  useEffect(() => {
    if (!editor || skipAutosave.current) return;
    triggerAutosave();
  }, [mood]);

  // Cleanup timer on unmount or date change
  useEffect(() => {
    return () => { if (autosaveTimer.current) clearTimeout(autosaveTimer.current); };
  }, [date]);

  const doUpload = useCallback(async (file: File) => {
    if (!editor) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const resp = await api.post<{ url: string }>("/journal/upload-image", fd, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      editor.chain().focus().setImage({ src: `${API_URL}${resp.data.url}` }).run();
    } catch { /* ignore */ }
  }, [editor]);

  function handleImageUpload() {
    if (!isPremium) { usePaywallStore.getState().show("screenshots"); return; }
    const input = document.createElement("input");
    input.type = "file";
    input.accept = "image/*";
    input.multiple = true;
    input.onchange = () => Array.from(input.files ?? []).forEach((f) => doUpload(f));
    input.click();
  }

  const skipAutosave = useRef(false);
  const prevDateRef = useRef(date);
  useEffect(() => {
    // Flush save for previous day before switching
    if (prevDateRef.current !== date && editor && autosaveTimer.current) {
      clearTimeout(autosaveTimer.current);
      autosaveTimer.current = null;
      const html = editor.getHTML();
      const content = html === "<p></p>" ? "" : html;
      upsert.mutate({ date: prevDateRef.current, content, mood });
    }
    prevDateRef.current = date;

    const note = notesByDate[date];
    setMood(note?.mood ?? undefined);
    setSaved(false);
    if (autosaveTimer.current) clearTimeout(autosaveTimer.current);
    if (editor) {
      skipAutosave.current = true;
      setTimeout(() => {
        editor.commands.setContent(note?.content ?? "");
        setTimeout(() => { skipAutosave.current = false; }, 50);
      }, 0);
    }
  }, [date, notes, editor]);

  async function handleSave() {
    if (!editor) return;
    const html = editor.getHTML();
    const content = html === "<p></p>" ? "" : html;
    await upsert.mutateAsync({ date, content, mood });
    setSaved(true);
    setTimeout(() => setSaved(false), 2000);
  }

  return (
    <div className="flex-1 flex flex-col gap-3 overflow-hidden min-h-0">
      {/* Header */}
      <div className="flex items-center justify-between flex-shrink-0">
        <div>
          <p className="text-sm font-semibold">
            {format(new Date(date + "T12:00:00"), "d MMMM yyyy, EEEE", { locale: lang === "ru" ? ru : enUS })}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {!isMentorView && (
          <Button
            onClick={handleSave}
            disabled={upsert.isPending}
            size="sm"
          >
            <Save size={12} />
            {saved ? t("journal.saved") : upsert.isPending ? "..." : t("journal.save")}
          </Button>
          )}
          {showClose && onClose && (
            <Button variant="ghost" size="icon-xs" onClick={onClose}>
              <X size={16} />
            </Button>
          )}
        </div>
      </div>

      {/* Mood */}
      {!isMentorView && (
      <div className="flex gap-1.5 flex-shrink-0">
        {MOOD_KEYS.map(({ val, emoji, key }) => (
          <button
            key={val}
            onClick={() => setMood((m) => (m === val ? undefined : val))}
            className={`flex-1 py-1.5 rounded-lg text-center transition-colors border ${
              mood === val ? "border-blue-500 bg-blue-900/30" : "border-border hover:border-muted-foreground bg-card"
            }`}
          >
            <div className="text-base">{emoji}</div>
            <div className="text-[10px] text-muted-foreground">{t(key)}</div>
          </button>
        ))}
      </div>
      )}

      {/* Day trades summary */}
      {(() => {
        const dayTrades = allTrades.filter((t) => {
          const td = t.open_time.slice(0, 10);
          const cd = t.close_time?.slice(0, 10);
          return td === date || cd === date;
        });
        if (!dayTrades.length) return null;
        const closed = dayTrades.filter((t) => t.profit_loss != null && t.close_time?.slice(0, 10) === date);
        const pnl = closed.reduce((s, t) => s + convert(t.profit_loss!, t.currency), 0);
        const wins = closed.filter((t) => t.profit_loss! > 0).length;
        const losses = closed.filter((t) => t.profit_loss! < 0).length;
        return (
          <div className="flex-shrink-0 flex items-center gap-3 text-xs bg-muted/50 rounded-lg px-3 py-1.5">
            <span className="text-muted-foreground">{dayTrades.length} {t("journal.trades")}</span>
            <span className="text-green-400">{wins}W</span>
            <span className="text-red-400">{losses}L</span>
            <span className={pnl >= 0 ? "text-green-400" : "text-red-400"}>
              {fmtCurrency(pnl)}
            </span>
          </div>
        );
      })()}

      {/* Editor */}
      <Card
        className={`flex-1 flex flex-col min-h-0 p-3 gap-0 relative transition-colors ${dragOver ? "ring-2 ring-primary/50 bg-primary/5" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          const files = Array.from(e.dataTransfer.files).filter((f) => f.type.startsWith("image/"));
          if (!files.length) return;
          if (!isPremium) { usePaywallStore.getState().show("screenshots"); return; }
          files.forEach((file) => doUpload(file));
        }}
      >
        {dragOver && (
          <div className="absolute inset-0 z-10 flex items-center justify-center rounded-xl bg-primary/10 border-2 border-dashed border-primary/40 pointer-events-none">
            <p className="text-sm text-primary font-medium">{t("journal.dropImages")}</p>
          </div>
        )}
        <Toolbar editor={editor} onImageUpload={handleImageUpload} />
        <div className="flex-1 overflow-y-auto min-h-0">
          <EditorContent editor={editor} />
        </div>
      </Card>
    </div>
  );
}

// ── Main page ──────────────────────────────────────────────────────────────────
// ── Resize divider ────────────────────────────────────────────────────────────
function ResizeDivider({ onResize }: { onResize: (delta: number) => void }) {
  const [dragging, setDragging] = useState(false);
  const startX = useRef(0);
  const onResizeRef = useRef(onResize);
  onResizeRef.current = onResize;

  const onMouseDown = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    setDragging(true);
    startX.current = e.clientX;
  }, []);

  useEffect(() => {
    if (!dragging) return;
    const onMove = (e: MouseEvent) => {
      const delta = e.clientX - startX.current;
      startX.current = e.clientX;
      onResizeRef.current(delta);
    };
    const onUp = () => setDragging(false);
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
  }, [dragging]);

  return (
    <div
      onMouseDown={onMouseDown}
      className={`w-3 flex-shrink-0 cursor-col-resize flex items-center justify-center group transition-colors ${
        dragging ? "" : ""
      }`}
    >
      <div className={`w-1 h-16 rounded-full transition-colors flex items-center justify-center ${
        dragging ? "bg-blue-500" : "bg-muted-foreground/30 group-hover:bg-blue-400"
      }`} />
    </div>
  );
}

export default function JournalPage() {
  const t = useT();
  const { symbol: currSym, format: fmtCurrency, convert } = useCurrency();
  const buyShort = t("trades.buyShort"), sellShort = t("trades.sellShort");
  const lang = useLangStore((s) => s.lang);
  const user = useAuthStore((s) => s.user);
  const isDemo = user?.username?.startsWith("demo");
  const demoDate = "2026-04-07";
  const [currentMonth, setCurrentMonth] = useState(() => isDemo ? new Date(demoDate + "T12:00:00") : new Date());
  const [selectedDate, setSelectedDate] = useState(() => isDemo ? demoDate : format(new Date(), "yyyy-MM-dd"));
  const [secondDate, setSecondDate] = useState<string | null>(null);
  const [splitRatio, setSplitRatio] = useState(50);
  const containerRef = useRef<HTMLDivElement>(null);
  const handleSplitResize = useCallback((delta: number) => {
    if (!containerRef.current) return;
    const totalW = containerRef.current.offsetWidth;
    const pctDelta = (delta / totalW) * 100;
    setSplitRatio((r) => Math.max(20, Math.min(80, r + pctDelta)));
  }, []);
  const [editTrade, setEditTrade] = useState<Trade | null>(null);
  const [showTradeModal, setShowTradeModal] = useState(false);
  const { data: accounts = [] } = useAccounts();
  const qc = useQueryClient();

  const month = format(currentMonth, "yyyy-MM");
  const { data: notes = [] } = useJournal(month);
  const { data: tradesData } = useTrades(undefined, undefined, 1, 1000, "open_time", "asc");

  // Auto-navigate to latest entry month if current month is empty (skip for demo)
  const { data: latestDate } = useLatestJournalDate();
  const didAutoNav = useRef(false);
  useEffect(() => {
    if (isDemo || didAutoNav.current || !latestDate) return;
    const todayMonth = format(new Date(), "yyyy-MM");
    const latestMonth = latestDate.slice(0, 7);
    if (todayMonth !== latestMonth) {
      didAutoNav.current = true;
      setCurrentMonth(new Date(latestDate + "T12:00:00"));
      setSelectedDate(latestDate);
    }
  }, [latestDate, isDemo]);
  const allTrades = tradesData?.items ?? [];

  const notesByDate = Object.fromEntries(notes.map((n) => [n.date, n]));

  function handleDayClick(dateStr: string, e: React.MouseEvent) {
    if (e.ctrlKey || e.metaKey) {
      // Ctrl/Cmd + click = open second pane
      if (dateStr !== selectedDate) {
        setSecondDate(dateStr);
      }
    } else {
      setSelectedDate(dateStr);
      // Don't close second pane on normal click
    }
  }

  const days = eachDayOfInterval({ start: startOfMonth(currentMonth), end: endOfMonth(currentMonth) });
  const firstDayOfWeek = (getDay(days[0]) + 6) % 7;

  return (
    <div className="p-3 sm:p-6 flex flex-col md:flex-row gap-4 md:gap-6 h-[calc(100dvh-56px)] md:h-[calc(100vh-0px)] overflow-y-auto md:overflow-hidden">
      {/* Left: calendar */}
      <div className="w-full md:w-72 flex-shrink-0 flex flex-col gap-3 md:gap-4 md:overflow-y-auto">
        <Card size="sm" className="p-0">
          <CardContent className="p-2 sm:p-4">
            <div className="flex items-center justify-between mb-1 sm:mb-4">
              <Button variant="ghost" size="icon-xs" onClick={() => setCurrentMonth((m) => subMonths(m, 1))}>
                <ChevronLeft size={16} />
              </Button>
              <span className="text-xs sm:text-sm font-medium capitalize">
                {format(currentMonth, "LLLL yyyy", { locale: lang === "ru" ? ru : enUS })}
              </span>
              <Button variant="ghost" size="icon-xs" onClick={() => setCurrentMonth((m) => addMonths(m, 1))}>
                <ChevronRight size={16} />
              </Button>
            </div>

            <div className="grid grid-cols-7 mb-0.5 sm:mb-1">
              {t("journal.weekDays").split(",").map((d) => (
                <div key={d} className="text-center text-[10px] sm:text-xs text-muted-foreground/50 py-0.5 sm:py-1">{d}</div>
              ))}
            </div>

            <div className="grid grid-cols-7 gap-0.5 sm:gap-1">
              {Array.from({ length: firstDayOfWeek }).map((_, i) => <div key={`empty-${i}`} />)}
              {days.map((day) => {
                const dateStr = format(day, "yyyy-MM-dd");
                const note = notesByDate[dateStr];
                const isSelected = dateStr === selectedDate;
                const isSecond = dateStr === secondDate;
                const isToday = dateStr === format(new Date(), "yyyy-MM-dd");
                const hasNote = !!note?.content && note.content !== "<p></p>";
                const hasMood = note?.mood != null;
                const moodEmoji = hasMood ? MOOD_KEYS.find((m) => m.val === note.mood)?.emoji : null;

                return (
                  <button
                    key={dateStr}
                    onClick={(e) => handleDayClick(dateStr, e)}
                    className={`relative sm:aspect-square rounded-md sm:rounded-lg flex flex-col items-center justify-center py-1 sm:py-0 text-[11px] sm:text-xs transition-colors ${
                      isSelected
                        ? "bg-blue-600 text-white"
                        : isSecond
                        ? "bg-purple-600 text-white"
                        : isToday
                        ? "bg-blue-900/40 text-blue-300 hover:bg-blue-900/60"
                        : "hover:bg-muted text-muted-foreground"
                    }`}
                  >
                    <span>{format(day, "d")}</span>
                    {moodEmoji && <span className="text-[8px] sm:text-[10px] leading-none">{moodEmoji}</span>}
                    {hasNote && !moodEmoji && (
                      <span className="absolute bottom-0 sm:bottom-0.5 left-1/2 -translate-x-1/2 w-1 h-1 bg-blue-400 rounded-full" />
                    )}
                  </button>
                );
              })}
            </div>

            {/* Split hint — desktop only */}
            <p className="hidden md:block text-[10px] text-muted-foreground/50 mt-3 text-center">
              {t("journal.ctrlHint")}
            </p>
          </CardContent>
        </Card>

        {/* Trades for selected days */}
        <div className="contents">
        {[...new Set([selectedDate, secondDate].filter(Boolean))].map((d) => {
          const dt = allTrades.filter((t) => {
            const td = t.open_time.slice(0, 10);
            const cd = t.close_time?.slice(0, 10);
            return td === d || cd === d;
          });
          if (!dt.length) return null;
          const pnl = dt.filter((t) => t.profit_loss != null).reduce((s, t) => s + convert(t.profit_loss!, t.currency), 0);
          return (
            <Card key={d} size="sm" className="p-0">
              <CardContent className="p-3 space-y-1.5">
                <div className="flex items-center justify-between">
                  <h4 className="text-[10px] text-muted-foreground uppercase tracking-wide">{d}</h4>
                  <span className={`text-xs font-medium ${pnl >= 0 ? "text-green-400" : "text-red-400"}`}>
                    {fmtCurrency(pnl)}
                  </span>
                </div>
                <div className="space-y-0.5">
                  {dt.map((t) => (
                    <Button
                      key={t.id}
                      variant="ghost"
                      size="sm"
                      onClick={() => { setEditTrade(t); setShowTradeModal(true); }}
                      className="w-full flex items-center justify-between text-xs text-muted-foreground hover:text-foreground px-1.5 py-1 h-auto"
                    >
                      <span>
                        <span className={`font-medium ${t.direction === "buy" ? "text-green-500" : "text-red-500"}`}>
                          {t.direction === "buy" ? buyShort : sellShort}
                        </span>
                        {" "}{t.symbol}
                      </span>
                      {t.profit_loss != null && (
                        <span className={t.profit_loss >= 0 ? "text-green-400" : "text-red-400"}>
                          {fmtCurrency(t.profit_loss, t.currency)}
                        </span>
                      )}
                    </Button>
                  ))}
                </div>
              </CardContent>
            </Card>
          );
        })}
        </div>
      </div>

      {/* Right: editor(s) */}
      <div ref={containerRef} className="flex-1 flex gap-0 overflow-hidden min-h-[300px] md:min-h-0">
        <div style={{ width: secondDate ? `${splitRatio}%` : "100%" }} className="flex min-w-0">
          <DayEditor
            key={selectedDate}
            date={selectedDate}
            notesByDate={notesByDate}
            notes={notes}
            allTrades={allTrades}
            showClose={false}
          />
        </div>
        {secondDate && (
          <>
            <div className="flex-shrink-0 flex items-center px-1">
              <ResizeDivider onResize={handleSplitResize} />
            </div>
            <div style={{ width: `${100 - splitRatio}%` }} className="flex min-w-0">
              <DayEditor
                key={secondDate}
                date={secondDate}
                notesByDate={notesByDate}
                notes={notes}
                allTrades={allTrades}
                showClose={true}
                onClose={() => { setSecondDate(null); setSplitRatio(50); }}
              />
            </div>
          </>
        )}
      </div>

      {showTradeModal && (
        <TradeModal
          trade={editTrade}
          accounts={accounts}
          onClose={() => { setShowTradeModal(false); setEditTrade(null); }}
          onSaved={() => { qc.invalidateQueries({ queryKey: ["trades"] }); }}
        />
      )}
    </div>
  );
}
