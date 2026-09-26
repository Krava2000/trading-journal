"use client";
import { useEffect, useState, useCallback, useRef } from "react";
import api from "@/lib/api";
import { notifyError, getErrorMessage } from "@/lib/errors";
import { ChevronDown, X, TrendingUp, TrendingDown, RefreshCw, AlertCircle, Settings, Zap, Star, StarOff } from "lucide-react";
import { useT } from "@/lib/useT";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { useCurrency } from "@/lib/useCurrency";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { currencySymbol } from "@/lib/currencies";

// ── Types ──────────────────────────────────────────────────────────────────────
interface MT5Account { id: number; name: string; mt5_login: number; currency: string; current_balance: number | null; current_equity: number | null; }
interface Tick { symbol: string; bid: number; ask: number; spread: number; digits: number; point: number; tick_size: number; tick_value: number; min_lot: number; max_lot: number; lot_step: number; }
interface Position { ticket: number; symbol: string; type: "buy"|"sell"; volume: number; open_price: number; current_price: number; sl: number; tp: number; profit: number; swap: number; comment: string; }
interface PendingOrder { ticket: number; symbol: string; type: string; volume: number; price: number; sl: number; tp: number; comment: string; }
interface Defaults { slMode: string; tpMode: string; slValue: string; tpValue: string; volMode: string; volume: string; riskUsd: string; }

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
const modeBtn = (current: string, val: string, label: string, set: (v: string) => void) => (
  <Button variant={current === val ? "default" : "ghost"} size="xs" onClick={() => set(val)} className={current === val ? "" : "text-muted-foreground"}>{label}</Button>
);

// ── Component ─────────────────────────────────────────────────────────────────
export default function TradingPage() {
  const t = useT();
  const confirm = useConfirm();
  const { symbol: currSym, convert } = useCurrency();
  const [accounts, setAccounts] = useState<MT5Account[]>([]);
  const [acct, setAcct] = useState<MT5Account | null>(null);

  const [symbol, setSymbol] = useState("XAUUSD");
  const [symbolSearch, setSymbolSearch] = useState("");
  const [allSymbols, setAllSymbols] = useState<string[]>([]);
  const [showSymbolDD, setShowSymbolDD] = useState(false);

  const [orderType, setOrderType] = useState("buy");
  const [customPrice, setCustomPrice] = useState("");

  // SL / TP state
  const [slMode, setSlMode] = useState<string>("pips");
  const [tpMode, setTpMode] = useState<string>("pips");
  const [slValue, setSlValue] = useState("50");
  const [tpValue, setTpValue] = useState("100");

  // Volume
  const [volMode, setVolMode] = useState<string>("manual");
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
  const [mobilePane, setMobilePane] = useState<"ticket" | "positions">("ticket");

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

  // Risk/reward preview. MT5's tick_value is in the account's deposit
  // currency, so these amounts are too (the *Usd names are historical).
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
      const body: Record<string, unknown> = {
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
      setSuccess(t("trading.orderPlaced", { ticket: String(r.data.ticket) }));
      setTimeout(() => setSuccess(null), 4000);
      refreshPositions();
    } catch (e: unknown) {
      setError(getErrorMessage(e, "trading.error"));
    } finally { setPlacing(false); }
  }

  async function closePosition(ticket: number) {
    if (!acct) return;
    const ok = await confirm({ description: t("trading.confirmClose", { ticket: String(ticket) }), variant: "destructive" });
    if (!ok) return;
    try { await api.delete(`/trading/position/${ticket}?account_id=${acct.id}`); refreshPositions(); }
    catch (e: unknown) { notifyError(e, "trading.error"); }
  }
  async function cancelOrder(ticket: number) {
    if (!acct) return;
    const ok = await confirm({ description: t("trading.confirmCancel", { ticket: String(ticket) }) });
    if (!ok) return;
    try { await api.delete(`/trading/order/${ticket}?account_id=${acct.id}`); refreshPositions(); }
    catch (e: unknown) { notifyError(e, "trading.error"); }
  }

  const filteredSymbols = (allSymbols.length > 0 ? allSymbols : POPULAR_SYMBOLS)
    .filter(s => s.toLowerCase().includes(symbolSearch.toLowerCase())).slice(0, 40);

  const digits = tick?.digits ?? 5;

  return (
    <div className="flex flex-col md:flex-row h-[calc(100dvh-var(--app-top)-var(--app-bottom))] md:h-screen overflow-hidden">
      {/* Mobile: horizontal account chips */}
      <div className="md:hidden flex gap-2 overflow-x-auto no-scrollbar border-b border-border bg-card p-2 shrink-0">
        {accounts.map(a => (
          <Button key={a.id} variant={acct?.id === a.id ? "default" : "outline"} size="sm"
            onClick={() => setAcct(a)} className="shrink-0">
            {a.name}
          </Button>
        ))}
        {accounts.length === 0 && <p className="text-xs text-muted-foreground px-1 py-1.5">{t("trading.noMt5")}</p>}
      </div>

      {/* Account sidebar */}
      <aside className="hidden md:flex w-52 bg-card border-r border-border flex-col p-3 gap-2 overflow-y-auto shrink-0">
        <p className="text-xs text-muted-foreground font-medium uppercase tracking-wider px-1 mb-1">{t("trading.accounts")}</p>
        {accounts.map(a => (
          <Button key={a.id} variant={acct?.id === a.id ? "default" : "outline"} onClick={() => setAcct(a)}
            className={`h-auto text-left justify-start px-3 py-2.5 flex flex-col items-start ${acct?.id === a.id ? "" : "text-muted-foreground"}`}>
            <p className="font-medium truncate w-full">{a.name}</p>
            <p className="text-xs opacity-70">#{a.mt5_login}</p>
            {a.current_balance != null && <p className="text-xs opacity-70">{currencySymbol(a.currency)}{a.current_balance.toLocaleString()}</p>}
          </Button>
        ))}
        {accounts.length === 0 && <p className="text-xs text-muted-foreground px-1">{t("trading.noMt5")}</p>}
      </aside>

      {!acct ? (
        <div className="flex-1 flex items-center justify-center text-muted-foreground">{t("trading.selectAccount")}</div>
      ) : (
        <div className="flex-1 flex flex-col overflow-hidden">

          {/* Top bar */}
          <div className="bg-card border-b border-border px-3 sm:px-5 py-2 sm:py-2.5 flex items-center gap-3 sm:gap-5 flex-wrap shrink-0">
            {/* Symbol picker */}
            <div className="relative">
              <Button variant="outline" size="sm" onClick={() => setShowSymbolDD(v => !v)}
                className="flex items-center gap-1.5 font-bold">
                {symbol} <ChevronDown size={13} />
              </Button>
              {showSymbolDD && (
                <Card className="absolute top-full left-0 mt-1 w-60 z-50 shadow-xl">
                  <CardContent className="p-2">
                    <Input autoFocus value={symbolSearch} onChange={e => setSymbolSearch(e.target.value)}
                      placeholder={t("trading.search")} className="mb-2" />
                    <div className="max-h-60 overflow-y-auto">
                      {filteredSymbols.map(s => (
                        <Button key={s} variant="ghost" size="sm" onClick={() => { setSymbol(s); setShowSymbolDD(false); setSymbolSearch(""); }}
                          className={`w-full justify-start ${s === symbol ? "text-blue-400" : ""}`}>
                          {s}
                        </Button>
                      ))}
                    </div>
                  </CardContent>
                </Card>
              )}
            </div>

            {/* Bid / Ask */}
            {tick ? (
              <div className="flex items-center gap-5">
                <div><p className="text-xs text-muted-foreground">BID</p><p className="text-base sm:text-lg font-bold text-red-400">{fmt(tick.bid, digits)}</p></div>
                <div><p className="text-xs text-muted-foreground">ASK</p><p className="text-base sm:text-lg font-bold text-green-400">{fmt(tick.ask, digits)}</p></div>
                <div><p className="text-xs text-muted-foreground">SPREAD</p><p className="text-sm text-muted-foreground">{tick.spread}</p></div>
              </div>
            ) : <p className="text-sm text-muted-foreground">{t("common.loading")}</p>}

            {/* Favorites bar */}
            <div className="flex items-center gap-1 border-l border-border pl-4 overflow-x-auto no-scrollbar max-w-[40vw] sm:max-w-md">
              {favorites.map(fav => (
                <Button key={fav} variant={symbol === fav ? "default" : "outline"} size="xs" onClick={() => { setSymbol(fav); }}
                  className="shrink-0">
                  {fav}
                </Button>
              ))}
              <Button variant="ghost" size="icon-xs" onClick={() => toggleFavorite(symbol)} title={favorites.includes(symbol) ? t("trading.removeFav") : t("trading.addFav")}
                className="shrink-0 text-muted-foreground hover:text-yellow-400">
                {favorites.includes(symbol) ? <StarOff size={14} /> : <Star size={14} />}
              </Button>
            </div>

            <div className="ml-auto flex items-center gap-3 text-xs text-muted-foreground">
              <span>{acct.name}</span>
              {acct.current_equity != null && <Badge variant="secondary">Equity: ${acct.current_equity.toLocaleString()}</Badge>}
              <Button variant="ghost" size="icon-xs" onClick={refreshPositions}><RefreshCw size={13} /></Button>
            </div>
          </div>

          {/* Mobile: Ticket | Positions switcher */}
          <div className="md:hidden flex border-b border-border bg-card shrink-0">
            {(["ticket", "positions"] as const).map(p => (
              <button key={p} type="button" onClick={() => setMobilePane(p)} aria-pressed={mobilePane === p}
                className={`flex-1 py-2.5 text-sm font-medium border-b-2 transition-colors ${
                  mobilePane === p ? "border-primary text-foreground" : "border-transparent text-muted-foreground"
                }`}>
                {p === "ticket" ? t("trading.ticket") : `${t("trading.openPositions")} (${positions.length + pending.length})`}
              </button>
            ))}
          </div>

          <div className="flex-1 flex overflow-hidden">
            {/* Order panel */}
            <div className={`${mobilePane === "ticket" ? "flex" : "hidden"} md:flex w-full md:w-80 md:border-r border-border bg-card/50 flex-col overflow-y-auto shrink-0`}>
              <div className="p-4 space-y-4">

                {/* Order type */}
                <div>
                  <Label className="text-xs text-muted-foreground mb-2 block">{t("trading.orderType")}</Label>
                  <div className="grid grid-cols-2 gap-1">
                    {ORDER_TYPES.map(ot => (
                      <Button key={ot.value} variant={orderType === ot.value ? "default" : "outline"} size="sm"
                        onClick={() => setOrderType(ot.value)}
                        className={
                          orderType === ot.value
                            ? (ot.value.includes("buy") ? "bg-blue-600 hover:bg-blue-700 text-white border-transparent" : "bg-red-600 hover:bg-red-700 text-white border-transparent")
                            : "text-muted-foreground"
                        }>
                        {ot.label}
                      </Button>
                    ))}
                  </div>
                </div>

                {/* Pending price */}
                {isPending && (
                  <div>
                    <Label className="text-xs text-muted-foreground mb-1 block">{isStopLimit ? t("trading.stopPrice") : t("trading.price")}</Label>
                    <Input type="number" value={customPrice} onChange={e => setCustomPrice(e.target.value)}
                      placeholder={tick ? fmt(isBuy ? tick.ask : tick.bid, digits) : "0.00000"}
                      step={tick?.point} />
                    {isStopLimit && (
                      <Input type="number" value={stopLimitPrice} onChange={e => setStopLimitPrice(e.target.value)}
                        placeholder={t("trading.limitPrice")} step={tick?.point} className="mt-2" />
                    )}
                  </div>
                )}

                {/* Volume */}
                <div>
                  <div className="flex items-center justify-between mb-1">
                    <Label className="text-xs text-muted-foreground">{t("trading.volume")}</Label>
                    <div className="flex gap-1">
                      {modeBtn(volMode, "manual", t("trading.manual"), setVolMode)}
                      {modeBtn(volMode, "auto", t("trading.autoUsd"), setVolMode)}
                    </div>
                  </div>
                  {volMode === "manual" ? (
                    <>
                      <div className="flex items-center gap-2">
                        <Button variant="outline" size="icon" onClick={() => setVolume(v => Math.max(tick?.min_lot ?? 0.01, parseFloat(v) - (tick?.lot_step ?? 0.01)).toFixed(2))}
                          className="text-lg">{"−"}</Button>
                        <Input type="number" value={volume} onChange={e => setVolume(e.target.value)}
                          step={tick?.lot_step ?? 0.01} min={tick?.min_lot ?? 0.01}
                          className="flex-1 text-center font-bold" />
                        <Button variant="outline" size="icon" onClick={() => setVolume(v => (parseFloat(v) + (tick?.lot_step ?? 0.01)).toFixed(2))}
                          className="text-lg">+</Button>
                      </div>
                      <div className="flex gap-1 mt-1.5">
                        {[0.01, 0.05, 0.1, 0.25, 0.5, 1.0].map(v => (
                          <Button key={v} variant="ghost" size="xs" onClick={() => setVolume(v.toFixed(2))}
                            className="flex-1 text-muted-foreground">{v}</Button>
                        ))}
                      </div>
                    </>
                  ) : (
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="text-muted-foreground text-sm">$</span>
                        <Input type="number" value={riskUsd} onChange={e => setRiskUsd(e.target.value)}
                          placeholder="50" className="flex-1" />
                      </div>
                      {autoLots != null && (
                        <p className="text-xs text-blue-400 mt-1">
                          = {autoLots.toFixed(2)} {t("trading.lot")}{!slPrice ? ` (${t("trading.specifySl")})` : ""}
                        </p>
                      )}
                    </div>
                  )}
                </div>

                {/* SL */}
                <div>
                  <div className="flex items-center justify-between mb-1">
                    <Label className="text-xs text-red-400">Stop Loss</Label>
                    <div className="flex gap-1">
                      {modeBtn(slMode, "price", t("trading.priceSl"), setSlMode)}
                      {modeBtn(slMode, "pips", t("trading.pips"), setSlMode)}
                      {modeBtn(slMode, "usd", "$", setSlMode)}
                    </div>
                  </div>
                  <Input type="number" value={slValue} onChange={e => setSlValue(e.target.value)}
                    placeholder={slMode === "price" ? "0.00000" : slMode === "pips" ? "50" : "50"} />
                  {slPrice != null && (
                    <div className="flex justify-between text-xs mt-1 text-muted-foreground">
                      <span>{"→"} {fmt(slPrice, digits)}</span>
                      {slRiskUsd != null && <span className="text-red-400">{"−"}{currSym}{convert(slRiskUsd, acct?.currency).toFixed(2)}</span>}
                    </div>
                  )}
                </div>

                {/* TP */}
                <div>
                  <div className="flex items-center justify-between mb-1">
                    <Label className="text-xs text-green-400">Take Profit</Label>
                    <div className="flex gap-1">
                      {modeBtn(tpMode, "price", t("trading.priceSl"), setTpMode)}
                      {modeBtn(tpMode, "pips", t("trading.pips"), setTpMode)}
                      {modeBtn(tpMode, "usd", "$", setTpMode)}
                    </div>
                  </div>
                  <Input type="number" value={tpValue} onChange={e => setTpValue(e.target.value)}
                    placeholder={tpMode === "price" ? "0.00000" : tpMode === "pips" ? "100" : "100"} />
                  {tpPrice != null && (
                    <div className="flex justify-between text-xs mt-1 text-muted-foreground">
                      <span>{"→"} {fmt(tpPrice, digits)}</span>
                      {tpRewardUsd != null && <span className="text-green-400">+{currSym}{convert(tpRewardUsd, acct?.currency).toFixed(2)}</span>}
                    </div>
                  )}
                </div>

                {/* RR ratio */}
                {slRiskUsd != null && tpRewardUsd != null && slRiskUsd > 0 && (
                  <Card>
                    <CardContent className="px-3 py-2 text-xs flex justify-between items-center">
                      <span className="text-muted-foreground">Risk / Reward</span>
                      <span className="font-bold text-foreground">1 : {(tpRewardUsd / slRiskUsd).toFixed(2)}</span>
                    </CardContent>
                  </Card>
                )}

                {/* Comment */}
                <div>
                  <Label className="text-xs text-muted-foreground mb-1 block">{t("trading.comment")}</Label>
                  <Input value={comment} onChange={e => setComment(e.target.value)} placeholder={t("trading.optional")} />
                </div>

                {/* Error / Success */}
                {error && (
                  <div className="flex gap-2 bg-red-900/30 border border-red-800 rounded-lg p-3 text-xs text-red-300">
                    <AlertCircle size={13} className="mt-0.5 shrink-0" />{error}
                  </div>
                )}
                {success && <div className="bg-green-900/30 border border-green-800 rounded-lg p-3 text-xs text-green-300">{success}</div>}

                {/* Place button */}
                <Button onClick={placeOrder} disabled={placing || !tick}
                  className={`w-full py-3 h-auto font-bold text-sm ${
                    isBuy ? "bg-blue-600 hover:bg-blue-700" : "bg-red-600 hover:bg-red-700"
                  } text-white`}>
                  {placing ? <RefreshCw size={14} className="animate-spin" /> : (isBuy ? <TrendingUp size={14} /> : <TrendingDown size={14} />)}
                  {isPending
                    ? `${t("trading.place")} ${ORDER_TYPES.find(o => o.value === orderType)?.label}`
                    : `${isBuy ? "Buy" : "Sell"} ${effectiveLots.toFixed(2)} ${symbol}`}
                </Button>

                {/* Entry/SL/TP summary */}
                {tick && (
                  <div className="text-xs text-muted-foreground space-y-0.5 text-center">
                    <p>Entry: {fmt(entryPrice, digits)}</p>
                    {slPrice && <p className="text-red-700">SL: {fmt(slPrice, digits)}</p>}
                    {tpPrice && <p className="text-green-700">TP: {fmt(tpPrice, digits)}</p>}
                  </div>
                )}

                {/* Defaults / Quick */}
                <Separator />
                <div className="pt-1 flex gap-2">
                  <Button variant="outline" size="sm" onClick={() => setShowDefaults(v => !v)}
                    className="flex-1 text-muted-foreground">
                    <Settings size={12} /> {t("trading.defaultSettings")}
                  </Button>
                  <Button variant="outline" size="sm" onClick={applyDefaults}
                    className="text-muted-foreground">
                    <Zap size={12} /> {t("trading.apply")}
                  </Button>
                </div>

                {/* Defaults panel */}
                {showDefaults && (
                  <Card>
                    <CardHeader className="p-4 pb-2">
                      <CardTitle className="text-xs font-semibold">{t("trading.defaultSettings")}</CardTitle>
                    </CardHeader>
                    <CardContent className="p-4 pt-0 space-y-3 text-xs">
                      <div>
                        <Label className="text-muted-foreground mb-1 block">{t("trading.defaultSl")}</Label>
                        <div className="flex gap-1 mb-1.5">
                          {modeBtn(defaults.slMode, "pips", t("trading.pips"), v => setDefaults(d => ({...d, slMode: v})))}
                          {modeBtn(defaults.slMode, "usd",  "$",     v => setDefaults(d => ({...d, slMode: v})))}
                        </div>
                        <Input type="number" value={defaults.slValue} onChange={e => setDefaults(d => ({...d, slValue: e.target.value}))} />
                      </div>
                      <div>
                        <Label className="text-muted-foreground mb-1 block">{t("trading.defaultTp")}</Label>
                        <div className="flex gap-1 mb-1.5">
                          {modeBtn(defaults.tpMode, "pips", t("trading.pips"), v => setDefaults(d => ({...d, tpMode: v})))}
                          {modeBtn(defaults.tpMode, "usd",  "$",     v => setDefaults(d => ({...d, tpMode: v})))}
                        </div>
                        <Input type="number" value={defaults.tpValue} onChange={e => setDefaults(d => ({...d, tpValue: e.target.value}))} />
                      </div>
                      <div>
                        <Label className="text-muted-foreground mb-1 block">{t("trading.defaultVol")}</Label>
                        <div className="flex gap-1 mb-1.5">
                          {modeBtn(defaults.volMode, "manual", t("trading.manual"), v => setDefaults(d => ({...d, volMode: v})))}
                          {modeBtn(defaults.volMode, "auto",   t("trading.autoUsd"), v => setDefaults(d => ({...d, volMode: v})))}
                        </div>
                        {defaults.volMode === "manual"
                          ? <Input type="number" value={defaults.volume} onChange={e => setDefaults(d => ({...d, volume: e.target.value}))} />
                          : <Input type="number" value={defaults.riskUsd} onChange={e => setDefaults(d => ({...d, riskUsd: e.target.value}))}
                              placeholder={t("trading.riskInUsd")} />
                        }
                      </div>
                      <Button onClick={saveDefaults} className="w-full">
                        {t("trading.save")}
                      </Button>
                    </CardContent>
                  </Card>
                )}
              </div>
            </div>

            {/* Positions + Orders */}
            <div className={`${mobilePane === "positions" ? "block" : "hidden"} md:block flex-1 overflow-y-auto p-3 sm:p-5 space-y-6`}>
              <Tabs defaultValue="positions">
                <TabsList>
                  <TabsTrigger value="positions">{t("trading.openPositions")} <Badge variant="secondary" className="ml-1.5">{positions.length}</Badge></TabsTrigger>
                  <TabsTrigger value="pending">{t("trading.pendingOrders")} <Badge variant="secondary" className="ml-1.5">{pending.length}</Badge></TabsTrigger>
                </TabsList>

                <TabsContent value="positions" className="mt-3">
                  <div className="flex items-center justify-end mb-3">
                    <Button variant="ghost" size="xs" onClick={refreshPositions} className="text-muted-foreground">
                      <RefreshCw size={11} /> {t("trading.refresh")}
                    </Button>
                  </div>
                  {positions.length === 0 ? <p className="text-sm text-muted-foreground">{t("trading.noPositions")}</p> : (
                    <div className="space-y-2">
                      {positions.map(pos => (
                        <Card key={pos.ticket}>
                          <CardContent className="p-4 flex items-center gap-4">
                            <Badge className={pos.type === "buy" ? "bg-blue-900 text-blue-300" : "bg-red-900 text-red-300"}>
                              {pos.type.toUpperCase()}
                            </Badge>
                            <div className="flex-1 min-w-0">
                              <div className="flex items-center gap-3">
                                <span className="font-semibold text-sm">{pos.symbol}</span>
                                <span className="text-xs text-muted-foreground">{pos.volume} {t("trading.lot")}</span>
                              </div>
                              <div className="flex gap-4 text-xs text-muted-foreground mt-1 flex-wrap">
                                <span>{t("trading.open")}: {pos.open_price.toFixed(digits)}</span>
                                <span>{t("trading.current")}: {pos.current_price.toFixed(digits)}</span>
                                {pos.sl > 0 && <span className="text-red-400">SL: {pos.sl.toFixed(digits)}</span>}
                                {pos.tp > 0 && <span className="text-green-400">TP: {pos.tp.toFixed(digits)}</span>}
                              </div>
                            </div>
                            <div className="text-right shrink-0">
                              <p className={`font-bold text-sm ${pos.profit >= 0 ? "text-green-400" : "text-red-400"}`}>
                                {pos.profit >= 0 ? "+" : ""}{pos.profit.toFixed(2)}
                              </p>
                              <p className="text-xs text-muted-foreground">#{pos.ticket}</p>
                            </div>
                            <Button variant="ghost" size="icon-xs" onClick={() => closePosition(pos.ticket)} className="text-muted-foreground hover:text-red-400 shrink-0"><X size={16} /></Button>
                          </CardContent>
                        </Card>
                      ))}
                    </div>
                  )}
                </TabsContent>

                <TabsContent value="pending" className="mt-3">
                  {pending.length === 0 ? <p className="text-sm text-muted-foreground">{t("trading.noPending")}</p> : (
                    <div className="space-y-2">
                      {pending.map(ord => (
                        <Card key={ord.ticket}>
                          <CardContent className="p-4 flex items-center gap-4">
                            <Badge className="bg-yellow-900 text-yellow-300">{ord.type}</Badge>
                            <div className="flex-1 min-w-0">
                              <div className="flex items-center gap-3">
                                <span className="font-semibold text-sm">{ord.symbol}</span>
                                <span className="text-xs text-muted-foreground">{ord.volume} {t("trading.lot")}</span>
                              </div>
                              <div className="flex gap-4 text-xs text-muted-foreground mt-1">
                                <span>{t("trading.price")}: {ord.price.toFixed(digits)}</span>
                                {ord.sl > 0 && <span className="text-red-400">SL: {ord.sl.toFixed(digits)}</span>}
                                {ord.tp > 0 && <span className="text-green-400">TP: {ord.tp.toFixed(digits)}</span>}
                              </div>
                            </div>
                            <p className="text-xs text-muted-foreground shrink-0">#{ord.ticket}</p>
                            <Button variant="ghost" size="icon-xs" onClick={() => cancelOrder(ord.ticket)} className="text-muted-foreground hover:text-red-400 shrink-0"><X size={16} /></Button>
                          </CardContent>
                        </Card>
                      ))}
                    </div>
                  )}
                </TabsContent>
              </Tabs>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
