"use client";
import { useState, useMemo } from "react";
import { useAccounts } from "@/lib/queries";

// Standard contract sizes
const CONTRACT_SIZES: Record<string, number> = {
  XAUUSD: 100, XAGUSD: 5000, XPTUSD: 50,
  BTCUSD: 1, ETHUSD: 1, BTCUSDT: 1, ETHUSDT: 1,
  US500: 50, NAS100: 20, GER40: 25, UK100: 10, US30: 10,
};
function getContractSize(symbol: string): number {
  const upper = symbol.toUpperCase();
  for (const [key, val] of Object.entries(CONTRACT_SIZES)) {
    if (upper.includes(key)) return val;
  }
  return 100000; // default forex
}

// Pip size
function getPipSize(symbol: string): number {
  const upper = symbol.toUpperCase();
  if (upper.includes("XAU") || upper.includes("XAG")) return 0.01;
  if (upper.includes("JPY") || upper.includes("HUF") || upper.includes("KRW")) return 0.01;
  if (upper.includes("BTC") || upper.includes("ETH")) return 1;
  if (upper.includes("US500") || upper.includes("NAS") || upper.includes("GER") || upper.includes("UK1") || upper.includes("US30")) return 1;
  return 0.0001;
}

export default function CalculatorPage() {
  const { data: accounts = [] } = useAccounts();

  const [symbol, setSymbol] = useState("XAUUSD");
  const [balance, setBalance] = useState("");
  const [accountId, setAccountId] = useState("");
  const [riskPct, setRiskPct] = useState("1");
  const [riskUsd, setRiskUsd] = useState("");
  const [riskMode, setRiskMode] = useState<"pct" | "usd">("pct");
  const [entry, setEntry] = useState("");
  const [stopLoss, setStopLoss] = useState("");
  const [takeProfit, setTakeProfit] = useState("");
  const [direction, setDirection] = useState<"buy" | "sell">("buy");

  // Auto-fill balance from selected account
  const selectedAccount = accounts.find((a) => String(a.id) === accountId);
  const effectiveBalance = accountId && selectedAccount?.current_balance
    ? selectedAccount.current_balance
    : balance ? Number(balance) : null;

  const result = useMemo(() => {
    const entryN = Number(entry);
    const slN = Number(stopLoss);
    const tpN = Number(takeProfit);
    if (!entryN || !slN) return null;

    const pip = getPipSize(symbol);
    const contract = getContractSize(symbol);
    const slPips = Math.abs(entryN - slN) / pip;
    const tpPips = tpN ? Math.abs(entryN - tpN) / pip : null;

    const rr = tpPips ? tpPips / slPips : null;

    // Risk in USD
    let riskAmount: number | null = null;
    if (riskMode === "pct" && effectiveBalance && riskPct) {
      riskAmount = effectiveBalance * (Number(riskPct) / 100);
    } else if (riskMode === "usd" && riskUsd) {
      riskAmount = Number(riskUsd);
    }

    // Lot size
    let lots: number | null = null;
    let tpUsd: number | null = null;
    if (riskAmount !== null) {
      // pip value per lot ≈ pip * contract_size / entry (for non-USD quoted)
      // Simplified: for USD-quoted instruments, pip value per lot = pip * contract_size
      const pipValuePerLot = pip * contract;
      if (slPips > 0 && pipValuePerLot > 0) {
        lots = riskAmount / (slPips * pipValuePerLot);
        lots = Math.floor(lots * 100) / 100; // round down to 2 decimals
        if (tpPips) tpUsd = tpPips * pipValuePerLot * lots;
      }
    }

    return { slPips, tpPips, rr, riskAmount, lots, tpUsd, pip, contract };
  }, [symbol, entry, stopLoss, takeProfit, direction, riskMode, riskPct, riskUsd, effectiveBalance]);

  const QUICK_RISKS = ["0.5", "1", "1.5", "2", "3"];
  const QUICK_SYMBOLS = ["XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "BTCUSDT", "ETHUSDT", "US500", "NAS100"];

  return (
    <div className="p-6 max-w-2xl mx-auto space-y-6">
      <div>
        <h2 className="text-xl font-bold">Калькулятор позиции</h2>
        <p className="text-sm text-gray-400">Рассчитай размер лота под свой риск</p>
      </div>

      {/* Symbol + direction */}
      <div className="bg-gray-900 border border-gray-800 rounded-xl p-5 space-y-4">
        <h3 className="text-sm font-semibold text-gray-300">Инструмент</h3>
        <div className="flex flex-wrap gap-2 mb-2">
          {QUICK_SYMBOLS.map((s) => (
            <button
              key={s}
              onClick={() => setSymbol(s)}
              className={`px-3 py-1 rounded-lg text-xs font-medium transition-colors ${
                symbol === s ? "bg-blue-600 text-white" : "bg-gray-800 text-gray-400 hover:bg-gray-700"
              }`}
            >{s}</button>
          ))}
        </div>
        <input
          value={symbol}
          onChange={(e) => setSymbol(e.target.value.toUpperCase())}
          placeholder="Символ (XAUUSD, EURUSD...)"
          className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500 uppercase"
        />
        <div className="flex gap-2">
          {(["buy", "sell"] as const).map((d) => (
            <button
              key={d}
              onClick={() => setDirection(d)}
              className={`flex-1 py-2 rounded-lg text-sm font-medium border transition-colors ${
                direction === d
                  ? d === "buy" ? "bg-green-700 border-green-600 text-white" : "bg-red-700 border-red-600 text-white"
                  : "bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-600"
              }`}
            >{d === "buy" ? "BUY" : "SELL"}</button>
          ))}
        </div>
      </div>

      {/* Risk */}
      <div className="bg-gray-900 border border-gray-800 rounded-xl p-5 space-y-4">
        <h3 className="text-sm font-semibold text-gray-300">Риск</h3>
        <div className="flex gap-2">
          <button onClick={() => setRiskMode("pct")} className={`flex-1 py-2 rounded-lg text-sm border transition-colors ${riskMode === "pct" ? "bg-blue-600 border-blue-600 text-white" : "bg-gray-800 border-gray-700 text-gray-400"}`}>% от баланса</button>
          <button onClick={() => setRiskMode("usd")} className={`flex-1 py-2 rounded-lg text-sm border transition-colors ${riskMode === "usd" ? "bg-blue-600 border-blue-600 text-white" : "bg-gray-800 border-gray-700 text-gray-400"}`}>Фиксированный $</button>
        </div>

        {riskMode === "pct" && (
          <>
            <div>
              <label className="block text-xs text-gray-400 mb-1">Счёт (для баланса)</label>
              <select value={accountId} onChange={(e) => setAccountId(e.target.value)}
                className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
              >
                <option value="">Ввести вручную</option>
                {accounts.map((a) => <option key={a.id} value={a.id}>{a.name} (${a.current_balance?.toFixed(0) ?? a.initial_balance})</option>)}
              </select>
            </div>
            {!accountId && (
              <div>
                <label className="block text-xs text-gray-400 mb-1">Баланс счёта ($)</label>
                <input type="number" value={balance} onChange={(e) => setBalance(e.target.value)} placeholder="10000"
                  className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
                />
              </div>
            )}
            <div>
              <label className="block text-xs text-gray-400 mb-2">Риск %</label>
              <div className="flex gap-2 mb-2">
                {QUICK_RISKS.map((r) => (
                  <button key={r} onClick={() => setRiskPct(r)}
                    className={`flex-1 py-1.5 rounded text-xs font-medium transition-colors ${riskPct === r ? "bg-blue-600 text-white" : "bg-gray-800 text-gray-400 hover:bg-gray-700"}`}
                  >{r}%</button>
                ))}
              </div>
              <input type="number" step="0.1" value={riskPct} onChange={(e) => setRiskPct(e.target.value)} placeholder="1"
                className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
              />
            </div>
          </>
        )}

        {riskMode === "usd" && (
          <div>
            <label className="block text-xs text-gray-400 mb-1">Риск ($)</label>
            <input type="number" value={riskUsd} onChange={(e) => setRiskUsd(e.target.value)} placeholder="100"
              className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
            />
          </div>
        )}
      </div>

      {/* Entry / SL / TP */}
      <div className="bg-gray-900 border border-gray-800 rounded-xl p-5 space-y-4">
        <h3 className="text-sm font-semibold text-gray-300">Уровни</h3>
        <div className="grid grid-cols-3 gap-3">
          <div>
            <label className="block text-xs text-gray-400 mb-1">Вход</label>
            <input type="number" step="any" value={entry} onChange={(e) => setEntry(e.target.value)} placeholder="2350.00"
              className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs text-gray-400 mb-1">Stop Loss</label>
            <input type="number" step="any" value={stopLoss} onChange={(e) => setStopLoss(e.target.value)} placeholder="2340.00"
              className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs text-gray-400 mb-1">Take Profit</label>
            <input type="number" step="any" value={takeProfit} onChange={(e) => setTakeProfit(e.target.value)} placeholder="2375.00"
              className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
            />
          </div>
        </div>
      </div>

      {/* Result */}
      {result && (
        <div className="bg-gray-900 border border-blue-800/50 rounded-xl p-5 space-y-4">
          <h3 className="text-sm font-semibold text-white">Результат</h3>
          <div className="grid grid-cols-2 gap-3">
            {result.lots !== null && (
              <div className="bg-blue-900/30 border border-blue-700/50 rounded-xl p-4 col-span-2 text-center">
                <p className="text-xs text-blue-300 mb-1">Размер позиции</p>
                <p className="text-4xl font-bold text-white">{result.lots.toFixed(2)}</p>
                <p className="text-sm text-blue-300 mt-1">лота</p>
              </div>
            )}
            <div className="bg-gray-800 rounded-xl p-3 text-center">
              <p className="text-xs text-gray-500 mb-1">SL в пипсах</p>
              <p className="text-lg font-bold text-red-400">{result.slPips.toFixed(1)}</p>
            </div>
            {result.tpPips && (
              <div className="bg-gray-800 rounded-xl p-3 text-center">
                <p className="text-xs text-gray-500 mb-1">TP в пипсах</p>
                <p className="text-lg font-bold text-green-400">{result.tpPips.toFixed(1)}</p>
              </div>
            )}
            {result.riskAmount !== null && (
              <div className="bg-gray-800 rounded-xl p-3 text-center">
                <p className="text-xs text-gray-500 mb-1">Риск $</p>
                <p className="text-lg font-bold text-red-400">${result.riskAmount.toFixed(2)}</p>
              </div>
            )}
            {result.tpUsd !== null && (
              <div className="bg-gray-800 rounded-xl p-3 text-center">
                <p className="text-xs text-gray-500 mb-1">Потенциал $</p>
                <p className="text-lg font-bold text-green-400">${result.tpUsd.toFixed(2)}</p>
              </div>
            )}
            {result.rr !== null && (
              <div className="bg-gray-800 rounded-xl p-3 text-center col-span-2">
                <p className="text-xs text-gray-500 mb-1">Risk/Reward</p>
                <p className={`text-2xl font-bold ${result.rr >= 2 ? "text-green-400" : result.rr >= 1 ? "text-yellow-400" : "text-red-400"}`}>
                  1 : {result.rr.toFixed(2)}
                </p>
              </div>
            )}
          </div>
          <p className="text-xs text-gray-600 text-center">
            Pip = {result.pip} · Contract = {result.contract} · Расчёт приблизительный
          </p>
        </div>
      )}
    </div>
  );
}
