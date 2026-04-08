"""Tests for Binance Futures CSV/XLSX import and dedup logic."""
import io
import csv
import zipfile
import pytest
from datetime import datetime, timezone, timedelta

from backend.tests.conftest import TestSession


# ── Sample Binance CSV data ───────────────────────────────────────────────────

BINANCE_CSV_HEADER = "Uid,Time,Symbol,Side,Price,Quantity,Amount,Fee,Realized Profit,Buyer,Maker,Trade ID,Order ID"

# Two closing fills for one short trade (BUY to close), and two opening fills (SELL)
BINANCE_CSV_ROWS = [
    # Opening fills (pnl=0) — SELL to open a short
    "111,26-03-16 06:00:00,BTCUSDT,SELL,74000.0,0.6,44400.0,22.0 USDT,0,false,false,1001,ORD_OPEN_1",
    "111,26-03-16 06:00:00,BTCUSDT,SELL,74000.0,0.4,29600.0,14.8 USDT,0,false,false,1002,ORD_OPEN_1",
    # Closing fills (pnl!=0) — BUY to close the short (profit because price dropped)
    "111,26-03-16 09:00:00,BTCUSDT,BUY,73500.0,0.6,44100.0,22.05 USDT,300.0,true,false,2001,ORD_CLOSE_1",
    "111,26-03-16 09:00:00,BTCUSDT,BUY,73500.0,0.4,29400.0,14.7 USDT,200.0,true,false,2002,ORD_CLOSE_1",
    # Second trade: a long (BUY to open, SELL to close)
    "111,26-03-10 10:00:00,ETHUSDT,BUY,2000.0,5.0,10000.0,5.0 USDT,0,true,false,3001,ORD_OPEN_2",
    "111,26-03-10 12:00:00,ETHUSDT,SELL,2100.0,5.0,10500.0,5.25 USDT,500.0,false,false,4001,ORD_CLOSE_2",
]


def _make_csv(rows=BINANCE_CSV_ROWS) -> bytes:
    """Build a Binance CSV file from rows."""
    lines = [BINANCE_CSV_HEADER] + rows
    return ("\n".join(lines)).encode("utf-8-sig")


def _make_zip(csv_bytes: bytes, inner_name: str = "trades.csv") -> bytes:
    """Wrap CSV bytes into a ZIP archive."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(inner_name, csv_bytes)
    return buf.getvalue()


def _make_xlsx(rows=BINANCE_CSV_ROWS) -> bytes:
    """Build a Binance-style XLSX with metadata rows + header + data."""
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet0"

    # Metadata rows (like real Binance export)
    for _ in range(9):
        ws.append(["", ""])

    # Header row with 2 empty leading cols
    headers = BINANCE_CSV_HEADER.split(",")
    ws.append(["", ""] + headers)

    # Data rows
    for row_str in rows:
        cells = row_str.split(",")
        ws.append(["", ""] + cells)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture
def binance_account(client, auth_headers):
    """Create a Binance-type account."""
    resp = client.post("/accounts/", json={
        "name": "Binance Test",
        "initial_balance": 10000.0,
        "account_type": "real",
        "currency": "USD",
        "binance_api_key": "test_key_1234567890abcdef",
        "binance_api_secret": "test_secret_1234567890abcdef",
    }, headers=auth_headers)
    assert resp.status_code == 201
    return resp.json()


# ── Parser unit tests ─────────────────────────────────────────────────────────


class TestBinanceCsvDetection:
    def test_is_binance_csv_true(self):
        from backend.routers.trades import _is_binance_csv
        headers = BINANCE_CSV_HEADER.split(",")
        assert _is_binance_csv(headers) is True

    def test_is_binance_csv_false_mt5(self):
        from backend.routers.trades import _is_binance_csv
        assert _is_binance_csv(["Deal", "Open time", "Symbol", "Direction"]) is False

    def test_is_binance_csv_false_empty(self):
        from backend.routers.trades import _is_binance_csv
        assert _is_binance_csv([]) is False


class TestTimezoneExtraction:
    def test_extract_utc_plus(self):
        from backend.routers.trades import _extract_tz_offset
        assert _extract_tz_offset("Binance-Futures-Trade-History-2026(UTC+1).csv") == 1
        assert _extract_tz_offset("file(UTC+3).zip") == 3
        assert _extract_tz_offset("file(UTC+12).csv") == 12

    def test_extract_utc_minus(self):
        from backend.routers.trades import _extract_tz_offset
        assert _extract_tz_offset("file(UTC-5).csv") == -5

    def test_extract_utc_zero(self):
        from backend.routers.trades import _extract_tz_offset
        assert _extract_tz_offset("file(UTC+0).csv") == 0

    def test_no_utc_in_name(self):
        from backend.routers.trades import _extract_tz_offset
        assert _extract_tz_offset("random-file.csv") == 0


class TestBinanceTimeParser:
    def test_parse_utc0(self):
        from backend.routers.trades import _parse_binance_time
        dt = _parse_binance_time("26-03-16 09:00:00", tz_offset_hours=0)
        assert dt == datetime(2026, 3, 16, 9, 0, 0, tzinfo=timezone.utc)

    def test_parse_utc_plus1(self):
        from backend.routers.trades import _parse_binance_time
        dt = _parse_binance_time("26-03-16 10:00:00", tz_offset_hours=1)
        # 10:00 UTC+1 = 09:00 UTC
        assert dt == datetime(2026, 3, 16, 9, 0, 0, tzinfo=timezone.utc)

    def test_parse_utc_minus5(self):
        from backend.routers.trades import _parse_binance_time
        dt = _parse_binance_time("26-03-16 04:00:00", tz_offset_hours=-5)
        # 04:00 UTC-5 = 09:00 UTC
        assert dt == datetime(2026, 3, 16, 9, 0, 0, tzinfo=timezone.utc)


class TestBinanceFeeParser:
    def test_normal_fee(self):
        from backend.routers.trades import _parse_binance_fee
        assert _parse_binance_fee("13.84473360 BNFCR") == pytest.approx(13.8447336)

    def test_usdt_fee(self):
        from backend.routers.trades import _parse_binance_fee
        assert _parse_binance_fee("5.25 USDT") == pytest.approx(5.25)

    def test_empty(self):
        from backend.routers.trades import _parse_binance_fee
        assert _parse_binance_fee("") == 0.0
        assert _parse_binance_fee("  ") == 0.0


class TestZipExtraction:
    def test_extract_csv_from_zip(self):
        from backend.routers.trades import _extract_zip_csv
        csv_data = b"header1,header2\nval1,val2"
        zip_bytes = _make_zip(csv_data)
        result = _extract_zip_csv(zip_bytes)
        assert result == csv_data

    def test_not_a_zip(self):
        from backend.routers.trades import _extract_zip_csv
        assert _extract_zip_csv(b"just some text") is None

    def test_zip_without_csv(self):
        from backend.routers.trades import _extract_zip_csv
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("readme.txt", "hello")
        assert _extract_zip_csv(buf.getvalue()) is None


class TestBinanceXlsxExtraction:
    def test_extract_binance_xlsx(self):
        from backend.routers.trades import _extract_binance_xlsx_as_csv, _is_binance_csv
        xlsx_bytes = _make_xlsx()
        csv_bytes = _extract_binance_xlsx_as_csv(xlsx_bytes)
        assert csv_bytes is not None
        text = csv_bytes.decode("utf-8-sig")
        first_line = text.split("\n")[0]
        headers = [h.strip() for h in first_line.split(",")]
        assert _is_binance_csv(headers)

    def test_non_binance_xlsx_returns_none(self):
        from backend.routers.trades import _extract_binance_xlsx_as_csv
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Deal", "Open time", "Symbol", "Direction"])
        ws.append(["12345", "2026-01-01", "EURUSD", "buy"])
        buf = io.BytesIO()
        wb.save(buf)
        assert _extract_binance_xlsx_as_csv(buf.getvalue()) is None


# ── CSV parser integration tests ──────────────────────────────────────────────


class TestParseBinanceCsv:
    def test_parse_two_trades(self):
        from backend.routers.trades import _parse_binance_csv
        trades = _parse_binance_csv(_make_csv(), account_id=1, tz_offset=0)
        assert len(trades) == 2

    def test_short_trade_direction(self):
        from backend.routers.trades import _parse_binance_csv
        trades = _parse_binance_csv(_make_csv(), account_id=1, tz_offset=0)
        # ORD_CLOSE_1: BUY to close → was short → direction = "sell"
        short_trade = [t for t in trades if t["binance_trade_id"] == "f_ord_ORD_CLOSE_1"][0]
        assert short_trade["direction"].value == "sell"

    def test_long_trade_direction(self):
        from backend.routers.trades import _parse_binance_csv
        trades = _parse_binance_csv(_make_csv(), account_id=1, tz_offset=0)
        # ORD_CLOSE_2: SELL to close → was long → direction = "buy"
        long_trade = [t for t in trades if t["binance_trade_id"] == "f_ord_ORD_CLOSE_2"][0]
        assert long_trade["direction"].value == "buy"

    def test_pnl_aggregation(self):
        from backend.routers.trades import _parse_binance_csv
        trades = _parse_binance_csv(_make_csv(), account_id=1, tz_offset=0)
        short_trade = [t for t in trades if t["binance_trade_id"] == "f_ord_ORD_CLOSE_1"][0]
        assert short_trade["profit_loss"] == pytest.approx(500.0)  # 300 + 200
        assert short_trade["lots"] == pytest.approx(1.0)  # 0.6 + 0.4

    def test_commission_aggregation(self):
        from backend.routers.trades import _parse_binance_csv
        trades = _parse_binance_csv(_make_csv(), account_id=1, tz_offset=0)
        short_trade = [t for t in trades if t["binance_trade_id"] == "f_ord_ORD_CLOSE_1"][0]
        assert short_trade["commission"] == pytest.approx(36.75)  # 22.05 + 14.7

    def test_entry_price_calculation_short(self):
        from backend.routers.trades import _parse_binance_csv
        trades = _parse_binance_csv(_make_csv(), account_id=1, tz_offset=0)
        short_trade = [t for t in trades if t["binance_trade_id"] == "f_ord_ORD_CLOSE_1"][0]
        # Short: entry = exit + pnl/qty = 73500 + 500/1.0 = 74000
        assert short_trade["entry_price"] == pytest.approx(74000.0)

    def test_entry_price_calculation_long(self):
        from backend.routers.trades import _parse_binance_csv
        trades = _parse_binance_csv(_make_csv(), account_id=1, tz_offset=0)
        long_trade = [t for t in trades if t["binance_trade_id"] == "f_ord_ORD_CLOSE_2"][0]
        # Long: entry = exit - pnl/qty = 2100 - 500/5 = 2000
        assert long_trade["entry_price"] == pytest.approx(2000.0)

    def test_open_time_from_opening_fills(self):
        from backend.routers.trades import _parse_binance_csv
        trades = _parse_binance_csv(_make_csv(), account_id=1, tz_offset=0)
        short_trade = [t for t in trades if t["binance_trade_id"] == "f_ord_ORD_CLOSE_1"][0]
        # Opening fills are at 06:00, closing at 09:00
        assert short_trade["open_time"] == datetime(2026, 3, 16, 6, 0, tzinfo=timezone.utc)
        assert short_trade["close_time"] == datetime(2026, 3, 16, 9, 0, tzinfo=timezone.utc)

    def test_timezone_offset_applied(self):
        from backend.routers.trades import _parse_binance_csv
        trades_utc0 = _parse_binance_csv(_make_csv(), account_id=1, tz_offset=0)
        trades_utc1 = _parse_binance_csv(_make_csv(), account_id=1, tz_offset=1)
        t0 = trades_utc0[0]["close_time"]
        t1 = trades_utc1[0]["close_time"]
        assert (t0 - t1) == timedelta(hours=1)

    def test_source_marked_as_import(self):
        from backend.routers.trades import _parse_binance_csv
        trades = _parse_binance_csv(_make_csv(), account_id=1, tz_offset=0)
        for t in trades:
            assert t["source"] == "import"

    def test_all_trades_closed_status(self):
        from backend.routers.trades import _parse_binance_csv
        from backend.models import TradeStatus
        trades = _parse_binance_csv(_make_csv(), account_id=1, tz_offset=0)
        for t in trades:
            assert t["status"] == TradeStatus.closed

    def test_empty_csv(self):
        from backend.routers.trades import _parse_binance_csv
        csv_data = BINANCE_CSV_HEADER.encode("utf-8-sig")
        trades = _parse_binance_csv(csv_data, account_id=1)
        assert trades == []

    def test_only_opening_fills_no_trades(self):
        from backend.routers.trades import _parse_binance_csv
        rows = [
            "111,26-03-16 06:00:00,BTCUSDT,SELL,74000.0,1.0,74000.0,37.0 USDT,0,false,false,1001,ORD1",
        ]
        trades = _parse_binance_csv(_make_csv(rows), account_id=1)
        assert trades == []


# ── Endpoint integration tests ────────────────────────────────────────────────


class TestImportCsvEndpoint:
    def test_import_binance_csv(self, client, auth_headers, binance_account):
        csv_bytes = _make_csv()
        resp = client.post(
            f"/trades/import-csv?account_id={binance_account['id']}&currency=USD&tz_offset=0",
            files={"file": ("trades.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["imported"] == 2
        assert data["total"] == 2
        assert data.get("skipped", 0) == 0

    def test_import_binance_xlsx(self, client, auth_headers, binance_account):
        xlsx_bytes = _make_xlsx()
        resp = client.post(
            f"/trades/import-csv?account_id={binance_account['id']}&currency=USD&tz_offset=0",
            files={"file": ("trades.xlsx", io.BytesIO(xlsx_bytes), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["imported"] == 2

    def test_import_binance_zip(self, client, auth_headers, binance_account):
        csv_bytes = _make_csv()
        zip_bytes = _make_zip(csv_bytes, "Binance-Futures-Trade-History(UTC+0).csv")
        resp = client.post(
            f"/trades/import-csv?account_id={binance_account['id']}&currency=USD",
            files={"file": ("export(UTC+0).zip", io.BytesIO(zip_bytes), "application/zip")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["imported"] == 2

    def test_reimport_same_csv_no_duplicates(self, client, auth_headers, binance_account):
        csv_bytes = _make_csv()
        acc_id = binance_account["id"]

        # First import
        resp1 = client.post(
            f"/trades/import-csv?account_id={acc_id}&currency=USD&tz_offset=0",
            files={"file": ("trades.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp1.json()["imported"] == 2

        # Second import of same file — upsert by binance_trade_id
        resp2 = client.post(
            f"/trades/import-csv?account_id={acc_id}&currency=USD&tz_offset=0",
            files={"file": ("trades.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp2.json()["imported"] == 0

        # Verify only 2 trades exist, not 4
        trades_resp = client.get(f"/trades/?account_id={acc_id}&page_size=100", headers=auth_headers)
        assert trades_resp.json()["total"] == 2

    def test_import_with_tz_offset(self, client, auth_headers, binance_account):
        csv_bytes = _make_csv()
        acc_id = binance_account["id"]

        resp = client.post(
            f"/trades/import-csv?account_id={acc_id}&currency=USD&tz_offset=3",
            files={"file": ("trades.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["imported"] == 2

        # Check that times are shifted by -3 hours
        trades_resp = client.get(f"/trades/?account_id={acc_id}&page_size=100&sort_by=open_time&sort_dir=desc", headers=auth_headers)
        items = trades_resp.json()["items"]
        # Closing fill at 09:00 with tz_offset=3 → 06:00 UTC
        short_trade = [t for t in items if t["symbol"] == "BTCUSDT" and t["profit_loss"] == 500.0][0]
        assert "06:00:00" in short_trade["close_time"]

    def test_source_field_set_to_import(self, client, auth_headers, binance_account):
        csv_bytes = _make_csv()
        client.post(
            f"/trades/import-csv?account_id={binance_account['id']}&currency=USD&tz_offset=0",
            files={"file": ("trades.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        # Check source in DB
        db = TestSession()
        from backend.models import Trade
        trades = db.query(Trade).filter(Trade.account_id == binance_account["id"]).all()
        for t in trades:
            assert t.source == "import"
        db.close()


class TestFuzzyDedup:
    def test_fuzzy_match_skips_api_synced_trades(self, client, auth_headers, binance_account):
        """Simulate API-synced trades, then import CSV — should skip all."""
        acc_id = binance_account["id"]
        db = TestSession()
        from backend.models import Trade, TradeDirection, TradeStatus

        # Insert trades as if synced by API (different binance_trade_id format)
        db.add(Trade(
            account_id=acc_id, symbol="BTCUSDT", direction=TradeDirection.sell,
            status=TradeStatus.closed, entry_price=74000, exit_price=73500,
            lots=1.0, profit_loss=500.0, commission=36.75,
            open_time=datetime(2026, 3, 16, 6, 0, tzinfo=timezone.utc),
            close_time=datetime(2026, 3, 16, 9, 0, tzinfo=timezone.utc),
            binance_trade_id="f_inc_api_12345",
        ))
        db.add(Trade(
            account_id=acc_id, symbol="ETHUSDT", direction=TradeDirection.buy,
            status=TradeStatus.closed, entry_price=2000, exit_price=2100,
            lots=5.0, profit_loss=500.0, commission=5.25,
            open_time=datetime(2026, 3, 10, 10, 0, tzinfo=timezone.utc),
            close_time=datetime(2026, 3, 10, 12, 0, tzinfo=timezone.utc),
            binance_trade_id="f_inc_api_12346",
        ))
        db.commit()
        db.close()

        # Now import CSV with same trades
        csv_bytes = _make_csv()
        resp = client.post(
            f"/trades/import-csv?account_id={acc_id}&currency=USD&tz_offset=0",
            files={"file": ("trades.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        data = resp.json()
        assert data["imported"] == 0
        assert data["skipped"] == 2

        # Verify still only 2 trades
        trades_resp = client.get(f"/trades/?account_id={acc_id}&page_size=100", headers=auth_headers)
        assert trades_resp.json()["total"] == 2

    def test_fuzzy_match_allows_different_trades(self, client, auth_headers, binance_account):
        """API-synced trade for BTCUSDT, but CSV has ETHUSDT — should import."""
        acc_id = binance_account["id"]
        db = TestSession()
        from backend.models import Trade, TradeDirection, TradeStatus

        # Only a BTC trade exists from API
        db.add(Trade(
            account_id=acc_id, symbol="BTCUSDT", direction=TradeDirection.sell,
            status=TradeStatus.closed, entry_price=74000, exit_price=73500,
            lots=1.0, profit_loss=500.0, commission=36.75,
            open_time=datetime(2026, 3, 16, 6, 0, tzinfo=timezone.utc),
            close_time=datetime(2026, 3, 16, 9, 0, tzinfo=timezone.utc),
            binance_trade_id="f_inc_api_99999",
        ))
        db.commit()
        db.close()

        csv_bytes = _make_csv()
        resp = client.post(
            f"/trades/import-csv?account_id={acc_id}&currency=USD&tz_offset=0",
            files={"file": ("trades.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        data = resp.json()
        # BTC skipped (fuzzy match), ETH imported
        assert data["skipped"] == 1
        assert data["imported"] == 1

    def test_fuzzy_match_unit(self):
        """Unit test for _fuzzy_match_exists."""
        from backend.routers.trades import _fuzzy_match_exists
        from backend.models import Trade, TradeDirection, TradeStatus

        db = TestSession()
        db.add(Trade(
            account_id=999, symbol="BTCUSDT", direction=TradeDirection.sell,
            status=TradeStatus.closed, entry_price=74000, exit_price=73500,
            lots=1.0, profit_loss=500.0, commission=10,
            open_time=datetime(2026, 3, 16, 6, 0, tzinfo=timezone.utc),
            close_time=datetime(2026, 3, 16, 9, 0, tzinfo=timezone.utc),
            binance_trade_id="existing_1",
        ))
        db.commit()

        # Same trade — should match
        assert _fuzzy_match_exists(db, 999, {
            "symbol": "BTCUSDT",
            "close_time": datetime(2026, 3, 16, 9, 0, 30, tzinfo=timezone.utc),  # 30s diff
            "profit_loss": 500.0,
        }) is True

        # Different symbol — no match
        assert _fuzzy_match_exists(db, 999, {
            "symbol": "ETHUSDT",
            "close_time": datetime(2026, 3, 16, 9, 0, tzinfo=timezone.utc),
            "profit_loss": 500.0,
        }) is False

        # Same symbol but time too far (3 min > 2 min window)
        assert _fuzzy_match_exists(db, 999, {
            "symbol": "BTCUSDT",
            "close_time": datetime(2026, 3, 16, 9, 3, 0, tzinfo=timezone.utc),
            "profit_loss": 500.0,
        }) is False

        # Same symbol/time but pnl too different
        assert _fuzzy_match_exists(db, 999, {
            "symbol": "BTCUSDT",
            "close_time": datetime(2026, 3, 16, 9, 0, tzinfo=timezone.utc),
            "profit_loss": 1000.0,  # 100% diff
        }) is False

        db.close()


class TestImportSourceField:
    """Verify that all file-imported trades get source='import'."""

    def test_mt5_csv_import_sets_source(self, client, auth_headers, account):
        """MT5 CSV import should also set source=import."""
        # Build a minimal MT5-style CSV
        rows = [
            "Позиция,Время открытия,Символ,Тип,Объём,Цена открытия,S/L,T/P,Время закрытия,Цена закрытия,Комиссия,Своп,Прибыль",
            "12345,2026.01.15 10:00:00,EURUSD,buy,0.1,1.1000,0,0,2026.01.15 12:00:00,1.1050,-2.0,0,50.0",
        ]
        csv_bytes = "\n".join(rows).encode("utf-8-sig")

        resp = client.post(
            f"/trades/import-csv?account_id={account['id']}&currency=USD",
            files={"file": ("report.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 200

        db = TestSession()
        from backend.models import Trade
        trades = db.query(Trade).filter(Trade.account_id == account["id"]).all()
        for t in trades:
            assert t.source == "import"
        db.close()
