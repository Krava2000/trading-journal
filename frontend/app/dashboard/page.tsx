"use client";
import { useEffect, useState } from "react";
import api from "@/lib/api";
import { Analytics, Account } from "@/lib/types";
import { Wallet, UserCheck } from "lucide-react";
import { useActiveAccount } from "@/lib/useActiveAccount";

function StatCard({ label, value, sub, positive }: {
  label: string; value: string; sub?: string; positive?: boolean;
}) {
  return (
    <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
      <p className="text-sm text-gray-400 mb-1">{label}</p>
      <p className={`text-2xl font-bold ${positive === true ? "text-green-400" : positive === false ? "text-red-400" : "text-white"}`}>
        {value}
      </p>
      {sub && <p className="text-xs text-gray-500 mt-1">{sub}</p>}
    </div>
  );
}

export default function DashboardPage() {
  const [analytics, setAnalytics] = useState<Analytics | null>(null);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const { enabled, accountId, setEnabled, setAccountId } = useActiveAccount();

  useEffect(() => {
    api.get<Analytics>("/trades/analytics").then((r) => setAnalytics(r.data));
    api.get<Account[]>("/accounts/").then((r) => {
      setAccounts(r.data);
      // auto-set accountId if only one account exists and mode is enabled
      if (r.data.length === 1 && !accountId) {
        setAccountId(r.data[0].id);
      }
    });
  }, []);

  const a = analytics;

  return (
    <div className="p-6 space-y-6">
      <div>
        <h2 className="text-xl font-bold">Обзор</h2>
        <p className="text-gray-400 text-sm">Общая статистика по всем счетам</p>
      </div>

      {/* Stats grid */}
      <div className="grid grid-cols-2 xl:grid-cols-4 gap-4">
        <StatCard
          label="Всего сделок"
          value={a ? String(a.total_trades) : "—"}
          sub={a ? `${a.winning_trades}W / ${a.losing_trades}L` : undefined}
        />
        <StatCard
          label="Винрейт"
          value={a ? `${a.win_rate}%` : "—"}
          positive={a ? a.win_rate >= 50 : undefined}
        />
        <StatCard
          label="Profit Factor"
          value={a ? String(a.profit_factor) : "—"}
          positive={a ? a.profit_factor >= 1 : undefined}
        />
        <StatCard
          label="Общий P&L"
          value={a ? `$${a.total_profit_loss.toFixed(2)}` : "—"}
          positive={a ? a.total_profit_loss >= 0 : undefined}
        />
        <StatCard label="Средняя прибыль" value={a ? `$${a.avg_profit}` : "—"} positive={true} />
        <StatCard label="Средний убыток" value={a ? `$${a.avg_loss}` : "—"} positive={false} />
        <StatCard label="Лучшая сделка" value={a ? `$${a.best_trade}` : "—"} positive={true} />
        <StatCard label="Худшая сделка" value={a ? `$${a.worst_trade}` : "—"} positive={false} />
      </div>

      {/* Single account mode */}
      <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <UserCheck size={20} className={enabled ? "text-blue-400" : "text-gray-500"} />
            <div>
              <p className="font-medium text-sm">Менеджмент одного аккаунта</p>
              <p className="text-xs text-gray-500">Все операции (импорт, сделки) автоматически используют выбранный счёт</p>
            </div>
          </div>
          <button
            onClick={() => setEnabled(!enabled)}
            className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors ${enabled ? "bg-blue-600" : "bg-gray-700"}`}
          >
            <span className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${enabled ? "translate-x-6" : "translate-x-1"}`} />
          </button>
        </div>
        {enabled && (
          <div className="mt-4 pt-4 border-t border-gray-800">
            <label className="block text-xs text-gray-400 mb-1">Активный счёт</label>
            {accounts.length === 0 ? (
              <p className="text-xs text-gray-500">
                Сначала <a href="/dashboard/accounts" className="text-blue-400 hover:underline">добавьте счёт</a> (без MT5 — просто имя и баланс)
              </p>
            ) : (
              <select
                value={accountId ?? ""}
                onChange={(e) => setAccountId(e.target.value ? Number(e.target.value) : null)}
                className="w-full max-w-xs bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
              >
                <option value="">— выберите счёт —</option>
                {accounts.map((a) => (
                  <option key={a.id} value={a.id}>{a.name}</option>
                ))}
              </select>
            )}
          </div>
        )}
      </div>

      {/* Accounts */}
      <div>
        <h3 className="text-lg font-semibold mb-3">Счета</h3>
        {accounts.length === 0 ? (
          <div className="bg-gray-900 border border-gray-800 rounded-xl p-8 text-center text-gray-500">
            <Wallet size={32} className="mx-auto mb-2 opacity-40" />
            <p>Нет счетов. <a href="/dashboard/accounts" className="text-blue-400 hover:underline">Добавить счёт</a></p>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            {accounts.map((acc) => (
              <div key={acc.id} className="bg-gray-900 border border-gray-800 rounded-xl p-5">
                <div className="flex justify-between items-start mb-3">
                  <div>
                    <p className="font-semibold">{acc.name}</p>
                    <p className="text-xs text-gray-500">{acc.broker || acc.prop_firm || "—"}</p>
                  </div>
                  <span className={`text-xs px-2 py-1 rounded-full ${
                    acc.account_type === "real" ? "bg-green-900 text-green-300" :
                    acc.account_type === "funded" ? "bg-blue-900 text-blue-300" :
                    acc.account_type === "challenge" ? "bg-yellow-900 text-yellow-300" :
                    "bg-gray-800 text-gray-400"
                  }`}>
                    {acc.account_type}
                  </span>
                </div>
                <p className="text-xl font-bold">
                  ${(acc.current_balance ?? acc.initial_balance).toLocaleString()}
                </p>
                <p className="text-xs text-gray-500 mt-1">
                  Начальный: ${acc.initial_balance.toLocaleString()}
                </p>
                {acc.max_drawdown && (
                  <p className="text-xs text-gray-500">Max DD: {acc.max_drawdown}%</p>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

    </div>
  );
}
