"""Re-importing the same MT5 history report must be idempotent.

MT5 rows whose Position/ticket cell is blank or non-numeric get mt5_ticket=None
and fall into the `without_ticket` bucket. That bucket must fuzzy-dedup against
already-persisted trades (like the Binance/Bybit/QUIK paths) so re-uploading the
same report does not duplicate every ticketless row.
"""

from backend.tests.conftest import TestSession
from backend.models import Trade


# Positions-format MT5 export. The leading Position cell is BLANK → ticketless
# (mt5_ticket=None). Two distinct symbols so they don't fuzzy-match each other.
TICKETLESS_CSV = (
    "Position,Symbol,Type,Volume,Open Price,Open Time,Close Time,Close Price,Profit\n"
    ",EURUSD,buy,0.10,1.1000,2026.01.15 10:00:00,2026.01.15 12:00:00,1.1050,50.00\n"
    ",GBPUSD,sell,0.20,1.2700,2026.01.16 09:00:00,2026.01.16 11:00:00,1.2650,80.00\n"
).encode("utf-8")

# Two GENUINELY DISTINCT ticketless EURUSD trades closing ~1 min apart with
# similar P&L — they differ in direction, lots, open time and prices, so the
# dedup must NOT collapse them (doing so silently drops a real trade).
_HDR = "Position,Symbol,Type,Volume,Open Price,Open Time,Close Time,Close Price,Profit\n"
DISTINCT_A = (
    _HDR + ",EURUSD,buy,0.10,1.1000,2026.01.15 10:00:00,2026.01.15 12:00:00,1.1050,50.00\n"
).encode("utf-8")
DISTINCT_B = (
    _HDR + ",EURUSD,sell,0.30,1.1040,2026.01.15 11:30:00,2026.01.15 12:01:00,1.1010,52.00\n"
).encode("utf-8")

# Same export but WITH numeric Position tickets.
TICKETED_CSV = (
    "Position,Symbol,Type,Volume,Open Price,Open Time,Close Time,Close Price,Profit\n"
    "1001,EURUSD,buy,0.10,1.1000,2026.01.15 10:00:00,2026.01.15 12:00:00,1.1050,50.00\n"
    "1002,GBPUSD,sell,0.20,1.2700,2026.01.16 09:00:00,2026.01.16 11:00:00,1.2650,80.00\n"
).encode("utf-8")


def _import(client, auth_headers, account_id, body):
    return client.post(
        f"/api/trades/import-csv?account_id={account_id}",
        files={"file": ("history.csv", body, "text/csv")},
        headers=auth_headers,
    )


def _import_xlsx(client, auth_headers, account_id, body):
    return client.post(
        f"/api/trades/import-csv?account_id={account_id}",
        files={"file": ("history.xlsx", body,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        headers=auth_headers,
    )


def _mt5_positions_xlsx() -> bytes:
    """MT5 'Positions' history xlsx with two ticketless rows (blank Position)."""
    import io
    from datetime import datetime
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Positions"])  # section title (single cell)
    ws.append(["Time", "Position", "Symbol", "Type", "Volume", "Price",
               "S/L", "T/P", "Time", "Price", "Commission", "Swap", "Profit"])
    ws.append([datetime(2026, 1, 15, 10, 0, 0), None, "EURUSD", "buy", 0.10, 1.1000,
               None, None, datetime(2026, 1, 15, 12, 0, 0), 1.1050, 0, 0, 50.00])
    ws.append([datetime(2026, 1, 16, 9, 0, 0), None, "GBPUSD", "sell", 0.20, 1.2700,
               None, None, datetime(2026, 1, 16, 11, 0, 0), 1.2650, 0, 0, 80.00])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _trade_count(account_id):
    db = TestSession()
    try:
        return db.query(Trade).filter(Trade.account_id == account_id).count()
    finally:
        db.close()


def test_ticketless_mt5_first_import_inserts_all(client, auth_headers, account):
    r = _import(client, auth_headers, account["id"], TICKETLESS_CSV)
    assert r.status_code == 200, r.text
    assert r.json()["imported"] == 2
    assert _trade_count(account["id"]) == 2


def test_ticketless_mt5_reimport_is_idempotent(client, auth_headers, account):
    assert _import(client, auth_headers, account["id"], TICKETLESS_CSV).status_code == 200
    assert _trade_count(account["id"]) == 2

    # Re-uploading the identical report must NOT duplicate the ticketless rows.
    r2 = _import(client, auth_headers, account["id"], TICKETLESS_CSV)
    assert r2.status_code == 200, r2.text
    assert r2.json()["imported"] == 0, "ticketless rows were re-inserted on re-import"
    assert _trade_count(account["id"]) == 2, "re-import duplicated ticketless trades"


def test_distinct_sametime_ticketless_trades_are_not_collapsed(client, auth_headers, account):
    """Two distinct trades on the same symbol, closing within 120s with similar
    P&L, must NOT be deduped — they differ in direction/lots/open_time. Skipping
    the second would be silent data loss."""
    assert _import(client, auth_headers, account["id"], DISTINCT_A).status_code == 200
    assert _trade_count(account["id"]) == 1

    r = _import(client, auth_headers, account["id"], DISTINCT_B)
    assert r.status_code == 200, r.text
    assert r.json()["imported"] == 1, "a genuinely distinct trade was wrongly skipped as a duplicate"
    assert _trade_count(account["id"]) == 2


def test_ticketed_mt5_reimport_still_idempotent(client, auth_headers, account):
    """Guard: the existing ticket-based upsert path stays idempotent."""
    assert _import(client, auth_headers, account["id"], TICKETED_CSV).status_code == 200
    assert _trade_count(account["id"]) == 2
    r2 = _import(client, auth_headers, account["id"], TICKETED_CSV)
    assert r2.status_code == 200, r2.text
    assert _trade_count(account["id"]) == 2


def test_ticketless_mt5_xlsx_reimport_is_idempotent(client, auth_headers, account):
    """The xlsx import path is a SEPARATE call site for the dedup helper; cover it
    too so a regression there is caught (the CSV tests only hit the other path)."""
    body = _mt5_positions_xlsx()
    assert _import_xlsx(client, auth_headers, account["id"], body).status_code == 200
    assert _trade_count(account["id"]) == 2

    r2 = _import_xlsx(client, auth_headers, account["id"], body)
    assert r2.status_code == 200, r2.text
    assert r2.json()["imported"] == 0, "ticketless xlsx rows were re-inserted on re-import"
    assert _trade_count(account["id"]) == 2
