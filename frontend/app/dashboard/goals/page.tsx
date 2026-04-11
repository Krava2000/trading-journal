"use client";
import { useState } from "react";
import { useGoals, useCreateGoal, useDeleteGoal, useAccounts } from "@/lib/queries";
import { Goal } from "@/lib/types";
import { format } from "date-fns";
import { Plus, Trash2, Target, TrendingUp, BarChart2, Trophy } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useT } from "@/lib/useT";
import { useCurrency } from "@/lib/useCurrency";

const TARGET_TYPE_KEYS = [
  { value: "profit", labelKey: "goals.targetProfit", icon: TrendingUp, placeholderKey: "goals.egProfit" },
  { value: "winrate", labelKey: "goals.targetWinrate", icon: BarChart2, placeholderKey: "goals.egWinrate" },
  { value: "trades", labelKey: "goals.targetTrades", icon: Target, placeholderKey: "goals.egTrades" },
  { value: "rr", labelKey: "goals.targetRR", icon: Trophy, placeholderKey: "goals.egRR" },
];

const PERIOD_TYPE_KEYS = [
  { value: "monthly", labelKey: "goals.monthly" },
  { value: "weekly", labelKey: "goals.weekly" },
];

function currentMonthPeriod() {
  return format(new Date(), "yyyy-MM");
}

function currentWeekPeriod() {
  const now = new Date();
  const week = format(now, "ww");
  return `${now.getFullYear()}-W${week}`;
}

function formatPeriod(period: string, type: string) {
  if (type === "monthly") {
    const [year, month] = period.split("-");
    const d = new Date(Number(year), Number(month) - 1, 1);
    return format(d, "MMMM yyyy");
  }
  return period;
}

function progressColor(pct: number) {
  if (pct >= 100) return "bg-green-500";
  if (pct >= 60) return "bg-blue-500";
  if (pct >= 30) return "bg-yellow-500";
  return "bg-red-500";
}

function GoalCard({ goal, onDelete }: { goal: Goal; onDelete: () => void }) {
  const t = useT();
  const { symbol: currSym, convert } = useCurrency();
  const tt = TARGET_TYPE_KEYS.find((x) => x.value === goal.target_type);
  const pct = Math.min(goal.progress_pct, 100);
  const isComplete = goal.progress_pct >= 100;
  const isProfit = goal.target_type === "profit";
  const isWinrate = goal.target_type === "winrate";
  const isRR = goal.target_type === "rr";

  const formatVal = (v: number) => {
    if (isProfit) return `${currSym}${convert(v).toFixed(2)}`;
    if (isWinrate) return `${v.toFixed(1)}%`;
    if (isRR) return `${v.toFixed(2)}R`;
    return String(Math.round(v));
  };

  const formatTarget = (v: number) => {
    if (isProfit) return `${currSym}${convert(v).toFixed(0)}`;
    if (isWinrate) return `${v}%`;
    if (isRR) return `${v}R`;
    return String(v);
  };

  return (
    <Card className={isComplete ? "border-green-700/50" : ""}>
      <CardHeader>
        <div className="flex items-start justify-between gap-2">
          <div>
            <div className="flex items-center gap-2">
              {isComplete && <span className="text-green-400 text-sm">✓</span>}
              <CardTitle className="text-sm">{goal.title}</CardTitle>
            </div>
            <p className="text-xs text-muted-foreground mt-0.5">
              {formatPeriod(goal.period, goal.period_type)} · {tt ? t(tt.labelKey) : ""}
            </p>
          </div>
          <Button variant="ghost" size="icon-xs" onClick={onDelete} className="text-muted-foreground hover:text-destructive flex-shrink-0">
            <Trash2 size={14} />
          </Button>
        </div>
      </CardHeader>

      <CardContent className="space-y-4">
        <div>
          <div className="flex justify-between text-xs text-muted-foreground mb-1.5">
            <span>{formatVal(goal.current_value)}</span>
            <span className={isComplete ? "text-green-400" : ""}>{goal.progress_pct.toFixed(0)}%</span>
            <span>{formatTarget(goal.target_value)}</span>
          </div>
          <div className="h-2 bg-muted rounded-full overflow-hidden">
            <div
              className={`h-full rounded-full transition-all ${progressColor(pct)}`}
              style={{ width: `${pct}%` }}
            />
          </div>
        </div>

        {isComplete && (
          <p className="text-xs text-green-400 text-center">{t("goals.achieved")}</p>
        )}
      </CardContent>
    </Card>
  );
}

export default function GoalsPage() {
  const t = useT();
  const { data: goals = [] } = useGoals();
  const { data: accounts = [] } = useAccounts();
  const createGoal = useCreateGoal();
  const deleteGoal = useDeleteGoal();

  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState({
    title: "",
    period_type: "monthly",
    target_type: "profit",
    target_value: "",
    account_id: "",
  });

  function set(k: string, v: string) {
    setForm((f) => ({ ...f, [k]: v }));
  }

  const period = form.period_type === "monthly" ? currentMonthPeriod() : currentWeekPeriod();

  async function handleCreate() {
    if (!form.title || !form.target_value) return;
    await createGoal.mutateAsync({
      title: form.title,
      period,
      period_type: form.period_type,
      target_type: form.target_type,
      target_value: Number(form.target_value),
      account_id: form.account_id ? Number(form.account_id) : undefined,
    });
    setShowForm(false);
    setForm({ title: "", period_type: "monthly", target_type: "profit", target_value: "", account_id: "" });
  }

  // Group by period
  const byPeriod = goals.reduce<Record<string, Goal[]>>((acc, g) => {
    if (!acc[g.period]) acc[g.period] = [];
    acc[g.period].push(g);
    return acc;
  }, {});

  const currentPeriod = currentMonthPeriod();
  const periods = Object.keys(byPeriod).sort((a, b) => b.localeCompare(a));

  return (
    <div className="p-3 sm:p-6 space-y-4 sm:space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-bold">{t("goals.title")}</h2>
          <p className="text-sm text-muted-foreground">{t("goals.subtitle")}</p>
        </div>
        <Button onClick={() => setShowForm((v) => !v)}>
          <Plus size={16} /> {t("goals.newGoal")}
        </Button>
      </div>

      {/* Create form */}
      {showForm && (
        <Card>
          <CardHeader>
            <CardTitle className="text-sm">{t("goals.newGoal")}</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <Input
              value={form.title}
              onChange={(e) => set("title", e.target.value)}
              placeholder={t("goals.goalName")}
              autoFocus
            />

            <div className="grid grid-cols-2 gap-3">
              <div>
                <Label className="text-xs text-muted-foreground mb-1">{t("goals.period")}</Label>
                <div className="flex gap-2">
                  {PERIOD_TYPE_KEYS.map(({ value, labelKey }) => (
                    <Button
                      key={value}
                      variant={form.period_type === value ? "default" : "outline"}
                      size="lg"
                      className="flex-1"
                      onClick={() => set("period_type", value)}
                    >
                      {t(labelKey)}
                    </Button>
                  ))}
                </div>
              </div>
              <div>
                <Label className="text-xs text-muted-foreground mb-1">{t("goals.accountLabel")}</Label>
                <Select value={form.account_id || null} onValueChange={(v) => set("account_id", v === "all" ? "" : v ?? "")}>
                  <SelectTrigger className="w-full">
                    <SelectValue placeholder={t("goals.allAccounts")}>{(value: string) => { const a = accounts.find(x => String(x.id) === value); return a ? a.name : t("goals.allAccounts"); }}</SelectValue>
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all" label={t("goals.allAccounts")}>{t("goals.allAccounts")}</SelectItem>
                    {accounts.map((a) => <SelectItem key={a.id} value={String(a.id)} label={a.name}>{a.name}</SelectItem>)}
                  </SelectContent>
                </Select>
              </div>
            </div>

            <div>
              <Label className="text-xs text-muted-foreground mb-2">{t("goals.targetType")}</Label>
              <div className="grid grid-cols-2 gap-2">
                {TARGET_TYPE_KEYS.map(({ value, labelKey, icon: Icon }) => (
                  <Button
                    key={value}
                    variant={form.target_type === value ? "default" : "outline"}
                    className="justify-start gap-2"
                    onClick={() => set("target_type", value)}
                  >
                    <Icon size={14} />
                    {t(labelKey)}
                  </Button>
                ))}
              </div>
            </div>

            <div>
              <Label className="text-xs text-muted-foreground mb-1">
                {t("goals.targetLabel")} ({(() => { const tt = TARGET_TYPE_KEYS.find((x) => x.value === form.target_type); return tt ? t(tt.labelKey) : ""; })()})
              </Label>
              <Input
                type="number"
                step="any"
                value={form.target_value}
                onChange={(e) => set("target_value", e.target.value)}
                placeholder={(() => { const tt = TARGET_TYPE_KEYS.find((x) => x.value === form.target_type); return tt ? t(tt.placeholderKey) : ""; })()}
              />
            </div>

            <div className="flex gap-2 justify-end">
              <Button variant="ghost" onClick={() => setShowForm(false)}>{t("goals.cancel")}</Button>
              <Button
                onClick={handleCreate}
                disabled={!form.title || !form.target_value || createGoal.isPending}
              >
                {t("goals.create")}
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Goals list */}
      {goals.length === 0 ? (
        <Card>
          <CardContent className="p-12 text-center">
            <Target size={40} className="mx-auto text-muted-foreground/30 mb-3" />
            <p className="text-muted-foreground mb-2">{t("goals.noGoals")}</p>
            <p className="text-sm text-muted-foreground/60">{t("goals.noGoalsHint")}</p>
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-6">
          {periods.map((period) => (
            <div key={period}>
              <div className="flex items-center gap-2 mb-3">
                <h3 className="text-sm font-medium text-muted-foreground">
                  {formatPeriod(period, byPeriod[period][0].period_type)}
                </h3>
                {period === currentPeriod && (
                  <Badge variant="secondary" className="text-xs">{t("goals.current")}</Badge>
                )}
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
                {byPeriod[period].map((goal) => (
                  <GoalCard key={goal.id} goal={goal} onDelete={() => deleteGoal.mutate(goal.id)} />
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
