"use client";
import { useState } from "react";
import { Plus, Pencil, Trash2, X, Check } from "lucide-react";
import { useConfluences, useCreateConfluence, useUpdateConfluence, useDeleteConfluence } from "@/lib/queries";
import { Confluence } from "@/lib/types";
import { Card, CardContent, CardHeader, CardTitle, CardDescription, CardAction } from "@/components/ui/card";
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
              <Card key={c.id} size="sm">
                <CardContent className="flex items-center gap-3">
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
                </CardContent>
              </Card>
            )
          )}
        </div>
      )}
    </div>
  );
}
