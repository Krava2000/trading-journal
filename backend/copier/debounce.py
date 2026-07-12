"""Modify-storm debouncer. A trailing stop dragged from the phone emits a
burst of SL edits; slaves should only receive the final value. Keyed by
(kind, ticket); each push resets the timer and replaces the payload."""
from .events import Event


class Debouncer:
    def __init__(self, window_s: float = 0.5):
        self.window_s = window_s
        self._held: dict[tuple[str, int], tuple[float, Event]] = {}

    def push(self, event: Event, now: float) -> None:
        self._held[(event.kind, event.ticket)] = (now, event)

    def drop(self, ticket: int) -> None:
        """Discard held events for `ticket` — called when a terminal event
        (close/delete/fill) supersedes any pending modify for that ticket,
        so a stale SL edit can never be released after the close."""
        self._held = {k: v for k, v in self._held.items() if k[1] != ticket}

    def clear(self) -> None:
        """Forget everything held — used when the watcher re-arms (kill switch
        off): pre-disable modifies must not leak across the boundary."""
        self._held = {}

    def due(self, now: float) -> list[Event]:
        out, keep = [], {}
        for key, (ts, ev) in self._held.items():
            if now - ts >= self.window_s:
                out.append(ev)
            else:
                keep[key] = (ts, ev)
        self._held = keep
        return out
