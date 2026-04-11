"use client";
import { useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useT } from "@/lib/useT";

type InstrumentType = "gold" | "index" | "crypto" | "stock" | "forex";
type RiskMode = "pct" | "usd";

/**
 * Risk per $1 price move per 1 standard lot.
 *
 * Gold:   1 lot = 100 oz   → $100 per $1 move
 * Index/Crypto/Stock: 1 contract → $1 per $1 move
 * Forex (USD quote, e.g. EURUSD): 100,000 units → $100,000 per $1 move
 */
function calcRiskPerLot(type: InstrumentType): number {
  switch (type) {
    case "gold": return 100;
    case "index":
    case "crypto":
    case "stock": return 1;
    case "forex": return 100_000;
    default: return 1;
  }
}

export default function CalculatorPage() {
  const t = useT();

  const [instrumentType, setInstrumentType] = useState<InstrumentType>("gold");
  const [direction, setDirection] = useState<"buy" | "sell">("buy");
  const [riskMode, setRiskMode] = useState<RiskMode>("pct");
  const [balance, setBalance] = useState("");
  const [riskPct, setRiskPct] = useState("1");
  const [riskUsd, setRiskUsd] = useState("");
  const [entry, setEntry] = useState("");
  const [stopLoss, setStopLoss] = useState("");
  const [showResult, setShowResult] = useState(false);

  // Risk in $
  const riskAmount =
    riskMode === "pct" && balance && riskPct
      ? Number(balance) * (Number(riskPct) / 100)
      : riskMode === "usd" && riskUsd
      ? Number(riskUsd)
      : null;

  function calculate() {
    setShowResult(true);
  }

  const entryN = Number(entry);
  const slN = Number(stopLoss);
  const distance = entryN && slN ? Math.abs(entryN - slN) : 0;

  let lots: number | null = null;

  if (riskAmount && distance > 0 && entryN > 0) {
    const multiplier = calcRiskPerLot(instrumentType);
    const riskPerLot = distance * multiplier;
    lots = riskAmount / riskPerLot;
    lots = Math.floor(lots * 100) / 100;
  }

  const canCalculate = entryN > 0 && slN > 0 && riskAmount !== null && riskAmount > 0 && distance > 0;

  const INSTRUMENT_TYPES: { value: InstrumentType; labelKey: string }[] = [
    { value: "gold", labelKey: "calculator.typeGold" },
    { value: "index", labelKey: "calculator.typeIndex" },
    { value: "crypto", labelKey: "calculator.typeCrypto" },
    { value: "stock", labelKey: "calculator.typeStock" },
    { value: "forex", labelKey: "calculator.typeForex" },
  ];

  const QUICK_RISKS = ["0.5", "1", "5"];

  return (
    <div className="p-3 sm:p-6 max-w-2xl mx-auto space-y-4 sm:space-y-6">
      <div>
        <h2 className="text-xl font-bold">{t("calculator.pageTitle")}</h2>
        <p className="text-sm text-muted-foreground">{t("calculator.subtitle")}</p>
      </div>

      {/* 1. Instrument */}
      <Card>
        <CardHeader>
          <CardTitle>{t("calculator.instrument")}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          {/* Instrument type */}
          <div>
            <Label className="text-xs text-muted-foreground mb-2">{t("calculator.instrumentType")}</Label>
            <div className="flex flex-wrap gap-2">
              {INSTRUMENT_TYPES.map(({ value, labelKey }) => (
                <Button
                  key={value}
                  variant={instrumentType === value ? "default" : "outline"}
                  size="sm"
                  onClick={() => { setInstrumentType(value); setShowResult(false); }}
                >{t(labelKey)}</Button>
              ))}
            </div>
          </div>

          {/* Direction */}
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => { setDirection("buy"); setShowResult(false); }}
              className={`flex-1 px-4 py-2 rounded-lg text-sm font-medium border transition-colors ${
                direction === "buy"
                  ? "bg-green-600 border-green-500 text-white"
                  : "border-border text-muted-foreground hover:bg-accent"
              }`}
            >{t("trades.buy")}</button>
            <button
              type="button"
              onClick={() => { setDirection("sell"); setShowResult(false); }}
              className={`flex-1 px-4 py-2 rounded-lg text-sm font-medium border transition-colors ${
                direction === "sell"
                  ? "bg-red-600 border-red-500 text-white"
                  : "border-border text-muted-foreground hover:bg-accent"
              }`}
            >{t("trades.sell")}</button>
          </div>
        </CardContent>
      </Card>

      {/* 2. Risk */}
      <Card>
        <CardHeader>
          <CardTitle>{t("calculator.risk")}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex gap-2">
            <Button
              variant={riskMode === "pct" ? "default" : "outline"}
              className="flex-1"
              onClick={() => { setRiskMode("pct"); setShowResult(false); }}
            >{t("calculator.pctOfBalance")}</Button>
            <Button
              variant={riskMode === "usd" ? "default" : "outline"}
              className="flex-1"
              onClick={() => { setRiskMode("usd"); setShowResult(false); }}
            >{t("calculator.fixedUsd")}</Button>
          </div>

          {riskMode === "pct" && (
            <>
              <div>
                <Label className="text-xs text-muted-foreground mb-1">{t("calculator.accountBalance")}</Label>
                <Input type="number" value={balance} onChange={(e) => { setBalance(e.target.value); setShowResult(false); }} placeholder="10000" />
              </div>
              <div>
                <Label className="text-xs text-muted-foreground mb-2">{t("calculator.riskPct")}</Label>
                <div className="flex gap-2 mb-2">
                  {QUICK_RISKS.map((r) => (
                    <Button
                      key={r}
                      variant={riskPct === r ? "default" : "outline"}
                      size="sm"
                      className="flex-1"
                      onClick={() => { setRiskPct(r); setShowResult(false); }}
                    >{r}%</Button>
                  ))}
                  <Button
                    variant={!QUICK_RISKS.includes(riskPct) ? "default" : "outline"}
                    size="sm"
                    className="flex-1"
                    onClick={() => { setRiskPct(""); setShowResult(false); }}
                  >{t("calculator.custom")}</Button>
                </div>
                {!QUICK_RISKS.includes(riskPct) && (
                  <Input type="number" step="0.1" value={riskPct} onChange={(e) => { setRiskPct(e.target.value); setShowResult(false); }} placeholder="2.5" />
                )}
              </div>
              {riskAmount !== null && (
                <p className="text-xs text-muted-foreground">{t("calculator.riskEquals")} <strong className="text-foreground">${riskAmount.toFixed(2)}</strong></p>
              )}
            </>
          )}

          {riskMode === "usd" && (
            <div>
              <Label className="text-xs text-muted-foreground mb-1">{t("calculator.riskUsd")}</Label>
              <Input type="number" value={riskUsd} onChange={(e) => { setRiskUsd(e.target.value); setShowResult(false); }} placeholder="100" />
            </div>
          )}
        </CardContent>
      </Card>

      {/* 3. Entry + SL */}
      <Card>
        <CardHeader>
          <CardTitle>{t("calculator.levels")}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label className="text-xs text-muted-foreground mb-1">{t("calculator.entry")}</Label>
              <Input type="number" step="any" value={entry} onChange={(e) => { setEntry(e.target.value); setShowResult(false); }} placeholder="2350.00" />
            </div>
            <div>
              <Label className="text-xs text-muted-foreground mb-1">{t("calculator.stopLoss")}</Label>
              <Input type="number" step="any" value={stopLoss} onChange={(e) => { setStopLoss(e.target.value); setShowResult(false); }} placeholder="2340.00" />
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Calculate button */}
      <Button
        className="w-full text-base py-5"
        disabled={!canCalculate}
        onClick={calculate}
      >
        {t("calculator.calculateBtn")}
      </Button>

      {/* Result */}
      {showResult && lots !== null && riskAmount !== null && (
        <Card className="border-primary/30 bg-primary/5">
          <CardContent className="p-6 text-center space-y-4">
            <div>
              <p className="text-sm text-muted-foreground mb-1">{t("calculator.positionSize")}</p>
              <p className="text-5xl font-bold text-primary">{lots.toFixed(2)}</p>
              <p className="text-sm text-muted-foreground mt-1">{t("calculator.lots")}</p>
            </div>
            <p className="text-sm text-foreground/80">
              {t("calculator.resultText")
                .replace("{risk}", `$${riskAmount.toFixed(2)}`)
                .replace("{entry}", entry)
                .replace("{sl}", stopLoss)
                .replace("{volume}", lots.toFixed(2))}
            </p>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
