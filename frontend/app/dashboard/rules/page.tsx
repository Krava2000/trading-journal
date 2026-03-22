"use client";
import { useState } from "react";
import { useRules, useCreateRule, useUpdateRule, useDeleteRule, useTrades } from "@/lib/queries";
import { Rule } from "@/lib/types";
import { Plus, Pencil, Trash2, X, Save, GripVertical } from "lucide-react";

const COLORS = [
  "#3b82f6", "#22c55e", "#ef4444", "#f59e0b", "#8b5cf6",
  "#06b6d4", "#ec4899", "#f97316", "#84cc16", "#6b7280",
];

function RuleForm({
  initial,
  onSave,
  onCancel,
}: {
  initial?: Partial<Rule>;
  onSave: (data: { name: string; description: string; color: string }) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(initial?.name ?? "");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [color, setColor] = useState(initial?.color ?? COLORS[0]);

  return (
    <div className="bg-gray-800 border border-gray-700 rounded-xl p-4 space-y-3">
      <input
        value={name}
        onChange={(e) => setName(e.target.value)}
        placeholder="Название правила..."
        className="w-full bg-gray-700 border border-gray-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
        autoFocus
      />
      <input
        value={description}
        onChange={(e) => setDescription(e.target.value)}
        placeholder="Описание (необязательно)"
        className="w-full bg-gray-700 border border-gray-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
      />
      <div className="flex gap-2 flex-wrap">
        {COLORS.map((c) => (
          <button
            key={c}
            onClick={() => setColor(c)}
            className={`w-6 h-6 rounded-full transition-transform ${color === c ? "ring-2 ring-white ring-offset-1 ring-offset-gray-800 scale-110" : ""}`}
            style={{ background: c }}
          />
        ))}
      </div>
      <div className="flex gap-2 justify-end">
        <button onClick={onCancel} className="px-3 py-1.5 text-sm text-gray-400 hover:text-white">Отмена</button>
        <button
          onClick={() => name.trim() && onSave({ name: name.trim(), description, color })}
          disabled={!name.trim()}
          className="flex items-center gap-1.5 px-3 py-1.5 bg-blue-600 hover:bg-blue-700 disabled:opacity-50 rounded-lg text-sm transition-colors"
        >
          <Save size={13} /> Сохранить
        </button>
      </div>
    </div>
  );
}

export default function RulesPage() {
  const { data: rules = [] } = useRules();
  const createRule = useCreateRule();
  const updateRule = useUpdateRule();
  const deleteRule = useDeleteRule();
  const { data: tradesData } = useTrades(undefined, undefined, 1, 5000, "open_time", "desc", undefined, true);
  const trades = tradesData?.items ?? [];

  const [adding, setAdding] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);

  // Compute stats per rule from trades
  const ruleStats = rules.map((rule) => {
    // We'd need rule_checks data per trade — for now show basic info
    // In a full implementation we'd fetch /rules/checks for all trades
    return { rule, followed: 0, broken: 0 };
  });

  // Win rate with rule followed vs broken — requires fetching all checks
  // For now show the rule list with management UI

  return (
    <div className="p-6 space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-bold">Правила торговли</h2>
          <p className="text-sm text-gray-400">Настрой свои правила — они появятся в чеклисте при редактировании сделки</p>
        </div>
        {!adding && (
          <button
            onClick={() => setAdding(true)}
            className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 rounded-lg text-sm font-medium transition-colors"
          >
            <Plus size={16} /> Добавить правило
          </button>
        )}
      </div>

      {adding && (
        <RuleForm
          onSave={async (data) => {
            await createRule.mutateAsync({ ...data, order_index: rules.length });
            setAdding(false);
          }}
          onCancel={() => setAdding(false)}
        />
      )}

      {rules.length === 0 && !adding ? (
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-12 text-center">
          <p className="text-gray-500 mb-4">Правил ещё нет</p>
          <p className="text-sm text-gray-600">
            Добавь свои правила входа и выхода из сделки.<br />
            Они будут показываться при каждом редактировании сделки как чеклист.
          </p>
          <button
            onClick={() => setAdding(true)}
            className="mt-4 flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 rounded-lg text-sm font-medium mx-auto transition-colors"
          >
            <Plus size={16} /> Добавить первое правило
          </button>
        </div>
      ) : (
        <div className="space-y-2">
          {rules.map((rule, idx) => (
            <div key={rule.id}>
              {editingId === rule.id ? (
                <RuleForm
                  initial={rule}
                  onSave={async (data) => {
                    await updateRule.mutateAsync({ id: rule.id, data });
                    setEditingId(null);
                  }}
                  onCancel={() => setEditingId(null)}
                />
              ) : (
                <div className="bg-gray-900 border border-gray-800 rounded-xl px-4 py-3 flex items-center gap-3 group">
                  <GripVertical size={16} className="text-gray-700 flex-shrink-0" />
                  <div className="w-3 h-3 rounded-full flex-shrink-0" style={{ background: rule.color }} />
                  <div className="flex-1 min-w-0">
                    <p className="text-sm font-medium">{rule.name}</p>
                    {rule.description && <p className="text-xs text-gray-500 truncate">{rule.description}</p>}
                  </div>
                  <div className="flex gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                    <button
                      onClick={() => setEditingId(rule.id)}
                      className="p-1.5 text-gray-400 hover:text-white hover:bg-gray-700 rounded"
                    ><Pencil size={13} /></button>
                    <button
                      onClick={() => deleteRule.mutate(rule.id)}
                      className="p-1.5 text-gray-400 hover:text-red-400 hover:bg-gray-700 rounded"
                    ><Trash2 size={13} /></button>
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {rules.length > 0 && (
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
          <h3 className="font-semibold mb-2">Как использовать</h3>
          <p className="text-sm text-gray-400">
            При открытии любой сделки на редактирование ты увидишь раздел <span className="text-white">"Чеклист правил"</span> где сможешь отметить — соблюдал или нарушал каждое правило.
            В будущем здесь появится статистика: какой у тебя вин рейт когда соблюдаешь все правила vs когда нарушаешь.
          </p>
        </div>
      )}
    </div>
  );
}
