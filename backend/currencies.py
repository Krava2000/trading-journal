"""Currencies a user can pick — as an account's currency or as the display
currency in Settings — and the one rule for which currency a trade's P&L is in.

The frontend mirrors SUPPORTED/SYMBOLS in frontend/lib/currencies.ts; keep the
two lists identical (adding a currency is one line in each file)."""
from __future__ import annotations

SUPPORTED: tuple[str, ...] = ("USD", "EUR", "GBP", "CNY")

SYMBOLS: dict[str, str] = {"USD": "$", "EUR": "€", "GBP": "£", "CNY": "¥"}

# USD-pegged coins the rates provider has no quote for: they convert as USD.
STABLECOINS: frozenset[str] = frozenset({"USDT", "USDC", "BUSD", "FDUSD"})


def effective_currency(trade_currency: str | None, account_currency: str | None) -> str:
    """The currency a trade's P&L is in: its own when set, else its account's,
    else USD. NULL/"" on a trade means "same as the account" (models.Trade.currency)."""
    return trade_currency or account_currency or "USD"


def normalize_display(code: str | None) -> str:
    """A stored base_currency as a supported display currency; anything else → USD."""
    return code if code in SUPPORTED else "USD"


def symbol(code: str | None) -> str:
    """Display symbol; an unknown code renders as the code itself, never "$"."""
    c = (code or "USD").upper()
    return SYMBOLS.get(c, c)
