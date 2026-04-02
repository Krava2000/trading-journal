"use client";
import { useState, memo } from "react";
import { format } from "date-fns";
import { Plus, Search, ChevronLeft, ChevronRight, ArrowUp, ArrowDown, ArrowUpDown, Download, Upload, X, CheckCircle, AlertCircle } from "lucide-react";
import TradeModal from "@/components/TradeModal";
import api from "@/lib/api";
import { useTrades, useAccounts, useDeleteTrade } from "@/lib/queries";
import { useQueryClient } from "@tanstack/react-query";
import { useDebounce } from "@/lib/useDebounce";
import { Trade } from "@/lib/types";
import { useActiveAccount } from "@/lib/useActiveAccount";

const PAGE_SIZE = 15;

type SortKey = "symbol" | "direction" | "entry_price" | "exit_price" | "lots" | "profit_loss" | "open_time" | "setup";
type SortDir = "asc" | "desc";

const SortIcon = memo(function SortIcon({ col, sortKey, sortDir }: { col: SortKey; sortKey: SortKey; sortDir: SortDir }) {
  if (col !== sortKey) return <ArrowUpDown size={12} className="ml-1 opacity-30" />;
  return sortDir === "asc"
    ? <ArrowUp size={12} className="ml-1 text-blue-400" />
    : <ArrowDown size={12} className="ml-1 text-blue-400" />;
});

function exportToCsv(trades: Trade[], from: string, to: string) {
  const fromDate = from ? new Date(from) : null;
  const toDate = to ? new Date(to + "T23:59:59") : null;

  const filtered = trades.filter((t) => {
    const d = new Date(t.open_time);
    if (fromDate && d < fromDate) return false;
    if (toDate && d > toDate) return false;
    return true;
  });

  if (filtered.length === 0) return 0;

  const escape = (v: unknown) => {
    const s = v == null ? "" : String(v);
    return s.includes(",") || s.includes('"') || s.includes("\n")
      ? `"${s.replace(/"/g, '""')}"`
      : s;
  };

  const headers = [
    "ID", "Account ID", "MT5 Ticket", "Symbol", "Direction", "Status",
    "Entry Price", "Exit Price", "Stop Loss", "Take Profit",
    "Lots", "P&L ($)", "R-Multiple", "P&L (pips)", "Commission", "Swap",
    "Open Time", "Close Time",
    "Setup", "Emotion", "Execution Score",
    "Timeframe", "Entry Quality", "Exit Reason", "Market Context", "Session", "Classification", "Source",
    "Notes", "Tags", "Confluences",
  ];

  const rows = filtered.map((t) => {
    const rMultiple = (() => {
      if (!t.stop_loss || !t.exit_price) return "";
      const risk = Math.abs(t.entry_price - t.stop_loss);
      if (!risk) return "";
      const reward = t.direction === "buy" ? t.exit_price - t.entry_price : t.entry_price - t.exit_price;
      return (reward / risk).toFixed(3);
    })();
    return [
      t.id,
      t.account_id,
      t.mt5_ticket ?? "",
      t.symbol,
      t.direction,
      t.status,
      t.entry_price,
      t.exit_price ?? "",
      t.stop_loss ?? "",
      t.take_profit ?? "",
      t.lots,
      t.profit_loss ?? "",
      rMultiple,
      t.profit_loss_pips ?? "",
      t.commission,
      t.swap,
      format(new Date(t.open_time), "dd.MM.yyyy HH:mm"),
      t.close_time ? format(new Date(t.close_time), "dd.MM.yyyy HH:mm") : "",
      t.setup ?? "",
      t.emotion ?? "",
      t.execution_score ?? "",
      t.timeframe ?? "",
      t.entry_quality ?? "",
      t.exit_reason ?? "",
      t.market_context ?? "",
      t.session ?? "",
      t.classification ?? "",
      t.source ?? "",
      t.notes ?? "",
      t.tags.map((tag) => tag.name).join("; "),
      t.confluences.map((c) => c.name).join("; "),
    ];
  });

  const csv = [headers, ...rows].map((row) => row.map(escape).join(",")).join("\n");
  const blob = new Blob(["\uFEFF" + csv], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `trades_${from || "all"}_${to || "all"}.csv`;
  a.click();
  URL.revokeObjectURL(url);
  return filtered.length;
}

function ExportModal({ accountId, symbol, showCancelled, onClose }: {
  accountId?: string; symbol?: string; showCancelled: boolean; onClose: () => void;
}) {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleExport() {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (accountId) params.set("account_id", accountId);
      if (symbol) params.set("symbol", symbol);
      if (showCancelled) params.set("include_cancelled", "true");
      if (from) params.set("from_date", from);
      if (to) params.set("to_date", to);
      params.set("page", "1");
      params.set("page_size", "10000");
      params.set("sort_by", "open_time");
      params.set("sort_dir", "desc");
      const res = await api.get<{ items: Trade[] }>(`/trades/?${params}`);
      const count = exportToCsv(res.data.items, "", "");
      if (count > 0) onClose();
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4">
      <div className="bg-gray-900 border border-gray-800 rounded-xl w-full max-w-md">
        <div className="flex items-center justify-between p-5 border-b border-gray-800">
          <h3 className="font-semibold">Экспорт в CSV</h3>
          <button onClick={onClose} className="text-gray-400 hover:text-white"><X size={20} /></button>
        </div>
        <div className="p-5 space-y-4">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-gray-400 mb-1">От</label>
              <input
                type="date"
                value={from}
                onChange={(e) => setFrom(e.target.value)}
                className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
              />
            </div>
            <div>
              <label className="block text-xs text-gray-400 mb-1">До</label>
              <input
                type="date"
                value={to}
                onChange={(e) => setTo(e.target.value)}
                className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
              />
            </div>
          </div>

          <p className="text-xs text-gray-500">
            Экспортируются все сделки с текущими фильтрами. Опционально укажите диапазон дат.
          </p>
        </div>
        <div className="flex gap-3 justify-end p-5 pt-0">
          <button onClick={onClose} className="px-4 py-2 text-sm text-gray-400 hover:text-white transition-colors">
            Отмена
          </button>
          <button
            onClick={handleExport}
            disabled={loading}
            className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 disabled:opacity-40 disabled:cursor-not-allowed rounded-lg text-sm font-medium transition-colors"
          >
            <Download size={15} /> {loading ? "Загрузка..." : "Скачать CSV"}
          </button>
        </div>
      </div>
    </div>
  );
}

function ImportModal({ accounts, onClose, onDone }: {
  accounts: { id: number; name: string }[];
  onClose: () => void;
  onDone: () => void;
}) {
  const { enabled: singleMode, accountId: activeAccountId } = useActiveAccount();
  const defaultId = singleMode && activeAccountId
    ? activeAccountId.toString()
    : (accounts[0]?.id?.toString() ?? "");
  const [accountId, setAccountId] = useState(defaultId);
  const [file, setFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<{ imported: number; total: number } | null>(null);
  const [error, setError] = useState("");

  async function handleImport() {
    if (!file || !accountId) return;
    setLoading(true);
    setError("");
    setResult(null);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await api.post(`/trades/import-csv?account_id=${accountId}`, form, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      setResult(res.data);
      onDone();
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail ?? "Ошибка импорта";
      setError(msg);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4">
      <div className="bg-gray-900 border border-gray-800 rounded-xl w-full max-w-md">
        <div className="flex items-center justify-between p-5 border-b border-gray-800">
          <h3 className="font-semibold">Импорт из MT5 CSV</h3>
          <button onClick={onClose} className="text-gray-400 hover:text-white"><X size={20} /></button>
        </div>
        <div className="p-5 space-y-4">
          {singleMode && activeAccountId ? (
            <p className="text-xs text-blue-400 bg-blue-500/10 rounded-lg px-3 py-2">
              Счёт: <strong>{accounts.find(a => a.id === activeAccountId)?.name ?? activeAccountId}</strong>
            </p>
          ) : (
            <div>
              <label className="block text-xs text-gray-400 mb-1">Счёт</label>
              <select
                value={accountId}
                onChange={(e) => setAccountId(e.target.value)}
                className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
              >
                {accounts.map((a) => (
                  <option key={a.id} value={a.id}>{a.name}</option>
                ))}
              </select>
            </div>
          )}
          <div>
            <label className="block text-xs text-gray-400 mb-1">CSV файл</label>
            <input
              type="file"
              accept=".xlsx,.xls,.html,.htm,.xml,.csv,.tsv"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500 file:mr-3 file:py-1 file:px-2 file:rounded file:border-0 file:text-xs file:bg-gray-700 file:text-gray-300"
            />
          </div>
          <p className="text-xs text-gray-500">
            В MT5: История → ПКМ → Отчёт → Open XML (Excel 2007)<br />
            Экспортируются Позиции и Ордера
          </p>
          {error && (
            <div className="flex items-start gap-2 text-red-400 text-sm bg-red-500/10 rounded-lg p-3">
              <AlertCircle size={15} className="mt-0.5 shrink-0" />
              {error}
            </div>
          )}
          {result && (
            <div className="flex items-center gap-2 text-green-400 text-sm bg-green-500/10 rounded-lg p-3">
              <CheckCircle size={15} />
              Импортировано {result.imported} новых из {result.total} сделок
            </div>
          )}
        </div>
        <div className="flex gap-3 justify-end p-5 pt-0">
          <button onClick={onClose} className="px-4 py-2 text-sm text-gray-400 hover:text-white transition-colors">
            {result ? "Закрыть" : "Отмена"}
          </button>
          {!result && (
            <button
              onClick={handleImport}
              disabled={!file || !accountId || loading}
              className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 disabled:opacity-40 disabled:cursor-not-allowed rounded-lg text-sm font-medium transition-colors"
            >
              <Upload size={15} /> {loading ? "Импорт..." : "Импортировать"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

export default function TradesPage() {
  const [search, setSearch] = useState("");
  const [accountFilter, setAccountFilter] = useState("");
  const [showCancelled, setShowCancelled] = useState(false);
  const [showModal, setShowModal] = useState(false);
  const [showExport, setShowExport] = useState(false);
  const [showImport, setShowImport] = useState(false);
  const [editTrade, setEditTrade] = useState<Trade | null>(null);
  const [page, setPage] = useState(1);
  const [sortKey, setSortKey] = useState<SortKey>("open_time");
  const [sortDir, setSortDir] = useState<SortDir>("desc");

  const debouncedSearch = useDebounce(search, 400);
  const qc = useQueryClient();
  const { data, refetch } = useTrades(
    accountFilter || undefined,
    debouncedSearch || undefined,
    page, PAGE_SIZE, sortKey, sortDir,
    undefined, showCancelled
  );
  const trades = data?.items ?? [];
  const totalPages = data?.pages ?? 1;
  const totalCount = data?.total ?? 0;
  const { data: accounts = [] } = useAccounts();
  const deleteMutation = useDeleteTrade();

  function load() {
    refetch();
    qc.invalidateQueries({ queryKey: ["analytics"] });
  }

  function handleSort(key: SortKey) {
    if (sortKey === key) {
      setSortDir(sortDir === "asc" ? "desc" : "asc");
    } else {
      setSortKey(key);
      setSortDir("asc");
    }
    setPage(1);
  }

  function openEdit(trade: Trade) {
    setEditTrade(trade);
    setShowModal(true);
  }

  async function deleteTrade(id: number) {
    if (!confirm("Удалить сделку?")) return;
    deleteMutation.mutate(id);
  }

  const cols: { key: SortKey; label: string; align: "left" | "right" }[] = [
    { key: "symbol", label: "Символ", align: "left" },
    { key: "direction", label: "Направление", align: "left" },
    { key: "entry_price", label: "Вход", align: "right" },
    { key: "exit_price", label: "Выход", align: "right" },
    { key: "lots", label: "Лоты", align: "right" },
    { key: "profit_loss", label: "P&L", align: "right" },
    { key: "open_time", label: "Дата", align: "left" },
  ];
  const extraCols = ["R / MFE(R)", "Оценка", "Класс", "Сессия", "Конфлюенсы"];

  return (
    <div className="p-6">
      <div className="flex items-center justify-between mb-5">
        <div>
          <h2 className="text-xl font-bold">Сделки</h2>
          <p className="text-sm text-gray-400">{totalCount} сделок</p>
        </div>
        <div className="flex gap-2">
          <button
            onClick={() => setShowExport(true)}
            className="flex items-center gap-2 bg-gray-800 hover:bg-gray-700 border border-gray-700 px-4 py-2 rounded-lg text-sm font-medium transition-colors"
          >
            <Download size={15} /> Экспорт
          </button>
          <button
            onClick={() => setShowImport(true)}
            className="flex items-center gap-2 bg-gray-800 hover:bg-gray-700 border border-gray-700 px-4 py-2 rounded-lg text-sm font-medium transition-colors"
          >
            <Upload size={15} /> Импорт MT5
          </button>
          <button
            onClick={() => { setEditTrade(null); setShowModal(true); }}
            className="flex items-center gap-2 bg-blue-600 hover:bg-blue-700 px-4 py-2 rounded-lg text-sm font-medium transition-colors"
          >
            <Plus size={16} /> Добавить
          </button>
        </div>
      </div>

      {/* Filters */}
      <div className="flex gap-3 mb-4 flex-wrap items-center">
        <div className="relative flex-1 max-w-xs">
          <Search size={14} className="absolute left-3 top-2.5 text-gray-500" />
          <input
            value={search}
            onChange={(e) => { setSearch(e.target.value); setPage(1); }}
            placeholder="Поиск по символу..."
            className="w-full bg-gray-800 border border-gray-700 rounded-lg pl-8 pr-3 py-2 text-sm focus:outline-none focus:border-blue-500"
          />
        </div>
        <select
          value={accountFilter}
          onChange={(e) => { setAccountFilter(e.target.value); setPage(1); }}
          className="bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
        >
          <option value="">Все счета</option>
          {accounts.map((a) => (
            <option key={a.id} value={String(a.id)}>{a.name}</option>
          ))}
        </select>
        <label className="flex items-center gap-2 cursor-pointer select-none text-sm text-gray-400 hover:text-white transition-colors">
          <input
            type="checkbox"
            checked={showCancelled}
            onChange={(e) => { setShowCancelled(e.target.checked); setPage(1); }}
            className="w-4 h-4 rounded accent-blue-500"
          />
          Отменённые
        </label>
        {(sortKey !== "open_time" || sortDir !== "desc") && (
          <button
            onClick={() => { setSortKey("open_time"); setSortDir("desc"); setPage(1); }}
            className="text-xs text-gray-500 hover:text-white border border-gray-700 rounded-lg px-2 py-1.5 transition-colors"
          >
            Сброс сортировки
          </button>
        )}
      </div>

      {/* Table */}
      <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-gray-800 text-gray-400 text-xs uppercase">
              {cols.map(({ key, label, align }) => (
                <th
                  key={key}
                  onClick={() => handleSort(key)}
                  className={`px-4 py-3 cursor-pointer hover:text-white select-none transition-colors ${
                    align === "right" ? "text-right" : "text-left"
                  } ${sortKey === key ? "text-white" : ""}`}
                >
                  <span className={`inline-flex items-center ${align === "right" ? "flex-row-reverse" : ""}`}>
                    {label}
                    <SortIcon col={key} sortKey={sortKey} sortDir={sortDir} />
                  </span>
                </th>
              ))}
              {extraCols.map((label) => (
                <th key={label} className="px-4 py-3 text-left">{label}</th>
              ))}
              <th className="px-4 py-3" />
            </tr>
          </thead>
          <tbody>
            {trades.length === 0 ? (
              <tr>
                <td colSpan={12} className="text-center py-12 text-gray-500">
                  Нет сделок. Добавьте первую.
                </td>
              </tr>
            ) : (
              trades.map((t) => (
                <tr
                  key={t.id}
                  className={`border-b border-gray-800/50 hover:bg-gray-800/30 cursor-pointer transition-colors ${
                    t.status === "cancelled" ? "opacity-50" : ""
                  }`}
                  onClick={() => openEdit(t)}
                >
                  <td className="px-4 py-3 font-medium">
                    <span className={t.status === "cancelled" ? "line-through text-gray-500" : ""}>{t.symbol}</span>
                  </td>
                  <td className="px-4 py-3">
                    <span className={`px-2 py-0.5 rounded text-xs font-medium ${
                      t.direction === "buy" ? "bg-green-900 text-green-300" : "bg-red-900 text-red-300"
                    }`}>
                      {t.direction === "buy" ? "BUY" : "SELL"}
                    </span>
                    {t.status === "cancelled" && (
                      <span className="ml-1 px-2 py-0.5 rounded text-xs font-medium bg-gray-800 text-gray-500">Отменён</span>
                    )}
                  </td>
                  <td className="px-4 py-3 text-right text-gray-300">{t.entry_price}</td>
                  <td className="px-4 py-3 text-right text-gray-300">{t.exit_price ?? "—"}</td>
                  <td className="px-4 py-3 text-right text-gray-300">{t.lots}</td>
                  <td className={`px-4 py-3 text-right font-medium ${
                    t.profit_loss == null ? "text-gray-500" :
                    t.profit_loss >= 0 ? "text-green-400" : "text-red-400"
                  }`}>
                    {t.profit_loss != null ? `$${t.profit_loss.toFixed(2)}` : "—"}
                  </td>
                  <td className="px-4 py-3 text-gray-400 text-xs">
                    {format(new Date(t.open_time), "dd.MM.yy HH:mm")}
                  </td>
                  {/* R-Multiple */}
                  <td className="px-4 py-3 text-right text-xs font-medium">
                    {(() => {
                      if (!t.stop_loss || !t.exit_price) return <span className="text-gray-600">—</span>;
                      const risk = Math.abs(t.entry_price - t.stop_loss);
                      if (risk === 0) return <span className="text-gray-600">—</span>;
                      const reward = t.direction === "buy" ? t.exit_price - t.entry_price : t.entry_price - t.exit_price;
                      const r = reward / risk;
                      const mfeStr = t.mfe != null ? `${t.mfe.toFixed(2)}R` : null;
                      return <span className={r >= 0 ? "text-green-400" : "text-red-400"}>{r >= 0 ? "+" : ""}{r.toFixed(2)}R{mfeStr != null ? <span className="text-blue-400"> / {mfeStr}</span> : ""}</span>;
                    })()}
                  </td>
                  {/* Execution score */}
                  <td className="px-4 py-3 text-center">
                    {t.execution_score != null ? (
                      <span className={`text-xs font-bold px-1.5 py-0.5 rounded ${
                        t.execution_score >= 4 ? "bg-green-900/50 text-green-400" :
                        t.execution_score >= 3 ? "bg-blue-900/50 text-blue-400" :
                        "bg-red-900/50 text-red-400"
                      }`}>{t.execution_score}/5</span>
                    ) : <span className="text-gray-600 text-xs">—</span>}
                  </td>
                  {/* Classification */}
                  <td className="px-4 py-3 text-center">
                    {t.classification ? (
                      <span className={`px-2 py-0.5 rounded text-xs font-bold ${
                        { "A+": "bg-green-900/50 text-green-400", A: "bg-emerald-900/50 text-emerald-400",
                          B: "bg-yellow-900/50 text-yellow-400", C: "bg-red-900/50 text-red-400",
                          miss_delivered: "bg-purple-900/50 text-purple-400", miss_breached: "bg-purple-900/50 text-purple-300",
                          cancel_delivered: "bg-gray-700/50 text-gray-400", cancel_breached: "bg-gray-700/50 text-gray-300",
                        }[t.classification] ?? "bg-gray-700/50 text-gray-400"
                      }`}>{t.classification}</span>
                    ) : <span className="text-gray-600 text-xs">—</span>}
                  </td>
                  {/* Session */}
                  <td className="px-4 py-3">
                    {t.session ? (
                      <span className="px-2 py-0.5 rounded text-xs font-medium bg-purple-900/40 text-purple-300 border border-purple-800/40">
                        {{ asian: "Азия", london: "Лондон", new_york: "NY", london_ny: "Overlap" }[t.session] ?? t.session}
                      </span>
                    ) : <span className="text-gray-600 text-xs">—</span>}
                  </td>
                  <td className="px-4 py-3">
                    {t.confluences && t.confluences.length > 0 ? (
                      <div className="flex flex-wrap gap-1">
                        {t.confluences.map((c) => (
                          <span key={c.id} className="px-1.5 py-0.5 rounded text-xs bg-blue-900/50 text-blue-300 border border-blue-800/50">
                            {c.name}
                          </span>
                        ))}
                      </div>
                    ) : (
                      <span className="text-gray-600 text-xs">—</span>
                    )}
                  </td>
                  <td className="px-4 py-3" onClick={(e) => e.stopPropagation()}>
                    <button
                      onClick={() => deleteTrade(t.id)}
                      className="text-gray-600 hover:text-red-400 text-xs transition-colors"
                    >
                      Удалить
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex items-center justify-between mt-4">
          <p className="text-sm text-gray-500">
            {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, totalCount)} из {totalCount}
          </p>
          <div className="flex items-center gap-1">
            <button onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page === 1}
              className="p-2 rounded-lg hover:bg-gray-800 disabled:opacity-30 disabled:cursor-not-allowed transition-colors">
              <ChevronLeft size={16} />
            </button>
            {Array.from({ length: totalPages }, (_, i) => i + 1)
              .filter((p) => p === 1 || p === totalPages || Math.abs(p - page) <= 2)
              .reduce<(number | "...")[]>((acc, p, idx, arr) => {
                if (idx > 0 && p - (arr[idx - 1] as number) > 1) acc.push("...");
                acc.push(p);
                return acc;
              }, [])
              .map((p, i) =>
                p === "..." ? (
                  <span key={`dots-${i}`} className="px-2 text-gray-600">…</span>
                ) : (
                  <button key={p} onClick={() => setPage(p as number)}
                    className={`w-8 h-8 rounded-lg text-sm transition-colors ${
                      page === p ? "bg-blue-600 text-white" : "hover:bg-gray-800 text-gray-400"
                    }`}>
                    {p}
                  </button>
                )
              )}
            <button onClick={() => setPage((p) => Math.min(totalPages, p + 1))} disabled={page === totalPages}
              className="p-2 rounded-lg hover:bg-gray-800 disabled:opacity-30 disabled:cursor-not-allowed transition-colors">
              <ChevronRight size={16} />
            </button>
          </div>
        </div>
      )}

      {showExport && (
        <ExportModal
          accountId={accountFilter || undefined}
          symbol={debouncedSearch || undefined}
          showCancelled={showCancelled}
          onClose={() => setShowExport(false)}
        />
      )}

      {showImport && (
        <ImportModal
          accounts={accounts}
          onClose={() => setShowImport(false)}
          onDone={load}
        />
      )}

      {showModal && (
        <TradeModal
          trade={editTrade}
          accounts={accounts}
          onClose={() => setShowModal(false)}
          onSaved={load}
        />
      )}
    </div>
  );
}
