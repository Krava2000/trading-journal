"use client";
import { useState, useMemo } from "react";
import { format } from "date-fns";
import { Search, XCircle } from "lucide-react";
import { useTrades, useAccounts } from "@/lib/queries";
import { useDebounce } from "@/lib/useDebounce";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

export default function CancelledPage() {
  const [search, setSearch] = useState("");
  const [accountFilter, setAccountFilter] = useState("");

  const debouncedSearch = useDebounce(search, 400);
  const { data } = useTrades(
    accountFilter || undefined,
    debouncedSearch || undefined,
    1, 500, "open_time", "desc",
    "cancelled"
  );
  const trades = data?.items ?? [];
  const { data: accounts = [] } = useAccounts();

  const sorted = useMemo(
    () => [...trades].sort((a, b) => new Date(b.open_time).getTime() - new Date(a.open_time).getTime()),
    [trades]
  );

  return (
    <div className="p-6">
      <div className="flex items-center justify-between mb-5">
        <div>
          <h2 className="text-xl font-bold">Отменённые ордера</h2>
          <p className="text-sm text-gray-400">{trades.length} ордеров</p>
        </div>
      </div>

      {/* Filters */}
      <div className="flex gap-3 mb-4">
        <div className="relative flex-1 max-w-xs">
          <Search size={14} className="absolute left-3 top-2.5 text-gray-500" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Поиск по символу..."
            className="w-full bg-gray-800 border border-gray-700 rounded-lg pl-8 pr-3 py-2 text-sm focus:outline-none focus:border-blue-500"
          />
        </div>
        <Select value={accountFilter || null} onValueChange={(v) => setAccountFilter(v === "all" ? "" : v ?? "")}>
          <SelectTrigger className="w-[180px]">
            <SelectValue placeholder="Все счета">{(value: string) => { const a = accounts.find(x => String(x.id) === value); return a ? a.name : "Все счета"; }}</SelectValue>
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all" label="Все счета">Все счета</SelectItem>
            {accounts.map((a) => (
              <SelectItem key={a.id} value={String(a.id)} label={a.name}>{a.name}</SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {/* Table */}
      <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-gray-800 text-gray-400 text-xs uppercase">
              <th className="px-4 py-3 text-left">Символ</th>
              <th className="px-4 py-3 text-left">Направление</th>
              <th className="px-4 py-3 text-left">Тип ордера</th>
              <th className="px-4 py-3 text-right">Цена</th>
              <th className="px-4 py-3 text-right">Лоты</th>
              <th className="px-4 py-3 text-right">Stop Loss</th>
              <th className="px-4 py-3 text-right">Take Profit</th>
              <th className="px-4 py-3 text-left">Поставлен</th>
              <th className="px-4 py-3 text-left">Заметки</th>
            </tr>
          </thead>
          <tbody>
            {sorted.length === 0 ? (
              <tr>
                <td colSpan={9} className="text-center py-16 text-gray-500">
                  <div className="flex flex-col items-center gap-2">
                    <XCircle size={32} className="text-gray-700" />
                    <p>Отменённых ордеров нет.</p>
                    <p className="text-xs text-gray-600">
                      Они появятся здесь после синхронизации с MT5 или если вручную установить статус "cancelled".
                    </p>
                  </div>
                </td>
              </tr>
            ) : (
              sorted.map((t) => (
                <tr key={t.id} className="border-b border-gray-800/50 hover:bg-gray-800/20 transition-colors">
                  <td className="px-4 py-3 font-medium">{t.symbol}</td>
                  <td className="px-4 py-3">
                    <span className={`px-2 py-0.5 rounded text-xs font-medium ${
                      t.direction === "buy" ? "bg-green-900/60 text-green-400" : "bg-red-900/60 text-red-400"
                    }`}>
                      {t.direction === "buy" ? "BUY" : "SELL"}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-gray-400 text-xs">
                    {t.setup || "—"}
                  </td>
                  <td className="px-4 py-3 text-right text-gray-300">{t.entry_price}</td>
                  <td className="px-4 py-3 text-right text-gray-300">{t.lots}</td>
                  <td className="px-4 py-3 text-right text-gray-400 text-xs">
                    {t.stop_loss ?? "—"}
                  </td>
                  <td className="px-4 py-3 text-right text-gray-400 text-xs">
                    {t.take_profit ?? "—"}
                  </td>
                  <td className="px-4 py-3 text-gray-400 text-xs">
                    {format(new Date(t.open_time), "dd.MM.yy HH:mm")}
                  </td>
                  <td className="px-4 py-3 text-gray-500 text-xs max-w-[200px] truncate">
                    {t.notes || "—"}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
