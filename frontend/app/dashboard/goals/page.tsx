"use client";
import { useState } from "react";
import { useGoals, useCreateGoal, useDeleteGoal, useAccounts } from "@/lib/queries";
import { Goal } from "@/lib/types";
import { format } from "date-fns";
import { Plus, Trash2, Target, TrendingUp, BarChart2, Trophy } from "lucide-react";

const TARGET_TYPES = [
  { value: "profit", label: "P&L ($)", icon: TrendingUp, placeholder: "напр. 500" },
  { value: "winrate", label: "Вин рейт (%)", icon: BarChart2, placeholder: "напр. 60" },
  { value: "trades", label: "Кол-во сделок", icon: Target, placeholder: "напр. 20" },
  { value: "rr", label: "Avg R-Multiple", icon: Trophy, placeholder: "напр. 1.5" },
];

const PERIOD_TYPES = [
  { value: "monthly", label: "Месяц" },
  { value: "weekly", label: "Неделя" },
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
  const tt = TARGET_TYPES.find((t) => t.value === goal.target_type);
  const pct = Math.min(goal.progress_pct, 100);
  const isComplete = goal.progress_pct >= 100;
  const isProfit = goal.target_type === "profit";
  const isWinrate = goal.target_type === "winrate";
  const isRR = goal.target_type === "rr";

  const formatVal = (v: number) => {
    if (isProfit) return `$${v.toFixed(2)}`;
    if (isWinrate) return `${v.toFixed(1)}%`;
    if (isRR) return `${v.toFixed(2)}R`;
    return String(Math.round(v));
  };

  const formatTarget = (v: number) => {
    if (isProfit) return `$${v}`;
    if (isWinrate) return `${v}%`;
    if (isRR) return `${v}R`;
    return String(v);
  };

  return (
    <div className={`bg-gray-900 border rounded-xl p-5 space-y-4 ${isComplete ? "border-green-700/50" : "border-gray-800"}`}>
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="flex items-center gap-2">
            {isComplete && <span className="text-green-400 text-sm">✓</span>}
            <h3 className="font-semibold text-sm">{goal.title}</h3>
          </div>
          <p className="text-xs text-gray-500 mt-0.5">
            {formatPeriod(goal.period, goal.period_type)} · {tt?.label}
          </p>
        </div>
        <button onClick={onDelete} className="text-gray-600 hover:text-red-400 p-1 transition-colors flex-shrink-0">
          <Trash2 size={14} />
        </button>
      </div>

      <div>
        <div className="flex justify-between text-xs text-gray-400 mb-1.5">
          <span>{formatVal(goal.current_value)}</span>
          <span className={isComplete ? "text-green-400" : ""}>{goal.progress_pct.toFixed(0)}%</span>
          <span>{formatTarget(goal.target_value)}</span>
        </div>
        <div className="h-2 bg-gray-800 rounded-full overflow-hidden">
          <div
            className={`h-full rounded-full transition-all ${progressColor(pct)}`}
            style={{ width: `${pct}%` }}
          />
        </div>
      </div>

      {isComplete && (
        <p className="text-xs text-green-400 text-center">Цель достигнута!</p>
      )}
    </div>
  );
}

export default function GoalsPage() {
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
    <div className="p-6 space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-bold">Цели</h2>
          <p className="text-sm text-gray-400">Ставь цели на месяц или неделю и отслеживай прогресс</p>
        </div>
        <button
          onClick={() => setShowForm((v) => !v)}
          className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 rounded-lg text-sm font-medium transition-colors"
        >
          <Plus size={16} /> Новая цель
        </button>
      </div>

      {/* Create form */}
      {showForm && (
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-5 space-y-4">
          <h3 className="font-semibold text-sm">Новая цель</h3>
          <input
            value={form.title}
            onChange={(e) => set("title", e.target.value)}
            placeholder="Название цели..."
            className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
            autoFocus
          />

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-gray-400 mb-1">Период</label>
              <div className="flex gap-2">
                {PERIOD_TYPES.map(({ value, label }) => (
                  <button
                    key={value}
                    onClick={() => set("period_type", value)}
                    className={`flex-1 py-2 rounded-lg text-sm border transition-colors ${
                      form.period_type === value
                        ? "bg-blue-600 border-blue-600 text-white"
                        : "bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-600"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <label className="block text-xs text-gray-400 mb-1">Счёт</label>
              <select
                value={form.account_id}
                onChange={(e) => set("account_id", e.target.value)}
                className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
              >
                <option value="">Все счета</option>
                {accounts.map((a) => <option key={a.id} value={String(a.id)}>{a.name}</option>)}
              </select>
            </div>
          </div>

          <div>
            <label className="block text-xs text-gray-400 mb-2">Тип цели</label>
            <div className="grid grid-cols-2 gap-2">
              {TARGET_TYPES.map(({ value, label, icon: Icon }) => (
                <button
                  key={value}
                  onClick={() => set("target_type", value)}
                  className={`flex items-center gap-2 p-3 rounded-lg border text-sm transition-colors ${
                    form.target_type === value
                      ? "bg-blue-900/40 border-blue-600 text-white"
                      : "bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-600"
                  }`}
                >
                  <Icon size={14} />
                  {label}
                </button>
              ))}
            </div>
          </div>

          <div>
            <label className="block text-xs text-gray-400 mb-1">
              Цель ({TARGET_TYPES.find((t) => t.value === form.target_type)?.label})
            </label>
            <input
              type="number"
              step="any"
              value={form.target_value}
              onChange={(e) => set("target_value", e.target.value)}
              placeholder={TARGET_TYPES.find((t) => t.value === form.target_type)?.placeholder}
              className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
            />
          </div>

          <div className="flex gap-2 justify-end">
            <button onClick={() => setShowForm(false)} className="px-3 py-2 text-sm text-gray-400 hover:text-white">Отмена</button>
            <button
              onClick={handleCreate}
              disabled={!form.title || !form.target_value || createGoal.isPending}
              className="px-4 py-2 bg-blue-600 hover:bg-blue-700 disabled:opacity-50 rounded-lg text-sm font-medium transition-colors"
            >
              Создать
            </button>
          </div>
        </div>
      )}

      {/* Goals list */}
      {goals.length === 0 ? (
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-12 text-center">
          <Target size={40} className="mx-auto text-gray-700 mb-3" />
          <p className="text-gray-500 mb-2">Целей ещё нет</p>
          <p className="text-sm text-gray-600">Поставь цель на этот месяц — напр. заработать $500 или достичь 60% вин рейта</p>
        </div>
      ) : (
        <div className="space-y-6">
          {periods.map((period) => (
            <div key={period}>
              <div className="flex items-center gap-2 mb-3">
                <h3 className="text-sm font-medium text-gray-300">
                  {formatPeriod(period, byPeriod[period][0].period_type)}
                </h3>
                {period === currentPeriod && (
                  <span className="text-xs bg-blue-600/30 text-blue-400 px-2 py-0.5 rounded-full">Текущий</span>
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
