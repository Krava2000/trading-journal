"""Generate a demo MT5 XLSX history report for the AI-analysis video demo.

The 35 trades are designed (by symbol/direction/day-of-week/lots/W-L) to hit a
specific narrative the AI coach can quote concretely:
  - NAS100 is the bleeder (~22% WR, ~−$3k)
  - Shorts underperform vs longs (gold-fade + nas-fade)
  - Friday WR is collapse-level (~22%) vs mid-week (~55%)
  - 4+ trades/day bucket is the revenge-trade tilt (~17% WR vs 60% on calm)
  - Commission/swap = ~25% of net P&L

Prices are pinned to real 2026 H1 candles from historical_data/{symbol}/H1.parquet.
For each trade we look up the candle starting at the trade's open hour and
place entry between low and high, then back-compute exit so the gross profit
equals the designed target.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pandas as pd
import openpyxl

ROOT = Path(__file__).resolve().parent.parent
HD = ROOT / "historical_data"
OUT = ROOT / "mt5_history_2026.xlsx"

# (contract size in USD per 1.0 unit-of-price move per 1.0 lot, price decimals)
CONTRACT = {
    "XAUUSD": (100.0, 2),       # 100 oz/lot, $100 per $1 move per lot
    "GBPUSD": (100_000.0, 5),   # $100k/lot, $10 per 0.0001 move per lot
    "NAS100": (1.0, 2),         # $1 per index point per lot
}

# Round-turn commission per lot (USD). Realistic ECN/prop pricing.
COMM_RT = {"XAUUSD": 14.0, "GBPUSD": 14.0, "NAS100": 8.0}

# SL/TP distances per symbol (in price units).
RR = {
    "XAUUSD": (18.0, 36.0),       # $18 SL, $36 TP (1:2)
    "GBPUSD": (0.0050, 0.0100),   # 50 pip SL, 100 pip TP
    "NAS100": (180.0, 360.0),     # 180 pt SL, 360 pt TP
}


@dataclass
class Spec:
    open_dt: str        # "YYYY-MM-DD HH:MM" UTC
    symbol: str
    side: str           # "buy" or "sell"
    lots: float
    target_profit: float  # gross profit_loss (before commission/swap)
    hold_h: float


# ── 35-trade narrative ────────────────────────────────────────────────────────
# Designed to: net ≈ +$1.7k on $100k account, NAS100 = bleeder, shorts > longs
# losses, Fridays + tilt-day clusters = bad. See aggregate verification at end.
SPECS: list[Spec] = [
    # === January (10 calm trades on 7 days) ===
    Spec("2026-01-05 09:30", "XAUUSD", "buy",  0.90,  950, 5),    # Mon
    Spec("2026-01-06 13:00", "GBPUSD", "buy",  1.00,  310, 3),    # Tue
    Spec("2026-01-07 10:30", "XAUUSD", "sell", 0.50, -210, 2),    # Wed
    Spec("2026-01-08 14:00", "NAS100", "sell", 1.30, -540, 4),    # Thu
    Spec("2026-01-12 09:00", "XAUUSD", "buy",  1.00,  900, 6),    # Mon
    Spec("2026-01-12 14:30", "GBPUSD", "sell", 0.80, -140, 2),    # Mon
    Spec("2026-01-14 11:00", "GBPUSD", "buy",  1.00,  300, 3),    # Wed
    Spec("2026-01-22 13:00", "NAS100", "sell", 1.30, -500, 4),    # Thu
    Spec("2026-01-27 09:30", "XAUUSD", "buy",  1.00, 1020, 5),    # Tue
    Spec("2026-01-27 15:00", "XAUUSD", "sell", 0.50, -180, 2),    # Tue
    # === February (8 trades on 5 days, including Feb 6 tilt) ===
    Spec("2026-02-03 10:00", "GBPUSD", "buy",  1.00,  290, 3),    # Tue
    # Friday Feb 6 — TILT (4 trades, 0W 4L, revenge cycle)
    Spec("2026-02-06 08:30", "XAUUSD", "sell", 0.60, -230, 1),
    Spec("2026-02-06 11:00", "NAS100", "sell", 1.50, -510, 2),
    Spec("2026-02-06 13:30", "GBPUSD", "sell", 0.80, -140, 2),
    Spec("2026-02-06 16:00", "XAUUSD", "buy",  0.50, -330, 1),
    Spec("2026-02-12 13:00", "XAUUSD", "buy",  1.00,  950, 5),    # Thu
    Spec("2026-02-19 11:00", "GBPUSD", "buy",  0.90, -160, 2),    # Thu
    Spec("2026-02-26 14:00", "NAS100", "buy",  1.00,  220, 4),    # Thu — lone NAS buy W
    # === March (9 trades on 6 days, including Mar 17 tilt) ===
    Spec("2026-03-05 10:00", "XAUUSD", "buy",  1.00, 1050, 5),    # Thu
    Spec("2026-03-11 09:30", "GBPUSD", "buy",  1.00,  290, 3),    # Wed
    Spec("2026-03-13 12:00", "GBPUSD", "sell", 0.90,  280, 2),    # Fri — calm winner
    # Tuesday Mar 17 — TILT (4 trades, 1W 3L)
    Spec("2026-03-17 09:00", "NAS100", "sell", 1.50, -540, 2),
    Spec("2026-03-17 11:30", "XAUUSD", "sell", 0.60, -200, 1),
    Spec("2026-03-17 14:00", "GBPUSD", "buy",  0.70, -140, 2),
    Spec("2026-03-17 17:00", "XAUUSD", "sell", 0.50,  300, 2),    # rare XAU short W
    Spec("2026-03-19 11:00", "NAS100", "sell", 1.50, -510, 4),    # Thu
    Spec("2026-03-30 10:00", "XAUUSD", "buy",  1.00, 1040, 5),    # Mon
    # === April (6 trades, including Apr 24 tilt) ===
    Spec("2026-04-07 14:00", "GBPUSD", "buy",  0.90, -150, 3),    # Tue
    Spec("2026-04-16 14:00", "NAS100", "sell", 1.00,  200, 4),    # Thu — lone NAS sell W
    # Friday Apr 24 — TILT (4 trades, 0W 4L, brutal end-of-week)
    Spec("2026-04-24 08:00", "XAUUSD", "sell", 0.50, -180, 1),
    Spec("2026-04-24 10:30", "NAS100", "buy",  1.40, -540, 2),
    Spec("2026-04-24 13:00", "GBPUSD", "sell", 0.70, -130, 2),
    Spec("2026-04-24 15:30", "NAS100", "sell", 1.20, -450, 1),
    # === May (2 trades) ===
    Spec("2026-05-05 11:00", "GBPUSD", "buy",  1.00,  300, 3),    # Tue
    Spec("2026-05-07 13:00", "XAUUSD", "buy",  0.90, -330, 6),    # Thu
]

assert len(SPECS) == 35, f"Expected 35 specs, got {len(SPECS)}"


# ── Candle loading + lookup ───────────────────────────────────────────────────

def load_h1(symbol: str) -> pd.DataFrame:
    df = pd.read_parquet(HD / symbol / "H1.parquet")
    if pd.api.types.is_datetime64_any_dtype(df["time"]) and df["time"].dt.tz is None:
        df["time"] = df["time"].dt.tz_localize("UTC")
    return df.sort_values("time").reset_index(drop=True)


def find_candle(df: pd.DataFrame, dt: datetime) -> pd.Series:
    """Return the H1 candle bracketing ``dt`` (or the nearest prior)."""
    target = pd.Timestamp(dt).floor("h").tz_convert("UTC") if pd.Timestamp(dt).tz else pd.Timestamp(dt, tz="UTC").floor("h")
    # Use searchsorted on times to find nearest
    pos = df["time"].searchsorted(target)
    if pos >= len(df):
        pos = len(df) - 1
    elif pos > 0 and df.iloc[pos]["time"] > target:
        pos -= 1
    return df.iloc[pos]


# ── Trade composition ────────────────────────────────────────────────────────

def compose(spec: Spec, candle: pd.Series, ticket: int) -> dict:
    contract_value, decimals = CONTRACT[spec.symbol]
    sl_dist, tp_dist = RR[spec.symbol]

    open_dt = datetime.strptime(spec.open_dt, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
    close_dt = open_dt + timedelta(hours=spec.hold_h)

    low = float(candle["low"])
    high = float(candle["high"])
    # Entry inside the actual candle range — bias slightly toward the side
    # the trader is taking (buys near low side of the H1, sells near high)
    if spec.side == "buy":
        entry = round(low + (high - low) * 0.35, decimals)
    else:
        entry = round(high - (high - low) * 0.35, decimals)

    # Exit back-computed so gross profit_loss == spec.target_profit
    # For buy:  pnl = (exit - entry) * lots * contract_value
    # For sell: pnl = (entry - exit) * lots * contract_value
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
    # Small swap on overnights (>22h held); approx -$0.50/lot/day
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


# ── XLSX writer ──────────────────────────────────────────────────────────────

def write_xlsx(trades: list[dict], path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Report"

    # MT5-style header rows (cosmetic — the importer skips until it finds
    # the "Positions" section title)
    ws.append(["Trading History Report"])
    ws.append(["Account:", "1041234 (FundedNext-Pro, 100000 USD)"])
    ws.append(["Name:", "Demo Trader"])
    ws.append(["Period:", "2026.01.01 - 2026.05.18"])
    ws.append([])

    # The importer locates this row by the single-cell "Positions" marker.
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
    # Blank row terminates the section for the parser
    ws.append([])

    # Summary footer (cosmetic only)
    ws.append(["Summary"])
    ws.append(["Total Net Profit:", round(sum(t["profit"] + t["commission"] + t["swap"] for t in trades), 2)])
    ws.append(["Gross Profit:", round(sum(t["profit"] for t in trades if t["profit"] > 0), 2)])
    ws.append(["Gross Loss:", round(sum(t["profit"] for t in trades if t["profit"] < 0), 2)])
    ws.append(["Total Trades:", len(trades)])

    wb.save(path)


# ── Verification ─────────────────────────────────────────────────────────────

def verify(trades: list[dict]) -> None:
    """Print the aggregates the AI will see, to confirm narrative targets."""
    import collections

    print("\n" + "=" * 72)
    print(f"VERIFICATION — {len(trades)} trades")
    print("=" * 72)

    def net(t: dict) -> float:
        return t["profit"] + t["commission"] + t["swap"]

    total_profit = sum(t["profit"] for t in trades)
    total_comm = sum(t["commission"] for t in trades)
    total_swap = sum(t["swap"] for t in trades)
    total_net = sum(net(t) for t in trades)
    wins = sum(1 for t in trades if net(t) > 0)
    losses = sum(1 for t in trades if net(t) < 0)

    print(f"Gross profit_loss: ${total_profit:+,.2f}")
    print(f"Total commission:  ${total_comm:+,.2f}")
    print(f"Total swap:        ${total_swap:+,.2f}")
    print(f"Net P&L:           ${total_net:+,.2f}")
    print(f"WR overall: {wins}/{len(trades)} = {wins/len(trades)*100:.1f}%")
    fees_pct = abs(total_comm + total_swap) / max(abs(total_net), 1) * 100
    print(f"fees_pct_of_pnl:   {fees_pct:.1f}%")

    # By symbol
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

    # By direction
    print("\nBy direction:")
    by_dir = collections.defaultdict(lambda: {"trades": 0, "wins": 0, "pnl": 0.0})
    for t in trades:
        b = by_dir[t["type"]]
        b["trades"] += 1
        b["wins"] += 1 if net(t) > 0 else 0
        b["pnl"] += net(t)
    for d, b in by_dir.items():
        print(f"  {d:5s} trades={b['trades']:2d}  WR={b['wins']/b['trades']*100:5.1f}%  pnl=${b['pnl']:+,.2f}")

    # By day of week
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

    # By trades-per-day bucket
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


# ── Main ─────────────────────────────────────────────────────────────────────

def main() -> None:
    candles = {s: load_h1(s) for s in {"XAUUSD", "GBPUSD", "NAS100"}}

    trades: list[dict] = []
    ticket = 178350001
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
