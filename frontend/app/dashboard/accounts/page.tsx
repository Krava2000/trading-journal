"use client";
import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { Account } from "@/lib/types";
import { Plug, RefreshCw } from "lucide-react";
import { Plus, X, RefreshCcw } from "lucide-react";

const emptyForm = {
  name: "", broker: "", account_type: "real", currency: "USD",
  initial_balance: "", prop_firm: "", max_drawdown: "", profit_target: "",
  mt5_login: "", mt5_password: "", mt5_server: "",
  bybit_api_key: "", bybit_api_secret: "", bybit_testnet: false,
};

export default function AccountsPage() {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState(emptyForm);
  const queryClient = useQueryClient();

  async function load() {
    const res = await api.get<Account[]>("/accounts/");
    setAccounts(res.data);
  }

  useEffect(() => { load(); }, []);

  function set(k: string, v: string) { setForm((f) => ({ ...f, [k]: v })); }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api.post("/accounts/", {
        name: form.name,
        broker: form.broker || null,
        account_type: form.account_type,
        currency: form.currency,
        initial_balance: Number(form.initial_balance),
        prop_firm: form.prop_firm || null,
        max_drawdown: form.max_drawdown ? Number(form.max_drawdown) : null,
        profit_target: form.profit_target ? Number(form.profit_target) : null,
        mt5_login: form.mt5_login ? Number(form.mt5_login) : null,
        mt5_password: form.mt5_password || null,
        mt5_server: form.mt5_server || null,
        bybit_api_key: form.bybit_api_key || null,
        bybit_api_secret: form.bybit_api_secret || null,
        bybit_testnet: form.bybit_testnet,
      });
      setForm(emptyForm);
      setShowForm(false);
      load();
    } catch (e: any) {
      alert(e?.response?.data?.detail || "Ошибка при создании счёта");
    }
  }

  async function deleteAccount(id: number) {
    if (!confirm("Удалить счёт и все его сделки?")) return;
    await api.delete(`/accounts/${id}`);
    load();
  }

  const [syncing, setSyncing] = useState<number | null>(null);
  const [syncError, setSyncError] = useState<string | null>(null);

  async function syncAll() {
    setSyncing(-1);
    setSyncError(null);
    try {
      await api.post("/accounts/sync-all");
      pollSyncStatus(-1);
    } catch (e: any) {
      alert(e?.response?.data?.detail || "Ошибка синка");
      setSyncing(null);
    }
  }

  function pollSyncStatus(id: number) {
    const interval = setInterval(async () => {
      try {
        const { data } = await api.get("/accounts/sync-status");
        await load();
        if (data.state === "error") {
          setSyncError(data.error);
          setSyncing(null);
          clearInterval(interval);
        } else if (data.state === "idle" && data.accounts_done === data.accounts_total && data.accounts_total > 0) {
          setSyncing(null);
          clearInterval(interval);
          // Invalidate trades/analytics so other tabs show fresh data
          queryClient.invalidateQueries({ queryKey: ["trades"] });
          queryClient.invalidateQueries({ queryKey: ["analytics"] });
        }
      } catch {
        setSyncing(null);
        clearInterval(interval);
      }
    }, 2000);
    setTimeout(() => { clearInterval(interval); setSyncing(null); }, 120000);
  }

  async function connectMt5(id: number) {
    setSyncing(id);
    setSyncError(null);
    try {
      await api.post(`/accounts/${id}/connect-mt5`);
      pollSyncStatus(id);
    } catch (e: any) {
      alert(e?.response?.data?.detail || "Ошибка подключения");
      setSyncing(null);
    }
  }

  const typeColors: Record<string, string> = {
    real: "bg-green-900 text-green-300",
    funded: "bg-blue-900 text-blue-300",
    challenge: "bg-yellow-900 text-yellow-300",
    demo: "bg-gray-800 text-gray-400",
  };

  return (
    <div className="p-6">
      <div className="flex items-center justify-between mb-5">
        <div>
          <h2 className="text-xl font-bold">Счета</h2>
          <p className="text-sm text-gray-400">{accounts.length} счетов</p>
        </div>
        <div className="flex gap-2">
          <button onClick={syncAll} disabled={!!syncing}
            className="flex items-center gap-2 bg-gray-800 hover:bg-gray-700 px-4 py-2 rounded-lg text-sm font-medium transition-colors disabled:opacity-50"
          >
            <RefreshCcw size={16} className={syncing === -1 ? "animate-spin" : ""} />
            Синхронизировать все
          </button>
          <button onClick={() => setShowForm(true)}
            className="flex items-center gap-2 bg-blue-600 hover:bg-blue-700 px-4 py-2 rounded-lg text-sm font-medium transition-colors"
          >
            <Plus size={16} /> Добавить счёт
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
        {accounts.map((acc) => (
          <div key={acc.id} className="bg-gray-900 border border-gray-800 rounded-xl p-5 relative overflow-hidden">
            {/* Прогресс-бар синхронизации (анимированный пока идёт синк) */}
            {(syncing === acc.id || syncing === -1) && (
              <div className="absolute top-0 left-0 right-0 h-0.5 overflow-hidden bg-gray-800">
                <div className="h-full bg-blue-500 animate-[progress_1.5s_ease-in-out_infinite]"
                  style={{ width: "40%", animation: "progress 1.5s ease-in-out infinite" }}
                />
              </div>
            )}

            <div className="flex justify-between items-start mb-3">
              <div>
                <p className="font-semibold">{acc.name}</p>
                <p className="text-xs text-gray-500">{acc.broker || acc.prop_firm || "—"}</p>
              </div>
              <div className="flex items-center gap-2">
                <span className={`text-xs px-2 py-1 rounded-full ${typeColors[acc.account_type]}`}>
                  {acc.account_type}
                </span>
                <button onClick={() => deleteAccount(acc.id)}
                  className="text-gray-600 hover:text-red-400 transition-colors"
                >
                  <X size={14} />
                </button>
              </div>
            </div>

            <p className="text-2xl font-bold mb-1">
              ${(acc.current_balance ?? acc.initial_balance).toLocaleString()}
              <span className="text-sm text-gray-500 ml-1">{acc.currency}</span>
            </p>
            <div className="flex items-center gap-3 text-xs text-gray-500">
              <span>Начальный: ${acc.initial_balance.toLocaleString()}</span>
              {acc.trade_count > 0 && <span className="text-gray-600">• {acc.trade_count} сделок</span>}
            </div>

            {(acc.max_drawdown || acc.profit_target || acc.mt5_login || acc.bybit_api_key) && (
              <div className="mt-3 pt-3 border-t border-gray-800 flex items-center justify-between flex-wrap gap-2">
                <div className="flex gap-4 text-xs text-gray-400">
                  {acc.max_drawdown && <span>Max DD: {acc.max_drawdown}%</span>}
                  {acc.profit_target && <span>Цель: {acc.profit_target}%</span>}
                  {acc.mt5_login && (
                    <span className="flex items-center gap-1 text-green-500">
                      <Plug size={11} /> MT5 #{acc.mt5_login}
                    </span>
                  )}
                  {acc.bybit_api_key && (
                    <span className="flex items-center gap-1 text-yellow-500">
                      <Plug size={11} /> Bybit API
                    </span>
                  )}
                </div>
                {(acc.mt5_login || acc.bybit_api_key) && (
                  <div className="flex flex-col items-end gap-1">
                    <button
                      onClick={() => connectMt5(acc.id)}
                      disabled={syncing === acc.id}
                      className="flex items-center gap-1 text-xs px-2 py-1 rounded-md bg-blue-600/20 hover:bg-blue-600/40 text-blue-400 transition-colors disabled:opacity-50"
                    >
                      <RefreshCw size={11} className={syncing === acc.id ? "animate-spin" : ""} />
                      {syncing === acc.id ? "Синхронизация..." : "Синхронизировать"}
                    </button>
                    {syncError && syncing !== acc.id && (
                      <span className="text-xs text-red-400">{syncError}</span>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        ))}
      </div>

      {/* Форма добавления */}
      {showForm && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4">
          <div className="bg-gray-900 border border-gray-800 rounded-xl w-full max-w-lg">
            <div className="flex items-center justify-between p-5 border-b border-gray-800">
              <h3 className="font-semibold">Новый счёт</h3>
              <button onClick={() => setShowForm(false)} className="text-gray-400 hover:text-white">
                <X size={20} />
              </button>
            </div>

            <form onSubmit={handleSubmit} className="p-5 space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <div className="col-span-2">
                  <label className="block text-xs text-gray-400 mb-1">Название *</label>
                  <input value={form.name} onChange={(e) => set("name", e.target.value)}
                    placeholder="ICMarkets Real, FTMO Challenge..."
                    className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
                    required
                  />
                </div>

                <div>
                  <label className="block text-xs text-gray-400 mb-1">Тип счёта</label>
                  <select value={form.account_type} onChange={(e) => set("account_type", e.target.value)}
                    className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
                  >
                    <option value="real">Real</option>
                    <option value="demo">Demo</option>
                    <option value="challenge">Challenge</option>
                    <option value="funded">Funded</option>
                  </select>
                </div>

                <div>
                  <label className="block text-xs text-gray-400 mb-1">Валюта</label>
                  <select value={form.currency} onChange={(e) => set("currency", e.target.value)}
                    className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
                  >
                    <option>USD</option>
                    <option>EUR</option>
                    <option>GBP</option>
                  </select>
                </div>

                <div>
                  <label className="block text-xs text-gray-400 mb-1">Брокер</label>
                  <input value={form.broker} onChange={(e) => set("broker", e.target.value)}
                    placeholder="ICMarkets, Pepperstone..."
                    className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
                  />
                </div>

                <div>
                  <label className="block text-xs text-gray-400 mb-1">Начальный баланс *</label>
                  <input type="number" value={form.initial_balance} onChange={(e) => set("initial_balance", e.target.value)}
                    placeholder="10000"
                    className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
                    required
                  />
                </div>

                <div>
                  <label className="block text-xs text-gray-400 mb-1">Проп фирма</label>
                  <input value={form.prop_firm} onChange={(e) => set("prop_firm", e.target.value)}
                    placeholder="FTMO, Funded Next..."
                    className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
                  />
                </div>

                <div>
                  <label className="block text-xs text-gray-400 mb-1">Max Drawdown %</label>
                  <input type="number" step="0.1" value={form.max_drawdown}
                    onChange={(e) => set("max_drawdown", e.target.value)}
                    placeholder="10"
                    className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
                  />
                </div>

                <div>
                  <label className="block text-xs text-gray-400 mb-1">Цель по прибыли %</label>
                  <input type="number" step="0.1" value={form.profit_target}
                    onChange={(e) => set("profit_target", e.target.value)}
                    placeholder="10"
                    className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
                  />
                </div>
              </div>

              {/* MT5 секция */}
              <div className="border-t border-gray-800 pt-3">
                <p className="text-xs text-gray-500 mb-2">MT5 подключение <span className="text-gray-600">(опционально — только Windows)</span></p>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs text-gray-400 mb-1">Логин MT5</label>
                    <input type="number" value={form.mt5_login}
                      onChange={(e) => set("mt5_login", e.target.value)}
                      placeholder="12345678"
                      className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
                    />
                  </div>
                  <div>
                    <label className="block text-xs text-gray-400 mb-1">Сервер MT5</label>
                    <input value={form.mt5_server}
                      onChange={(e) => set("mt5_server", e.target.value)}
                      placeholder="ICMarkets-Live01"
                      className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
                    />
                  </div>
                  <div className="col-span-2">
                    <label className="block text-xs text-gray-400 mb-1">Пароль MT5</label>
                    <input type="password" value={form.mt5_password}
                      onChange={(e) => set("mt5_password", e.target.value)}
                      placeholder="Пароль от торгового счёта"
                      className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
                    />
                  </div>
                </div>
              </div>

              {/* Bybit секция */}
              <div className="border-t border-gray-800 pt-3">
                <p className="text-xs text-gray-500 mb-2">Bybit API <span className="text-gray-600">(опционально — работает на любой ОС)</span></p>
                <div className="grid grid-cols-2 gap-3">
                  <div className="col-span-2">
                    <label className="block text-xs text-gray-400 mb-1">API Key</label>
                    <input value={form.bybit_api_key}
                      onChange={(e) => set("bybit_api_key", e.target.value)}
                      placeholder="xxxxxxxxxxxxxxxxxxx"
                      className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
                    />
                  </div>
                  <div className="col-span-2">
                    <label className="block text-xs text-gray-400 mb-1">API Secret</label>
                    <input type="password" value={form.bybit_api_secret}
                      onChange={(e) => set("bybit_api_secret", e.target.value)}
                      placeholder="xxxxxxxxxxxxxxxxxxx"
                      className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
                    />
                  </div>
                  <div className="col-span-2 flex items-center gap-2">
                    <input type="checkbox" id="bybit_testnet" checked={form.bybit_testnet}
                      onChange={(e) => setForm(f => ({ ...f, bybit_testnet: e.target.checked }))}
                      className="rounded"
                    />
                    <label htmlFor="bybit_testnet" className="text-xs text-gray-400">Testnet</label>
                  </div>
                </div>
              </div>

              <div className="flex gap-3 justify-end pt-2">
                <button type="button" onClick={() => setShowForm(false)}
                  className="px-4 py-2 text-sm text-gray-400 hover:text-white"
                >
                  Отмена
                </button>
                <button type="submit"
                  className="px-4 py-2 bg-blue-600 hover:bg-blue-700 rounded-lg text-sm font-medium transition-colors"
                >
                  Создать
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
