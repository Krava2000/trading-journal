"use client";
import { useState, useMemo } from "react";
import { useAccounts } from "@/lib/queries";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Separator } from "@/components/ui/separator";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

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
        <p className="text-sm text-muted-foreground">Рассчитай размер лота под свой риск</p>
      </div>

      {/* Symbol + direction */}
      <Card>
        <CardHeader>
          <CardTitle>Инструмент</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex flex-wrap gap-2 mb-2">
            {QUICK_SYMBOLS.map((s) => (
              <Button
                key={s}
                variant={symbol === s ? "default" : "outline"}
                size="sm"
                onClick={() => setSymbol(s)}
              >{s}</Button>
            ))}
          </div>
          <Input
            value={symbol}
            onChange={(e) => setSymbol(e.target.value.toUpperCase())}
            placeholder="Символ (XAUUSD, EURUSD...)"
            className="uppercase"
          />
          <div className="flex gap-2">
            {(["buy", "sell"] as const).map((d) => (
              <Button
                key={d}
                variant="outline"
                className={`flex-1 ${
                  direction === d
                    ? d === "buy" ? "bg-green-700 border-green-600 text-white hover:bg-green-700" : "bg-red-700 border-red-600 text-white hover:bg-red-700"
                    : ""
                }`}
                onClick={() => setDirection(d)}
              >{d === "buy" ? "BUY" : "SELL"}</Button>
            ))}
          </div>
        </CardContent>
      </Card>

      {/* Risk */}
      <Card>
        <CardHeader>
          <CardTitle>Риск</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex gap-2">
            <Button
              variant={riskMode === "pct" ? "default" : "outline"}
              className="flex-1"
              onClick={() => setRiskMode("pct")}
            >% от баланса</Button>
            <Button
              variant={riskMode === "usd" ? "default" : "outline"}
              className="flex-1"
              onClick={() => setRiskMode("usd")}
            >Фиксированный $</Button>
          </div>

          {riskMode === "pct" && (
            <>
              <div>
                <Label className="text-xs text-muted-foreground mb-1">Счёт (для баланса)</Label>
                <Select value={accountId || null} onValueChange={(v) => setAccountId(v === "none" ? "" : v ?? "")}>
                  <SelectTrigger className="w-full">
                    <SelectValue placeholder="Ввести вручную">{(value: string) => { if (!value || value === "none") return "Ввести вручную"; const a = accounts.find(x => String(x.id) === value); return a ? a.name : "Ввести вручную"; }}</SelectValue>
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="none" label="Ввести вручную">Ввести вручную</SelectItem>
                    {accounts.map((a) => { const lbl = `${a.name} ($${a.current_balance?.toFixed(0) ?? a.initial_balance})`; return <SelectItem key={a.id} value={String(a.id)} label={lbl}>{lbl}</SelectItem>; })}
                  </SelectContent>
                </Select>
              </div>
              {!accountId && (
                <div>
                  <Label className="text-xs text-muted-foreground mb-1">Баланс счёта ($)</Label>
                  <Input type="number" value={balance} onChange={(e) => setBalance(e.target.value)} placeholder="10000" />
                </div>
              )}
              <div>
                <Label className="text-xs text-muted-foreground mb-2">Риск %</Label>
                <div className="flex gap-2 mb-2">
                  {QUICK_RISKS.map((r) => (
                    <Button
                      key={r}
                      variant={riskPct === r ? "default" : "outline"}
                      size="sm"
                      className="flex-1"
                      onClick={() => setRiskPct(r)}
                    >{r}%</Button>
                  ))}
                </div>
                <Input type="number" step="0.1" value={riskPct} onChange={(e) => setRiskPct(e.target.value)} placeholder="1" />
              </div>
            </>
          )}

          {riskMode === "usd" && (
            <div>
              <Label className="text-xs text-muted-foreground mb-1">Риск ($)</Label>
              <Input type="number" value={riskUsd} onChange={(e) => setRiskUsd(e.target.value)} placeholder="100" />
            </div>
          )}
        </CardContent>
      </Card>

      {/* Entry / SL / TP */}
      <Card>
        <CardHeader>
          <CardTitle>Уровни</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-3 gap-3">
            <div>
              <Label className="text-xs text-muted-foreground mb-1">Вход</Label>
              <Input type="number" step="any" value={entry} onChange={(e) => setEntry(e.target.value)} placeholder="2350.00" />
            </div>
            <div>
              <Label className="text-xs text-muted-foreground mb-1">Stop Loss</Label>
              <Input type="number" step="any" value={stopLoss} onChange={(e) => setStopLoss(e.target.value)} placeholder="2340.00" />
            </div>
            <div>
              <Label className="text-xs text-muted-foreground mb-1">Take Profit</Label>
              <Input type="number" step="any" value={takeProfit} onChange={(e) => setTakeProfit(e.target.value)} placeholder="2375.00" />
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Result */}
      {result && (
        <Card className="border-blue-800/50">
          <CardHeader>
            <CardTitle>Результат</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid grid-cols-2 gap-3">
              {result.lots !== null && (
                <div className="bg-blue-900/30 border border-blue-700/50 rounded-xl p-4 col-span-2 text-center">
                  <p className="text-xs text-blue-300 mb-1">Размер позиции</p>
                  <p className="text-4xl font-bold text-white">{result.lots.toFixed(2)}</p>
                  <p className="text-sm text-blue-300 mt-1">лота</p>
                </div>
              )}
              <div className="bg-card rounded-xl p-3 text-center border border-border">
                <p className="text-xs text-muted-foreground mb-1">SL в пипсах</p>
                <p className="text-lg font-bold text-red-400">{result.slPips.toFixed(1)}</p>
              </div>
              {result.tpPips && (
                <div className="bg-card rounded-xl p-3 text-center border border-border">
                  <p className="text-xs text-muted-foreground mb-1">TP в пипсах</p>
                  <p className="text-lg font-bold text-green-400">{result.tpPips.toFixed(1)}</p>
                </div>
              )}
              {result.riskAmount !== null && (
                <div className="bg-card rounded-xl p-3 text-center border border-border">
                  <p className="text-xs text-muted-foreground mb-1">Риск $</p>
                  <p className="text-lg font-bold text-red-400">${result.riskAmount.toFixed(2)}</p>
                </div>
              )}
              {result.tpUsd !== null && (
                <div className="bg-card rounded-xl p-3 text-center border border-border">
                  <p className="text-xs text-muted-foreground mb-1">Потенциал $</p>
                  <p className="text-lg font-bold text-green-400">${result.tpUsd.toFixed(2)}</p>
                </div>
              )}
              {result.rr !== null && (
                <div className="bg-card rounded-xl p-3 text-center col-span-2 border border-border">
                  <p className="text-xs text-muted-foreground mb-1">Risk/Reward</p>
                  <p className={`text-2xl font-bold ${result.rr >= 2 ? "text-green-400" : result.rr >= 1 ? "text-yellow-400" : "text-red-400"}`}>
                    1 : {result.rr.toFixed(2)}
                  </p>
                </div>
              )}
            </div>
            <Separator />
            <p className="text-xs text-muted-foreground text-center">
              Pip = {result.pip} · Contract = {result.contract} · Расчёт приблизительный
            </p>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
