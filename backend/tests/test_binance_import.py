"""Tests for Binance/Bybit Futures CSV/XLSX import and dedup logic."""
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
    resp = client.post("/api/accounts/", json={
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


class TestZipRejected:
    """ZIP uploads must be rejected on all import endpoints."""

    def test_import_csv_rejects_zip(self, client, auth_headers, binance_account):
        zip_bytes = _make_zip(_make_csv(), "trades.csv")
        resp = client.post(
            f"/api/trades/import-csv?account_id={binance_account['id']}&currency=USD",
            files={"file": ("export.zip", io.BytesIO(zip_bytes), "application/zip")},
            headers=auth_headers,
        )
        assert resp.status_code == 400
        assert "ZIP" in resp.json()["detail"]

    def test_preview_csv_rejects_zip(self, client, auth_headers):
        zip_bytes = _make_zip(_make_csv(), "trades.csv")
        resp = client.post(
            "/api/trades/preview-csv",
            files={"file": ("export.zip", io.BytesIO(zip_bytes), "application/zip")},
            headers=auth_headers,
        )
        assert resp.status_code == 400
        assert "ZIP" in resp.json()["detail"]


class TestImportSizeLimit:
    """Uploads above 10MB must be rejected with 400."""

    def test_import_csv_rejects_oversize(self, client, auth_headers, binance_account):
        big = b"a" * (10 * 1024 * 1024 + 1)
        resp = client.post(
            f"/api/trades/import-csv?account_id={binance_account['id']}&currency=USD",
            files={"file": ("big.csv", io.BytesIO(big), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 400
        assert "too large" in resp.json()["detail"].lower()

    def test_preview_csv_rejects_oversize(self, client, auth_headers):
        big = b"a" * (10 * 1024 * 1024 + 1)
        resp = client.post(
            "/api/trades/preview-csv",
            files={"file": ("big.csv", io.BytesIO(big), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 400
        assert "too large" in resp.json()["detail"].lower()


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
        # Stored negative (cost) so net PnL = profit_loss + commission + swap
        # works consistently with synced trades and the accounts balance calc.
        assert short_trade["commission"] == pytest.approx(-36.75)  # -(22.05 + 14.7)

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
            f"/api/trades/import-csv?account_id={binance_account['id']}&currency=USD&tz_offset=0",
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
            f"/api/trades/import-csv?account_id={binance_account['id']}&currency=USD&tz_offset=0",
            files={"file": ("trades.xlsx", io.BytesIO(xlsx_bytes), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["imported"] == 2

    def test_reimport_same_csv_no_duplicates(self, client, auth_headers, binance_account):
        csv_bytes = _make_csv()
        acc_id = binance_account["id"]

        # First import
        resp1 = client.post(
            f"/api/trades/import-csv?account_id={acc_id}&currency=USD&tz_offset=0",
            files={"file": ("trades.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp1.json()["imported"] == 2

        # Second import of same file — upsert by binance_trade_id
        resp2 = client.post(
            f"/api/trades/import-csv?account_id={acc_id}&currency=USD&tz_offset=0",
            files={"file": ("trades.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp2.json()["imported"] == 0

        # Verify only 2 trades exist, not 4
        trades_resp = client.get(f"/api/trades/?account_id={acc_id}&page_size=100", headers=auth_headers)
        assert trades_resp.json()["total"] == 2

    def test_import_with_tz_offset(self, client, auth_headers, binance_account):
        csv_bytes = _make_csv()
        acc_id = binance_account["id"]

        resp = client.post(
            f"/api/trades/import-csv?account_id={acc_id}&currency=USD&tz_offset=3",
            files={"file": ("trades.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["imported"] == 2

        # Check that times are shifted by -3 hours
        trades_resp = client.get(f"/api/trades/?account_id={acc_id}&page_size=100&sort_by=open_time&sort_dir=desc", headers=auth_headers)
        items = trades_resp.json()["items"]
        # Closing fill at 09:00 with tz_offset=3 → 06:00 UTC
        short_trade = [t for t in items if t["symbol"] == "BTCUSDT" and t["profit_loss"] == 500.0][0]
        assert "06:00:00" in short_trade["close_time"]

    def test_source_field_set_to_import(self, client, auth_headers, binance_account):
        csv_bytes = _make_csv()
        client.post(
            f"/api/trades/import-csv?account_id={binance_account['id']}&currency=USD&tz_offset=0",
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

        # Insert trades as if synced by API (different binance_trade_id format).
        # Must set user_id so user-scoped fuzzy dedup can find them.
        from backend.models import Account
        owner_id = db.query(Account.user_id).filter(Account.id == acc_id).scalar()
        db.add(Trade(
            account_id=acc_id, user_id=owner_id, symbol="BTCUSDT", direction=TradeDirection.sell,
            status=TradeStatus.closed, entry_price=74000, exit_price=73500,
            lots=1.0, profit_loss=500.0, commission=36.75,
            open_time=datetime(2026, 3, 16, 6, 0, tzinfo=timezone.utc),
            close_time=datetime(2026, 3, 16, 9, 0, tzinfo=timezone.utc),
            binance_trade_id="f_inc_api_12345",
        ))
        db.add(Trade(
            account_id=acc_id, user_id=owner_id, symbol="ETHUSDT", direction=TradeDirection.buy,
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
            f"/api/trades/import-csv?account_id={acc_id}&currency=USD&tz_offset=0",
            files={"file": ("trades.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        data = resp.json()
        assert data["imported"] == 0
        assert data["skipped"] == 2

        # Verify still only 2 trades
        trades_resp = client.get(f"/api/trades/?account_id={acc_id}&page_size=100", headers=auth_headers)
        assert trades_resp.json()["total"] == 2

    def test_fuzzy_match_allows_different_trades(self, client, auth_headers, binance_account):
        """API-synced trade for BTCUSDT, but CSV has ETHUSDT — should import."""
        acc_id = binance_account["id"]
        db = TestSession()
        from backend.models import Trade, TradeDirection, TradeStatus

        # Only a BTC trade exists from API
        from backend.models import Account
        owner_id = db.query(Account.user_id).filter(Account.id == acc_id).scalar()
        db.add(Trade(
            account_id=acc_id, user_id=owner_id, symbol="BTCUSDT", direction=TradeDirection.sell,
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
            f"/api/trades/import-csv?account_id={acc_id}&currency=USD&tz_offset=0",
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
        from backend.models import Trade, TradeDirection, TradeStatus, User, Account

        db = TestSession()
        # Conftest enables SQLite foreign_keys=ON so production-like FK
        # enforcement runs in tests. The inserted trade needs valid
        # account_id + user_id rows; create stub parents first.
        db.add(User(id=999, email="fuzzy@test", username="fuzzy",
                    hashed_password="x", is_verified=True))
        db.add(Account(id=999, user_id=999, name="fuzzy-acc",
                       currency="USD", initial_balance=1000.0))
        db.flush()
        db.add(Trade(
            account_id=999, user_id=999, symbol="BTCUSDT", direction=TradeDirection.sell,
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
            f"/api/trades/import-csv?account_id={account['id']}&currency=USD",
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


# ══════════════════════════════════════════════════════════════════════════════
# Bybit UM Transaction Log tests
# ══════════════════════════════════════════════════════════════════════════════

BYBIT_CSV_HEADER = "Currency,Contract,Type,Direction,Quantity,Position,Filled Price,Funding,Fee Paid,Cash Flow,Change,Wallet Balance,Action,OrderId,TradeId,Time"

BYBIT_CSV_ROWS = [
    # OPEN fills — SELL to open a short
    "USDT,BTCUSDT,TRADE,SELL,0.60000,0.60000,74000.00,0,-25.56000,0,0,9974.44,OPEN,ord-short-1,tid-1,2026-03-10 10:00:00.000",
    "USDT,BTCUSDT,TRADE,SELL,0.40000,1.00000,74000.00,0,-17.04000,0,0,9957.40,OPEN,ord-short-1,tid-2,2026-03-10 10:00:00.000",
    # CLOSE fills — BUY to close the short (profit: price dropped)
    "USDT,BTCUSDT,TRADE,BUY,0.60000,0.40000,73500.00,0,-24.18000,300.00,275.82,10233.22,CLOSE,ord-close-1,tid-3,2026-03-10 14:00:00.000",
    "USDT,BTCUSDT,TRADE,BUY,0.40000,0.00000,73500.00,0,-16.12000,200.00,183.88,10417.10,CLOSE,ord-close-1,tid-4,2026-03-10 14:00:00.000",
    # Second trade: OPEN long
    "USDT,ETHUSDT,TRADE,BUY,5.00000,5.00000,2000.00,0,-5.50000,0,0,10411.60,OPEN,ord-long-1,tid-5,2026-03-11 08:00:00.000",
    # CLOSE long — SELL
    "USDT,ETHUSDT,TRADE,SELL,5.00000,0.00000,2100.00,0,-5.78000,500.00,494.22,10905.82,CLOSE,ord-close-2,tid-6,2026-03-11 12:00:00.000",
    # Non-TRADE rows (should be ignored)
    "USDT,,TRANSFER_IN,--,0,0,0,0,0,5000.00,5000.00,5000.00,--,--,--,2026-03-09 08:00:00.000",
    "USDT,,SETTLEMENT,--,0,0,0,0,0,-1.23,-1.23,9998.77,--,--,--,2026-03-10 00:00:00.000",
]


def _make_bybit_csv(rows=BYBIT_CSV_ROWS) -> bytes:
    lines = [BYBIT_CSV_HEADER] + rows
    return ("\n".join(lines)).encode("utf-8-sig")


@pytest.fixture
def bybit_account(client, auth_headers):
    resp = client.post("/api/accounts/", json={
        "name": "Bybit Test",
        "initial_balance": 10000.0,
        "account_type": "real",
        "currency": "USD",
        "bybit_api_key": "test_bybit_key_1234567890",
        "bybit_api_secret": "test_bybit_secret_1234567890",
    }, headers=auth_headers)
    assert resp.status_code == 201
    return resp.json()


class TestBybitCsvDetection:
    def test_is_bybit_csv_true(self):
        from backend.routers.trades import _is_bybit_csv
        headers = BYBIT_CSV_HEADER.split(",")
        assert _is_bybit_csv(headers) is True

    def test_is_bybit_csv_false(self):
        from backend.routers.trades import _is_bybit_csv
        assert _is_bybit_csv(["Deal", "Open time", "Symbol"]) is False

    def test_not_confused_with_binance(self):
        from backend.routers.trades import _is_bybit_csv, _is_binance_csv
        binance_h = BINANCE_CSV_HEADER.split(",")
        bybit_h = BYBIT_CSV_HEADER.split(",")
        assert _is_bybit_csv(binance_h) is False
        assert _is_binance_csv(bybit_h) is False


class TestParseBybitCsv:
    def test_parse_two_trades(self):
        from backend.routers.trades import _parse_bybit_csv
        trades = _parse_bybit_csv(_make_bybit_csv(), account_id=1)
        assert len(trades) == 2

    def test_short_trade(self):
        from backend.routers.trades import _parse_bybit_csv
        trades = _parse_bybit_csv(_make_bybit_csv(), account_id=1)
        short = [t for t in trades if t["bybit_order_id"] == "ord-close-1"][0]
        assert short["direction"].value == "sell"
        assert short["profit_loss"] == pytest.approx(500.0)
        assert short["lots"] == pytest.approx(1.0)
        assert short["entry_price"] == pytest.approx(74000.0)
        assert short["exit_price"] == pytest.approx(73500.0)
        assert short["commission"] == pytest.approx(-40.30)  # negative cost

    def test_long_trade(self):
        from backend.routers.trades import _parse_bybit_csv
        trades = _parse_bybit_csv(_make_bybit_csv(), account_id=1)
        long = [t for t in trades if t["bybit_order_id"] == "ord-close-2"][0]
        assert long["direction"].value == "buy"
        assert long["profit_loss"] == pytest.approx(500.0)
        assert long["entry_price"] == pytest.approx(2000.0)
        assert long["exit_price"] == pytest.approx(2100.0)

    def test_open_time_matched(self):
        from backend.routers.trades import _parse_bybit_csv
        trades = _parse_bybit_csv(_make_bybit_csv(), account_id=1)
        short = [t for t in trades if t["bybit_order_id"] == "ord-close-1"][0]
        assert short["open_time"] == datetime(2026, 3, 10, 10, 0, tzinfo=timezone.utc)
        assert short["close_time"] == datetime(2026, 3, 10, 14, 0, tzinfo=timezone.utc)

    def test_ignores_non_trade_rows(self):
        from backend.routers.trades import _parse_bybit_csv
        trades = _parse_bybit_csv(_make_bybit_csv(), account_id=1)
        assert len(trades) == 2

    def test_source_is_import(self):
        from backend.routers.trades import _parse_bybit_csv
        trades = _parse_bybit_csv(_make_bybit_csv(), account_id=1)
        for t in trades:
            assert t["source"] == "import"

    def test_uses_bybit_order_id(self):
        from backend.routers.trades import _parse_bybit_csv
        trades = _parse_bybit_csv(_make_bybit_csv(), account_id=1)
        for t in trades:
            assert "bybit_order_id" in t

    def test_empty_csv(self):
        from backend.routers.trades import _parse_bybit_csv
        trades = _parse_bybit_csv(BYBIT_CSV_HEADER.encode("utf-8-sig"), account_id=1)
        assert trades == []


class TestBybitImportEndpoint:
    def test_import_bybit_csv(self, client, auth_headers, bybit_account):
        csv_bytes = _make_bybit_csv()
        resp = client.post(
            f"/api/trades/import-csv?account_id={bybit_account['id']}&currency=USD",
            files={"file": ("bybit.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["imported"] == 2
        assert data["total"] == 2

    def test_reimport_no_duplicates(self, client, auth_headers, bybit_account):
        csv_bytes = _make_bybit_csv()
        acc_id = bybit_account["id"]

        resp1 = client.post(
            f"/api/trades/import-csv?account_id={acc_id}&currency=USD",
            files={"file": ("bybit.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp1.json()["imported"] == 2

        resp2 = client.post(
            f"/api/trades/import-csv?account_id={acc_id}&currency=USD",
            files={"file": ("bybit.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp2.json()["imported"] == 0

        trades_resp = client.get(f"/api/trades/?account_id={acc_id}&page_size=100", headers=auth_headers)
        assert trades_resp.json()["total"] == 2

    def test_fuzzy_dedup_vs_api_synced(self, client, auth_headers, bybit_account):
        acc_id = bybit_account["id"]
        db = TestSession()
        from backend.models import Trade, TradeDirection, TradeStatus

        from backend.models import Account
        owner_id = db.query(Account.user_id).filter(Account.id == acc_id).scalar()
        db.add(Trade(
            account_id=acc_id, user_id=owner_id, symbol="BTCUSDT", direction=TradeDirection.sell,
            status=TradeStatus.closed, entry_price=74000, exit_price=73500,
            lots=1.0, profit_loss=500.0, commission=40.30,
            open_time=datetime(2026, 3, 10, 10, 0, tzinfo=timezone.utc),
            close_time=datetime(2026, 3, 10, 14, 0, tzinfo=timezone.utc),
            bybit_order_id="api-synced-uuid-1234",
        ))
        db.commit()
        db.close()

        csv_bytes = _make_bybit_csv()
        resp = client.post(
            f"/api/trades/import-csv?account_id={acc_id}&currency=USD",
            files={"file": ("bybit.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        data = resp.json()
        assert data["skipped"] == 1
        assert data["imported"] == 1


# ══════════════════════════════════════════════════════════════════════════════
# Manual column mapping tests
# ══════════════════════════════════════════════════════════════════════════════

CUSTOM_CSV_HEADER = "ticker,side,entry,exit,sl,tp,size,pnl,fee,opened,closed"
CUSTOM_CSV_ROWS = [
    "XAUUSD,buy,2350.00,2375.00,2340.00,2380.00,0.5,1250.00,12.50,2026-03-10 10:00:00,2026-03-10 14:00:00",
    "EURUSD,sell,1.1050,1.1000,1.1080,1.0950,1.0,50.00,2.00,2026-03-11 08:00:00,2026-03-11 12:00:00",
    "BTCUSDT,buy,70000,72000,69000,75000,0.1,200.00,5.00,2026-03-12 09:00:00,",
]

CUSTOM_MAPPING = {
    "symbol": "ticker",
    "direction": "side",
    "entry_price": "entry",
    "exit_price": "exit",
    "stop_loss": "sl",
    "take_profit": "tp",
    "lots": "size",
    "profit_loss": "pnl",
    "commission": "fee",
    "open_time": "opened",
    "close_time": "closed",
}


def _make_custom_csv(header=CUSTOM_CSV_HEADER, rows=CUSTOM_CSV_ROWS) -> bytes:
    lines = [header] + rows
    return ("\n".join(lines)).encode("utf-8-sig")


# No direction column CSV
NODIRECTION_CSV_HEADER = "ticker,entry,size,opened"
NODIRECTION_CSV_ROWS = [
    "XAUUSD,2350.00,0.5,2026-03-10 10:00:00",
    "EURUSD,1.1050,1.0,2026-03-11 08:00:00",
]


class TestPreviewCsv:
    def test_preview_returns_headers_and_rows(self, client, auth_headers):
        csv_bytes = _make_custom_csv()
        resp = client.post(
            "/api/trades/preview-csv",
            files={"file": ("custom.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "headers" in data
        assert "sample_rows" in data
        assert "row_count" in data
        assert "ticker" in data["headers"]
        assert data["row_count"] == 3
        assert len(data["sample_rows"]) == 3

    def test_preview_xlsx(self, client, auth_headers):
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["sym", "price", "vol"])
        ws.append(["XAUUSD", "2350", "0.5"])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)

        resp = client.post(
            "/api/trades/preview-csv",
            files={"file": ("test.xlsx", buf, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert "sym" in resp.json()["headers"]

    def test_preview_returns_unique_values(self, client, auth_headers):
        csv_bytes = _make_custom_csv()
        resp = client.post(
            "/api/trades/preview-csv",
            files={"file": ("custom.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        data = resp.json()
        assert "unique_values" in data
        headers = data["headers"]
        uniques = data["unique_values"]
        assert len(uniques) == len(headers)
        side_idx = headers.index("side")
        # CSV has both "buy" and "sell" in side column
        assert set(uniques[side_idx]) == {"buy", "sell"}

    def test_preview_unique_values_capped_at_five(self, client, auth_headers):
        # 7 distinct tickers should be capped to the first 5 encountered and
        # flagged as truncated so the UI can warn the user.
        header = "ticker,entry,size,opened"
        rows = [
            f"SYM{i},100,1,2026-03-10 10:00:00" for i in range(7)
        ]
        csv_bytes = ("\n".join([header] + rows)).encode("utf-8-sig")
        resp = client.post(
            "/api/trades/preview-csv",
            files={"file": ("many.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        data = resp.json()
        ticker_idx = data["headers"].index("ticker")
        assert len(data["unique_values"][ticker_idx]) == 5
        assert data["unique_values_truncated"][ticker_idx] is True
        # A column with only 2 values must not be flagged as truncated.
        size_idx = data["headers"].index("size")
        assert data["unique_values_truncated"][size_idx] is False

    def test_preview_flags_duplicate_values(self, client, auth_headers):
        """has_duplicates is True when any row repeats a value already seen.

        Used by the UI to warn users who map Order ID (repeats across fills)
        as the trade-level external_id.
        """
        header = "order_id,trade_id,entry,time"
        # order_id repeats (simulating two fills of the same order),
        # trade_id is unique per row.
        rows = [
            "ORD-1,T-1,100,2026-03-10 10:00:00",
            "ORD-1,T-2,100,2026-03-10 10:00:01",
            "ORD-2,T-3,101,2026-03-10 10:00:02",
        ]
        csv_bytes = ("\n".join([header] + rows)).encode("utf-8-sig")
        resp = client.post(
            "/api/trades/preview-csv",
            files={"file": ("fills.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        data = resp.json()
        order_idx = data["headers"].index("order_id")
        trade_idx = data["headers"].index("trade_id")
        assert data["unique_values_has_duplicates"][order_idx] is True
        assert data["unique_values_has_duplicates"][trade_idx] is False

    def test_preview_unique_values_case_insensitive_dedup(self, client, auth_headers):
        header = "side,entry,size,opened"
        rows = [
            "Buy,100,1,2026-03-10 10:00:00",
            "BUY,101,1,2026-03-10 11:00:00",
            "sell,102,1,2026-03-10 12:00:00",
        ]
        csv_bytes = ("\n".join([header] + rows)).encode("utf-8-sig")
        resp = client.post(
            "/api/trades/preview-csv",
            files={"file": ("mixed.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        uniques = resp.json()["unique_values"]
        side_idx = resp.json()["headers"].index("side")
        # Only 2 uniques after case-insensitive dedup; first-seen casing preserved
        assert len(uniques[side_idx]) == 2
        assert uniques[side_idx][0] == "Buy"
        assert uniques[side_idx][1] == "sell"

    def test_preview_empty_file(self, client, auth_headers):
        resp = client.post(
            "/api/trades/preview-csv",
            files={"file": ("empty.csv", io.BytesIO(b""), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 400


class TestMappableFields:
    def test_fields_list_correct(self):
        from backend.routers.trades import _MAPPABLE_FIELDS
        keys = [f["key"] for f in _MAPPABLE_FIELDS]
        assert "symbol" in keys
        assert "entry_price" in keys
        assert "open_time" in keys
        assert "direction" in keys
        assert "lots" in keys
        required = [f for f in _MAPPABLE_FIELDS if f["required"]]
        assert len(required) == 5


_CUSTOM_DIR_VALUES = {"buy": "buy", "sell": "sell"}


class TestImportMapped:
    def test_basic_mapped_import(self, client, auth_headers, account):
        import json
        csv_bytes = _make_custom_csv()
        resp = client.post(
            f"/api/trades/import-mapped?account_id={account['id']}&currency=USD"
            f"&mapping={json.dumps(CUSTOM_MAPPING)}"
            f"&direction_values={json.dumps(_CUSTOM_DIR_VALUES)}",
            files={"file": ("custom.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["imported"] == 3
        assert data["total"] == 3

    def test_mapped_trades_correct_values(self, client, auth_headers, account):
        import json
        csv_bytes = _make_custom_csv()
        client.post(
            f"/api/trades/import-mapped?account_id={account['id']}&currency=USD"
            f"&mapping={json.dumps(CUSTOM_MAPPING)}"
            f"&direction_values={json.dumps(_CUSTOM_DIR_VALUES)}",
            files={"file": ("custom.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        # Check trades in DB
        db = TestSession()
        from backend.models import Trade
        trades = db.query(Trade).filter(Trade.account_id == account["id"]).order_by(Trade.open_time.asc()).all()
        assert len(trades) == 3

        # First trade: XAUUSD buy
        t = trades[0]
        assert t.symbol == "XAUUSD"
        assert t.direction.value == "buy"
        assert t.entry_price == pytest.approx(2350.0)
        assert t.exit_price == pytest.approx(2375.0)
        assert t.stop_loss == pytest.approx(2340.0)
        assert t.take_profit == pytest.approx(2380.0)
        assert t.lots == pytest.approx(0.5)
        assert t.profit_loss == pytest.approx(1250.0)
        # File lists the fee as a positive cost (12.50) — stored negative so
        # net = pnl + commission + swap treats it as a cost.
        assert t.commission == pytest.approx(-12.5)
        assert t.source == "import"

        # Second trade: EURUSD sell
        assert trades[1].direction.value == "sell"
        assert trades[1].symbol == "EURUSD"

        # Third trade: no close_time → still imported
        assert trades[2].close_time is None
        db.close()

    def test_commission_sign_normalized(self, client, auth_headers, account):
        """Broker files usually list commission as a positive cost; the system
        stores commission negative (net = pnl + commission + swap), so the
        mapped import must flip positive fees and keep already-negative ones.
        Swap is copied verbatim — positive swap is legitimate income."""
        import json
        header = "ticker,side,entry,size,pnl,fee,swp,opened"
        rows = [
            "XAUUSD,buy,2350.00,0.5,100.00,7.50,-1.25,2026-03-20 10:00:00",
            "EURUSD,sell,1.1050,1.0,-40.00,-2.00,3.00,2026-03-21 08:00:00",
        ]
        csv_bytes = ("\n".join([header] + rows)).encode("utf-8-sig")
        mapping = {
            "symbol": "ticker", "direction": "side", "entry_price": "entry",
            "lots": "size", "profit_loss": "pnl", "commission": "fee",
            "swap": "swp", "open_time": "opened",
        }
        resp = client.post(
            f"/api/trades/import-mapped?account_id={account['id']}&currency=USD"
            f"&mapping={json.dumps(mapping)}"
            f"&direction_values={json.dumps(_CUSTOM_DIR_VALUES)}",
            files={"file": ("fees.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        db = TestSession()
        from backend.models import Trade
        trades = (
            db.query(Trade)
            .filter(Trade.account_id == account["id"])
            .order_by(Trade.open_time.asc())
            .all()
        )
        assert len(trades) == 2
        # Positive fee in file → stored as a negative cost
        assert trades[0].commission == pytest.approx(-7.5)
        # Already-negative fee → kept negative, not flipped back
        assert trades[1].commission == pytest.approx(-2.0)
        # Swap keeps the file's sign in both directions
        assert trades[0].swap == pytest.approx(-1.25)
        assert trades[1].swap == pytest.approx(3.0)
        db.close()

    def test_direction_all_buy(self, client, auth_headers, account):
        import json
        csv_bytes = _make_custom_csv(
            NODIRECTION_CSV_HEADER,
            NODIRECTION_CSV_ROWS,
        )
        mapping = {
            "symbol": "ticker",
            "direction": "__all_buy__",
            "entry_price": "entry",
            "lots": "size",
            "open_time": "opened",
        }
        resp = client.post(
            f"/api/trades/import-mapped?account_id={account['id']}&currency=USD&mapping={json.dumps(mapping)}",
            files={"file": ("nodirection.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["imported"] == 2

        db = TestSession()
        from backend.models import Trade
        trades = db.query(Trade).filter(Trade.account_id == account["id"]).all()
        for t in trades:
            assert t.direction.value == "buy"
        db.close()

    def test_direction_all_sell(self, client, auth_headers, account):
        import json
        csv_bytes = _make_custom_csv(
            NODIRECTION_CSV_HEADER,
            NODIRECTION_CSV_ROWS,
        )
        mapping = {
            "symbol": "ticker",
            "direction": "__all_sell__",
            "entry_price": "entry",
            "lots": "size",
            "open_time": "opened",
        }
        resp = client.post(
            f"/api/trades/import-mapped?account_id={account['id']}&currency=USD&mapping={json.dumps(mapping)}",
            files={"file": ("nodirection.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        for t_row in TestSession().query(__import__("backend.models", fromlist=["Trade"]).Trade).filter_by(account_id=account["id"]).all():
            assert t_row.direction.value == "sell"

    def test_open_time_now(self, client, auth_headers, account):
        import json
        csv_bytes = _make_custom_csv(
            NODIRECTION_CSV_HEADER,
            NODIRECTION_CSV_ROWS,
        )
        mapping = {
            "symbol": "ticker",
            "direction": "__all_buy__",
            "entry_price": "entry",
            "lots": "size",
            "open_time": "__now__",
        }
        before = datetime.now(timezone.utc)
        resp = client.post(
            f"/api/trades/import-mapped?account_id={account['id']}&currency=USD&mapping={json.dumps(mapping)}",
            files={"file": ("notime.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        after = datetime.now(timezone.utc)
        assert resp.status_code == 200
        assert resp.json()["imported"] == 2

        db = TestSession()
        from backend.models import Trade
        trades = db.query(Trade).filter(Trade.account_id == account["id"]).all()
        for t in trades:
            assert before <= t.open_time.replace(tzinfo=timezone.utc) <= after
        db.close()

    def test_missing_required_field(self, client, auth_headers, account):
        import json
        csv_bytes = _make_custom_csv()
        # Missing 'symbol' mapping
        mapping = {
            "direction": "side",
            "entry_price": "entry",
            "lots": "size",
            "open_time": "opened",
        }
        resp = client.post(
            f"/api/trades/import-mapped?account_id={account['id']}&currency=USD&mapping={json.dumps(mapping)}",
            files={"file": ("custom.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 400
        assert "Symbol" in resp.json()["detail"]

    def test_invalid_column_name(self, client, auth_headers, account):
        import json
        mapping = {**CUSTOM_MAPPING, "symbol": "nonexistent_column"}
        csv_bytes = _make_custom_csv()
        resp = client.post(
            f"/api/trades/import-mapped?account_id={account['id']}&currency=USD&mapping={json.dumps(mapping)}",
            files={"file": ("custom.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 400
        assert "not found" in resp.json()["detail"]

    def test_reimport_dedup(self, client, auth_headers, account):
        import json
        csv_bytes = _make_custom_csv()
        acc_id = account["id"]

        dv = json.dumps(_CUSTOM_DIR_VALUES)
        # First import
        resp1 = client.post(
            f"/api/trades/import-mapped?account_id={acc_id}&currency=USD&mapping={json.dumps(CUSTOM_MAPPING)}&direction_values={dv}",
            files={"file": ("custom.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp1.json()["imported"] == 3

        # Second import — fuzzy dedup should skip all
        resp2 = client.post(
            f"/api/trades/import-mapped?account_id={acc_id}&currency=USD&mapping={json.dumps(CUSTOM_MAPPING)}&direction_values={dv}",
            files={"file": ("custom.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        # Trades with close_time should be deduped, one without close_time gets added
        data = resp2.json()
        assert data["skipped"] >= 2  # At least 2 with close_time deduped

    def test_source_set_to_import(self, client, auth_headers, account):
        import json
        csv_bytes = _make_custom_csv()
        client.post(
            f"/api/trades/import-mapped?account_id={account['id']}&currency=USD"
            f"&mapping={json.dumps(CUSTOM_MAPPING)}"
            f"&direction_values={json.dumps(_CUSTOM_DIR_VALUES)}",
            files={"file": ("custom.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        db = TestSession()
        from backend.models import Trade
        trades = db.query(Trade).filter(Trade.account_id == account["id"]).all()
        for t in trades:
            assert t.source == "import"
        db.close()

    def test_various_date_formats(self, client, auth_headers, account):
        import json
        header = "sym,dir,price,vol,time"
        rows = [
            "XAUUSD,buy,2350,0.5,2026-03-10 10:00:00",
            "EURUSD,buy,1.10,1.0,10.03.2026 10:00:00",
            "BTCUSDT,buy,70000,0.1,2026.03.12 09:00:00",
        ]
        csv_bytes = ("\n".join([header] + rows)).encode("utf-8-sig")
        mapping = {"symbol": "sym", "direction": "dir", "entry_price": "price", "lots": "vol", "open_time": "time"}
        resp = client.post(
            f"/api/trades/import-mapped?account_id={account['id']}&currency=USD"
            f"&mapping={json.dumps(mapping)}"
            f"&direction_values={json.dumps({'buy': 'buy'})}",
            files={"file": ("dates.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["imported"] == 3

    def test_currency_cleanup(self, client, auth_headers, account):
        import json
        header = "sym,dir,price,vol,time,pnl"
        rows = ["XAUUSD,buy,2 350.00,0.5,2026-03-10 10:00:00,$1 250.00"]
        csv_bytes = ("\n".join([header] + rows)).encode("utf-8-sig")
        mapping = {"symbol": "sym", "direction": "dir", "entry_price": "price", "lots": "vol", "open_time": "time", "profit_loss": "pnl"}
        resp = client.post(
            f"/api/trades/import-mapped?account_id={account['id']}&currency=USD"
            f"&mapping={json.dumps(mapping)}"
            f"&direction_values={json.dumps({'buy': 'buy'})}",
            files={"file": ("money.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        db = TestSession()
        from backend.models import Trade
        t = db.query(Trade).filter(Trade.account_id == account["id"]).first()
        assert t.entry_price == pytest.approx(2350.0)
        assert t.profit_loss == pytest.approx(1250.0)
        db.close()

    def test_custom_direction_values_long_short(self, client, auth_headers, account):
        """User-defined mapping: 'Long' → buy, 'Short' → sell."""
        import json
        header = "sym,position,entry,vol,time"
        rows = [
            "XAUUSD,Long,2350,0.5,2026-03-10 10:00:00",
            "EURUSD,Short,1.10,1.0,2026-03-11 10:00:00",
        ]
        csv_bytes = ("\n".join([header] + rows)).encode("utf-8-sig")
        mapping = {"symbol": "sym", "direction": "position", "entry_price": "entry", "lots": "vol", "open_time": "time"}
        dir_values = {"Long": "buy", "Short": "sell"}
        resp = client.post(
            f"/api/trades/import-mapped?account_id={account['id']}&currency=USD"
            f"&mapping={json.dumps(mapping)}"
            f"&direction_values={json.dumps(dir_values)}",
            files={"file": ("pos.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["imported"] == 2
        db = TestSession()
        from backend.models import Trade
        trades = db.query(Trade).filter(Trade.account_id == account["id"]).order_by(Trade.open_time.asc()).all()
        assert trades[0].direction.value == "buy"
        assert trades[1].direction.value == "sell"
        db.close()

    def test_direction_values_case_insensitive(self, client, auth_headers, account):
        """'BUY' in CSV should match 'buy' key in dir_values regardless of casing."""
        import json
        header = "sym,side,entry,vol,time"
        rows = [
            "XAUUSD,BUY,2350,0.5,2026-03-10 10:00:00",
            "EURUSD,Sell,1.10,1.0,2026-03-11 10:00:00",
        ]
        csv_bytes = ("\n".join([header] + rows)).encode("utf-8-sig")
        mapping = {"symbol": "sym", "direction": "side", "entry_price": "entry", "lots": "vol", "open_time": "time"}
        # Keys in dir_values match the original casing shown to the user; lookup
        # is case-insensitive so "BUY" in the file matches "buy" in the map.
        dir_values = {"buy": "buy", "sell": "sell"}
        resp = client.post(
            f"/api/trades/import-mapped?account_id={account['id']}&currency=USD"
            f"&mapping={json.dumps(mapping)}"
            f"&direction_values={json.dumps(dir_values)}",
            files={"file": ("mixed.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["imported"] == 2

    def test_unmapped_direction_value_is_skipped(self, client, auth_headers, account):
        """Rows whose direction value isn't in the user map are skipped, not misclassified."""
        import json
        header = "sym,side,entry,vol,time"
        rows = [
            "XAUUSD,купить,2350,0.5,2026-03-10 10:00:00",
            "EURUSD,продать,1.10,1.0,2026-03-11 10:00:00",
            # 'держать' isn't mapped → row must be skipped, not silently imported as buy
            "BTCUSDT,держать,70000,0.1,2026-03-12 09:00:00",
        ]
        csv_bytes = ("\n".join([header] + rows)).encode("utf-8-sig")
        mapping = {"symbol": "sym", "direction": "side", "entry_price": "entry", "lots": "vol", "open_time": "time"}
        dir_values = {"купить": "buy", "продать": "sell"}
        resp = client.post(
            f"/api/trades/import-mapped?account_id={account['id']}&currency=USD"
            f"&mapping={json.dumps(mapping)}"
            f"&direction_values={json.dumps(dir_values)}",
            files={"file": ("ru.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["imported"] == 2
        assert data["parse_skipped"] == 1

    def test_invalid_direction_values_json(self, client, auth_headers, account):
        import json
        csv_bytes = _make_custom_csv()
        resp = client.post(
            f"/api/trades/import-mapped?account_id={account['id']}&currency=USD"
            f"&mapping={json.dumps(CUSTOM_MAPPING)}"
            f"&direction_values=not-json",
            files={"file": ("custom.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 400
        assert "direction_values" in resp.json()["detail"]

    def test_lots_all_one(self, client, auth_headers, account):
        """The '__all_one__' sentinel forces lots=1.0 for every imported row."""
        import json
        header = "sym,dir,price,time"
        rows = [
            "XAUUSD,buy,2350,2026-03-10 10:00:00",
            "EURUSD,buy,1.10,2026-03-11 10:00:00",
        ]
        csv_bytes = ("\n".join([header] + rows)).encode("utf-8-sig")
        mapping = {
            "symbol": "sym",
            "direction": "dir",
            "entry_price": "price",
            "lots": "__all_one__",
            "open_time": "time",
        }
        resp = client.post(
            f"/api/trades/import-mapped?account_id={account['id']}&currency=USD"
            f"&mapping={json.dumps(mapping)}"
            f"&direction_values={json.dumps({'buy': 'buy'})}",
            files={"file": ("nolots.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["imported"] == 2
        db = TestSession()
        from backend.models import Trade
        trades = db.query(Trade).filter(Trade.account_id == account["id"]).all()
        for t in trades:
            assert t.lots == pytest.approx(1.0)
        db.close()

    def test_external_id_upsert_on_reimport(self, client, auth_headers, account):
        """Mapping a column as external_id makes re-import idempotent."""
        import json
        header = "sym,side,entry,vol,time,order_id"
        rows = [
            "XAUUSD,buy,2350,0.5,2026-03-10 10:00:00,ORD-001",
            "EURUSD,sell,1.10,1.0,2026-03-11 10:00:00,ORD-002",
        ]
        csv_bytes = ("\n".join([header] + rows)).encode("utf-8-sig")
        mapping = {
            "symbol": "sym", "direction": "side", "entry_price": "entry",
            "lots": "vol", "open_time": "time", "external_id": "order_id",
        }
        dv = json.dumps({"buy": "buy", "sell": "sell"})
        url = (f"/api/trades/import-mapped?account_id={account['id']}&currency=USD"
               f"&mapping={json.dumps(mapping)}&direction_values={dv}")
        first = client.post(url, files={"file": ("a.csv", io.BytesIO(csv_bytes), "text/csv")}, headers=auth_headers)
        assert first.status_code == 200
        assert first.json()["imported"] == 2
        second = client.post(url, files={"file": ("a.csv", io.BytesIO(csv_bytes), "text/csv")}, headers=auth_headers)
        assert second.json()["imported"] == 0
        db = TestSession()
        from backend.models import Trade
        assert db.query(Trade).filter(Trade.account_id == account["id"]).count() == 2
        db.close()

    def test_bug_scenario_1_same_user_two_accounts(self, client, auth_headers):
        """Re-importing the same file to a different account of the same user
        must not duplicate — this is the documented per-user dedup scope."""
        import json
        acc_a = client.post("/api/accounts/", json={"name": "A", "initial_balance": 1000, "account_type": "real", "currency": "USD"}, headers=auth_headers).json()
        acc_b = client.post("/api/accounts/", json={"name": "B", "initial_balance": 1000, "account_type": "real", "currency": "USD"}, headers=auth_headers).json()
        header = "sym,side,entry,vol,time,order_id"
        rows = ["BTCUSDT,buy,70000,0.1,2026-03-10 10:00:00,BX-42"]
        csv_bytes = ("\n".join([header] + rows)).encode("utf-8-sig")
        mapping = {"symbol": "sym", "direction": "side", "entry_price": "entry", "lots": "vol", "open_time": "time", "external_id": "order_id"}
        dv = json.dumps({"buy": "buy"})
        r1 = client.post(
            f"/api/trades/import-mapped?account_id={acc_a['id']}&currency=USD&mapping={json.dumps(mapping)}&direction_values={dv}",
            files={"file": ("f.csv", io.BytesIO(csv_bytes), "text/csv")}, headers=auth_headers)
        assert r1.json()["imported"] == 1
        r2 = client.post(
            f"/api/trades/import-mapped?account_id={acc_b['id']}&currency=USD&mapping={json.dumps(mapping)}&direction_values={dv}",
            files={"file": ("f.csv", io.BytesIO(csv_bytes), "text/csv")}, headers=auth_headers)
        assert r2.json()["imported"] == 0  # user-scoped dedup kicks in
        db = TestSession()
        from backend.models import Trade
        assert db.query(Trade).count() == 1
        db.close()

    def test_bug_scenario_2_two_users_same_ticket(self):
        """Two different users must be able to hold the same exchange ticket —
        previously blocked by a globally-UNIQUE mt5_ticket column."""
        import json
        from fastapi.testclient import TestClient
        from backend.main import app
        from backend.models import User, Subscription

        def _setup(username, email):
            c = TestClient(app)  # fresh cookie jar per user
            c.post("/api/auth/register", json={"email": email, "username": username, "password": "secret123"})
            resp = c.post("/api/auth/login", json={"username": username, "password": "secret123"})
            token = resp.cookies["access_token"]
            h = {"Authorization": f"Bearer {token}"}
            db = TestSession()
            u = db.query(User).filter(User.username == username).first()
            sub = db.query(Subscription).filter(Subscription.user_id == u.id).first()
            if sub:
                sub.plan = "pro"
            else:
                db.add(Subscription(user_id=u.id, plan="pro", status="active"))
            db.commit()
            db.close()
            acc_resp = c.post("/api/accounts/", json={"name": username, "initial_balance": 1000, "account_type": "real", "currency": "USD"}, headers=h)
            assert acc_resp.status_code == 201, acc_resp.text
            return c, h, acc_resp.json()

        c1, h1, acc1 = _setup("alice", "alice@test.com")
        c2, h2, acc2 = _setup("bob", "bob@test.com")
        header = "sym,side,entry,vol,time,order_id"
        rows = ["BTCUSDT,buy,70000,0.1,2026-03-10 10:00:00,SHARED-123"]
        csv_bytes = ("\n".join([header] + rows)).encode("utf-8-sig")
        mapping = {"symbol": "sym", "direction": "side", "entry_price": "entry", "lots": "vol", "open_time": "time", "external_id": "order_id"}
        dv = json.dumps({"buy": "buy"})
        r1 = c1.post(
            f"/api/trades/import-mapped?account_id={acc1['id']}&currency=USD&mapping={json.dumps(mapping)}&direction_values={dv}",
            files={"file": ("f.csv", io.BytesIO(csv_bytes), "text/csv")}, headers=h1)
        assert r1.status_code == 200, r1.text
        assert r1.json()["imported"] == 1
        r2 = c2.post(
            f"/api/trades/import-mapped?account_id={acc2['id']}&currency=USD&mapping={json.dumps(mapping)}&direction_values={dv}",
            files={"file": ("f.csv", io.BytesIO(csv_bytes), "text/csv")}, headers=h2)
        assert r2.status_code == 200, r2.text
        assert r2.json()["imported"] == 1  # different user, same ticket → must coexist
        db = TestSession()
        from backend.models import Trade
        assert db.query(Trade).count() == 2
        db.close()

    def test_invalid_direction_values_side(self, client, auth_headers, account):
        """Values other than 'buy'/'sell' must be rejected at the API boundary."""
        import json
        csv_bytes = _make_custom_csv()
        resp = client.post(
            f"/api/trades/import-mapped?account_id={account['id']}&currency=USD"
            f"&mapping={json.dumps(CUSTOM_MAPPING)}"
            f"&direction_values={json.dumps({'buy': 'hold'})}",
            files={"file": ("custom.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 400
        assert "buy" in resp.json()["detail"]
