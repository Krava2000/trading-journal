import { forwardRef } from "react";
import { ShareShow } from "@/lib/shareCard";

export interface ShareSetup { name: string; color: string; }

export interface TradeShareCardProps {
  symbol: string;
  direction: "buy" | "sell";
  isWin: boolean;
  dateLabel: string;
  pnlText: string;
  rText: string | null;
  pctText: string | null;
  entry: string;
  exit: string;
  stop: string | null;
  lots: string;
  setups: ShareSetup[];
  labels: { entry: string; exit: string; stop: string; lots: string; buy: string; sell: string; tagline: string };
  show: ShareShow;
}

const C = {
  bg: "#0b0e14", border: "#1c2330", divider: "#1c2330", text: "#e7ecf3",
  muted: "#5d6878", muted2: "#7b8696", muted3: "#8b97a8",
  green: "#34d399", red: "#f87171", tag: "#475063",
};

const TradeShareCard = forwardRef<HTMLDivElement, TradeShareCardProps>(function TradeShareCard(p, ref) {
  const result = p.isWin ? C.green : C.red;
  const dir = p.direction === "buy" ? C.green : C.red;
  // Secondary metric in the pill / hero: R when a stop is set, otherwise the
  // price-move %. Shown beside the $ hero (amount on) or as the hero itself
  // (amount off).
  const heroR = p.rText ?? p.pctText;

  const showDollarHero = p.show.amount;
  const showRPill = p.show.amount && p.show.r && heroR != null;
  const showRHero = !p.show.amount && p.show.r && heroR != null;
  const showHero = showDollarHero || showRHero;

  const priceCols: { label: string; value: string }[] = [];
  if (p.show.prices) {
    priceCols.push({ label: p.labels.entry, value: p.entry });
    priceCols.push({ label: p.labels.exit, value: p.exit });
    if (p.stop) priceCols.push({ label: p.labels.stop, value: p.stop });
  }
  if (p.show.lots) priceCols.push({ label: p.labels.lots, value: p.lots });

  const setups = p.show.setups ? p.setups.slice(0, 4) : [];
  const extra = p.show.setups ? Math.max(0, p.setups.length - 4) : 0;

  return (
    <div ref={ref} style={{
      width: 1080, height: 1080, background: C.bg, borderRadius: 48,
      border: `2px solid ${C.border}`, padding: "72px 76px 56px", boxSizing: "border-box",
      display: "flex", flexDirection: "column", color: C.text, overflow: "hidden",
    }}>
      {/* Header — pinned to the top */}
      <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 24 }}>
          <span style={{ fontSize: 92, fontWeight: 500, letterSpacing: "-1px" }}>{p.symbol}</span>
          {p.show.direction && (
            <span style={{ fontSize: 32, fontWeight: 500, color: dir, background: dir + "20", border: `2px solid ${dir}40`, padding: "8px 28px", borderRadius: 999 }}>
              {p.direction === "buy" ? p.labels.buy : p.labels.sell}
            </span>
          )}
        </div>
        {p.show.date && p.dateLabel && (
          <span style={{ fontSize: 32, color: C.muted3, paddingTop: 16 }}>{p.dateLabel}</span>
        )}
      </div>

      {/* Result + prices + setups — vertically centered in the free space so
          the card stays balanced no matter how much content a trade carries
          (sparse trades no longer leave a dead gap above the footer). */}
      <div style={{ flex: 1, display: "flex", flexDirection: "column", justifyContent: "center" }}>
        {showHero && (
          <div style={{ display: "flex", alignItems: "baseline", gap: 28 }}>
            {showDollarHero && <span style={{ fontSize: 116, fontWeight: 500, color: result, letterSpacing: "-2px" }}>{p.pnlText}</span>}
            {showRPill && <span style={{ fontSize: 48, fontWeight: 500, color: result, background: result + "15", border: `2px solid ${result}40`, padding: "8px 28px", borderRadius: 24 }}>{heroR}</span>}
            {showRHero && <span style={{ fontSize: 116, fontWeight: 500, color: result, letterSpacing: "-2px" }}>{heroR}</span>}
          </div>
        )}

        {priceCols.length > 0 && <div style={{ height: 2, background: C.divider, margin: "48px 0 40px" }} />}

        {priceCols.length > 0 && (
          <div style={{ display: "flex", justifyContent: "space-between", gap: 24 }}>
            {priceCols.map((c) => (
              <div key={c.label}>
                <div style={{ fontSize: 30, color: C.muted, marginBottom: 8 }}>{c.label}</div>
                <div style={{ fontSize: 46, fontWeight: 500 }}>{c.value}</div>
              </div>
            ))}
          </div>
        )}

        {setups.length > 0 && (
          <div style={{ display: "flex", gap: 16, marginTop: 44, flexWrap: "wrap" }}>
            {setups.map((s) => (
              <span key={s.name} style={{ fontSize: 28, color: s.color, background: s.color + "1f", border: `2px solid ${s.color}40`, padding: "8px 24px", borderRadius: 999, display: "flex", alignItems: "center", gap: 12 }}>
                <span style={{ width: 16, height: 16, borderRadius: "50%", background: s.color }} />
                {s.name}
              </span>
            ))}
            {extra > 0 && (
              <span style={{ fontSize: 28, color: C.muted2, background: C.muted2 + "1f", border: `2px solid ${C.muted2}40`, padding: "8px 24px", borderRadius: 999 }}>+{extra}</span>
            )}
          </div>
        )}
      </div>

      {/* Footer — pinned to the bottom */}
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", paddingTop: 44 }}>
        <span style={{ fontSize: 32, color: C.muted2, letterSpacing: "0.5px" }}>dnevnik.trade</span>
        <span style={{ fontSize: 26, color: C.tag, letterSpacing: "1px" }}>{p.labels.tagline}</span>
      </div>
    </div>
  );
});

export default TradeShareCard;
