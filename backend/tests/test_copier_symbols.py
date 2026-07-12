from unittest.mock import MagicMock

from backend.copier.symbols import resolve_symbol
from backend.models import CopierSlave, CopierSymbolMap


def _sym(name, trade_mode=4):  # 4 = SYMBOL_TRADE_MODE_FULL
    # MagicMock(name=...) is ALWAYS intercepted by Mock.__init__'s own `name`
    # param (sets the mock's repr, not a real attribute) -- true whether passed
    # as a literal kwarg or via **{"name": ...}; dict-unpacking doesn't change
    # how Python binds keyword arguments. Verified empirically: with the
    # brief's `MagicMock(name_=name, **{"name": name, ...})` trick, `.name`
    # stays an auto-child MagicMock (`.name == name` is False), so the
    # suffix-scan path can never bind the real string. Setting `.name` as a
    # POST-construction attribute sidesteps the constructor's special-casing.
    m = MagicMock(trade_mode=trade_mode)
    m.name = name
    return m


def _seed_slave(db_session, slave_id=1):
    # copier_symbol_map.slave_id is a real FK -> copier_slaves.id, and this
    # repo's conftest forces SQLite PRAGMA foreign_keys=ON for prod parity, so
    # a parent CopierSlave row must exist before any row referencing it can be
    # inserted (same gap/fix as test_copier_models.py's
    # test_copier_position_map_unique). The brief hardcodes slave_id=1
    # throughout, so the id is pinned here rather than relying on autoincrement.
    db_session.add(CopierSlave(
        id=slave_id, name="ftmo-1", terminal_path=r"C:\mt5_copier\slave_1\terminal64.exe",
        login=111, server="FTMO-Server", password="secret-pass",
    ))
    db_session.commit()


def test_explicit_map_wins(db_session):
    _seed_slave(db_session)
    db_session.add(CopierSymbolMap(slave_id=1, master_symbol="EURUSD",
                                   slave_symbol="EURUSD.r", source="manual"))
    db_session.commit()
    mt5 = MagicMock()
    assert resolve_symbol(db_session, mt5, 1, "EURUSD") == "EURUSD.r"
    mt5.symbol_info.assert_not_called()


def test_exact_name_used_when_tradable(db_session):
    mt5 = MagicMock()
    mt5.symbol_info.return_value = _sym("EURUSD")
    assert resolve_symbol(db_session, mt5, 1, "EURUSD") == "EURUSD"


def test_suffix_scan_single_candidate_persisted(db_session):
    _seed_slave(db_session)
    mt5 = MagicMock()
    mt5.symbol_info.return_value = None                    # no exact match
    mt5.symbols_get.return_value = [_sym("EURUSDm")]
    assert resolve_symbol(db_session, mt5, 1, "EURUSD") == "EURUSDm"
    row = db_session.query(CopierSymbolMap).filter_by(slave_id=1, master_symbol="EURUSD").one()
    assert row.slave_symbol == "EURUSDm" and row.source == "auto"
    # Second call resolves from the persisted row, no scan.
    mt5.symbols_get.reset_mock()
    assert resolve_symbol(db_session, mt5, 1, "EURUSD") == "EURUSDm"
    mt5.symbols_get.assert_not_called()


def test_ambiguous_or_missing_returns_none(db_session):
    mt5 = MagicMock()
    mt5.symbol_info.return_value = None
    mt5.symbols_get.return_value = [_sym("EURUSDm"), _sym("EURUSD.x")]  # ambiguous
    assert resolve_symbol(db_session, mt5, 1, "EURUSD") is None
    mt5.symbols_get.return_value = []                                   # nothing
    assert resolve_symbol(db_session, mt5, 1, "EURUSD") is None
    assert db_session.query(CopierSymbolMap).count() == 0


def test_non_tradable_candidates_ignored(db_session):
    _seed_slave(db_session)
    mt5 = MagicMock()
    mt5.symbol_info.return_value = None
    # trade_mode 0 = SYMBOL_TRADE_MODE_DISABLED — filtered out, leaving one.
    mt5.symbols_get.return_value = [_sym("EURUSDm"), _sym("EURUSD.old", trade_mode=0)]
    assert resolve_symbol(db_session, mt5, 1, "EURUSD") == "EURUSDm"
