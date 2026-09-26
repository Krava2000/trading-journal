"use client";
import { useState, useEffect, useCallback, useRef } from "react";
import { useJournal, useUpsertNote, useSearchJournal, useTrades, useMySubscription, useLatestJournalDate, useJournalTags, useJournalTemplates, useCreateTemplate, useUpdateTemplate, useDeleteTemplate } from "@/lib/queries";
import { format, startOfMonth, endOfMonth, eachDayOfInterval, getDay, addMonths, subMonths } from "date-fns";
import { ru, enUS } from "date-fns/locale";
import { ChevronLeft, ChevronRight, ChevronDown, Save, Bold, Italic, Underline as UnderlineIcon, List, ListOrdered, Image as ImageIcon, Heading1, Heading2, Undo, Redo, Strikethrough, X, FileText, Pencil, ImagePlus, Plus, Trash2, Search } from "lucide-react";
import { useT } from "@/lib/useT";
import { useLangStore } from "@/store/lang";
import { useEditor, EditorContent, type Editor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import Placeholder from "@tiptap/extension-placeholder";
import UnderlineExt from "@tiptap/extension-underline";
import ResizableImage from "@/components/ResizableImage";
import { useIsMobile } from "@/hooks/useIsMobile";
import api from "@/lib/api";
import { useAuthStore, isDemoUser } from "@/store/auth";
import { Trade, Account, DailyNote } from "@/lib/types";
import { tradePnL } from "@/lib/pnl";
import TradeModal from "@/components/TradeModal";
import { useAccounts } from "@/lib/queries";
import { useQueryClient } from "@tanstack/react-query";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";
import { useCurrency } from "@/lib/useCurrency";
import { PnLBadge } from "@/components/PnLBadge";
import { useMentorStore } from "@/store/mentor";
import { usePaywallStore } from "@/store/paywall";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "@/components/ui/dialog";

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
    `p-2 rounded transition-colors shrink-0 ${active ? "bg-blue-600 text-white" : "text-muted-foreground hover:bg-muted hover:text-foreground"}`;

  return (
    <div className="flex items-center gap-0.5 overflow-x-auto no-scrollbar border-b border-border pb-2 mb-2 shrink-0">
      <button type="button" onClick={() => editor.chain().focus().toggleHeading({ level: 1 }).run()} className={btn(editor.isActive("heading", { level: 1 }))}><Heading1 size={16} /></button>
      <button type="button" onClick={() => editor.chain().focus().toggleHeading({ level: 2 }).run()} className={btn(editor.isActive("heading", { level: 2 }))}><Heading2 size={16} /></button>
      <Separator orientation="vertical" className="h-4 mx-0.5 shrink-0" />
      <button type="button" onClick={() => editor.chain().focus().toggleBold().run()} className={btn(editor.isActive("bold"))}><Bold size={16} /></button>
      <button type="button" onClick={() => editor.chain().focus().toggleItalic().run()} className={btn(editor.isActive("italic"))}><Italic size={16} /></button>
      <button type="button" onClick={() => editor.chain().focus().toggleUnderline().run()} className={btn(editor.isActive("underline"))}><UnderlineIcon size={16} /></button>
      <button type="button" onClick={() => editor.chain().focus().toggleStrike().run()} className={btn(editor.isActive("strike"))}><Strikethrough size={16} /></button>
      <Separator orientation="vertical" className="h-4 mx-0.5 shrink-0" />
      <button type="button" onClick={() => editor.chain().focus().toggleBulletList().run()} className={btn(editor.isActive("bulletList"))}><List size={16} /></button>
      <button type="button" onClick={() => editor.chain().focus().toggleOrderedList().run()} className={btn(editor.isActive("orderedList"))}><ListOrdered size={16} /></button>
      <Separator orientation="vertical" className="h-4 mx-0.5 shrink-0" />
      {showImageBtn && <button type="button" onClick={onImageUpload} className={btn(false)} title="Insert photo"><ImageIcon size={16} /></button>}
      <Separator orientation="vertical" className="h-4 mx-0.5 shrink-0" />
      <button type="button" onClick={() => editor.chain().focus().undo().run()} disabled={!editor.can().undo()} className={`${btn(false)} disabled:opacity-30`}><Undo size={16} /></button>
      <button type="button" onClick={() => editor.chain().focus().redo().run()} disabled={!editor.can().redo()} className={`${btn(false)} disabled:opacity-30`}><Redo size={16} /></button>
    </div>
  );
}

// ── Journal template ──────────────────────────────────────────────────────────
function getJournalTemplate(lang: string): string {
  if (lang === "ru") {
    return `<h2>Перед торговлей</h2>
<ul>
<li>Какие инструменты буду смотреть сегодня?</li>
<li>Ключевые уровни и зоны:</li>
<li>Как я себя чувствую? Готов ли торговать?</li>
</ul>
<h2>Торговая сессия</h2>
<ul>
<li>Какие сделки открыл и почему?</li>
<li>Вход был спокойным или импульсивным?</li>
<li>Соблюдал ли правила?</li>
</ul>
<h2>Итоги дня</h2>
<ul>
<li>Что сделал хорошо:</li>
<li>Что сделал плохо:</li>
<li>Один урок на завтра:</li>
</ul>`;
  }
  return `<h2>Before trading</h2>
<ul>
<li>Which instruments will I watch today?</li>
<li>Key levels and zones:</li>
<li>How am I feeling? Am I ready to trade?</li>
</ul>
<h2>Trading session</h2>
<ul>
<li>What trades did I take and why?</li>
<li>Was the entry calm or impulsive?</li>
<li>Did I follow my rules?</li>
</ul>
<h2>End of day</h2>
<ul>
<li>What I did well:</li>
<li>What I did poorly:</li>
<li>One lesson for tomorrow:</li>
</ul>`;
}

// ── Template Manager Modal (API-backed, per-user) ───────────────────────────
function TemplateManagerModal({
  open, onClose, lang, onInsert,
}: {
  open: boolean; onClose: () => void; lang: string; onInsert?: (html: string) => void;
}) {
  const t = useT();
  const { data: templates = [] } = useJournalTemplates();
  const createMut = useCreateTemplate();
  const updateMut = useUpdateTemplate();
  const deleteMut = useDeleteTemplate();
  const [editingId, setEditingId] = useState<number | "new" | null>(null);
  const [editName, setEditName] = useState("");
  const [saved, setSaved] = useState(false);

  const templateEditor = useEditor({
    immediatelyRender: false,
    extensions: [StarterKit, UnderlineExt, Placeholder.configure({ placeholder: "..." })],
    content: "",
    editorProps: {
      attributes: {
        class: "prose prose-invert prose-sm max-w-none focus:outline-none min-h-[200px] text-gray-200 px-3 py-2",
      },
    },
  });

  // Reset the edit form each time the modal opens ("adjust state during
  // render" — avoids the effect-driven double render).
  const [prevOpen, setPrevOpen] = useState(open);
  if (prevOpen !== open) {
    setPrevOpen(open);
    if (open) { setEditingId(null); setSaved(false); }
  }

  function startEdit(tpl: { id: number; name: string; content: string }) {
    setEditingId(tpl.id);
    setEditName(tpl.name);
    setSaved(false);
    if (templateEditor) templateEditor.commands.setContent(tpl.content);
  }

  function startNew() {
    setEditingId("new");
    setEditName("");
    setSaved(false);
    if (templateEditor) templateEditor.commands.setContent(getJournalTemplate(lang));
  }

  async function handleSave() {
    if (!templateEditor || !editingId) return;
    const html = templateEditor.getHTML();
    const content = html === "<p></p>" ? "" : html;
    const name = editName.trim() || t("journal.templateDefaultName");
    if (editingId === "new") {
      await createMut.mutateAsync({ name, content });
    } else {
      await updateMut.mutateAsync({ id: editingId, name, content });
    }
    setEditingId(null);
    setSaved(true);
    setTimeout(() => setSaved(false), 1500);
  }

  async function handleDelete(id: number) {
    await deleteMut.mutateAsync(id);
    if (editingId === id) setEditingId(null);
  }

  const isSaving = createMut.isPending || updateMut.isPending;

  return (
    <Dialog open={open} onOpenChange={(v) => { if (!v) onClose(); }}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("journal.templateManagerTitle")}</DialogTitle>
          <p className="text-xs text-muted-foreground">{t("journal.templateManagerDesc")}</p>
        </DialogHeader>

        {editingId != null ? (
          <>
            <input
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              placeholder={t("journal.templateNamePlaceholder")}
              className="w-full px-3 py-2 rounded-lg border border-border bg-card text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
              autoFocus
            />
            <div className="rounded-lg border border-border bg-card overflow-y-auto max-h-[40vh]">
              <EditorContent editor={templateEditor} />
            </div>
            <DialogFooter>
              <Button variant="ghost" size="sm" onClick={() => setEditingId(null)} className="mr-auto">
                {t("journal.templateBack")}
              </Button>
              <Button size="sm" onClick={handleSave} disabled={!editName.trim() || isSaving}>
                <Save size={14} />
                {isSaving ? "..." : t("journal.templateSave")}
              </Button>
            </DialogFooter>
          </>
        ) : (
          <>
            <div className="space-y-1.5 max-h-[40vh] overflow-y-auto">
              {templates.length === 0 && (
                <p className="text-sm text-muted-foreground text-center py-4">{t("journal.templateEmpty")}</p>
              )}
              {templates.map((tpl) => (
                <div key={tpl.id} className="flex items-center gap-2 px-3 py-2.5 rounded-lg border border-border hover:bg-muted/50 group">
                  <FileText size={14} className="text-muted-foreground shrink-0" />
                  <span className="flex-1 text-sm truncate">{tpl.name}</span>
                  {onInsert && (
                    <Button variant="ghost" size="sm" onClick={() => { onInsert(tpl.content); onClose(); }} className="opacity-0 group-hover:opacity-100 text-xs h-7">
                      {t("journal.templateUse")}
                    </Button>
                  )}
                  <Button variant="ghost" size="icon-xs" onClick={() => startEdit(tpl)} className="opacity-0 group-hover:opacity-100">
                    <Pencil size={12} />
                  </Button>
                  <Button variant="ghost" size="icon-xs" onClick={() => handleDelete(tpl.id)} className="opacity-0 group-hover:opacity-100 text-red-400 hover:text-red-300">
                    <Trash2 size={12} />
                  </Button>
                </div>
              ))}
            </div>
            <DialogFooter>
              <Button variant="outline" size="sm" onClick={startNew} className="mr-auto">
                <Plus size={14} />
                {t("journal.templateNew")}
              </Button>
              {saved && <span className="text-xs text-green-400">{t("journal.saved")}</span>}
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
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
  const { symbol: currSym, format: fmtCurrency, convert, currency: displayCurrency } = useCurrency();
  const lang = useLangStore((s) => s.lang);
  const [mood, setMood] = useState<number | undefined>(undefined);
  const [saved, setSaved] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [dragOver, setDragOver] = useState(false);
  const [editorEmpty, setEditorEmpty] = useState(true);
  const [showTemplateManager, setShowTemplateManager] = useState(false);
  const [showMyTemplates, setShowMyTemplates] = useState(false);
  const myTemplatesRef = useRef<HTMLDivElement>(null);
  const upsert = useUpsertNote();
  const { data: _sub } = useMySubscription();
  const isPremium = (_sub?.plan || "free") !== "free";
  const user = useAuthStore((s) => s.user);
  const isDemo = isDemoUser(user);
  const { data: userTemplates = [] } = useJournalTemplates();
  const deleteTemplateMut = useDeleteTemplate();

  // These refs are declared before the editor/autosave closures that capture
  // them: a closure capturing a not-yet-declared ref makes the React compiler
  // treat it as a frozen value and reject later `.current` writes.
  const skipAutosave = useRef(false);
  const prevDateRef = useRef(date);
  const autosaveTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const autoSaveRef = useRef(() => {});

  // Debounced autosave — 2s after last change
  const triggerAutosave = useCallback(() => {
    if (autosaveTimer.current) clearTimeout(autosaveTimer.current);
    autosaveTimer.current = setTimeout(() => {
      autoSaveRef.current();
    }, 2000);
  }, []);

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
    onUpdate: ({ editor: e }) => {
      const html = e.getHTML();
      setEditorEmpty(!html || html === "<p></p>");
      if (skipAutosave.current) return;
      setSaved(false);
      setSaveError("");
      triggerAutosave();
    },
  });

  // Latest-ref pattern: the assignment lives in an effect because refs must
  // not be written during render. The autosave timer fires ≥2s later, long
  // after the effect has committed the fresh closure.
  useEffect(() => {
    autoSaveRef.current = () => {
      if (!editor || upsert.isPending) return;
      const html = editor.getHTML();
      const content = html === "<p></p>" ? "" : html;
      upsert.mutateAsync({ date, content, mood }).then(() => {
        setSaved(true);
        setSaveError("");
        setTimeout(() => setSaved(false), 2000);
      }).catch((e) => {
        const status = (e as { response?: { status?: number } })?.response?.status;
        setSaveError(status === 413 ? t("textBudget.exceeded") : t("modal.saveError"));
      });
    };
  });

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

  function insertTemplate(html?: string) {
    if (!editor) return;
    editor.commands.setContent(html || getJournalTemplate(lang));
    setEditorEmpty(false);
    setShowMyTemplates(false);
    setSaved(false);
    triggerAutosave();
  }

  // Close my-templates dropdown on outside click
  useEffect(() => {
    if (!showMyTemplates) return;
    function handleClick(e: MouseEvent) {
      if (myTemplatesRef.current && !myTemplatesRef.current.contains(e.target as Node)) {
        setShowMyTemplates(false);
      }
    }
    document.addEventListener("mousedown", handleClick);
    return () => document.removeEventListener("mousedown", handleClick);
  }, [showMyTemplates]);

  /* eslint-disable react-hooks/set-state-in-effect -- Seeding the new day's
     mood/saved/empty state is inseparable from this effect: the previous-day
     flush must read the PRE-switch `mood`, and the TipTap content swap is
     external-system work that must stay in an effect. */
  useEffect(() => {
    // Flush save for previous day before switching
    if (prevDateRef.current !== date && editor && autosaveTimer.current) {
      clearTimeout(autosaveTimer.current);
      autosaveTimer.current = null;
      const html = editor.getHTML();
      const content = html === "<p></p>" ? "" : html;
      // Flush the previous day's buffer. The editor has already switched, so
      // surface any failure (e.g. 413 over budget) instead of losing it silently.
      upsert.mutate({ date: prevDateRef.current, content, mood }, {
        onError: (e) => {
          const status = (e as { response?: { status?: number } })?.response?.status;
          setSaveError(status === 413 ? t("textBudget.exceeded") : t("modal.saveError"));
        },
      });
    }
    prevDateRef.current = date;

    const note = notesByDate[date];
    setMood(note?.mood ?? undefined);
    setSaved(false);
    if (autosaveTimer.current) clearTimeout(autosaveTimer.current);
    if (editor) {
      const c = note?.content ?? "";
      setEditorEmpty(!c || c === "<p></p>");
      // Only reset editor content if it actually differs (avoids cursor jump on autosave refetch)
      if (editor.getHTML() !== c) {
        skipAutosave.current = true;
        setTimeout(() => {
          editor.commands.setContent(c);
          setTimeout(() => { skipAutosave.current = false; }, 50);
        }, 0);
      }
    }
  }, [date, notes, editor]);
  /* eslint-enable react-hooks/set-state-in-effect */

  async function handleSave() {
    if (!editor) return;
    const html = editor.getHTML();
    const content = html === "<p></p>" ? "" : html;
    try {
      await upsert.mutateAsync({ date, content, mood });
      setSaved(true);
      setSaveError("");
      setTimeout(() => setSaved(false), 2000);
    } catch (e) {
      const status = (e as { response?: { status?: number } })?.response?.status;
      setSaveError(status === 413 ? t("textBudget.exceeded") : t("modal.saveError"));
    }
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
          {saveError && <span className="text-xs text-red-500">{saveError}</span>}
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

      {/* Tags */}
      {notesByDate[date]?.tags?.length > 0 && (
        <div className="flex gap-1 flex-wrap flex-shrink-0">
          {notesByDate[date].tags.map((tag: string) => (
            <span key={tag} className="text-[10px] px-1.5 py-0.5 rounded-full bg-primary/10 text-primary">
              #{tag}
            </span>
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
        const pnl = closed.reduce((s, t) => s + convert(tradePnL(t)!, t.currency), 0);
        const wins = closed.filter((t) => tradePnL(t)! > 0).length;
        const losses = closed.filter((t) => tradePnL(t)! < 0).length;
        return (
          <div className="flex-shrink-0 flex items-center gap-3 text-xs bg-muted/50 rounded-lg px-3 py-1.5">
            <span className="text-muted-foreground">{dayTrades.length} {t("journal.trades")}</span>
            <span className="text-green-400">{wins}W</span>
            <span className="text-red-400">{losses}L</span>
            <PnLBadge value={pnl} sourceCurrency={displayCurrency} />
          </div>
        );
      })()}

      {/* Templates — shown when editor is empty */}
      {editorEmpty && !isMentorView && (
        <div className="flex-shrink-0 flex gap-2">
          {/* Built-in template */}
          <button
            onClick={() => insertTemplate()}
            className="flex-1 flex items-center gap-3 px-4 py-3 rounded-lg border border-dashed border-primary/30 bg-primary/5 hover:bg-primary/10 hover:border-primary/50 transition-colors text-left"
          >
            <div className="flex items-center justify-center w-8 h-8 rounded-md bg-primary/10 text-primary shrink-0">
              <FileText size={16} />
            </div>
            <div className="flex-1">
              <p className="text-sm font-medium text-foreground">{t("journal.templateBtn")}</p>
              <p className="text-xs text-muted-foreground">{t("journal.templateHint")}</p>
            </div>
          </button>

          {/* My templates */}
          {!isDemo && (
            <div className="relative w-1/3 shrink-0" ref={myTemplatesRef}>
              <button
                onClick={() => setShowMyTemplates((v) => !v)}
                className="w-full h-full flex items-center justify-center gap-2 px-4 rounded-lg border border-dashed border-primary/30 bg-primary/5 hover:bg-primary/10 hover:border-primary/50 transition-colors"
              >
                <Pencil size={14} className="text-muted-foreground shrink-0" />
                <span className="text-sm font-medium text-foreground whitespace-nowrap">{t("journal.myTemplatesBtn")}</span>
                <ChevronDown size={14} className={`text-muted-foreground transition-transform ${showMyTemplates ? "rotate-180" : ""}`} />
              </button>

              {showMyTemplates && (
                <div className="absolute left-0 right-0 top-full mt-1 z-20 rounded-lg border border-border bg-popover shadow-lg overflow-hidden">
                  {userTemplates.length === 0 ? (
                    <div className="px-3 py-4 text-center">
                      <p className="text-sm text-muted-foreground">{t("journal.templateEmpty")}</p>
                    </div>
                  ) : (
                    userTemplates.map((tpl) => (
                      <div
                        key={tpl.id}
                        className="flex items-center border-b border-border last:border-b-0 hover:bg-muted/50 transition-colors"
                      >
                        <button
                          onClick={() => insertTemplate(tpl.content)}
                          className="flex-1 flex items-center gap-2.5 px-3 py-2.5 text-left"
                        >
                          <FileText size={14} className="text-muted-foreground shrink-0" />
                          <span className="text-sm">{tpl.name}</span>
                        </button>
                        <button
                          onClick={() => deleteTemplateMut.mutate(tpl.id)}
                          className="px-2.5 py-2.5 text-muted-foreground hover:text-red-400 transition-colors shrink-0"
                        >
                          <Trash2 size={13} />
                        </button>
                      </div>
                    ))
                  )}
                  <button
                    onClick={() => { setShowMyTemplates(false); setShowTemplateManager(true); }}
                    className="w-full flex items-center justify-center gap-2 px-3 py-2.5 hover:bg-muted/50 transition-colors border-t border-border text-primary"
                  >
                    <Plus size={14} className="shrink-0" />
                    <span className="text-sm font-medium">{t("journal.templateNew")}</span>
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      )}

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
        {/* Give the typing area an explicit min height on mobile — the
            surrounding flex column squeezes it to zero otherwise, leaving
            nothing tappable below the toolbar. */}
        <div className="flex-1 overflow-y-auto min-h-[320px] md:min-h-0">
          <EditorContent editor={editor} />
        </div>
        {isPremium && !isMentorView && (
          <div className="flex items-center gap-1.5 pt-2 border-t border-border mt-1">
            <ImagePlus size={12} className="text-muted-foreground/50" />
            <p className="text-[11px] text-muted-foreground/50">{t("journal.screenshotHint")}</p>
          </div>
        )}
      </Card>

      {/* Template manager modal */}
      <TemplateManagerModal
        open={showTemplateManager}
        onClose={() => setShowTemplateManager(false)}
        lang={lang}
        onInsert={editorEmpty ? (html) => insertTemplate(html) : undefined}
      />
    </div>
  );
}

// ── Main page ──────────────────────────────────────────────────────────────────
// ── Resize divider ────────────────────────────────────────────────────────────
function ResizeDivider({ onResize }: { onResize: (delta: number) => void }) {
  const [dragging, setDragging] = useState(false);
  const startX = useRef(0);
  // Latest-ref pattern via effect: refs must not be written during render.
  const onResizeRef = useRef(onResize);
  useEffect(() => {
    onResizeRef.current = onResize;
  });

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
  const { symbol: currSym, format: fmtCurrency, convert, currency: displayCurrency } = useCurrency();
  const buyShort = t("trades.buyShort"), sellShort = t("trades.sellShort");
  const lang = useLangStore((s) => s.lang);
  const user = useAuthStore((s) => s.user);
  const isDemo = isDemoUser(user);
  const isMobile = useIsMobile();
  // Lazy state: Date.now() may not run in the render body (purity rule), and
  // pinning "2 days ago" at mount also stops it drifting across midnight.
  const [demoDate] = useState(() => {
    const d = new Date(Date.now() - 2 * 86400000);
    return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")}`;
  });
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

  const [searchQuery, setSearchQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedQuery(searchQuery), 300);
    return () => clearTimeout(timer);
  }, [searchQuery]);
  const { data: searchResults } = useSearchJournal(debouncedQuery);

  const month = format(currentMonth, "yyyy-MM");
  const { data: notes = [] } = useJournal(month);
  const { data: allTags = [] } = useJournalTags();
  const { data: tradesData } = useTrades({ pageSize: 1000, sortDir: "asc" });

  // Auto-navigate to latest entry month if current month is empty (skip for
  // demo). Runs as an "adjust state during render" step once the latest-date
  // query lands; todayMonth is pinned at mount (Date.now is impure in render).
  const { data: latestDate } = useLatestJournalDate();
  const [todayMonth] = useState(() => format(new Date(), "yyyy-MM"));
  const [didAutoNav, setDidAutoNav] = useState(false);
  if (!isDemo && !didAutoNav && latestDate) {
    const latestMonth = latestDate.slice(0, 7);
    if (todayMonth !== latestMonth) {
      setDidAutoNav(true);
      setCurrentMonth(new Date(latestDate + "T12:00:00"));
      setSelectedDate(latestDate);
    }
  }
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
  // Split compare view is desktop-only — a mobile viewport doesn't have room
  // for two panes side by side. secondDate itself is left alone so resizing
  // back up to desktop restores the pane.
  const splitActive = secondDate !== null && !isMobile;

  return (
    <div className="p-3 sm:p-6 flex flex-col md:flex-row gap-4 md:gap-6 h-[calc(100dvh-var(--app-top)-var(--app-bottom))] md:h-[calc(100vh-0px)] overflow-y-auto md:overflow-hidden">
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
                const isSecond = splitActive && dateStr === secondDate;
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

            {/* Search bar */}
            <div className="mt-3">
              <div className="relative">
                <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground" />
                <input
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder={t("journal.searchPlaceholder")}
                  className="w-full pl-8 pr-8 py-1.5 text-xs bg-background border border-input rounded-lg focus:outline-none focus:border-ring"
                />
                {searchQuery && (
                  <button onClick={() => setSearchQuery("")} className="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground">
                    <X size={12} />
                  </button>
                )}
              </div>
              {/* Tag chips */}
              {allTags.length > 0 && (
                <div className="flex gap-1 flex-wrap mt-2">
                  {allTags.map((tag) => (
                    <button
                      key={tag}
                      onClick={() => setSearchQuery(`#${tag}`)}
                      className={`text-[10px] px-1.5 py-0.5 rounded-full transition-colors ${
                        searchQuery === `#${tag}`
                          ? "bg-primary/20 text-primary"
                          : "bg-muted/50 text-muted-foreground hover:bg-primary/10 hover:text-primary"
                      }`}
                    >
                      #{tag}
                    </button>
                  ))}
                </div>
              )}
              {debouncedQuery && searchResults && (
                <div className="mt-2 space-y-1 max-h-[200px] overflow-y-auto">
                  {searchResults.length === 0 ? (
                    <p className="text-xs text-muted-foreground text-center py-3">{t("journal.noResults")}</p>
                  ) : (
                    searchResults.map((r) => (
                      <button
                        key={r.date}
                        onClick={() => {
                          setSelectedDate(r.date);
                          setCurrentMonth(new Date(r.date + "T12:00:00"));
                          setSearchQuery("");
                        }}
                        className="w-full text-left px-3 py-2 rounded-lg hover:bg-muted/50 transition-colors"
                      >
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-medium">{r.date}</span>
                          {r.tags.length > 0 && (
                            <div className="flex gap-1">
                              {r.tags.slice(0, 3).map((tag) => (
                                <span key={tag} className="text-[10px] px-1.5 py-0.5 rounded-full bg-primary/10 text-primary">
                                  #{tag}
                                </span>
                              ))}
                            </div>
                          )}
                        </div>
                        <p className="text-[11px] text-muted-foreground mt-0.5 line-clamp-2">{r.preview}</p>
                      </button>
                    ))
                  )}
                </div>
              )}
            </div>
          </CardContent>
        </Card>

        {/* Trades for selected days */}
        <div className="contents">
        {[...new Set([selectedDate, splitActive ? secondDate : null].filter(Boolean))].map((d) => {
          const dt = allTrades.filter((t) => {
            const td = t.open_time.slice(0, 10);
            const cd = t.close_time?.slice(0, 10);
            return td === d || cd === d;
          });
          if (!dt.length) return null;
          const pnl = dt.filter((t) => t.profit_loss != null).reduce((s, t) => s + convert(tradePnL(t)!, t.currency), 0);
          return (
            <Card key={d} size="sm" className="p-0">
              <CardContent className="p-3 space-y-1.5">
                <div className="flex items-center justify-between">
                  <h4 className="text-[10px] text-muted-foreground uppercase tracking-wide">{d}</h4>
                  <PnLBadge value={pnl} sourceCurrency={displayCurrency} className="text-xs font-medium" />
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
                        <PnLBadge value={tradePnL(t)} sourceCurrency={t.currency} />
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
      <div ref={containerRef} className="flex-1 flex gap-0 overflow-hidden min-h-[600px] md:min-h-0">
        <div style={{ width: splitActive ? `${splitRatio}%` : "100%" }} className="flex min-w-0">
          <DayEditor
            key={selectedDate}
            date={selectedDate}
            notesByDate={notesByDate}
            notes={notes}
            allTrades={allTrades}
            showClose={false}
          />
        </div>
        {splitActive && (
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
          key={editTrade?.id ?? "new"}
          trade={editTrade}
          accounts={accounts}
          onClose={() => { setShowTradeModal(false); setEditTrade(null); }}
          onSaved={() => { qc.invalidateQueries({ queryKey: ["trades"] }); }}
        />
      )}
    </div>
  );
}
