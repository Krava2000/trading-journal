"use client";
import { useState } from "react";
import { useRules, useCreateRule, useUpdateRule, useDeleteRule } from "@/lib/queries";
import { Rule } from "@/lib/types";
import { Plus, Pencil, Trash2, X, Save, GripVertical, BookOpen, Check } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useT } from "@/lib/useT";
import { useMentorStore } from "@/store/mentor";

const COLORS = [
  "#3b82f6", "#22c55e", "#ef4444", "#f59e0b", "#8b5cf6",
  "#06b6d4", "#ec4899", "#f97316", "#84cc16", "#6b7280",
];

const RULE_TEMPLATES = [
  { key: "rules.tpl.stopLoss", color: "#ef4444" },
  { key: "rules.tpl.riskLimit", color: "#f59e0b" },
  { key: "rules.tpl.confirmation", color: "#3b82f6" },
  { key: "rules.tpl.afterLosses", color: "#8b5cf6" },
  { key: "rules.tpl.noNews", color: "#f97316" },
  { key: "rules.tpl.noMoveStop", color: "#ef4444" },
  { key: "rules.tpl.trendOnly", color: "#22c55e" },
  { key: "rules.tpl.sessionOnly", color: "#06b6d4" },
  { key: "rules.tpl.noRevenge", color: "#ec4899" },
  { key: "rules.tpl.noAvgDown", color: "#f59e0b" },
  { key: "rules.tpl.rrMinimum", color: "#22c55e" },
  { key: "rules.tpl.planBeforeEntry", color: "#3b82f6" },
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
  const t = useT();
  const [name, setName] = useState(initial?.name ?? "");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [color, setColor] = useState(initial?.color ?? COLORS[0]);

  return (
    <Card>
      <CardContent className="space-y-3">
        <Input
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder={t("rules.ruleName")}
          autoFocus
        />
        <Input
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder={t("rules.ruleDesc")}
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
          <Button variant="ghost" size="sm" onClick={onCancel}>{t("rules.cancel")}</Button>
          <Button
            size="sm"
            onClick={() => name.trim() && onSave({ name: name.trim(), description, color })}
            disabled={!name.trim()}
          >
            <Save size={13} /> {t("rules.save")}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

export default function RulesPage() {
  const t = useT();
  const isMentorView = !!useMentorStore((s) => s.viewingStudentId);
  const { data: rules = [] } = useRules();
  const createRule = useCreateRule();
  const updateRule = useUpdateRule();
  const deleteRule = useDeleteRule();
  const [adding, setAdding] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [showTemplates, setShowTemplates] = useState(false);
  const [addedTemplates, setAddedTemplates] = useState<Set<string>>(new Set());

  // Win rate with rule followed vs broken — requires fetching all checks
  // For now show the rule list with management UI

  return (
    <div className="p-3 sm:p-6 space-y-4 sm:space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-bold">{t("rules.pageTitle")}</h2>
          <p className="text-sm text-muted-foreground">{t("rules.subtitle")}</p>
        </div>
        {!adding && !isMentorView && (
          <Button onClick={() => setAdding(true)}>
            <Plus size={16} /> {t("rules.addRule")}
          </Button>
        )}
      </div>

      {!isMentorView && (
        <div>
          <Button variant="outline" size="sm" onClick={() => setShowTemplates((v) => !v)}>
            <BookOpen size={14} /> {t("rules.templates")}
          </Button>
          {showTemplates && (
            <Card className="mt-3 p-4">
              <div className="mb-2">
                <h3 className="text-sm font-semibold">{t("rules.templatesTitle")}</h3>
                <p className="text-xs text-muted-foreground">{t("rules.templatesHint")}</p>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                {RULE_TEMPLATES.map((tpl) => {
                  const name = t(tpl.key);
                  const alreadyExists = rules.some((r) => r.name === name);
                  const justAdded = addedTemplates.has(tpl.key);
                  const disabled = alreadyExists || justAdded;
                  return (
                    <button
                      key={tpl.key}
                      disabled={disabled}
                      onClick={async () => {
                        await createRule.mutateAsync({ name, description: "", color: tpl.color, order_index: rules.length });
                        setAddedTemplates((p) => new Set(p).add(tpl.key));
                      }}
                      className={`flex items-center gap-2 px-3 py-2 rounded-lg text-sm text-left transition-colors ${disabled ? "opacity-40 cursor-default" : "hover:bg-muted cursor-pointer"}`}
                    >
                      <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: tpl.color }} />
                      <span className="flex-1">{name}</span>
                      {disabled && <Check size={14} className="text-green-400 shrink-0" />}
                    </button>
                  );
                })}
              </div>
            </Card>
          )}
        </div>
      )}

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
            <p className="text-muted-foreground mb-4">{t("rules.noRules")}</p>
            <p className="text-sm text-muted-foreground/60">
              {t("rules.noRulesHint1")}<br />
              {t("rules.noRulesHint2")}
            </p>
            {!isMentorView && (
            <Button
              onClick={() => setAdding(true)}
              className="mt-4 mx-auto"
            >
              <Plus size={16} /> {t("rules.addFirst")}
            </Button>
            )}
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
                    {!isMentorView && (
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
                    )}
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
            <CardTitle>{t("rules.howToUse")}</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-sm text-muted-foreground">
              {t("rules.howToUseText1")} <span className="text-foreground">{t("rules.howToUseChecklist")}</span> {t("rules.howToUseText2")}
            </p>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
