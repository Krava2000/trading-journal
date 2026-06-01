"""Regression for the import upsert crash on duplicate external_id.

A single INSERT ... ON CONFLICT cannot affect the same conflict target twice —
PostgreSQL raises a cardinality violation and aborts the whole import (500,
nothing saved); SQLite silently merges but the inserted-count is then wrong.
Both importers must collapse rows sharing an external_id before the upsert.
"""
import sys
from unittest.mock import MagicMock

if "MetaTrader5" not in sys.modules:
    sys.modules["MetaTrader5"] = MagicMock()


def test_dedup_by_external_id_keeps_last_occurrence():
    from backend.routers.trades import _dedup_by_external_id
    rows = [
        {"external_id": "A", "profit_loss": 1.0},
        {"external_id": "B", "profit_loss": 2.0},
        {"external_id": "A", "profit_loss": 9.0},  # later A supersedes earlier A
    ]
    out = _dedup_by_external_id(rows)
    # Unique external_ids, original order preserved.
    assert [r["external_id"] for r in out] == ["A", "B"]
    # Last occurrence wins (latest fill state).
    a = next(r for r in out if r["external_id"] == "A")
    assert a["profit_loss"] == 9.0


def test_dedup_by_external_id_noop_when_unique():
    from backend.routers.trades import _dedup_by_external_id
    rows = [{"external_id": "X", "v": 1}, {"external_id": "Y", "v": 2}]
    assert _dedup_by_external_id(rows) == rows


def test_dedup_by_external_id_empty():
    from backend.routers.trades import _dedup_by_external_id
    assert _dedup_by_external_id([]) == []
