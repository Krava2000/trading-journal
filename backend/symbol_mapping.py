"""Map broker-specific symbol tickers to the canonical set we have data for.

The simulator data store keys off ten canonical names (``XAUUSD``, ``EURUSD``,
``BTCUSD``, …). Real trades in the journal carry whatever symbol the broker
returned — ``XAUUSDm``, ``GOLD``, ``BTCUSDT.P``, ``USA500.cash``, etc.

``resolve_symbol`` collapses those broker variants to a canonical name when
possible, or returns ``None`` if the trade's symbol isn't covered by the
simulator's ten supported instruments. The trade-replay button on the frontend
uses this to decide whether to render at all.

Note on crypto: Bybit/Binance perpetuals (``BTCUSDT``) are technically a
separate product from the spot pair Dukascopy quotes (``BTC/USD``), and prices
diverge by basis. We accept this in v1 — recorded in the spec under "known
limits". Same for ``USDT`` vs ``USD`` quote.
"""
from __future__ import annotations

import re
from typing import Iterable

from .dukascopy_service import SUPPORTED_INSTRUMENTS

# Aliases keyed by canonical symbol. Match is case-insensitive after stripping
# everything except A-Z and 0-9 — that handles ``XAU/USD``, ``XAU-USD``,
# ``XAU.USD`` and similar separators in one shot.
_ALIASES: dict[str, list[str]] = {
    # Metals
    "XAUUSD": ["XAUUSD", "GOLD", "GOLDUSD"],
    "XAGUSD": ["XAGUSD", "SILVER", "SILVERUSD"],
    # FX majors
    "EURUSD": ["EURUSD"],
    "GBPUSD": ["GBPUSD"],
    "USDJPY": ["USDJPY"],
    "AUDUSD": ["AUDUSD"],
    "NZDUSD": ["NZDUSD"],
    "USDCAD": ["USDCAD"],
    "USDCHF": ["USDCHF"],
    # FX crosses — base alias is the canonical, broker suffixes (.raw, m,
    # .ecn, etc.) are peeled off by the suffix regex.
    "EURJPY": ["EURJPY"],
    "GBPJPY": ["GBPJPY"],
    "AUDJPY": ["AUDJPY"],
    "NZDJPY": ["NZDJPY"],
    "CADJPY": ["CADJPY"],
    "CHFJPY": ["CHFJPY"],
    "EURGBP": ["EURGBP"],
    "EURAUD": ["EURAUD"],
    "EURCHF": ["EURCHF"],
    "GBPCHF": ["GBPCHF"],
    # Crypto
    "BTCUSD": ["BTCUSD", "BTCUSDT", "BTCUSDC", "XBTUSD", "XBTUSDT"],
    "ETHUSD": ["ETHUSD", "ETHUSDT", "ETHUSDC"],
    # Indices
    "US500":  ["US500", "USA500", "SPX500", "SP500", "SPX", "ES", "SANDP500"],
    "NAS100": ["NAS100", "NAS100USD", "NDX100", "NDX", "USTEC", "USATECH", "USTECH100", "NQ", "NASDAQ100", "US100"],
    "US30":   ["US30", "USA30", "DJ30", "WS30", "DJI", "YM", "DOW30"],
    "GER40":  ["GER40", "DE40", "DAX", "DAX40", "GERMANY40", "DEU40"],
    "EU50":   ["EU50", "EUSTX50", "STOXX50", "EUROSTOXX50", "ESX50", "STX50", "FESX"],
}


def _normalize(s: str) -> str:
    """Uppercase and strip every char that isn't A-Z/0-9.

    Collapses ``xau/usd``, ``XAU.USD``, ``xau-usd``, ``XAUUSD#`` and friends
    to ``XAUUSD`` so a single alias entry matches all of them.
    """
    return re.sub(r"[^A-Z0-9]", "", s.upper())


# Pre-compute normalized alias → canonical lookup once at import time.
_LOOKUP: dict[str, str] = {}
for canonical, aliases in _ALIASES.items():
    for alias in aliases:
        _LOOKUP[_normalize(alias)] = canonical


# Common broker suffixes we should peel off before the final lookup.
# ``XAUUSDm``, ``XAUUSD.r``, ``XAUUSD.cash``, ``XAUUSDecn`` etc. all collapse
# to ``XAUUSD`` once the suffix is removed. ``-PERP`` and ``.P`` (perpetuals)
# strip down the same way so ``BTCUSDT.P`` → ``BTCUSDT`` → ``BTCUSD``.
_SUFFIX_RE = re.compile(
    r"(?:"
    r"M|MICRO|RAW|ECN|PRO|CASH|"
    r"R|C|S|I|"
    r"PERP|"
    r"[A-Z]"             # any single trailing letter (covers ``XAUUSDm`` etc.)
    r")$"
)


def resolve_symbol(raw: str | None) -> str | None:
    """Return the canonical symbol for ``raw`` or ``None`` if unsupported.

    The lookup is forgiving: separators are stripped, case is ignored, and a
    handful of common broker suffixes (``.r``, ``.cash``, ``m``, ``ecn``…) are
    peeled off iteratively.
    """
    if not raw:
        return None

    norm = _normalize(raw)
    if not norm:
        return None

    # Direct hit on a known alias, no suffix games.
    if norm in _LOOKUP:
        return _LOOKUP[norm]

    # Peel suffixes one at a time. Stop as soon as we either hit an alias or
    # the string stops shrinking — prevents unbounded loops on adversarial
    # input.
    candidate = norm
    for _ in range(8):  # plenty for any realistic broker convention
        shorter = _SUFFIX_RE.sub("", candidate)
        if shorter == candidate:
            break
        candidate = shorter
        if candidate in _LOOKUP:
            return _LOOKUP[candidate]

    return None


def is_supported(raw: str | None) -> bool:
    """Convenience wrapper for ``resolve_symbol(...) is not None``."""
    return resolve_symbol(raw) is not None


def supported_canonical_symbols() -> Iterable[str]:
    """Iterate the canonical names the simulator actually has data for."""
    return SUPPORTED_INSTRUMENTS.keys()
