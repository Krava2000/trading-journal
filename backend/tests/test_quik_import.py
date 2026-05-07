"""Tests for QUIK terminal CSV/TXT import and dedup logic."""
import io
import csv
import pytest
from datetime import datetime, timezone

from backend.tests.conftest import TestSession


# ── Sample QUIK data ─────────────────────────────────────────────────────────

QUIK_STANDARD_CSV = """\
Номер сделки;Дата сделки;Время сделки;Код инструмента;Код класса;Операция;Цена;Кол-во;Объем;Комиссия
1234567;15.01.2026;10:30:45;SBER;TQBR;Купля;285.50;10;28550.00;2.85
1234568;15.01.2026;10:31:02;SBER;TQBR;Купля;285.55;5;14277.50;1.43
1234570;15.01.2026;14:22:18;SBER;TQBR;Продажа;287.10;15;43065.00;4.31
1234580;15.01.2026;11:05:33;GAZP;TQBR;Купля;152.30;20;30460.00;3.05
1234590;15.01.2026;15:40:10;GAZP;TQBR;Продажа;153.80;20;30760.00;3.08
1234600;16.01.2026;10:15:00;LKOH;TQBR;Купля;7150.00;2;14300.00;1.43
1234610;16.01.2026;16:45:30;LKOH;TQBR;Продажа;7085.00;2;14170.00;1.42
1234620;16.01.2026;10:00:05;SiH6;SPBFUT;Купля;84500;3;253500.00;1.50
1234630;16.01.2026;10:45:20;SiH6;SPBFUT;Продажа;84750;3;254250.00;1.50
"""

QUIK_LUA_CSV = """\
1234ABC;SBER;9876543;20260115;103045;B;10;285.50;
1234ABC;SBER;9876544;20260115;103102;B;5;285.55;
1234ABC;SBER;9876550;20260115;142218;S;15;287.10;
1234ABC;GAZP;9876560;20260115;110533;B;20;152.30;
1234ABC;GAZP;9876570;20260115;154010;S;20;153.80;
"""

QUIK_TAB_CSV = "Дата\tВремя\tИнструмент\tОперация\tЦена\tКоличество\tОбъём\n" \
               "15.01.2026\t10:30:45\tSBER\tКупля\t285.50\t10\t28550.00\n" \
               "15.01.2026\t14:22:18\tSBER\tПродажа\t287.10\t10\t28710.00\n"


def _make_quik_csv(text: str, encoding: str = "utf-8") -> bytes:
    return text.encode(encoding)


# ── Detection tests ──────────────────────────────────────────────────────────


class TestQuikDetection:
    def test_is_quik_csv_semicolon(self):
        from backend.routers.trades import _is_quik_csv
        headers = "Номер сделки;Дата сделки;Время сделки;Код инструмента;Операция;Цена;Кол-во".split(";")
        assert _is_quik_csv(headers) is True

    def test_is_quik_csv_tab(self):
        from backend.routers.trades import _is_quik_csv
        headers = "Дата\tВремя\tИнструмент\tОперация\tЦена\tКоличество".split("\t")
        assert _is_quik_csv(headers) is True

    def test_is_quik_csv_negative(self):
        from backend.routers.trades import _is_quik_csv
        headers = "Date,Time,Symbol,Side,Price,Qty".split(",")
        assert _is_quik_csv(headers) is False

    def test_is_quik_lua(self):
        from backend.routers.trades import _is_quik_lua
        lines = QUIK_LUA_CSV.strip().split("\n")
        assert _is_quik_lua(lines) is True

    def test_is_quik_lua_negative(self):
        from backend.routers.trades import _is_quik_lua
        lines = QUIK_STANDARD_CSV.strip().split("\n")
        assert _is_quik_lua(lines) is False

    def test_not_binance_not_bybit(self):
        """QUIK CSV should not be detected as Binance or Bybit."""
        from backend.routers.trades import _is_binance_csv, _is_bybit_csv
        headers = "Номер сделки;Дата сделки;Код инструмента;Операция;Цена;Кол-во".split(";")
        assert _is_binance_csv(headers) is False
        assert _is_bybit_csv(headers) is False


# ── Date/time parsing tests ──────────────────────────────────────────────────


class TestQuikDateParsing:
    def test_dd_mm_yyyy(self):
        from backend.routers.trades import _parse_quik_date
        dt = _parse_quik_date("15.01.2026")
        assert dt.year == 2026
        assert dt.month == 1
        assert dt.day == 15

    def test_yyyy_mm_dd(self):
        from backend.routers.trades import _parse_quik_date
        dt = _parse_quik_date("2026.01.15")
        assert dt.year == 2026
        assert dt.month == 1
        assert dt.day == 15

    def test_iso_format(self):
        from backend.routers.trades import _parse_quik_date
        dt = _parse_quik_date("2026-01-15")
        assert dt.year == 2026
        assert dt.day == 15

    def test_compact_format(self):
        from backend.routers.trades import _parse_quik_date
        dt = _parse_quik_date("20260115")
        assert dt.year == 2026
        assert dt.month == 1

    def test_invalid_date(self):
        from backend.routers.trades import _parse_quik_date
        with pytest.raises(ValueError):
            _parse_quik_date("not-a-date")

    def test_time_hms(self):
        from backend.routers.trades import _parse_quik_time
        h, m, s = _parse_quik_time("10:30:45")
        assert (h, m, s) == (10, 30, 45)

    def test_time_compact(self):
        from backend.routers.trades import _parse_quik_time
        h, m, s = _parse_quik_time("103045")
        assert (h, m, s) == (10, 30, 45)


# ── Side parsing tests ───────────────────────────────────────────────────────


class TestQuikSideParsing:
    def test_kuplia(self):
        from backend.routers.trades import _parse_quik_side
        assert _parse_quik_side("Купля") == "buy"

    def test_prodazha(self):
        from backend.routers.trades import _parse_quik_side
        assert _parse_quik_side("Продажа") == "sell"

    def test_b_s(self):
        from backend.routers.trades import _parse_quik_side
        assert _parse_quik_side("B") == "buy"
        assert _parse_quik_side("S") == "sell"

    def test_pokupka(self):
        from backend.routers.trades import _parse_quik_side
        assert _parse_quik_side("Покупка") == "buy"

    def test_unknown_raises(self):
        from backend.routers.trades import _parse_quik_side
        with pytest.raises(ValueError):
            _parse_quik_side("Unknown")


# ── Execution parsing tests ─────────────────────────────────────────────────


class TestQuikExecutionParsing:
    def test_standard_format(self):
        """Parse standard semicolon-delimited QUIK export."""
        from backend.routers.trades import _parse_quik_executions
        content = _make_quik_csv(QUIK_STANDARD_CSV)
        execs = _parse_quik_executions(content)
        assert len(execs) == 9
        assert execs[0]["symbol"] == "SBER"
        assert execs[0]["side"] == "buy"
        assert execs[0]["price"] == 285.50
        assert execs[0]["quantity"] == 10.0

    def test_standard_commission(self):
        from backend.routers.trades import _parse_quik_executions
        content = _make_quik_csv(QUIK_STANDARD_CSV)
        execs = _parse_quik_executions(content)
        assert execs[0]["commission"] == 2.85

    def test_standard_datetime(self):
        from backend.routers.trades import _parse_quik_executions
        content = _make_quik_csv(QUIK_STANDARD_CSV)
        execs = _parse_quik_executions(content)
        assert execs[0]["datetime"].year == 2026
        assert execs[0]["datetime"].month == 1
        assert execs[0]["datetime"].day == 15
        assert execs[0]["datetime"].hour == 10
        assert execs[0]["datetime"].minute == 30

    def test_standard_trade_num(self):
        from backend.routers.trades import _parse_quik_executions
        content = _make_quik_csv(QUIK_STANDARD_CSV)
        execs = _parse_quik_executions(content)
        assert execs[0]["trade_num"] == "1234567"

    def test_lua_format(self):
        """Parse Lua Хранитель сделок format."""
        from backend.routers.trades import _parse_quik_executions
        content = _make_quik_csv(QUIK_LUA_CSV)
        execs = _parse_quik_executions(content)
        assert len(execs) == 5
        assert execs[0]["symbol"] == "SBER"
        assert execs[0]["side"] == "buy"
        assert execs[0]["price"] == 285.50
        assert execs[0]["quantity"] == 10.0
        assert execs[4]["side"] == "sell"

    def test_lua_datetime(self):
        from backend.routers.trades import _parse_quik_executions
        content = _make_quik_csv(QUIK_LUA_CSV)
        execs = _parse_quik_executions(content)
        assert execs[0]["datetime"].year == 2026
        assert execs[0]["datetime"].hour == 10
        assert execs[0]["datetime"].minute == 30
        assert execs[0]["datetime"].second == 45

    def test_tab_delimited(self):
        """Parse tab-delimited export with different column names."""
        from backend.routers.trades import _parse_quik_executions
        content = _make_quik_csv(QUIK_TAB_CSV)
        execs = _parse_quik_executions(content)
        assert len(execs) == 2
        assert execs[0]["symbol"] == "SBER"
        assert execs[0]["side"] == "buy"
        assert execs[1]["side"] == "sell"

    def test_cp1251_encoding(self):
        """Parse cp1251-encoded file."""
        from backend.routers.trades import _parse_quik_executions
        content = _make_quik_csv(QUIK_STANDARD_CSV, encoding="cp1251")
        execs = _parse_quik_executions(content)
        assert len(execs) == 9

    def test_empty_file(self):
        from backend.routers.trades import _parse_quik_executions
        execs = _parse_quik_executions(b"")
        assert execs == []

    def test_malformed_rows_skipped(self):
        """Malformed rows should be skipped, not crash."""
        from backend.routers.trades import _parse_quik_executions
        bad_csv = "Номер сделки;Дата сделки;Время сделки;Код инструмента;Операция;Цена;Кол-во\n" \
                  "111;15.01.2026;10:30:45;SBER;Купля;285.50;10\n" \
                  "bad;invalid;row;here;nope;abc;xyz\n" \
                  "222;15.01.2026;11:00:00;GAZP;Продажа;152.30;5\n"
        execs = _parse_quik_executions(bad_csv.encode("utf-8"))
        assert len(execs) == 2


# ── Grouping tests ───────────────────────────────────────────────────────────


class TestQuikGrouping:
    def test_group_standard_into_trades(self):
        """9 executions should group into 4 trades."""
        from backend.routers.trades import _parse_quik_executions, _group_quik_executions
        content = _make_quik_csv(QUIK_STANDARD_CSV)
        execs = _parse_quik_executions(content)
        trades = _group_quik_executions(execs, account_id=1)
        assert len(trades) == 4

    def test_sber_trade_long(self):
        """SBER: buy 15 then sell 15 = long trade with profit."""
        from backend.routers.trades import _parse_quik_executions, _group_quik_executions
        content = _make_quik_csv(QUIK_STANDARD_CSV)
        execs = _parse_quik_executions(content)
        trades = _group_quik_executions(execs, account_id=1)
        sber = next(t for t in trades if t["symbol"] == "SBER")
        assert sber["direction"] == "buy"
        assert sber["status"] == "closed"
        assert sber["lots"] == 15
        assert sber["profit_loss"] > 0  # profitable

    def test_sber_entry_price_weighted(self):
        """SBER entry price should be weighted average of 2 buy fills."""
        from backend.routers.trades import _parse_quik_executions, _group_quik_executions
        content = _make_quik_csv(QUIK_STANDARD_CSV)
        execs = _parse_quik_executions(content)
        trades = _group_quik_executions(execs, account_id=1)
        sber = next(t for t in trades if t["symbol"] == "SBER")
        expected_avg = (285.50 * 10 + 285.55 * 5) / 15
        assert abs(sber["entry_price"] - expected_avg) < 0.01

    def test_gazp_trade(self):
        """GAZP: buy 20, sell 20 → P&L = (153.80 - 152.30) * 20 = 30.0"""
        from backend.routers.trades import _parse_quik_executions, _group_quik_executions
        content = _make_quik_csv(QUIK_STANDARD_CSV)
        execs = _parse_quik_executions(content)
        trades = _group_quik_executions(execs, account_id=1)
        gazp = next(t for t in trades if t["symbol"] == "GAZP")
        assert gazp["profit_loss"] == 30.0

    def test_lkoh_losing_trade(self):
        """LKOH: buy 2 @ 7150, sell 2 @ 7085 → P&L = -130."""
        from backend.routers.trades import _parse_quik_executions, _group_quik_executions
        content = _make_quik_csv(QUIK_STANDARD_CSV)
        execs = _parse_quik_executions(content)
        trades = _group_quik_executions(execs, account_id=1)
        lkoh = next(t for t in trades if t["symbol"] == "LKOH")
        assert lkoh["profit_loss"] == -130.0

    def test_si_futures(self):
        """SiH6 futures: buy 3 @ 84500, sell 3 @ 84750 → P&L = 750."""
        from backend.routers.trades import _parse_quik_executions, _group_quik_executions
        content = _make_quik_csv(QUIK_STANDARD_CSV)
        execs = _parse_quik_executions(content)
        trades = _group_quik_executions(execs, account_id=1)
        si = next(t for t in trades if t["symbol"] == "SiH6")
        assert si["profit_loss"] == 750.0

    def test_commission_aggregated(self):
        """Total commission should be sum of all fills for that symbol+date."""
        from backend.routers.trades import _parse_quik_executions, _group_quik_executions
        content = _make_quik_csv(QUIK_STANDARD_CSV)
        execs = _parse_quik_executions(content)
        trades = _group_quik_executions(execs, account_id=1)
        sber = next(t for t in trades if t["symbol"] == "SBER")
        assert sber["commission"] == pytest.approx(-(2.85 + 1.43 + 4.31), abs=0.01)  # negative cost

    def test_quik_trade_num_key(self):
        """quik_trade_num should be semicolon-joined sorted trade nums."""
        from backend.routers.trades import _parse_quik_executions, _group_quik_executions
        content = _make_quik_csv(QUIK_STANDARD_CSV)
        execs = _parse_quik_executions(content)
        trades = _group_quik_executions(execs, account_id=1)
        sber = next(t for t in trades if t["symbol"] == "SBER")
        assert sber["quik_trade_num"] == "1234567;1234568;1234570"

    def test_lua_grouping(self):
        """Lua format should also group correctly."""
        from backend.routers.trades import _parse_quik_executions, _group_quik_executions
        content = _make_quik_csv(QUIK_LUA_CSV)
        execs = _parse_quik_executions(content)
        trades = _group_quik_executions(execs, account_id=1)
        assert len(trades) == 2  # SBER + GAZP

    def test_open_position_only_buys(self):
        """Only buy fills without matching sells → open position."""
        from backend.routers.trades import _parse_quik_executions, _group_quik_executions
        csv_text = "Номер сделки;Дата сделки;Время сделки;Код инструмента;Операция;Цена;Кол-во\n" \
                   "111;15.01.2026;10:30:45;SBER;Купля;285.50;10\n" \
                   "112;15.01.2026;10:31:00;SBER;Купля;285.60;5\n"
        execs = _parse_quik_executions(csv_text.encode("utf-8"))
        trades = _group_quik_executions(execs, account_id=1)
        assert len(trades) == 1
        assert trades[0]["status"] == "open"
        assert trades[0]["exit_price"] is None
        assert trades[0]["profit_loss"] is None

    def test_source_is_import(self):
        from backend.routers.trades import _parse_quik_executions, _group_quik_executions
        content = _make_quik_csv(QUIK_STANDARD_CSV)
        execs = _parse_quik_executions(content)
        trades = _group_quik_executions(execs, account_id=1)
        for t in trades:
            assert t["source"] == "import"


# ── Ungrouped parsing tests ─────────────────────────────────────────────────


class TestQuikUngrouped:
    def test_ungrouped_returns_individual_trades(self):
        from backend.routers.trades import _parse_quik_executions, _parse_quik_ungrouped
        content = _make_quik_csv(QUIK_STANDARD_CSV)
        execs = _parse_quik_executions(content)
        trades = _parse_quik_ungrouped(execs, account_id=1)
        assert len(trades) == 9
        assert all(t["source"] == "import" for t in trades)


# ── API endpoint tests ───────────────────────────────────────────────────────


@pytest.fixture
def quik_account(client, auth_headers):
    resp = client.post("/api/accounts/", json={
        "name": "QUIK Account",
        "initial_balance": 100000.0,
        "account_type": "real",
        "currency": "RUB",
    }, headers=auth_headers)
    return resp.json()


class TestQuikImportEndpoint:
    def test_import_quik_standard(self, client, auth_headers, quik_account):
        content = _make_quik_csv(QUIK_STANDARD_CSV)
        resp = client.post(
            f"/api/trades/import-csv?account_id={quik_account['id']}&currency=RUB",
            files={"file": ("quik_trades.csv", content, "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["imported"] == 4
        assert data["total"] == 4

    def test_import_quik_txt(self, client, auth_headers, quik_account):
        """Should also work with .txt extension."""
        content = _make_quik_csv(QUIK_TAB_CSV)
        resp = client.post(
            f"/api/trades/import-csv?account_id={quik_account['id']}&currency=RUB",
            files={"file": ("trades.txt", content, "text/plain")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["imported"] == 1  # 1 grouped trade (buy+sell SBER)

    def test_import_quik_lua(self, client, auth_headers, quik_account):
        content = _make_quik_csv(QUIK_LUA_CSV)
        resp = client.post(
            f"/api/trades/import-csv?account_id={quik_account['id']}&currency=RUB",
            files={"file": ("lua_trades.csv", content, "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["imported"] == 2

    def test_import_quik_cp1251(self, client, auth_headers, quik_account):
        content = _make_quik_csv(QUIK_STANDARD_CSV, encoding="cp1251")
        resp = client.post(
            f"/api/trades/import-csv?account_id={quik_account['id']}&currency=RUB",
            files={"file": ("quik.csv", content, "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["imported"] == 4

    def test_reimport_dedup(self, client, auth_headers, quik_account):
        """Re-importing same QUIK file should not create duplicates."""
        content = _make_quik_csv(QUIK_STANDARD_CSV)
        # First import
        resp1 = client.post(
            f"/api/trades/import-csv?account_id={quik_account['id']}&currency=RUB",
            files={"file": ("quik.csv", content, "text/csv")},
            headers=auth_headers,
        )
        assert resp1.json()["imported"] == 4

        # Second import — same file
        resp2 = client.post(
            f"/api/trades/import-csv?account_id={quik_account['id']}&currency=RUB",
            files={"file": ("quik.csv", content, "text/csv")},
            headers=auth_headers,
        )
        assert resp2.json()["imported"] == 0

    def test_imported_trades_in_list(self, client, auth_headers, quik_account):
        """Imported QUIK trades should appear in trades list."""
        content = _make_quik_csv(QUIK_STANDARD_CSV)
        client.post(
            f"/api/trades/import-csv?account_id={quik_account['id']}&currency=RUB",
            files={"file": ("quik.csv", content, "text/csv")},
            headers=auth_headers,
        )
        resp = client.get(f"/api/trades/?account_id={quik_account['id']}", headers=auth_headers)
        assert resp.status_code == 200
        items = resp.json()["items"]
        assert len(items) == 4
        symbols = {t["symbol"] for t in items}
        assert symbols == {"SBER", "GAZP", "LKOH", "SiH6"}

    def test_import_currency_set(self, client, auth_headers, quik_account):
        """Imported trades should have the specified currency."""
        content = _make_quik_csv(QUIK_STANDARD_CSV)
        client.post(
            f"/api/trades/import-csv?account_id={quik_account['id']}&currency=RUB",
            files={"file": ("quik.csv", content, "text/csv")},
            headers=auth_headers,
        )
        resp = client.get(f"/api/trades/?account_id={quik_account['id']}", headers=auth_headers)
        for t in resp.json()["items"]:
            assert t["currency"] == "RUB"
