"""Pure snapshot differ: (prev, curr) -> events. No MT5, no DB, no clock."""
from .events import Event, Snapshot


def diff_snapshots(prev: Snapshot, curr: Snapshot) -> list[Event]:
    events: list[Event] = []

    # Pendings first so pending_filled can consume the matching new position.
    filled_tickets = set()
    for ticket, pend in prev.pendings.items():
        if ticket in curr.pendings:
            c = curr.pendings[ticket]
            if (c.price, c.sl, c.tp, c.stoplimit) != (pend.price, pend.sl, pend.tp, pend.stoplimit):
                events.append(Event("pending_modified", ticket, c.symbol,
                                    {"type": c.type, "price": c.price, "sl": c.sl,
                                     "tp": c.tp, "stoplimit": c.stoplimit}))
        elif ticket in curr.positions:
            # Hedging: position ticket == the order ticket that opened it.
            pos = curr.positions[ticket]
            filled_tickets.add(ticket)
            events.append(Event("pending_filled", ticket, pos.symbol,
                                {"type": pos.type, "volume": pos.volume,
                                 "sl": pos.sl, "tp": pos.tp}))
        else:
            events.append(Event("pending_deleted", ticket, pend.symbol, {}))
    for ticket, pend in curr.pendings.items():
        if ticket not in prev.pendings:
            events.append(Event("pending_placed", ticket, pend.symbol,
                                {"type": pend.type, "volume": pend.volume,
                                 "price": pend.price, "sl": pend.sl,
                                 "tp": pend.tp, "stoplimit": pend.stoplimit}))

    for ticket, pos in curr.positions.items():
        if ticket in prev.positions:
            p = prev.positions[ticket]
            if pos.volume < p.volume:
                events.append(Event("position_partial_close", ticket, pos.symbol,
                                    {"prev_volume": p.volume, "volume": pos.volume}))
            if (pos.sl, pos.tp) != (p.sl, p.tp):
                events.append(Event("position_modified", ticket, pos.symbol,
                                    {"sl": pos.sl, "tp": pos.tp,
                                     "price_open": pos.price_open}))
        elif ticket not in filled_tickets and ticket not in curr.pendings:
            # `ticket in curr.pendings` = a partially-filled pending: the order
            # is still live at reduced volume while a position with the same
            # ticket already exists. Emitting position_opened here would copy
            # twice (again on the eventual pending_filled) — double exposure +
            # uq_copier_posmap collision. Copy once, on the final fill.
            events.append(Event("position_opened", ticket, pos.symbol,
                                {"type": pos.type, "volume": pos.volume,
                                 "sl": pos.sl, "tp": pos.tp,
                                 "price_open": pos.price_open}))
    for ticket, pos in prev.positions.items():
        if ticket not in curr.positions:
            events.append(Event("position_closed", ticket, pos.symbol, {}))

    return events
