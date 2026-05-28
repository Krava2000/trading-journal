"""Generate a SECOND demo MT5 XLSX — a CONSISTENTLY PROFITABLE trader.

Targets:
  - 42 trades Jan 5 → May 5 2026
  - Net ≈ +$7,000 on $100k account
  - Profit factor ≈ 1.8
  - Win rate ≈ 60% (25W / 17L)
  - Same 3 symbols: XAUUSD, GBPUSD, NAS100

Narrative the AI should pick up (positive-leaning):
  - XAUUSD is the workhorse — 70%+ WR and the main profit driver (~+$7.5k)
  - Long bias works in 2026 — longs ~73% WR vs shorts ~37%
  - NAS100 is the only drag — ~36% WR, modestly net negative
  - Tuesdays kill it (~80%+ WR); Fridays still slightly weak (~33%)
  - No overtrading: every day is 1–3 trades (discipline insight)

Same parquet-pinned prices as the losing-trader file; same XLSX layout.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pandas as pd
import openpyxl

ROOT = Path(__file__).resolve().parent.parent
HD = ROOT / "historical_data"
OUT = ROOT / "mt5_history_2026_profitable.xlsx"

CONTRACT = {
    "XAUUSD": (100.0, 2),
    "GBPUSD": (100_000.0, 5),
    "NAS100": (1.0, 2),
}
COMM_RT = {"XAUUSD": 14.0, "GBPUSD": 14.0, "NAS100": 8.0}
RR = {
    "XAUUSD": (18.0, 36.0),
    "GBPUSD": (0.0050, 0.0100),
    "NAS100": (180.0, 360.0),
}


@dataclass
class Spec:
    open_dt: str
    symbol: str
    side: str
    lots: float
    target_profit: float
    hold_h: float


# ── 42-trade narrative ───────────────────────────────────────────────────────
# Designed counts by (symbol, dir, W/L):
#   XAU buy:  10W 3L (workhorse)        XAU sell: 2W 2L
#   GBP buy:   6W 2L                    GBP sell: 3W 3L
#   NAS buy:   3W 2L                    NAS sell: 1W 5L (fading uptrend)
# By weekday: Mon 4W 2L · Tue 9W 2L · Wed 6W 3L · Thu 4W 6L · Fri 2W 4L
SPECS: list[Spec] = [
    # === January (10 trades on 6 days) ===
    Spec("2026-01-05 09:30", "XAUUSD", "buy",  1.20,  920, 5),    # Mon
    Spec("2026-01-05 15:00", "XAUUSD", "sell", 0.60, -420, 2),    # Mon
    Spec("2026-01-06 09:00", "XAUUSD", "buy",  1.10,  900, 6),    # Tue
    Spec("2026-01-06 14:00", "GBPUSD", "buy",  1.00,  460, 3),    # Tue
    Spec("2026-01-07 10:00", "XAUUSD", "buy",  1.00,  920, 5),    # Wed
    Spec("2026-01-07 14:30", "GBPUSD", "sell", 0.80,  390, 2),    # Wed
    Spec("2026-01-08 09:30", "XAUUSD", "buy",  0.80, -500, 3),    # Thu
    Spec("2026-01-08 14:00", "NAS100", "sell", 1.20, -760, 4),    # Thu
    Spec("2026-01-09 13:00", "XAUUSD", "sell", 0.60,  410, 3),    # Fri
    Spec("2026-01-13 10:00", "GBPUSD", "buy",  1.00,  440, 3),    # Tue
    # === February (11 trades on 7 days) ===
    Spec("2026-02-02 09:30", "GBPUSD", "buy",  1.00,  460, 3),    # Mon
    Spec("2026-02-02 15:00", "GBPUSD", "sell", 0.80, -300, 2),    # Mon
    Spec("2026-02-04 10:00", "XAUUSD", "buy",  1.00,  910, 5),    # Wed
    Spec("2026-02-10 09:00", "XAUUSD", "buy",  1.10,  920, 6),    # Tue
    Spec("2026-02-10 13:00", "NAS100", "buy",  1.20,  700, 4),    # Tue
    Spec("2026-02-12 09:30", "XAUUSD", "buy",  1.00,  900, 5),    # Thu
    Spec("2026-02-12 14:00", "NAS100", "buy",  1.10, -510, 3),    # Thu
    Spec("2026-02-17 10:00", "XAUUSD", "buy",  1.10,  920, 6),    # Tue
    Spec("2026-02-17 15:00", "GBPUSD", "sell", 0.80, -310, 2),    # Tue
    Spec("2026-02-18 11:00", "NAS100", "sell", 1.30, -740, 3),    # Wed
    Spec("2026-02-19 13:00", "GBPUSD", "sell", 0.90,  410, 2),    # Thu
    # === March (11 trades on 8 days) ===
    Spec("2026-03-02 10:00", "NAS100", "buy",  1.30,  730, 5),    # Mon
    Spec("2026-03-03 09:30", "XAUUSD", "buy",  1.00,  920, 5),    # Tue
    Spec("2026-03-03 14:00", "XAUUSD", "sell", 0.60,  400, 2),    # Tue
    Spec("2026-03-04 10:00", "GBPUSD", "buy",  1.00,  450, 3),    # Wed
    Spec("2026-03-04 14:30", "NAS100", "sell", 1.30, -750, 3),    # Wed
    Spec("2026-03-05 09:30", "XAUUSD", "buy",  1.00,  900, 5),    # Thu
    Spec("2026-03-05 14:00", "XAUUSD", "sell", 0.60, -400, 2),    # Thu
    Spec("2026-03-06 12:00", "NAS100", "sell", 1.00,  400, 3),    # Fri
    Spec("2026-03-13 11:00", "GBPUSD", "sell", 0.80, -300, 2),    # Fri
    Spec("2026-03-19 10:00", "XAUUSD", "buy",  0.80, -500, 3),    # Thu
    Spec("2026-03-20 13:00", "NAS100", "buy",  1.20, -500, 3),    # Fri
    # === April (8 trades on 6 days) ===
    Spec("2026-04-01 10:00", "GBPUSD", "buy",  1.00,  450, 3),    # Wed
    Spec("2026-04-01 14:00", "NAS100", "buy",  1.20,  710, 4),    # Wed
    Spec("2026-04-02 13:00", "NAS100", "sell", 1.30, -740, 4),    # Thu
    Spec("2026-04-07 10:30", "GBPUSD", "sell", 0.90,  390, 2),    # Tue
    Spec("2026-04-08 11:00", "GBPUSD", "buy",  0.80, -310, 3),    # Wed
    Spec("2026-04-09 14:00", "GBPUSD", "buy",  1.00,  450, 3),    # Thu
    Spec("2026-04-10 13:00", "GBPUSD", "buy",  0.80, -300, 3),    # Fri
    Spec("2026-04-17 13:00", "XAUUSD", "buy",  0.80, -500, 4),    # Fri
    # === May (2 trades) ===
    Spec("2026-05-04 10:00", "XAUUSD", "buy",  1.00,  920, 5),    # Mon
    Spec("2026-05-05 13:00", "NAS100", "sell", 1.30, -750, 4),    # Tue
]

assert len(SPECS) == 42, f"Expected 42 specs, got {len(SPECS)}"


def load_h1(symbol: str) -> pd.DataFrame:
    df = pd.read_parquet(HD / symbol / "H1.parquet")
    if pd.api.types.is_datetime64_any_dtype(df["time"]) and df["time"].dt.tz is None:
        df["time"] = df["time"].dt.tz_localize("UTC")
    return df.sort_values("time").reset_index(drop=True)


def find_candle(df: pd.DataFrame, dt: datetime) -> pd.Series:
    target = pd.Timestamp(dt).floor("h").tz_convert("UTC") if pd.Timestamp(dt).tz else pd.Timestamp(dt, tz="UTC").floor("h")
    pos = df["time"].searchsorted(target)
    if pos >= len(df):
        pos = len(df) - 1
    elif pos > 0 and df.iloc[pos]["time"] > target:
        pos -= 1
    return df.iloc[pos]


def compose(spec: Spec, candle: pd.Series, ticket: int) -> dict:
    contract_value, decimals = CONTRACT[spec.symbol]
    sl_dist, tp_dist = RR[spec.symbol]

    open_dt = datetime.strptime(spec.open_dt, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
    close_dt = open_dt + timedelta(hours=spec.hold_h)

    low = float(candle["low"])
    high = float(candle["high"])
    if spec.side == "buy":
        entry = round(low + (high - low) * 0.35, decimals)
    else:
        entry = round(high - (high - low) * 0.35, decimals)

    pnl_per_unit = spec.lots * contract_value
    move = spec.target_profit / pnl_per_unit
    if spec.side == "buy":
        exit_price = entry + move
        sl = entry - sl_dist
        tp = entry + tp_dist
    else:
        exit_price = entry - move
        sl = entry + sl_dist
        tp = entry - tp_dist

    exit_price = round(exit_price, decimals)
    sl = round(sl, decimals)
    tp = round(tp, decimals)

    commission = -round(spec.lots * COMM_RT[spec.symbol], 2)
    swap = 0.0
    if spec.hold_h > 22:
        days = spec.hold_h / 24
        swap = -round(0.6 * spec.lots * days, 2)

    return {
        "open_time": open_dt.strftime("%Y.%m.%d %H:%M:%S"),
        "position": ticket,
        "symbol": spec.symbol,
        "type": spec.side,
        "volume": spec.lots,
        "open_price": entry,
        "sl": sl,
        "tp": tp,
        "close_time": close_dt.strftime("%Y.%m.%d %H:%M:%S"),
        "close_price": exit_price,
        "commission": commission,
        "swap": swap,
        "profit": round(spec.target_profit, 2),
    }


def write_xlsx(trades: list[dict], path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Report"

    ws.append(["Trading History Report"])
    ws.append(["Account:", "2058917 (FundedNext-Pro, 100000 USD)"])
    ws.append(["Name:", "Demo Trader (Profitable)"])
    ws.append(["Period:", "2026.01.01 - 2026.05.26"])
    ws.append([])

    ws.append(["Positions"])
    ws.append([
        "Time", "Position", "Symbol", "Type", "Volume", "Price",
        "S / L", "T / P", "Time", "Price", "Commission", "Swap", "Profit",
    ])
    for tr in trades:
        ws.append([
            tr["open_time"], tr["position"], tr["symbol"], tr["type"],
            tr["volume"], tr["open_price"], tr["sl"], tr["tp"],
            tr["close_time"], tr["close_price"],
            tr["commission"], tr["swap"], tr["profit"],
        ])
    ws.append([])

    ws.append(["Summary"])
    ws.append(["Total Net Profit:", round(sum(t["profit"] + t["commission"] + t["swap"] for t in trades), 2)])
    ws.append(["Gross Profit:", round(sum(t["profit"] for t in trades if t["profit"] > 0), 2)])
    ws.append(["Gross Loss:", round(sum(t["profit"] for t in trades if t["profit"] < 0), 2)])
    ws.append(["Total Trades:", len(trades)])

    wb.save(path)


def verify(trades: list[dict]) -> None:
    import collections

    print("\n" + "=" * 72)
    print(f"VERIFICATION — {len(trades)} trades (PROFITABLE TRADER)")
    print("=" * 72)

    def net(t: dict) -> float:
        return t["profit"] + t["commission"] + t["swap"]

    total_profit = sum(t["profit"] for t in trades)
    total_comm = sum(t["commission"] for t in trades)
    total_swap = sum(t["swap"] for t in trades)
    total_net = sum(net(t) for t in trades)
    wins = sum(1 for t in trades if net(t) > 0)
    losses = sum(1 for t in trades if net(t) < 0)

    gp = sum(net(t) for t in trades if net(t) > 0)
    gl = sum(-net(t) for t in trades if net(t) < 0)
    pf = gp / gl if gl > 0 else 0

    print(f"Gross profit_loss: ${total_profit:+,.2f}")
    print(f"Total commission:  ${total_comm:+,.2f}")
    print(f"Total swap:        ${total_swap:+,.2f}")
    print(f"Net P&L:           ${total_net:+,.2f}")
    print(f"WR overall: {wins}/{len(trades)} = {wins/len(trades)*100:.1f}%")
    print(f"Profit factor (net): {pf:.2f}")
    fees_pct = abs(total_comm + total_swap) / max(abs(total_net), 1) * 100
    print(f"fees_pct_of_pnl:   {fees_pct:.1f}%")

    print("\nBy symbol:")
    by_sym = collections.defaultdict(lambda: {"trades": 0, "wins": 0, "pnl": 0.0, "lots": 0.0})
    for t in trades:
        b = by_sym[t["symbol"]]
        b["trades"] += 1
        b["wins"] += 1 if net(t) > 0 else 0
        b["pnl"] += net(t)
        b["lots"] += t["volume"]
    for s, b in by_sym.items():
        print(f"  {s:7s} trades={b['trades']:2d}  WR={b['wins']/b['trades']*100:5.1f}%  "
              f"pnl=${b['pnl']:+,.2f}  avg_lots={b['lots']/b['trades']:.2f}")

    print("\nBy direction:")
    by_dir = collections.defaultdict(lambda: {"trades": 0, "wins": 0, "pnl": 0.0})
    for t in trades:
        b = by_dir[t["type"]]
        b["trades"] += 1
        b["wins"] += 1 if net(t) > 0 else 0
        b["pnl"] += net(t)
    for d, b in by_dir.items():
        print(f"  {d:5s} trades={b['trades']:2d}  WR={b['wins']/b['trades']*100:5.1f}%  pnl=${b['pnl']:+,.2f}")

    print("\nBy day of week:")
    DOW = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    by_dow = collections.defaultdict(lambda: {"trades": 0, "wins": 0, "pnl": 0.0})
    for t in trades:
        dt = datetime.strptime(t["open_time"], "%Y.%m.%d %H:%M:%S")
        b = by_dow[DOW[dt.weekday()]]
        b["trades"] += 1
        b["wins"] += 1 if net(t) > 0 else 0
        b["pnl"] += net(t)
    for d in DOW:
        if d in by_dow:
            b = by_dow[d]
            print(f"  {d}  trades={b['trades']:2d}  WR={b['wins']/b['trades']*100:5.1f}%  pnl=${b['pnl']:+,.2f}")

    print("\nBy trades-per-day bucket:")
    daily = collections.defaultdict(list)
    for t in trades:
        dt = datetime.strptime(t["open_time"], "%Y.%m.%d %H:%M:%S")
        daily[dt.date()].append(t)
    bucketed = collections.defaultdict(lambda: {"trades": 0, "wins": 0, "pnl": 0.0, "days": 0})
    for day, ts in daily.items():
        n = len(ts)
        bucket = "1-3" if n <= 3 else "4-6" if n <= 6 else "7+"
        bucketed[bucket]["days"] += 1
        for t in ts:
            bucketed[bucket]["trades"] += 1
            bucketed[bucket]["wins"] += 1 if net(t) > 0 else 0
            bucketed[bucket]["pnl"] += net(t)
    for b_name in ("1-3", "4-6", "7+"):
        if b_name in bucketed:
            b = bucketed[b_name]
            print(f"  {b_name}/day on {b['days']:2d} days  "
                  f"trades={b['trades']:2d}  WR={b['wins']/b['trades']*100:5.1f}%  pnl=${b['pnl']:+,.2f}")

    print("=" * 72 + "\n")


def main() -> None:
    candles = {s: load_h1(s) for s in {"XAUUSD", "GBPUSD", "NAS100"}}

    trades: list[dict] = []
    ticket = 205891701
    for spec in SPECS:
        open_dt = datetime.strptime(spec.open_dt, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
        candle = find_candle(candles[spec.symbol], open_dt)
        trades.append(compose(spec, candle, ticket))
        ticket += 1

    verify(trades)
    write_xlsx(trades, OUT)
    print(f"Wrote {len(trades)} trades to {OUT}")


if __name__ == "__main__":
    main()
