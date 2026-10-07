"use client";
import { useRef, useState } from "react";
import { Plus, Pencil, Trash2, X, Check, BookOpen, ChevronDown, ChevronRight, ChevronUp } from "lucide-react";
import { useConfluences, useCreateConfluence, useUpdateConfluence, useDeleteConfluence, useAddCheckItem, useUpdateCheckItem, useReorderCheckItems, useDeleteCheckItem } from "@/lib/queries";
import { Confluence, CheckItem } from "@/lib/types";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useT } from "@/lib/useT";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { useMentorStore } from "@/store/mentor";

const COLORS = [
  "#3B82F6", "#10B981", "#F59E0B", "#EF4444", "#8B5CF6",
  "#EC4899", "#06B6D4", "#F97316", "#84CC16", "#6B7280",
];

const SETUP_TEMPLATES = [
  { nameKey: "confluences.tpl.orderBlock", descKey: "confluences.tpl.orderBlockDesc", color: "#3B82F6" },
  { nameKey: "confluences.tpl.fvg", descKey: "confluences.tpl.fvgDesc", color: "#8B5CF6" },
  { nameKey: "confluences.tpl.bos", descKey: "confluences.tpl.bosDesc", color: "#10B981" },
  { nameKey: "confluences.tpl.keyLevel", descKey: "confluences.tpl.keyLevelDesc", color: "#F59E0B" },
  { nameKey: "confluences.tpl.fibo", descKey: "confluences.tpl.fiboDesc", color: "#EC4899" },
  { nameKey: "confluences.tpl.supplyDemand", descKey: "confluences.tpl.supplyDemandDesc", color: "#F97316" },
  { nameKey: "confluences.tpl.liquidity", descKey: "confluences.tpl.liquidityDesc", color: "#EF4444" },
  { nameKey: "confluences.tpl.trendline", descKey: "confluences.tpl.trendlineDesc", color: "#06B6D4" },
  { nameKey: "confluences.tpl.divergence", descKey: "confluences.tpl.divergenceDesc", color: "#84CC16" },
  { nameKey: "confluences.tpl.pinbar", descKey: "confluences.tpl.pinbarDesc", color: "#F59E0B" },
  { nameKey: "confluences.tpl.engulfing", descKey: "confluences.tpl.engulfingDesc", color: "#EF4444" },
  { nameKey: "confluences.tpl.choch", descKey: "confluences.tpl.chochDesc", color: "#8B5CF6" },
];

function ConfluenceForm({
  initial,
  onSave,
  onCancel,
}: {
  initial?: Partial<Confluence>;
  onSave: (data: { name: string; description: string; color: string }) => void;
  onCancel: () => void;
}) {
  const t = useT();
  const [name, setName] = useState(initial?.name ?? "");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [color, setColor] = useState(initial?.color ?? COLORS[0]);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    onSave({ name: name.trim(), description: description.trim(), color });
  }

  return (
    <Card>
      <CardContent>
        <form onSubmit={handleSubmit} className="space-y-3">
          <div>
            <Label className="text-xs text-muted-foreground mb-1">{t("confluences.nameLabel")}</Label>
            <Input
              autoFocus
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Fibonacci 61.8%, Key Level..."
              required
            />
          </div>
          <div>
            <Label className="text-xs text-muted-foreground mb-1">{t("confluences.descLabel")}</Label>
            <textarea
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder={t("confluences.descPlaceholder")}
              rows={3}
              className="w-full px-3 py-2 rounded-lg border border-border bg-card text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary resize-y"
            />
          </div>
          <div>
            <Label className="text-xs text-muted-foreground mb-1">{t("confluences.colorLabel")}</Label>
            <div className="flex gap-2 flex-wrap">
              {COLORS.map((c) => (
                <button
                  key={c}
                  type="button"
                  onClick={() => setColor(c)}
                  className="w-7 h-7 rounded-full border-2 transition-all"
                  style={{
                    backgroundColor: c,
                    borderColor: color === c ? "white" : "transparent",
                  }}
                />
              ))}
            </div>
          </div>
          <div className="flex gap-2 justify-end">
            <Button type="button" variant="ghost" onClick={onCancel}>
              {t("confluences.cancel")}
            </Button>
            <Button type="submit">
              <Check size={14} /> {t("confluences.save")}
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function ChecklistSection({ confluence, isMentorView }: { confluence: Confluence; isMentorView: boolean }) {
  const t = useT();
  const [expanded, setExpanded] = useState(false);
  const [newItem, setNewItem] = useState("");
  const [editingId, setEditingId] = useState<number | null>(null);
  const [draft, setDraft] = useState("");
  // Id of the item whose edit is still open. Enter/Esc close it directly; the
  // blur that may follow (or not, if the window has no focus) is then a no-op.
  const openEdit = useRef<number | null>(null);
  const addItem = useAddCheckItem();
  const updateItem = useUpdateCheckItem();
  const reorderItems = useReorderCheckItems();
  const deleteItem = useDeleteCheckItem();
  const items = confluence.check_items ?? [];

  function doAdd() {
    if (!newItem.trim()) return;
    addItem.mutate(
      { confluenceId: confluence.id, name: newItem.trim() },
      { onSuccess: () => setNewItem("") },
    );
  }

  function startEdit(item: CheckItem) {
    if (isMentorView) return;
    openEdit.current = item.id;
    setEditingId(item.id);
    setDraft(item.name);
  }

  // Empty or unchanged = cancel; editing never deletes an item.
  function finishEdit(item: CheckItem, save: boolean) {
    if (openEdit.current !== item.id) return;
    openEdit.current = null;
    setEditingId(null);
    const name = draft.trim();
    if (save && name && name !== item.name) {
      updateItem.mutate({ itemId: item.id, name });
    }
  }

  function move(index: number, delta: -1 | 1) {
    const target = index + delta;
    if (target < 0 || target >= items.length) return;
    const ids = items.map((i) => i.id);
    [ids[index], ids[target]] = [ids[target], ids[index]];
    reorderItems.mutate({ confluenceId: confluence.id, itemIds: ids });
  }

  const ctrl = "p-0.5 rounded opacity-60 hover:opacity-100 disabled:opacity-20 disabled:pointer-events-none transition-opacity";

  return (
    <div className="mt-2 pt-2 border-t border-border/50">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors"
      >
        {expanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
        {t("confluences.checklist")}
        {items.length > 0 && <span className="text-[10px] opacity-60">({items.length})</span>}
      </button>
      {expanded && (
        <div className="mt-1.5 space-y-1">
          {items.map((item: CheckItem, idx: number) => (
            <div key={item.id} className="flex items-center gap-2 text-xs text-muted-foreground">
              <span className="w-1 h-1 rounded-full bg-muted-foreground/40 flex-shrink-0" />
              {editingId === item.id ? (
                <input
                  autoFocus
                  value={draft}
                  maxLength={200}
                  onChange={(e) => setDraft(e.target.value)}
                  onBlur={() => finishEdit(item, true)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") { e.preventDefault(); finishEdit(item, true); }
                    else if (e.key === "Escape") { e.preventDefault(); finishEdit(item, false); }
                  }}
                  className="flex-1 min-w-0 text-xs text-foreground bg-transparent border-b border-primary py-0.5 px-0 focus:outline-none"
                />
              ) : (
                <span className="flex-1 truncate" onDoubleClick={() => startEdit(item)}>{item.name}</span>
              )}
              {!isMentorView && editingId !== item.id && (
                // Hover-revealed on desktop; always visible on touch (no hover below sm).
                <div className="flex items-center gap-0.5 flex-shrink-0 sm:opacity-0 sm:group-hover/card:opacity-100 sm:focus-within:opacity-100 transition-opacity">
                  <button type="button" onClick={() => move(idx, -1)} disabled={idx === 0}
                    aria-label={t("confluences.moveUp")} title={t("confluences.moveUp")} className={`${ctrl} hover:text-foreground`}>
                    <ChevronUp size={12} />
                  </button>
                  <button type="button" onClick={() => move(idx, 1)} disabled={idx === items.length - 1}
                    aria-label={t("confluences.moveDown")} title={t("confluences.moveDown")} className={`${ctrl} hover:text-foreground`}>
                    <ChevronDown size={12} />
                  </button>
                  <button type="button" onClick={() => startEdit(item)}
                    aria-label={t("confluences.editItem")} title={t("confluences.editItem")} className={`${ctrl} hover:text-foreground`}>
                    <Pencil size={11} />
                  </button>
                  <button type="button" onClick={() => deleteItem.mutate(item.id)}
                    aria-label={t("confluences.deleteItem")} title={t("confluences.deleteItem")} className={`${ctrl} hover:text-destructive`}>
                    <X size={12} />
                  </button>
                </div>
              )}
            </div>
          ))}
          {!isMentorView && (
            <div className="flex items-center gap-1.5 mt-1">
              <input
                value={newItem}
                onChange={(e) => setNewItem(e.target.value)}
                placeholder={t("confluences.addCheckItem")}
                maxLength={200}
                className="flex-1 text-xs bg-transparent border-b border-border/50 py-0.5 px-0 focus:outline-none focus:border-primary placeholder:text-muted-foreground/50"
                onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); doAdd(); } }}
              />
              {newItem.trim() && (
                <button type="button" onClick={() => doAdd()} className="text-primary hover:text-primary/80">
                  <Plus size={12} />
                </button>
              )}
            </div>
          )}
          {items.length === 0 && !isMentorView && (
            <p className="text-[10px] text-muted-foreground/50">{t("confluences.checklistHint")}</p>
          )}
        </div>
      )}
    </div>
  );
}

export default function ConfluencesPage() {
  const t = useT();
  const confirm = useConfirm();
  const isMentorView = !!useMentorStore((s) => s.viewingStudentId);
  const { data: confluences = [] } = useConfluences();
  const createMutation = useCreateConfluence();
  const updateMutation = useUpdateConfluence();
  const deleteMutation = useDeleteConfluence();

  const [showAdd, setShowAdd] = useState(false);
  const [editId, setEditId] = useState<number | null>(null);
  const [showTemplates, setShowTemplates] = useState(false);
  const [addedTemplates, setAddedTemplates] = useState<Set<string>>(new Set());

  function handleCreate(data: { name: string; description: string; color: string }) {
    createMutation.mutate(data, { onSuccess: () => setShowAdd(false) });
  }

  function handleUpdate(id: number, data: { name: string; description: string; color: string }) {
    updateMutation.mutate({ id, data }, { onSuccess: () => setEditId(null) });
  }

  async function handleDelete(id: number) {
    const ok = await confirm({ description: t("confluences.confirmDelete"), variant: "destructive" });
    if (!ok) return;
    deleteMutation.mutate(id);
  }

  return (
    <div className="p-3 sm:p-6 max-w-2xl">
      <div className="flex items-center justify-between mb-6">
        <div>
          <h2 className="text-xl font-bold">{t("confluences.title")}</h2>
          <p className="text-sm text-muted-foreground">{t("confluences.subtitle")}</p>
        </div>
        {!showAdd && !isMentorView && (
          <Button onClick={() => setShowAdd(true)}>
            <Plus size={16} /> {t("confluences.add")}
          </Button>
        )}
      </div>

      {!isMentorView && (
        <div className="mb-4">
          <Button variant="outline" size="sm" onClick={() => setShowTemplates((v) => !v)}>
            <BookOpen size={14} /> {t("confluences.templates")}
          </Button>
          {showTemplates && (
            <Card className="mt-3 p-4">
              <div className="mb-2">
                <h3 className="text-sm font-semibold">{t("confluences.templatesTitle")}</h3>
                <p className="text-xs text-muted-foreground">{t("confluences.templatesHint")}</p>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                {SETUP_TEMPLATES.map((tpl) => {
                  const name = t(tpl.nameKey);
                  const desc = t(tpl.descKey);
                  const alreadyExists = confluences.some((c) => c.name === name);
                  const justAdded = addedTemplates.has(tpl.nameKey);
                  const disabled = alreadyExists || justAdded;
                  return (
                    <button
                      key={tpl.nameKey}
                      disabled={disabled}
                      onClick={() => {
                        createMutation.mutate({ name, description: desc, color: tpl.color }, {
                          onSuccess: () => setAddedTemplates((p) => new Set(p).add(tpl.nameKey)),
                        });
                      }}
                      className={`flex items-start gap-2 px-3 py-2 rounded-lg text-left transition-colors ${disabled ? "opacity-40 cursor-default" : "hover:bg-muted cursor-pointer"}`}
                    >
                      <span className="w-2.5 h-2.5 rounded-full shrink-0 mt-1" style={{ background: tpl.color }} />
                      <div className="flex-1 min-w-0">
                        <span className="text-sm font-medium">{name}</span>
                        <p className="text-xs text-muted-foreground line-clamp-2">{desc}</p>
                      </div>
                      {disabled && <Check size={14} className="text-green-400 shrink-0 mt-1" />}
                    </button>
                  );
                })}
              </div>
            </Card>
          )}
        </div>
      )}

      {showAdd && (
        <div className="mb-4">
          <ConfluenceForm onSave={handleCreate} onCancel={() => setShowAdd(false)} />
        </div>
      )}

      {confluences.length === 0 && !showAdd ? (
        <div className="text-center py-16 text-muted-foreground">
          <p>{t("confluences.empty")}</p>
          <p className="text-sm mt-1">{t("confluences.emptyHint")}</p>
        </div>
      ) : (
        <div className="space-y-2">
          {confluences.map((c) =>
            editId === c.id ? (
              <ConfluenceForm
                key={c.id}
                initial={c}
                onSave={(data) => handleUpdate(c.id, data)}
                onCancel={() => setEditId(null)}
              />
            ) : (
              <Card key={c.id} size="sm" className="group/card">
                <CardContent>
                  <div className="flex items-center gap-3">
                    <div className="w-3 h-3 rounded-full flex-shrink-0" style={{ backgroundColor: c.color }} />
                    <div className="flex-1 min-w-0">
                      <p className="text-sm font-medium">{c.name}</p>
                      {c.description && <p className="text-xs text-muted-foreground whitespace-pre-line">{c.description}</p>}
                    </div>
                    {!isMentorView && (
                    <div className="flex gap-1">
                      <Button
                        variant="ghost"
                        size="icon-xs"
                        onClick={() => setEditId(c.id)}
                      >
                        <Pencil size={14} />
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon-xs"
                        onClick={() => handleDelete(c.id)}
                        className="hover:text-destructive"
                      >
                        <Trash2 size={14} />
                      </Button>
                    </div>
                    )}
                  </div>
                  <ChecklistSection confluence={c} isMentorView={isMentorView} />
                </CardContent>
              </Card>
            )
          )}
        </div>
      )}

      {confluences.length > 0 && (
        <Card className="mt-4">
          <CardHeader>
            <CardTitle>{t("confluences.howToUse")}</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-sm text-muted-foreground">{t("confluences.howToUseText")}</p>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
