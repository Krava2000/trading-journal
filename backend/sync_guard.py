"""In-flight guard so a sync of a given account runs at most once at a time.

The broker connect-* / sync-all endpoints each spawn a daemon thread running
``sync_accounts_now``. Without a guard, a double-click, two browser tabs, or two
users would launch overlapping syncs of the SAME account — duplicate exchange
API calls (rate-limit / IP-ban risk, especially Binance's per-account thread
pool), races on the upsert path, and a shared module-global status dict stomped
by concurrent runs. MT5 serializes on its terminal lock; the exchange engines
have no such serialization. This guard adds per-account coalescing for all of
them: a second trigger for an account already syncing is dropped, not run.
"""
import logging
import threading
from typing import Callable, Iterable

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_in_flight: set[int] = set()


def _acquire(account_ids: Iterable[int]) -> list[int]:
    """Mark the not-already-syncing accounts as in-flight; return that subset."""
    with _lock:
        fresh = [a for a in account_ids if a not in _in_flight]
        _in_flight.update(fresh)
        return fresh


def _release(account_ids: Iterable[int]) -> None:
    with _lock:
        _in_flight.difference_update(account_ids)


def spawn_sync(target: Callable, account_ids: list[int], *args, **kwargs) -> list[int]:
    """Run ``target(scheduled_ids, *args, **kwargs)`` in a daemon thread, but only
    for accounts not already syncing — the rest are coalesced into the in-flight
    run. Returns the account ids actually scheduled ([] if all are in flight).
    The in-flight slots are always released when the run finishes, even on error.
    """
    account_ids = list(account_ids)  # iterated more than once below
    scheduled = _acquire(account_ids)
    if not scheduled:
        logger.info("sync skipped — accounts already in flight: %s", account_ids)
        return []

    def _run():
        try:
            target(scheduled, *args, **kwargs)
        except Exception:
            logger.exception("guarded sync crashed for accounts %s", scheduled)
        finally:
            _release(scheduled)

    try:
        threading.Thread(target=_run, daemon=True).start()
    except BaseException:
        # The thread never started (e.g. thread/FD/memory exhaustion), so its
        # finally can't release the slot — release it here, or the account would
        # be blocked from every future sync until restart.
        _release(scheduled)
        raise
    return scheduled


def in_flight() -> set[int]:
    """Snapshot of the account ids currently syncing (diagnostics / tests)."""
    with _lock:
        return set(_in_flight)
