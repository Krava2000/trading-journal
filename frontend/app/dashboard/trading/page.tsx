"use client";
import { useEffect, useState, useCallback, useRef } from "react";
import api from "@/lib/api";
import { ChevronDown, X, TrendingUp, TrendingDown, RefreshCw, AlertCircle, Settings, Zap, Star, StarOff } from "lucide-react";

// ── Types ──────────────────────────────────────────────────────────────────────
interface MT5Account { id: number; name: string; mt5_login: number; currency: string; current_balance: number | null; current_equity: number | null; }
interface Tick { symbol: string; bid: number; ask: number; spread: number; digits: number; point: number; tick_size: number; tick_value: number; min_lot: number; max_lot: number; lot_step: number; }
interface Position { ticket: number; symbol: string; type: "buy"|"sell"; volume: number; open_price: number; current_price: number; sl: number; tp: number; profit: number; swap: number; comment: string; }
interface PendingOrder { ticket: number; symbol: string; type: string; volume: number; price: number; sl: number; tp: number; comment: string; }
interface Defaults { slMode: "price"|"pips"|"usd"; tpMode: "price"|"pips"|"usd"; slValue: string; tpValue: string; volMode: "manual"|"auto"; volume: string; riskUsd: string; }

const DEFAULT_DEFAULTS: Defaults = { slMode: "pips", tpMode: "pips", slValue: "50", tpValue: "100", volMode: "manual", volume: "0.01", riskUsd: "50" };

const POPULAR_SYMBOLS = ["XAUUSD","EURUSD","GBPUSD","USDJPY","USDCHF","AUDUSD","USDCAD","NZDUSD","BTCUSD","US500","NAS100","GER40"];
const ORDER_TYPES = [
  { value:"buy",             label:"Buy",            pending:false },
  { value:"sell",            label:"Sell",           pending:false },
  { value:"buy_limit",       label:"Buy Limit",      pending:true  },
  { value:"sell_limit",      label:"Sell Limit",     pending:true  },
  { value:"buy_stop",        label:"Buy Stop",       pending:true  },
  { value:"sell_stop",       label:"Sell Stop",      pending:true  },
  { value:"buy_stop_limit",  label:"Buy SL",         pending:true  },
  { value:"sell_stop_limit", label:"Sell SL",        pending:true  },
];

// ── Calculations ──────────────────────────────────────────────────────────────
function pipValuePerLot(tick: Tick) {
  const tv = tick.tick_value || 1;
  const ts = tick.tick_size || tick.point || 0.00001;
  return (tv / ts) * tick.point;
}

function calcLotByRisk(tick: Tick, riskUsd: number, entryPrice: number, slPrice: number): number {
  const dist = Math.abs(entryPrice - slPrice);
  if (!dist) return 0;
  const ts = tick.tick_size || tick.point || 0.00001;
  const tv = tick.tick_value || 1;
  const lossPerLot = (dist / ts) * tv;
  if (!lossPerLot) return 0;
  const lots = riskUsd / lossPerLot;
  // round to lot_step
  const step = tick.lot_step;
  return Math.max(tick.min_lot, Math.round(lots / step) * step);
}

function calcSlPrice(tick: Tick, entry: number, isBuy: boolean, mode: string, value: number, volume: number): number | null {
  if (!value) return null;
  if (mode === "price") return value;
  if (mode === "pips") return isBuy ? entry - value * tick.point : entry + value * tick.point;
  if (mode === "usd") {
    const pvl = pipValuePerLot(tick);
    if (!pvl || !volume) return null;
    const dist = value / (volume * pvl / tick.point);
    return isBuy ? entry - dist : entry + dist;
  }
  return null;
}

function calcTpPrice(tick: Tick, entry: number, isBuy: boolean, mode: string, value: number, volume: number): number | null {
  if (!value) return null;
  if (mode === "price") return value;
  if (mode === "pips") return isBuy ? entry + value * tick.point : entry - value * tick.point;
  if (mode === "usd") {
    const pvl = pipValuePerLot(tick);
    if (!pvl || !volume) return null;
    const dist = value / (volume * pvl / tick.point);
    return isBuy ? entry + dist : entry - dist;
  }
  return null;
}

function priceToMode(tick: Tick, entry: number, priceAbs: number, isBuy: boolean, mode: string, volume: number): string {
  if (mode === "price") return priceAbs.toFixed(tick.digits);
  if (mode === "pips") {
    const pips = Math.abs(entry - priceAbs) / tick.point;
    return pips.toFixed(0);
  }
  if (mode === "usd") {
    const pvl = pipValuePerLot(tick);
    const pips = Math.abs(entry - priceAbs) / tick.point;
    return (pips * pvl * volume).toFixed(2);
  }
  return "";
}

const fmt = (v: number | null | undefined, digits = 5) => v != null ? v.toFixed(digits) : "—";
const modeBtn = (current: string, val: string, label: string, set: (v: any) => void) => (
  <button onClick={() => set(val)} className={`px-2 py-0.5 rounded text-xs transition-colors ${current === val ? "bg-blue-600 text-white" : "bg-gray-700 text-gray-400 hover:text-white"}`}>{label}</button>
);

// ── Component ─────────────────────────────────────────────────────────────────
export default function TradingPage() {
  const [accounts, setAccounts] = useState<MT5Account[]>([]);
  const [acct, setAcct] = useState<MT5Account | null>(null);

  const [symbol, setSymbol] = useState("XAUUSD");
  const [symbolSearch, setSymbolSearch] = useState("");
  const [allSymbols, setAllSymbols] = useState<string[]>([]);
  const [showSymbolDD, setShowSymbolDD] = useState(false);

  const [orderType, setOrderType] = useState("buy");
  const [customPrice, setCustomPrice] = useState("");

  // SL / TP state
  const [slMode, setSlMode] = useState<"price"|"pips"|"usd">("pips");
  const [tpMode, setTpMode] = useState<"price"|"pips"|"usd">("pips");
  const [slValue, setSlValue] = useState("50");
  const [tpValue, setTpValue] = useState("100");

  // Volume
  const [volMode, setVolMode] = useState<"manual"|"auto">("manual");
  const [volume, setVolume] = useState("0.01");
  const [riskUsd, setRiskUsd] = useState("50");

  const [comment, setComment] = useState("");
  const [stopLimitPrice, setStopLimitPrice] = useState("");

  const [tick, setTick] = useState<Tick | null>(null);
  const [positions, setPositions] = useState<Position[]>([]);
  const [pending, setPending] = useState<PendingOrder[]>([]);

  const [placing, setPlacing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [showDefaults, setShowDefaults] = useState(false);
  const [defaults, setDefaults] = useState<Defaults>(DEFAULT_DEFAULTS);
  const [favorites, setFavorites] = useState<string[]>(() => {
    try { return JSON.parse(localStorage.getItem("trading_favorites") || "[]"); } catch { return []; }
  });

  const tickRef = useRef<NodeJS.Timeout | null>(null);

  // Load accounts
  useEffect(() => {
    api.get("/trading/accounts").then(r => {
      setAccounts(r.data);
      if (r.data.length > 0) setAcct(r.data[0]);
    });
    const saved = localStorage.getItem("trading_defaults");
    if (saved) {
      try {
        const d: Defaults = JSON.parse(saved);
        setDefaults(d);
        setSlMode(d.slMode); setTpMode(d.tpMode);
        setSlValue(d.slValue); setTpValue(d.tpValue);
        setVolMode(d.volMode); setVolume(d.volume); setRiskUsd(d.riskUsd);
      } catch { /* ignore corrupted localStorage */ }
    }
  }, []);

  useEffect(() => {
    if (!acct) return;
    api.get(`/trading/symbols?account_id=${acct.id}`).then(r => setAllSymbols(r.data)).catch(() => {});
    refreshPositions();
  }, [acct]);

  // Tick polling
  const fetchTick = useCallback(async () => {
    if (!acct || !symbol) return;
    try {
      const r = await api.get(`/trading/tick/${symbol}?account_id=${acct.id}`);
      setTick(r.data);
    } catch { setTick(null); }
  }, [acct, symbol]);

  useEffect(() => {
    if (tickRef.current) clearInterval(tickRef.current);
    fetchTick();
    tickRef.current = setInterval(fetchTick, 2000);
    return () => { if (tickRef.current) clearInterval(tickRef.current); };
  }, [fetchTick]);

  async function refreshPositions() {
    if (!acct) return;
    try {
      const [p, o] = await Promise.all([
        api.get(`/trading/positions?account_id=${acct.id}`),
        api.get(`/trading/orders?account_id=${acct.id}`),
      ]);
      setPositions(p.data); setPending(o.data);
    } catch {}
  }

  // Derived values
  const isBuy = orderType.includes("buy");
  const isPending = ORDER_TYPES.find(o => o.value === orderType)?.pending ?? false;
  const isStopLimit = orderType.includes("stop_limit");

  const entryPrice = isPending && customPrice ? parseFloat(customPrice)
    : tick ? (isBuy ? tick.ask : tick.bid) : 0;

  const volNum = parseFloat(volume) || 0.01;
  const riskNum = parseFloat(riskUsd) || 50;
  const slNum = parseFloat(slValue) || 0;
  const tpNum = parseFloat(tpValue) || 0;

  const slPrice = tick && slNum ? calcSlPrice(tick, entryPrice, isBuy, slMode, slNum, volNum) : null;
  const tpPrice = tick && tpNum ? calcTpPrice(tick, entryPrice, isBuy, tpMode, tpNum, volNum) : null;

  const autoLots = tick && slPrice && volMode === "auto"
    ? calcLotByRisk(tick, riskNum, entryPrice, slPrice)
    : null;
  const effectiveLots = volMode === "auto" ? (autoLots ?? 0) : volNum;

  // $ risk display
  const ts = tick ? (tick.tick_size || tick.point || 0.00001) : 0.00001;
  const tv = tick ? (tick.tick_value || 1) : 1;
  const slRiskUsd = tick && slPrice && effectiveLots
    ? Math.abs(entryPrice - slPrice) / ts * tv * effectiveLots
    : null;
  const tpRewardUsd = tick && tpPrice && effectiveLots
    ? Math.abs(entryPrice - tpPrice) / ts * tv * effectiveLots
    : null;

  function toggleFavorite(sym: string) {
    setFavorites(prev => {
      const next = prev.includes(sym) ? prev.filter(s => s !== sym) : [...prev, sym];
      localStorage.setItem("trading_favorites", JSON.stringify(next));
      return next;
    });
  }

  function saveDefaults() {
    localStorage.setItem("trading_defaults", JSON.stringify(defaults));
    setShowDefaults(false);
  }

  function applyDefaults() {
    setSlMode(defaults.slMode); setTpMode(defaults.tpMode);
    setSlValue(defaults.slValue); setTpValue(defaults.tpValue);
    setVolMode(defaults.volMode); setVolume(defaults.volume); setRiskUsd(defaults.riskUsd);
  }

  async function placeOrder() {
    if (!acct || !tick) return;
    setPlacing(true); setError(null); setSuccess(null);
    try {
      const body: any = {
        account_id: acct.id,
        symbol,
        order_type: orderType,
        volume: parseFloat(effectiveLots.toFixed(2)),
        sl: slPrice ? parseFloat(slPrice.toFixed(tick.digits)) : null,
        tp: tpPrice ? parseFloat(tpPrice.toFixed(tick.digits)) : null,
        comment,
      };
      if (isPending) body.price = parseFloat(customPrice);
      if (isStopLimit) body.stop_limit_price = parseFloat(stopLimitPrice);

      const r = await api.post("/trading/order", body);
      setSuccess(`Ордер #${r.data.ticket} выставлен!`);
      setTimeout(() => setSuccess(null), 4000);
      refreshPositions();
    } catch (e: any) {
      setError(e?.response?.data?.detail || "Ошибка");
    } finally { setPlacing(false); }
  }

  async function closePosition(ticket: number) {
    if (!acct || !confirm(`Закрыть #${ticket}?`)) return;
    try { await api.delete(`/trading/position/${ticket}?account_id=${acct.id}`); refreshPositions(); }
    catch (e: any) { alert(e?.response?.data?.detail || "Ошибка"); }
  }
  async function cancelOrder(ticket: number) {
    if (!acct || !confirm(`Отменить #${ticket}?`)) return;
    try { await api.delete(`/trading/order/${ticket}?account_id=${acct.id}`); refreshPositions(); }
    catch (e: any) { alert(e?.response?.data?.detail || "Ошибка"); }
  }

  const filteredSymbols = (allSymbols.length > 0 ? allSymbols : POPULAR_SYMBOLS)
    .filter(s => s.toLowerCase().includes(symbolSearch.toLowerCase())).slice(0, 40);

  const digits = tick?.digits ?? 5;

  return (
    <div className="flex h-screen overflow-hidden">
      {/* Account sidebar */}
      <aside className="w-52 bg-gray-900 border-r border-gray-800 flex flex-col p-3 gap-2 overflow-y-auto shrink-0">
        <p className="text-xs text-gray-500 font-medium uppercase tracking-wider px-1 mb-1">Аккаунты</p>
        {accounts.map(a => (
          <button key={a.id} onClick={() => setAcct(a)}
            className={`text-left px-3 py-2.5 rounded-lg text-sm transition-colors ${acct?.id === a.id ? "bg-blue-600 text-white" : "bg-gray-800 hover:bg-gray-700 text-gray-300"}`}>
            <p className="font-medium truncate">{a.name}</p>
            <p className="text-xs opacity-70">#{a.mt5_login}</p>
            {a.current_balance != null && <p className="text-xs opacity-70">${a.current_balance.toLocaleString()}</p>}
          </button>
        ))}
        {accounts.length === 0 && <p className="text-xs text-gray-600 px-1">Нет MT5 аккаунтов</p>}
      </aside>

      {!acct ? (
        <div className="flex-1 flex items-center justify-center text-gray-500">Выберите аккаунт</div>
      ) : (
        <div className="flex-1 flex flex-col overflow-hidden">

          {/* Top bar */}
          <div className="bg-gray-900 border-b border-gray-800 px-5 py-2.5 flex items-center gap-5 shrink-0">
            {/* Symbol picker */}
            <div className="relative">
              <button onClick={() => setShowSymbolDD(v => !v)}
                className="flex items-center gap-1.5 bg-gray-800 hover:bg-gray-700 px-3 py-1.5 rounded-lg text-sm font-bold">
                {symbol} <ChevronDown size={13} />
              </button>
              {showSymbolDD && (
                <div className="absolute top-full left-0 mt-1 w-60 bg-gray-800 border border-gray-700 rounded-xl shadow-xl z-50">
                  <div className="p-2">
                    <input autoFocus value={symbolSearch} onChange={e => setSymbolSearch(e.target.value)}
                      placeholder="Поиск..." className="w-full bg-gray-700 rounded-lg px-3 py-1.5 text-sm outline-none" />
                  </div>
                  <div className="max-h-60 overflow-y-auto">
                    {filteredSymbols.map(s => (
                      <button key={s} onClick={() => { setSymbol(s); setShowSymbolDD(false); setSymbolSearch(""); }}
                        className={`w-full text-left px-4 py-1.5 text-sm hover:bg-gray-700 ${s === symbol ? "text-blue-400" : ""}`}>
                        {s}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* Bid / Ask */}
            {tick ? (
              <div className="flex items-center gap-5">
                <div><p className="text-xs text-gray-500">BID</p><p className="text-lg font-bold text-red-400">{fmt(tick.bid, digits)}</p></div>
                <div><p className="text-xs text-gray-500">ASK</p><p className="text-lg font-bold text-green-400">{fmt(tick.ask, digits)}</p></div>
                <div><p className="text-xs text-gray-500">SPREAD</p><p className="text-sm text-gray-400">{tick.spread}</p></div>
              </div>
            ) : <p className="text-sm text-gray-500">Загрузка...</p>}

            {/* Favorites bar */}
            <div className="flex items-center gap-1 border-l border-gray-800 pl-4 overflow-x-auto max-w-md">
              {favorites.map(fav => (
                <button key={fav} onClick={() => { setSymbol(fav); }}
                  className={`shrink-0 px-2.5 py-1 rounded-lg text-xs font-medium transition-colors ${
                    symbol === fav ? "bg-blue-600 text-white" : "bg-gray-800 hover:bg-gray-700 text-gray-300"
                  }`}>
                  {fav}
                </button>
              ))}
              <button onClick={() => toggleFavorite(symbol)} title={favorites.includes(symbol) ? "Убрать из избранного" : "Добавить в избранное"}
                className="shrink-0 p-1.5 rounded-lg hover:bg-gray-800 transition-colors text-gray-500 hover:text-yellow-400">
                {favorites.includes(symbol) ? <StarOff size={14} /> : <Star size={14} />}
              </button>
            </div>

            <div className="ml-auto flex items-center gap-3 text-xs text-gray-500">
              <span>{acct.name}</span>
              {acct.current_equity != null && <span className="bg-gray-800 px-2 py-1 rounded-full">Equity: ${acct.current_equity.toLocaleString()}</span>}
              <button onClick={refreshPositions} className="hover:text-white transition-colors"><RefreshCw size={13} /></button>
            </div>
          </div>

          <div className="flex-1 flex overflow-hidden">
            {/* Order panel */}
            <div className="w-80 border-r border-gray-800 bg-gray-950 flex flex-col overflow-y-auto shrink-0">
              <div className="p-4 space-y-4">

                {/* Order type */}
                <div>
                  <p className="text-xs text-gray-500 mb-2">Тип ордера</p>
                  <div className="grid grid-cols-2 gap-1">
                    {ORDER_TYPES.map(ot => (
                      <button key={ot.value} onClick={() => setOrderType(ot.value)}
                        className={`py-1.5 text-xs font-medium rounded-lg border transition-colors ${
                          orderType === ot.value
                            ? (ot.value.includes("buy") ? "bg-blue-600 border-transparent text-white" : "bg-red-600 border-transparent text-white")
                            : "bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-600"
                        }`}>
                        {ot.label}
                      </button>
                    ))}
                  </div>
                </div>

                {/* Pending price */}
                {isPending && (
                  <div>
                    <label className="text-xs text-gray-500 mb-1 block">{isStopLimit ? "Цена Stop" : "Цена"}</label>
                    <input type="number" value={customPrice} onChange={e => setCustomPrice(e.target.value)}
                      placeholder={tick ? fmt(isBuy ? tick.ask : tick.bid, digits) : "0.00000"}
                      step={tick?.point} className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500" />
                    {isStopLimit && (
                      <input type="number" value={stopLimitPrice} onChange={e => setStopLimitPrice(e.target.value)}
                        placeholder="Цена Limit" step={tick?.point}
                        className="w-full mt-2 bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500" />
                    )}
                  </div>
                )}

                {/* Volume */}
                <div>
                  <div className="flex items-center justify-between mb-1">
                    <label className="text-xs text-gray-500">Объём</label>
                    <div className="flex gap-1">
                      {modeBtn(volMode, "manual", "Ручной", setVolMode)}
                      {modeBtn(volMode, "auto", "Авто $", setVolMode)}
                    </div>
                  </div>
                  {volMode === "manual" ? (
                    <>
                      <div className="flex items-center gap-2">
                        <button onClick={() => setVolume(v => Math.max(tick?.min_lot ?? 0.01, parseFloat(v) - (tick?.lot_step ?? 0.01)).toFixed(2))}
                          className="bg-gray-800 hover:bg-gray-700 w-8 h-8 rounded-lg text-lg flex items-center justify-center">−</button>
                        <input type="number" value={volume} onChange={e => setVolume(e.target.value)}
                          step={tick?.lot_step ?? 0.01} min={tick?.min_lot ?? 0.01}
                          className="flex-1 bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm text-center font-bold focus:outline-none focus:border-blue-500" />
                        <button onClick={() => setVolume(v => (parseFloat(v) + (tick?.lot_step ?? 0.01)).toFixed(2))}
                          className="bg-gray-800 hover:bg-gray-700 w-8 h-8 rounded-lg text-lg flex items-center justify-center">+</button>
                      </div>
                      <div className="flex gap-1 mt-1.5">
                        {[0.01, 0.05, 0.1, 0.25, 0.5, 1.0].map(v => (
                          <button key={v} onClick={() => setVolume(v.toFixed(2))}
                            className="flex-1 text-xs py-1 bg-gray-800 hover:bg-gray-700 rounded text-gray-400">{v}</button>
                        ))}
                      </div>
                    </>
                  ) : (
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="text-gray-400 text-sm">$</span>
                        <input type="number" value={riskUsd} onChange={e => setRiskUsd(e.target.value)}
                          placeholder="50" className="flex-1 bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500" />
                      </div>
                      {autoLots != null && (
                        <p className="text-xs text-blue-400 mt-1">
                          = {autoLots.toFixed(2)} лот{!slPrice ? " (укажите SL)" : ""}
                        </p>
                      )}
                    </div>
                  )}
                </div>

                {/* SL */}
                <div>
                  <div className="flex items-center justify-between mb-1">
                    <label className="text-xs text-red-400">Stop Loss</label>
                    <div className="flex gap-1">
                      {modeBtn(slMode, "price", "Цена", setSlMode)}
                      {modeBtn(slMode, "pips", "Пипсы", setSlMode)}
                      {modeBtn(slMode, "usd", "$", setSlMode)}
                    </div>
                  </div>
                  <input type="number" value={slValue} onChange={e => setSlValue(e.target.value)}
                    placeholder={slMode === "price" ? "0.00000" : slMode === "pips" ? "50" : "50"}
                    className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-red-500" />
                  {slPrice != null && (
                    <div className="flex justify-between text-xs mt-1 text-gray-500">
                      <span>→ {fmt(slPrice, digits)}</span>
                      {slRiskUsd != null && <span className="text-red-400">−${slRiskUsd.toFixed(2)}</span>}
                    </div>
                  )}
                </div>

                {/* TP */}
                <div>
                  <div className="flex items-center justify-between mb-1">
                    <label className="text-xs text-green-400">Take Profit</label>
                    <div className="flex gap-1">
                      {modeBtn(tpMode, "price", "Цена", setTpMode)}
                      {modeBtn(tpMode, "pips", "Пипсы", setTpMode)}
                      {modeBtn(tpMode, "usd", "$", setTpMode)}
                    </div>
                  </div>
                  <input type="number" value={tpValue} onChange={e => setTpValue(e.target.value)}
                    placeholder={tpMode === "price" ? "0.00000" : tpMode === "pips" ? "100" : "100"}
                    className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-green-500" />
                  {tpPrice != null && (
                    <div className="flex justify-between text-xs mt-1 text-gray-500">
                      <span>→ {fmt(tpPrice, digits)}</span>
                      {tpRewardUsd != null && <span className="text-green-400">+${tpRewardUsd.toFixed(2)}</span>}
                    </div>
                  )}
                </div>

                {/* RR ratio */}
                {slRiskUsd != null && tpRewardUsd != null && slRiskUsd > 0 && (
                  <div className="bg-gray-900 rounded-lg px-3 py-2 text-xs flex justify-between items-center">
                    <span className="text-gray-500">Risk / Reward</span>
                    <span className="font-bold text-white">1 : {(tpRewardUsd / slRiskUsd).toFixed(2)}</span>
                  </div>
                )}

                {/* Comment */}
                <div>
                  <label className="text-xs text-gray-500 mb-1 block">Комментарий</label>
                  <input value={comment} onChange={e => setComment(e.target.value)} placeholder="Опционально"
                    className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500" />
                </div>

                {/* Error / Success */}
                {error && (
                  <div className="flex gap-2 bg-red-900/30 border border-red-800 rounded-lg p-3 text-xs text-red-300">
                    <AlertCircle size={13} className="mt-0.5 shrink-0" />{error}
                  </div>
                )}
                {success && <div className="bg-green-900/30 border border-green-800 rounded-lg p-3 text-xs text-green-300">{success}</div>}

                {/* Place button */}
                <button onClick={placeOrder} disabled={placing || !tick}
                  className={`w-full py-3 rounded-xl font-bold text-sm transition-colors disabled:opacity-50 flex items-center justify-center gap-2 ${
                    isBuy ? "bg-blue-600 hover:bg-blue-700" : "bg-red-600 hover:bg-red-700"
                  } text-white`}>
                  {placing ? <RefreshCw size={14} className="animate-spin" /> : (isBuy ? <TrendingUp size={14} /> : <TrendingDown size={14} />)}
                  {isPending
                    ? `Выставить ${ORDER_TYPES.find(o => o.value === orderType)?.label}`
                    : `${isBuy ? "Buy" : "Sell"} ${effectiveLots.toFixed(2)} ${symbol}`}
                </button>

                {/* Entry/SL/TP summary */}
                {tick && (
                  <div className="text-xs text-gray-600 space-y-0.5 text-center">
                    <p>Entry: {fmt(entryPrice, digits)}</p>
                    {slPrice && <p className="text-red-700">SL: {fmt(slPrice, digits)}</p>}
                    {tpPrice && <p className="text-green-700">TP: {fmt(tpPrice, digits)}</p>}
                  </div>
                )}

                {/* Defaults / Quick */}
                <div className="border-t border-gray-800 pt-3 flex gap-2">
                  <button onClick={() => setShowDefaults(v => !v)}
                    className="flex-1 flex items-center justify-center gap-1.5 text-xs py-2 bg-gray-800 hover:bg-gray-700 rounded-lg text-gray-400 transition-colors">
                    <Settings size={12} /> Настройки по умолчанию
                  </button>
                  <button onClick={applyDefaults}
                    className="flex items-center gap-1 text-xs py-2 px-3 bg-gray-800 hover:bg-gray-700 rounded-lg text-gray-400 transition-colors">
                    <Zap size={12} /> Применить
                  </button>
                </div>

                {/* Defaults panel */}
                {showDefaults && (
                  <div className="bg-gray-900 border border-gray-700 rounded-xl p-4 space-y-3 text-xs">
                    <p className="font-semibold text-gray-300">Настройки по умолчанию</p>
                    <div>
                      <label className="text-gray-500 mb-1 block">SL по умолчанию</label>
                      <div className="flex gap-1 mb-1.5">
                        {modeBtn(defaults.slMode, "pips", "Пипсы", v => setDefaults(d => ({...d, slMode: v})))}
                        {modeBtn(defaults.slMode, "usd",  "$",     v => setDefaults(d => ({...d, slMode: v})))}
                      </div>
                      <input type="number" value={defaults.slValue} onChange={e => setDefaults(d => ({...d, slValue: e.target.value}))}
                        className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-1.5 focus:outline-none" />
                    </div>
                    <div>
                      <label className="text-gray-500 mb-1 block">TP по умолчанию</label>
                      <div className="flex gap-1 mb-1.5">
                        {modeBtn(defaults.tpMode, "pips", "Пипсы", v => setDefaults(d => ({...d, tpMode: v})))}
                        {modeBtn(defaults.tpMode, "usd",  "$",     v => setDefaults(d => ({...d, tpMode: v})))}
                      </div>
                      <input type="number" value={defaults.tpValue} onChange={e => setDefaults(d => ({...d, tpValue: e.target.value}))}
                        className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-1.5 focus:outline-none" />
                    </div>
                    <div>
                      <label className="text-gray-500 mb-1 block">Объём по умолчанию</label>
                      <div className="flex gap-1 mb-1.5">
                        {modeBtn(defaults.volMode, "manual", "Ручной", v => setDefaults(d => ({...d, volMode: v})))}
                        {modeBtn(defaults.volMode, "auto",   "Авто $", v => setDefaults(d => ({...d, volMode: v})))}
                      </div>
                      {defaults.volMode === "manual"
                        ? <input type="number" value={defaults.volume} onChange={e => setDefaults(d => ({...d, volume: e.target.value}))}
                            className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-1.5 focus:outline-none" />
                        : <input type="number" value={defaults.riskUsd} onChange={e => setDefaults(d => ({...d, riskUsd: e.target.value}))}
                            placeholder="Риск в $" className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-1.5 focus:outline-none" />
                      }
                    </div>
                    <button onClick={saveDefaults} className="w-full py-2 bg-blue-600 hover:bg-blue-700 rounded-lg text-white font-medium transition-colors">
                      Сохранить
                    </button>
                  </div>
                )}
              </div>
            </div>

            {/* Positions + Orders */}
            <div className="flex-1 overflow-y-auto p-5 space-y-6">
              <div>
                <div className="flex items-center justify-between mb-3">
                  <h3 className="font-semibold text-sm">Открытые позиции <span className="text-gray-500 ml-1">{positions.length}</span></h3>
                  <button onClick={refreshPositions} className="text-xs text-gray-500 hover:text-white flex items-center gap-1 transition-colors">
                    <RefreshCw size={11} /> Обновить
                  </button>
                </div>
                {positions.length === 0 ? <p className="text-sm text-gray-600">Нет открытых позиций</p> : (
                  <div className="space-y-2">
                    {positions.map(pos => (
                      <div key={pos.ticket} className="bg-gray-900 border border-gray-800 rounded-xl p-4 flex items-center gap-4">
                        <div className={`text-xs font-bold px-2 py-0.5 rounded ${pos.type === "buy" ? "bg-blue-900 text-blue-300" : "bg-red-900 text-red-300"}`}>
                          {pos.type.toUpperCase()}
                        </div>
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-3">
                            <span className="font-semibold text-sm">{pos.symbol}</span>
                            <span className="text-xs text-gray-500">{pos.volume} лот</span>
                          </div>
                          <div className="flex gap-4 text-xs text-gray-500 mt-1 flex-wrap">
                            <span>Откр: {pos.open_price.toFixed(digits)}</span>
                            <span>Тек: {pos.current_price.toFixed(digits)}</span>
                            {pos.sl > 0 && <span className="text-red-400">SL: {pos.sl.toFixed(digits)}</span>}
                            {pos.tp > 0 && <span className="text-green-400">TP: {pos.tp.toFixed(digits)}</span>}
                          </div>
                        </div>
                        <div className="text-right shrink-0">
                          <p className={`font-bold text-sm ${pos.profit >= 0 ? "text-green-400" : "text-red-400"}`}>
                            {pos.profit >= 0 ? "+" : ""}{pos.profit.toFixed(2)}
                          </p>
                          <p className="text-xs text-gray-600">#{pos.ticket}</p>
                        </div>
                        <button onClick={() => closePosition(pos.ticket)} className="text-gray-600 hover:text-red-400 transition-colors shrink-0"><X size={16} /></button>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {pending.length > 0 && (
                <div>
                  <h3 className="font-semibold text-sm mb-3">Отложенные ордера <span className="text-gray-500 ml-1">{pending.length}</span></h3>
                  <div className="space-y-2">
                    {pending.map(ord => (
                      <div key={ord.ticket} className="bg-gray-900 border border-gray-800 rounded-xl p-4 flex items-center gap-4">
                        <div className="text-xs font-bold px-2 py-0.5 rounded bg-yellow-900 text-yellow-300">{ord.type}</div>
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-3">
                            <span className="font-semibold text-sm">{ord.symbol}</span>
                            <span className="text-xs text-gray-500">{ord.volume} лот</span>
                          </div>
                          <div className="flex gap-4 text-xs text-gray-500 mt-1">
                            <span>Цена: {ord.price.toFixed(digits)}</span>
                            {ord.sl > 0 && <span className="text-red-400">SL: {ord.sl.toFixed(digits)}</span>}
                            {ord.tp > 0 && <span className="text-green-400">TP: {ord.tp.toFixed(digits)}</span>}
                          </div>
                        </div>
                        <p className="text-xs text-gray-600 shrink-0">#{ord.ticket}</p>
                        <button onClick={() => cancelOrder(ord.ticket)} className="text-gray-600 hover:text-red-400 transition-colors shrink-0"><X size={16} /></button>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
