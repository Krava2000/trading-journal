import React from "react";
import { render, screen } from "@testing-library/react";
import TradeShareCard, { TradeShareCardProps } from "@/components/TradeShareCard";
import { DEFAULT_SHARE_PREFS } from "@/lib/shareCard";

const baseProps: TradeShareCardProps = {
  symbol: "XAUUSD", direction: "buy", isWin: true, dateLabel: "19 июн 2026",
  pnlText: "+$312.40", rText: "+2.6R", pctText: "+0.81%",
  entry: "1985.20", exit: "2001.30", stop: "1979.00", lots: "0.50",
  setups: [{ name: "Order Block", color: "#8b5cf6" }, { name: "FVG", color: "#0ea5e9" }],
  labels: { entry: "Вход", exit: "Выход", stop: "Стоп", lots: "Объём", buy: "buy", sell: "sell", tagline: "ЖУРНАЛ СДЕЛОК" },
  show: { ...DEFAULT_SHARE_PREFS },
};

describe("TradeShareCard", () => {
  it("renders symbol, dollar hero, R pill, prices, setups, watermark", () => {
    render(<TradeShareCard {...baseProps} />);
    expect(screen.getByText("XAUUSD")).toBeInTheDocument();
    expect(screen.getByText("+$312.40")).toBeInTheDocument();
    expect(screen.getByText("+2.6R")).toBeInTheDocument();
    expect(screen.getByText("Order Block")).toBeInTheDocument();
    expect(screen.getByText("dnevnik.trade")).toBeInTheDocument();
  });

  it("amount off: hides $ and shows R as hero", () => {
    render(<TradeShareCard {...baseProps} show={{ ...baseProps.show, amount: false }} />);
    expect(screen.queryByText("+$312.40")).not.toBeInTheDocument();
    expect(screen.getByText("+2.6R")).toBeInTheDocument();
  });

  it("r unavailable: hero falls back to %", () => {
    render(<TradeShareCard {...baseProps} rText={null} show={{ ...baseProps.show, amount: false }} />);
    expect(screen.getByText("+0.81%")).toBeInTheDocument();
  });

  it("lots off hides the lots column; setups off hides setups", () => {
    render(<TradeShareCard {...baseProps} show={{ ...baseProps.show, lots: false, setups: false }} />);
    expect(screen.queryByText("Объём")).not.toBeInTheDocument();
    expect(screen.queryByText("Order Block")).not.toBeInTheDocument();
  });

  it("prices off hides the price columns but keeps lots", () => {
    render(<TradeShareCard {...baseProps} show={{ ...baseProps.show, prices: false }} />);
    expect(screen.queryByText("Вход")).not.toBeInTheDocument();
    expect(screen.queryByText("Выход")).not.toBeInTheDocument();
    expect(screen.queryByText("Стоп")).not.toBeInTheDocument();
    expect(screen.getByText("Объём")).toBeInTheDocument();
  });

  it("caps setups at 4 with +N", () => {
    const many = Array.from({ length: 6 }, (_, i) => ({ name: `S${i}`, color: "#888888" }));
    render(<TradeShareCard {...baseProps} setups={many} />);
    expect(screen.getByText("+2")).toBeInTheDocument();
  });

  it("amount on + r on, no SL: shows $ plus the % fallback pill (not R)", () => {
    render(<TradeShareCard {...baseProps} rText={null} />);
    expect(screen.getByText("+$312.40")).toBeInTheDocument();
    expect(screen.getByText("+0.81%")).toBeInTheDocument();
    expect(screen.queryByText("+2.6R")).not.toBeInTheDocument();
  });
});
