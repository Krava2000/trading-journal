"""Trades whose P&L currency is NOT their account's get it stamped: Binance/Bybit
sync rows are USDT (on insert only — a re-sync never overwrites an edit), and the
data migration stamps the rows written before (backtest → USD, crypto sync → USDT)."""
from datetime import datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Boolean, Column, Integer, MetaData, String, Table, create_engine, text

from backend.models import Trade
from backend.tests.conftest import TestSession

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"
PREV_REV = "e4a0ca771c30"
STAMP_REV = "9c1e5a7d2f40"


def _row(**over):
    base = {
        "symbol": "BTCUSDT", "direction": "buy", "status": "closed",
        "entry_price": 60000.0, "exit_price": 60500.0, "stop_loss": None, "take_profit": None,
        "lots": 0.1, "profit_loss": 50.0, "commission": -0.5, "swap": 0.0,
        "open_time": datetime(2026, 4, 3, 10, tzinfo=timezone.utc),
        "close_time": datetime(2026, 4, 3, 11, tzinfo=timezone.utc),
    }
    base.update(over)
    return base


def _account(client, headers):
    # CNY on purpose: the synced P&L is USDT whatever the account's label says.
    r = client.post("/api/accounts/", json={"name": "Crypto", "initial_balance": 1000.0, "currency": "CNY"}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_bybit_sync_stamps_usdt_and_keeps_an_edit(client, auth_headers):
    from backend import bybit_sync
    aid = _account(client, auth_headers)
    db = TestSession()
    try:
        bybit_sync._upload_bybit_trades(db, aid, [_row(bybit_order_id="BY-1")])
        t = db.query(Trade).filter(Trade.bybit_order_id == "BY-1").one()
        assert t.currency == "USDT"
        t.currency = "USD"                 # a manual edit in the journal
        db.commit()
        bybit_sync._upload_bybit_trades(db, aid, [_row(bybit_order_id="BY-1", profit_loss=55.0)])
        db.expire_all()
        t = db.query(Trade).filter(Trade.bybit_order_id == "BY-1").one()
        assert t.currency == "USD"         # currency is not in the upsert update-set
        assert t.profit_loss == 55.0       # broker facts still update
    finally:
        db.close()


def test_binance_sync_stamps_usdt_and_keeps_an_edit(client, auth_headers):
    from backend.binance_sync import _upload_trades
    aid = _account(client, auth_headers)
    db = TestSession()
    try:
        _upload_trades(db, aid, [_row(symbol="ETHUSDT", binance_trade_id="BN-1")])
        t = db.query(Trade).filter(Trade.binance_trade_id == "BN-1").one()
        assert t.currency == "USDT"
        t.currency = "USD"
        db.commit()
        _upload_trades(db, aid, [_row(symbol="ETHUSDT", binance_trade_id="BN-1", profit_loss=55.0)])
        db.expire_all()
        t = db.query(Trade).filter(Trade.binance_trade_id == "BN-1").one()
        assert t.currency == "USD"
        assert t.profit_loss == 55.0
    finally:
        db.close()


def _legacy_schema(engine):
    """Only the columns the stamp revision touches."""
    meta = MetaData()
    Table("accounts", meta, Column("id", Integer, primary_key=True), Column("is_backtest", Boolean))
    Table(
        "trades", meta,
        Column("id", Integer, primary_key=True), Column("account_id", Integer),
        Column("currency", String), Column("binance_trade_id", String), Column("bybit_order_id", String),
    )
    meta.create_all(engine)


def test_migration_stamps_backtest_and_crypto_rows(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'stamp.db'}"
    eng = create_engine(url)
    _legacy_schema(eng)
    with eng.begin() as c:
        c.execute(text("INSERT INTO accounts (id, is_backtest) VALUES (1, 1), (2, 0)"))
        c.execute(text(
            "INSERT INTO trades (id, account_id, currency, binance_trade_id, bybit_order_id) VALUES "
            "(1, 1, NULL, NULL, NULL), "      # backtest            -> USD
            "(2, 1, 'EUR', NULL, NULL), "     # explicit            -> untouched
            "(3, 2, NULL, 'B-1', NULL), "     # binance sync        -> USDT
            "(4, 2, NULL, NULL, 'Y-1'), "     # bybit sync          -> USDT
            "(5, 2, NULL, NULL, NULL), "      # MT5/manual          -> keeps NULL (the account's)
            "(6, 2, 'CNY', 'B-2', NULL)"      # explicit            -> untouched
        ))
        c.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL, "
                       "CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num))"))
        c.execute(text(f"INSERT INTO alembic_version VALUES ('{PREV_REV}')"))
    eng.dispose()

    # env.py reads ALEMBIC_DATABASE_URL before settings.DATABASE_URL — the only
    # way to aim command.upgrade at this disposable file (see test_migrations.py).
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", url)
    command.upgrade(Config(str(ALEMBIC_INI)), STAMP_REV)

    eng2 = create_engine(url)
    try:
        with eng2.connect() as c:
            got = dict(c.execute(text("SELECT id, currency FROM trades ORDER BY id")).all())
    finally:
        eng2.dispose()
    assert got == {1: "USD", 2: "EUR", 3: "USDT", 4: "USDT", 5: None, 6: "CNY"}
