import io
import os
import pytest

from backend.routers.trades import _is_mt4_statement, _parse_mt4_statement, _parse_float
from backend.tests.conftest import TestSession

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "mt4_statement_sample.htm")

# A representative MT4 statement: balance row, 2 closed trades (with [tp]/[sl]
# annotation sub-rows), a closed-totals row, an empty "Open Trades" section, one
# "Working Orders" pending order (ticket 23), then "Summary".
MT4_HTML = b"""<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01//EN" "http://www.w3.org/TR/html4/strict.dtd">
<html><head>
<title>Statement: 61335902 - simulation</title>
<meta name="generator" content="MetaQuotes Software Corp.">
</head><body><div align=center>
<div style="font: 20pt Times New Roman"><b>Forex Simulator - XAUUSD</b></div><br>
<table cellspacing=1 cellpadding=3 border=0>
<tr align=left><td colspan=2><b>Account: 61335902</b></td><td colspan=2><b>Currency: USD</b></td></tr>
<tr align=left><td colspan=14><b>Closed Transactions:</b></td></tr>
<tr align=center bgcolor="#C0C0C0">
<td>Ticket</td><td>Open Time</td><td>Type</td><td>Size</td><td>Item</td>
<td>Price</td><td>S / L</td><td>T / P</td><td>Close Time</td>
<td>Price</td><td>Commission</td><td>Taxes</td><td>Swap</td><td>Profit</td></tr>
<tr align=right><td title="Initial deposit">0</td><td>2025.06.03 00:00:00</td><td>balance</td><td colspan=10 align=left>Initial deposit</td><td>10 000.00</td></tr>
<tr align=right><td title="[tp]">2</td><td>2025.06.03 08:49:33</td><td>sell</td><td>0.12</td><td>xauusd</td><td>3365.275</td><td>3373.496</td><td>3340.096</td><td>2025.06.03 17:00:12</td><td>3340.096</td><td>0.00</td><td>0.00</td><td>-1.50</td><td>302.15</td></tr>
<tr align=right><td colspan=9>&nbsp;</td><td>&nbsp;</td><td colspan=3>[tp]</td></tr>
<tr align=right><td title="[sl]">3</td><td>2025.06.04 01:03:29</td><td>buy</td><td>0.08</td><td>xauusd</td><td>3355.990</td><td>3368.551</td><td>3326.681</td><td>2025.06.04 04:37:04</td><td>3368.551</td><td>-0.80</td><td>0.00</td><td>0.00</td><td>-100.49</td></tr>
<tr align=right><td colspan=9>&nbsp;</td><td>&nbsp;</td><td colspan=3>[sl]</td></tr>
<tr align=right><td colspan=10>&nbsp;</td><td>-0.80</td><td>0.00</td><td>-1.50</td><td>201.66</td></tr>
<tr align=right><td colspan=12 align=right><b>Closed P/L:</b></td><td colspan=2 align=right><b>201.66</b></td></tr>
<tr align=left><td colspan=14><b>Open Trades:</b></td></tr>
<tr align=center bgcolor="#C0C0C0"><td>Ticket</td><td>Open Time</td><td>Type</td><td>Size</td><td>Item</td><td>Price</td><td>S / L</td><td>T / P</td><td>&nbsp;</td><td>Price</td><td>Commission</td><td>Taxes</td><td>Swap</td><td>Profit</td></tr>
<tr align=right><td colspan=13 align=center>No transactions</td></tr>
<tr align=left><td colspan=14><b>Working Orders:</b></td></tr>
<tr align=center bgcolor="#C0C0C0"><td>Ticket</td><td>Open Time</td><td>Type</td><td>Size</td><td>Item</td><td>Price</td><td>S / L</td><td>T / P</td><td colspan=2>Market Price</td><td colspan=4>&nbsp;</td></tr>
<tr align=right><td>23</td><td>2025.06.12 18:18:31</td><td>buy limit</td><td>0.07</td><td>xauusd</td><td>3372.119</td><td>3354.899</td><td>3423.461</td><td>&nbsp;</td><td>3425.516</td><td colspan=4>&nbsp;</td></tr>
<tr align=left><td colspan=14><b>Summary:</b></td></tr>
<tr align=right><td colspan=2><b>Deposit/Withdrawal:</b></td><td colspan=2>10 000.00</td></tr>
</table></div></body></html>"""

# An MT5 HTML report shares the MetaQuotes generator but uses "Positions"/"Symbol"
# section/column names and has no "Closed Transactions" section.
MT5_HTML = b"""<html><head><meta name="generator" content="MetaQuotes Software Corp."></head>
<body><table>
<tr><td>Positions</td></tr>
<tr><td>Time</td><td>Position</td><td>Symbol</td><td>Type</td><td>Volume</td><td>Price</td><td>S/L</td><td>T/P</td><td>Time</td><td>Price</td><td>Commission</td><td>Swap</td><td>Profit</td></tr>
<tr><td>2025.06.03 08:49:33</td><td>2</td><td>XAUUSD</td><td>sell</td><td>0.12</td><td>3365.275</td><td>0</td><td>0</td><td>2025.06.03 17:00:12</td><td>3340.096</td><td>0</td><td>0</td><td>302.15</td></tr>
</table></body></html>"""


# ── Detector ──────────────────────────────────────────────────────────────────

def test_detects_mt4_statement():
    assert _is_mt4_statement(MT4_HTML) is True


def test_does_not_detect_mt5_html():
    assert _is_mt4_statement(MT5_HTML) is False


# ── Parser ────────────────────────────────────────────────────────────────────

def test_parses_two_closed_trades():
    trades, skipped = _parse_mt4_statement(MT4_HTML, account_id=1)
    assert len(trades) == 2
    by_ticket = {t["mt4_ticket"]: t for t in trades}

    t2 = by_ticket[2]
    assert t2["symbol"] == "XAUUSD"            # uppercased from 'xauusd'
    assert t2["direction"].value == "sell"
    assert t2["lots"] == 0.12
    assert t2["entry_price"] == 3365.275
    assert t2["exit_price"] == 3340.096
    assert t2["stop_loss"] == 3373.496
    assert t2["take_profit"] == 3340.096
    assert t2["swap"] == -1.5
    assert t2["commission"] == 0.0
    assert t2["profit_loss"] == 302.15
    assert t2["status"].value == "closed"

    t3 = by_ticket[3]
    assert t3["direction"].value == "buy"
    assert t3["commission"] == -0.8           # Commission + Taxes
    assert t3["profit_loss"] == -100.49


def test_skips_balance_subrows_and_summary():
    trades, _ = _parse_mt4_statement(MT4_HTML, account_id=1)
    # Only the 2 real closed trades — not the balance/deposit row, the [tp]/[sl]
    # annotation sub-rows, the totals row, or anything in Summary.
    assert len(trades) == 2
    assert all(t["mt4_ticket"] in (2, 3) for t in trades)


def test_skipped_counts_working_orders_only():
    _, skipped = _parse_mt4_statement(MT4_HTML, account_id=1)
    # Open Trades = "No transactions" (0); Working Orders = ticket 23 (1).
    assert skipped == 1


def test_parse_float_handles_nbsp():
    # MetaTrader uses &nbsp; (U+00A0) as the thousands separator, decoded by
    # HTMLParser to \xa0. _parse_float must strip it like a regular space.
    assert _parse_float("1\xa0062.60") == 1062.60
    assert _parse_float("10\xa0000.00") == 10000.00
    assert _parse_float("1 304.12") == 1304.12


def test_parses_nbsp_thousands_separator():
    # Same statement but the profit uses an HTML &nbsp; thousands separator.
    html = MT4_HTML.replace(b"<td>302.15</td>", b"<td>1&nbsp;302.15</td>")
    trades, _ = _parse_mt4_statement(html, account_id=1)
    by_ticket = {t["mt4_ticket"]: t for t in trades}
    assert by_ticket[2]["profit_loss"] == 1302.15


def test_malformed_row_missing_required_returns_400(client, auth_headers, account):
    # A closed trade row with empty Open Time + open price -> required-field
    # filter must drop it and the endpoint must answer 400, never 500.
    bad = b"""<html><head><meta name="generator" content="MetaQuotes Software Corp."></head><body>
<table>
<tr align=left><td colspan=14><b>Closed Transactions:</b></td></tr>
<tr bgcolor="#C0C0C0"><td>Ticket</td><td>Open Time</td><td>Type</td><td>Size</td><td>Item</td><td>Price</td><td>S / L</td><td>T / P</td><td>Close Time</td><td>Price</td><td>Commission</td><td>Taxes</td><td>Swap</td><td>Profit</td></tr>
<tr align=right><td>5</td><td></td><td>buy</td><td>0.10</td><td>xauusd</td><td></td><td>0</td><td>0</td><td>2025.06.04 04:37:04</td><td>3368.551</td><td>0.00</td><td>0.00</td><td>0.00</td><td>-100.49</td></tr>
<tr align=left><td colspan=14><b>Summary:</b></td></tr>
</table></body></html>"""
    resp = client.post(
        f"/api/trades/import-csv?account_id={account['id']}&currency=USD",
        files={"file": ("Statement.htm", io.BytesIO(bad), "text/html")},
        headers=auth_headers,
    )
    assert resp.status_code == 400, resp.text


# ── Real statement fixture (the file the feature was built against) ────────────

@pytest.mark.skipif(not os.path.exists(FIXTURE), reason="real MT4 statement fixture missing")
def test_real_statement_full_parse():
    data = open(FIXTURE, "rb").read()
    assert _is_mt4_statement(data) is True
    trades, skipped = _parse_mt4_statement(data, account_id=1)
    assert len(trades) == 20            # matches the statement's "Total Trades: 20"
    assert skipped == 1                 # one Working Order (ticket 23)
    assert {t["symbol"] for t in trades} == {"XAUUSD"}

    by_ticket = {t["mt4_ticket"]: t for t in trades}
    # Spot-checks requested by the spec.
    assert by_ticket[2]["direction"].value == "sell"
    assert by_ticket[2]["entry_price"] == 3365.275
    assert by_ticket[2]["exit_price"] == 3340.096
    assert by_ticket[2]["profit_loss"] == 302.15
    assert by_ticket[15]["direction"].value == "buy"
    assert by_ticket[15]["lots"] == 1.00
    assert by_ticket[18]["direction"].value == "buy"
    assert by_ticket[18]["profit_loss"] == 1304.12

    # Net P/L + commission + swap must equal the statement's Closed P/L.
    net = sum(t["profit_loss"] + t["commission"] + t["swap"] for t in trades)
    assert round(net, 2) == 3859.12


# ── Endpoint ──────────────────────────────────────────────────────────────────

class TestMt4ImportEndpoint:
    def test_import_mt4_html(self, client, auth_headers, account):
        resp = client.post(
            f"/api/trades/import-csv?account_id={account['id']}&currency=USD",
            files={"file": ("Statement.htm", io.BytesIO(MT4_HTML), "text/html")},
            headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["ok"] is True
        assert data["imported"] == 2
        assert data["total"] == 2
        assert data["skipped"] == 1

    def test_reimport_mt4_no_duplicates(self, client, auth_headers, account):
        acc_id = account["id"]
        first = client.post(
            f"/api/trades/import-csv?account_id={acc_id}&currency=USD",
            files={"file": ("Statement.htm", io.BytesIO(MT4_HTML), "text/html")},
            headers=auth_headers,
        )
        assert first.json()["imported"] == 2
        second = client.post(
            f"/api/trades/import-csv?account_id={acc_id}&currency=USD",
            files={"file": ("Statement.htm", io.BytesIO(MT4_HTML), "text/html")},
            headers=auth_headers,
        )
        assert second.json()["imported"] == 0
        trades = client.get(f"/api/trades/?account_id={acc_id}&page_size=100", headers=auth_headers)
        assert trades.json()["total"] == 2

    def test_imported_trades_have_expected_fields(self, client, auth_headers, account):
        acc_id = account["id"]
        client.post(
            f"/api/trades/import-csv?account_id={acc_id}&currency=USD",
            files={"file": ("Statement.htm", io.BytesIO(MT4_HTML), "text/html")},
            headers=auth_headers,
        )
        items = client.get(f"/api/trades/?account_id={acc_id}&page_size=100", headers=auth_headers).json()["items"]
        symbols = {t["symbol"] for t in items}
        assert symbols == {"XAUUSD"}
        # `source` isn't serialized by TradeOut — verify it in the DB.
        db = TestSession()
        from backend.models import Trade
        rows = db.query(Trade).filter(Trade.account_id == acc_id).all()
        assert {t.source for t in rows} == {"import"}
        db.close()
