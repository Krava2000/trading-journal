"""Dataclasses shared by watcher and executors + snapshot capture.

Snapshot capture is the ONLY place that reads master state; everything
downstream is pure and testable without MT5.
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class PosState:
    symbol: str
    type: int          # 0 buy / 1 sell (mt5.POSITION_TYPE_*)
    volume: float
    sl: float
    tp: float
    price_open: float


@dataclass(frozen=True)
class PendState:
    symbol: str
    type: int          # mt5.ORDER_TYPE_* (2..7)
    volume: float
    price: float
    sl: float
    tp: float
    stoplimit: float


@dataclass(frozen=True)
class Snapshot:
    positions: dict = field(default_factory=dict)   # ticket -> PosState
    pendings: dict = field(default_factory=dict)    # ticket -> PendState


@dataclass(frozen=True)
class Event:
    kind: str
    ticket: int        # this node's ticket
    symbol: str
    data: dict


def snapshot_from_mt5(mt5, expected_login: int) -> Snapshot | None:
    """Capture this node's terminal state. Returns None when the terminal is not connected
    OR not on the expected account — the caller MUST skip the cycle: an empty
    positions_get() on a disconnected terminal must never be read as
    "everything closed" (the classic copier disaster that flattens every
    slave), and a connected terminal a human re-logged into ANOTHER account
    must never have its state diffed as the master's."""
    ti = mt5.terminal_info()
    if not ti or not ti.connected:
        return None
    ai = mt5.account_info()
    if not ai or ai.login != expected_login:
        return None
    positions = mt5.positions_get()
    pendings = mt5.orders_get()
    if positions is None or pendings is None:
        return None  # IPC hiccup mid-call — treat like a disconnect
    return Snapshot(
        positions={
            p.ticket: PosState(symbol=p.symbol, type=p.type, volume=p.volume,
                               sl=p.sl, tp=p.tp, price_open=p.price_open)
            for p in positions
        },
        pendings={
            o.ticket: PendState(symbol=o.symbol, type=o.type,
                                volume=o.volume_current, price=o.price_open,
                                sl=o.sl, tp=o.tp, stoplimit=o.price_stoplimit)
            # orders_get() also returns in-flight MARKET orders (type 0/1)
            # for the instant they await execution — transient, not pendings.
            # Only real pending types (2..7: limit/stop/stop-limit) qualify.
            for o in pendings if 2 <= o.type <= 7
        },
    )
