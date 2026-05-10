"""Unit tests for the simulator's broker-symbol → canonical-symbol mapper.

The mapper has to be forgiving: brokers attach suffixes (``XAUUSDm``,
``XAUUSD.r``, ``XAUUSD.cash``), use separators (``XAU/USD``, ``XAU-USD``),
and rename instruments wholesale (``GOLD`` → XAU/USD, ``USTEC`` → NAS100).
Without these aliases, the Replay button would silently disappear for most
prop-firm trades.
"""
import pytest

from backend.symbol_mapping import is_supported, resolve_symbol


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # Plain canonical
        ("XAUUSD", "XAUUSD"),
        ("EURUSD", "EURUSD"),
        ("GBPUSD", "GBPUSD"),
        ("USDJPY", "USDJPY"),
        ("GBPJPY", "GBPJPY"),
        ("BTCUSD", "BTCUSD"),
        ("ETHUSD", "ETHUSD"),
        ("US500",  "US500"),
        ("NAS100", "NAS100"),
        ("US30",   "US30"),
        # Case insensitive
        ("xauusd", "XAUUSD"),
        ("Gold",   "XAUUSD"),
        # Common broker suffixes
        ("XAUUSDm",     "XAUUSD"),
        ("XAUUSD.r",    "XAUUSD"),
        ("XAUUSD.cash", "XAUUSD"),
        ("XAUUSDecn",   "XAUUSD"),
        ("USDJPYm",     "USDJPY"),
        ("GBPJPY.r",    "GBPJPY"),
        # Separators
        ("XAU/USD",  "XAUUSD"),
        ("XAU.USD",  "XAUUSD"),
        ("XAU-USD",  "XAUUSD"),
        # FX majors with broker suffixes
        ("AUDUSD",     "AUDUSD"),
        ("NZDUSD.r",   "NZDUSD"),
        ("USDCADm",    "USDCAD"),
        ("USDCHF.raw", "USDCHF"),
        # FX crosses — common broker setups (raw / .raw / m suffixes)
        ("AUDJPY",      "AUDJPY"),
        ("AUDJPY.raw",  "AUDJPY"),
        ("AUDJPY.r",    "AUDJPY"),
        ("AUDJPYm",     "AUDJPY"),
        ("EURJPY",      "EURJPY"),
        ("CADJPY",      "CADJPY"),
        ("CHFJPY",      "CHFJPY"),
        ("NZDJPY",      "NZDJPY"),
        ("EURGBP",      "EURGBP"),
        ("EURAUD.cash", "EURAUD"),
        ("EURCHF",      "EURCHF"),
        ("GBPCHF",      "GBPCHF"),
        # Silver
        ("XAGUSD",     "XAGUSD"),
        ("SILVER",     "XAGUSD"),
        # Crypto perpetuals — Bybit / Binance variants
        ("BTCUSDT",      "BTCUSD"),
        ("BTCUSDT.P",    "BTCUSD"),
        ("BTCUSDT-PERP", "BTCUSD"),
        ("XBTUSD",       "BTCUSD"),
        ("ETHUSDT",      "ETHUSD"),
        # Index broker conventions
        ("USA500.cash", "US500"),
        ("SPX500",      "US500"),
        ("USTEC",       "NAS100"),
        ("US100",       "NAS100"),
        ("US100.CASH",  "NAS100"),
        ("US100.cash",  "NAS100"),
        ("USTECH100",   "NAS100"),
        ("DJ30",        "US30"),
        # European indices
        ("GER40",       "GER40"),
        ("DAX",         "GER40"),
        ("DAX40",       "GER40"),
        ("DE40.cash",   "GER40"),
        ("EU50",        "EU50"),
        ("STOXX50",     "EU50"),
        ("EUSTX50",     "EU50"),
    ],
)
def test_resolve_symbol_supported(raw: str, expected: str) -> None:
    assert resolve_symbol(raw) == expected
    assert is_supported(raw) is True


@pytest.mark.parametrize(
    "raw",
    [
        # Russian equities and other unsupported symbols — Replay button hides
        "SBER", "GAZP.MOEX", "AAPL", "TSLA",
        # Crypto we don't currently store
        "SOLUSDT", "DOGEUSDT", "AVAXUSD",
        # Junk
        "", None, "   ", "@@@",
    ],
)
def test_resolve_symbol_unsupported(raw) -> None:
    assert resolve_symbol(raw) is None
    assert is_supported(raw) is False
