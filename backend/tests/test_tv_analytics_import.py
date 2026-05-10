"""Tests for TradingView-style "analytics" CSV import.

The parser auto-detects this format by header signature so users can drop
the file in without going through the column mapper. Covers detection,
parsing semantics (symbol prefix, direction synonyms, typo column,
date format), and dedup by external_id.
"""
import pytest
from datetime import datetime, timezone


# Real-world sample: TradingView paper-trading export. Headers include
# the typo `initalSL`, slash-separated YYYY/MM/DD dates, and exchange-
# prefixed pair values.
SAMPLE_CSV = """\
id,dateStart,dateEnd,pair,uPnL,rPnL,side,entryPrice,initalSL,maxTP,idealTP,amount,amountClosed,status,day,tags,avgClosePrice,avgRiskReward,maxRiskReward,exchangeRate,initialBalance,currentRealizedBalance
222789294,2026/04/06 02:59:55,2026/04/06 08:46:10,OANDA:XAUUSD,0,4839.2,buy,4648.105,,4696.497,4858.215,100,100,closed,1,,4696.497,,0.01,1,100000,104839.2
222792436,2026/04/07 06:59:55,2026/04/07 07:32:10,OANDA:XAUUSD,0,4792.5,sell,4653.585,,4637.61,4607.63,300,300,closed,2,,4637.61,,0,1,100000,109631.7
"""


def _csv_bytes(text: str) -> bytes:
    return text.encode("utf-8")


# ── Detection ────────────────────────────────────────────────────────────────


class TestDetection:
    def test_matches_real_export(self):
        from backend.routers.trades import _is_tv_analytics_csv
        headers = SAMPLE_CSV.split("\n", 1)[0].split(",")
        assert _is_tv_analytics_csv(headers) is True

    def test_does_not_match_binance(self):
        from backend.routers.trades import _is_tv_analytics_csv
        headers = ["UID", "Time", "Symbol", "Side", "Price", "Quantity",
                   "Realized Profit", "Trade ID", "Order ID"]
        assert _is_tv_analytics_csv(headers) is False

    def test_does_not_match_bybit(self):
        from backend.routers.trades import _is_tv_analytics_csv
        headers = ["Currency", "Contract", "Type", "Direction", "Quantity",
                   "Filled Price", "Fee Paid", "Cash Flow", "Action",
                   "OrderId", "Time"]
        assert _is_tv_analytics_csv(headers) is False

    def test_partial_overlap_rejected(self):
        """A file with `id`, `side`, `amount` alone shouldn't match — needs
        the full TV-flavored set."""
        from backend.routers.trades import _is_tv_analytics_csv
        headers = ["id", "side", "amount", "price", "time"]
        assert _is_tv_analytics_csv(headers) is False


# ── Parsing ──────────────────────────────────────────────────────────────────


class TestParse:
    def test_basic_round_trip(self):
        from backend.routers.trades import _parse_tv_analytics_csv
        trades = _parse_tv_analytics_csv(_csv_bytes(SAMPLE_CSV), account_id=1)
        assert len(trades) == 2

    def test_symbol_prefix_stripped(self):
        from backend.routers.trades import _parse_tv_analytics_csv
        trades = _parse_tv_analytics_csv(_csv_bytes(SAMPLE_CSV), account_id=1)
        assert all(t["symbol"] == "XAUUSD" for t in trades)

    def test_first_trade_fields(self):
        from backend.routers.trades import _parse_tv_analytics_csv
        trades = _parse_tv_analytics_csv(_csv_bytes(SAMPLE_CSV), account_id=1)
        t = trades[0]
        assert t["direction"].value == "buy"
        assert t["entry_price"] == pytest.approx(4648.105)
        assert t["exit_price"] == pytest.approx(4696.497)
        assert t["lots"] == pytest.approx(100.0)
        assert t["profit_loss"] == pytest.approx(4839.2)
        assert t["take_profit"] == pytest.approx(4858.215)
        assert t["stop_loss"] is None
        assert t["external_id"] == "222789294"
        assert t["status"].value == "closed"
        assert t["open_time"] == datetime(2026, 4, 6, 2, 59, 55, tzinfo=timezone.utc)
        assert t["close_time"] == datetime(2026, 4, 6, 8, 46, 10, tzinfo=timezone.utc)

    def test_short_trade(self):
        from backend.routers.trades import _parse_tv_analytics_csv
        trades = _parse_tv_analytics_csv(_csv_bytes(SAMPLE_CSV), account_id=1)
        sell = [t for t in trades if t["direction"].value == "sell"][0]
        assert sell["entry_price"] == pytest.approx(4653.585)
        assert sell["exit_price"] == pytest.approx(4637.61)
        assert sell["take_profit"] == pytest.approx(4607.63)

    def test_long_short_synonyms(self):
        """Sources sometimes ship side as long/short — accept both."""
        from backend.routers.trades import _parse_tv_analytics_csv
        csv = SAMPLE_CSV.replace(",buy,", ",long,").replace(",sell,", ",short,")
        trades = _parse_tv_analytics_csv(_csv_bytes(csv), account_id=1)
        directions = sorted(t["direction"].value for t in trades)
        assert directions == ["buy", "sell"]

    def test_initial_sl_correct_spelling(self):
        """If a future export fixes the typo, fall through to `initialSL`."""
        from backend.routers.trades import _parse_tv_analytics_csv
        csv = SAMPLE_CSV.replace(
            "initalSL", "initialSL"
        ).replace(
            # Inject a real SL value so we can verify the fallback works
            "OANDA:XAUUSD,0,4839.2,buy,4648.105,,",
            "OANDA:XAUUSD,0,4839.2,buy,4648.105,4600.0,",
        )
        trades = _parse_tv_analytics_csv(_csv_bytes(csv), account_id=1)
        long_trade = [t for t in trades if t["direction"].value == "buy"][0]
        assert long_trade["stop_loss"] == pytest.approx(4600.0)

    def test_unknown_direction_skipped(self):
        from backend.routers.trades import _parse_tv_analytics_csv
        csv = SAMPLE_CSV.replace(",buy,", ",bogus,")
        trades = _parse_tv_analytics_csv(_csv_bytes(csv), account_id=1)
        # The "buy" row is dropped; the "sell" row remains.
        assert len(trades) == 1
        assert trades[0]["direction"].value == "sell"

    def test_multi_colon_symbol(self):
        """rsplit defends against nested namespaces like EX:GROUP:SYMBOL."""
        from backend.routers.trades import _parse_tv_analytics_csv
        csv = SAMPLE_CSV.replace("OANDA:XAUUSD", "EXCHANGE:GROUP:XAUUSD")
        trades = _parse_tv_analytics_csv(_csv_bytes(csv), account_id=1)
        assert all(t["symbol"] == "XAUUSD" for t in trades)

    def test_commission_swap_zeroed(self):
        """Format has no fee columns — both default to 0 for consistency
        with cTrader/QUIK importers."""
        from backend.routers.trades import _parse_tv_analytics_csv
        trades = _parse_tv_analytics_csv(_csv_bytes(SAMPLE_CSV), account_id=1)
        assert all(t["commission"] == 0.0 and t["swap"] == 0.0 for t in trades)
