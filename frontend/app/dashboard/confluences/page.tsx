"use client";
import { useState } from "react";
import { Plus, Pencil, Trash2, X, Check } from "lucide-react";
import { useConfluences, useCreateConfluence, useUpdateConfluence, useDeleteConfluence } from "@/lib/queries";
import { Confluence } from "@/lib/types";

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
  const [name, setName] = useState(initial?.name ?? "");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [color, setColor] = useState(initial?.color ?? COLORS[0]);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    onSave({ name: name.trim(), description: description.trim(), color });
  }

  return (
    <form onSubmit={handleSubmit} className="bg-gray-800 border border-gray-700 rounded-xl p-4 space-y-3">
      <div>
        <label className="block text-xs text-gray-400 mb-1">Название *</label>
        <input
          autoFocus
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Fibonacci 61.8%, Key Level..."
          className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
          required
        />
      </div>
      <div>
        <label className="block text-xs text-gray-400 mb-1">Описание</label>
        <input
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="Необязательное описание..."
          className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
        />
      </div>
      <div>
        <label className="block text-xs text-gray-400 mb-1">Цвет</label>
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
        <button type="button" onClick={onCancel} className="px-3 py-1.5 text-sm text-gray-400 hover:text-white transition-colors">
          Отмена
        </button>
        <button type="submit" className="flex items-center gap-1.5 px-3 py-1.5 bg-blue-600 hover:bg-blue-700 rounded-lg text-sm font-medium transition-colors">
          <Check size={14} /> Сохранить
        </button>
      </div>
    </form>
  );
}

export default function ConfluencesPage() {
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

  function handleDelete(id: number) {
    if (!confirm("Удалить конфлюэнс?")) return;
    deleteMutation.mutate(id);
  }

  return (
    <div className="p-6 max-w-2xl">
      <div className="flex items-center justify-between mb-6">
        <div>
          <h2 className="text-xl font-bold">Конфлюэнсы</h2>
          <p className="text-sm text-gray-400">Создайте свои конфлюэнсы для разметки сделок</p>
        </div>
        {!showAdd && (
          <button
            onClick={() => setShowAdd(true)}
            className="flex items-center gap-2 bg-blue-600 hover:bg-blue-700 px-4 py-2 rounded-lg text-sm font-medium transition-colors"
          >
            <Plus size={16} /> Добавить
          </button>
        )}
      </div>

      {showAdd && (
        <div className="mb-4">
          <ConfluenceForm onSave={handleCreate} onCancel={() => setShowAdd(false)} />
        </div>
      )}

      {confluences.length === 0 && !showAdd ? (
        <div className="text-center py-16 text-gray-500">
          <p>Конфлюэнсов пока нет.</p>
          <p className="text-sm mt-1">Добавьте первый — например, "Fibonacci 61.8%" или "Key Level".</p>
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
              <div
                key={c.id}
                className="flex items-center gap-3 bg-gray-900 border border-gray-800 rounded-xl px-4 py-3"
              >
                <div className="w-3 h-3 rounded-full flex-shrink-0" style={{ backgroundColor: c.color }} />
                <div className="flex-1 min-w-0">
                  <p className="text-sm font-medium">{c.name}</p>
                  {c.description && <p className="text-xs text-gray-500 truncate">{c.description}</p>}
                </div>
                <div className="flex gap-1">
                  <button
                    onClick={() => setEditId(c.id)}
                    className="p-1.5 text-gray-500 hover:text-white rounded-lg hover:bg-gray-800 transition-colors"
                  >
                    <Pencil size={14} />
                  </button>
                  <button
                    onClick={() => handleDelete(c.id)}
                    className="p-1.5 text-gray-500 hover:text-red-400 rounded-lg hover:bg-gray-800 transition-colors"
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              </div>
            )
          )}
        </div>
      )}
    </div>
  );
}
