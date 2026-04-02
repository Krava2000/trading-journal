"use client";
import { useState } from "react";
import { useRules, useCreateRule, useUpdateRule, useDeleteRule, useTrades } from "@/lib/queries";
import { Rule } from "@/lib/types";
import { Plus, Pencil, Trash2, X, Save, GripVertical } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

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
    <Card>
      <CardContent className="space-y-3">
        <Input
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Название правила..."
          autoFocus
        />
        <Input
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="Описание (необязательно)"
        />
        <div className="flex gap-2 flex-wrap">
          {COLORS.map((c) => (
            <button
              key={c}
              onClick={() => setColor(c)}
              className={`w-6 h-6 rounded-full transition-transform ${color === c ? "ring-2 ring-white ring-offset-1 ring-offset-background scale-110" : ""}`}
              style={{ background: c }}
            />
          ))}
        </div>
        <div className="flex gap-2 justify-end">
          <Button variant="ghost" size="sm" onClick={onCancel}>Отмена</Button>
          <Button
            size="sm"
            onClick={() => name.trim() && onSave({ name: name.trim(), description, color })}
            disabled={!name.trim()}
          >
            <Save size={13} /> Сохранить
          </Button>
        </div>
      </CardContent>
    </Card>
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
          <p className="text-sm text-muted-foreground">Настрой свои правила — они появятся в чеклисте при редактировании сделки</p>
        </div>
        {!adding && (
          <Button onClick={() => setAdding(true)}>
            <Plus size={16} /> Добавить правило
          </Button>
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
        <Card>
          <CardContent className="p-12 text-center">
            <p className="text-muted-foreground mb-4">Правил ещё нет</p>
            <p className="text-sm text-muted-foreground/60">
              Добавь свои правила входа и выхода из сделки.<br />
              Они будут показываться при каждом редактировании сделки как чеклист.
            </p>
            <Button
              onClick={() => setAdding(true)}
              className="mt-4 mx-auto"
            >
              <Plus size={16} /> Добавить первое правило
            </Button>
          </CardContent>
        </Card>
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
                <Card size="sm">
                  <CardContent className="flex items-center gap-3 py-0">
                    <GripVertical size={16} className="text-muted-foreground/40 flex-shrink-0" />
                    <div className="w-3 h-3 rounded-full flex-shrink-0" style={{ background: rule.color }} />
                    <div className="flex-1 min-w-0">
                      <p className="text-sm font-medium">{rule.name}</p>
                      {rule.description && <p className="text-xs text-muted-foreground truncate">{rule.description}</p>}
                    </div>
                    <div className="flex gap-1 opacity-0 group-hover/card:opacity-100 transition-opacity">
                      <Button
                        variant="ghost"
                        size="icon-xs"
                        onClick={() => setEditingId(rule.id)}
                      >
                        <Pencil size={13} />
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon-xs"
                        onClick={() => deleteRule.mutate(rule.id)}
                        className="hover:text-destructive"
                      >
                        <Trash2 size={13} />
                      </Button>
                    </div>
                  </CardContent>
                </Card>
              )}
            </div>
          ))}
        </div>
      )}

      {rules.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Как использовать</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-sm text-muted-foreground">
              При открытии любой сделки на редактирование ты увидишь раздел <span className="text-foreground">"Чеклист правил"</span> где сможешь отметить — соблюдал или нарушал каждое правило.
              В будущем здесь появится статистика: какой у тебя вин рейт когда соблюдаешь все правила vs когда нарушаешь.
            </p>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
