"""Per-terminal MT5 session management for the copier.

Differs from mt5_sync's shared-terminal logic in two hard ways:
1. Every call is pinned to ONE terminal path (portable install) and ONE
   account — there is no login switching, ever.
2. kill_terminal() kills by exe PATH. `taskkill /IM terminal64.exe` would
   take down the user-sync terminal and every other copier terminal too.
"""
import logging
import ntpath
import subprocess
import time

logger = logging.getLogger(__name__)

INIT_TIMEOUT_MS = 10000
RESTART_TIMEOUT_MS = 30000


def normalize_terminal_path(p: str) -> str:
    """Canonical form for Python-side terminal-path comparisons.

    Windows paths are case-insensitive and slash-agnostic; raw string compares
    are not (C:/x vs C:\\x vs c:\\X) — a variant path silently fails every
    equality check it feeds. ntpath (not os.path) so the result is identical
    on Linux CI runners."""
    return ntpath.normcase(ntpath.normpath(p)) if p else p


def init_kwargs(path: str, timeout_ms: int, login: int | None = None,
                password: str | None = None, server: str | None = None) -> dict:
    kwargs = {"path": path, "timeout": timeout_ms}
    if login is not None:
        kwargs.update(login=login, password=password, server=server)
    return kwargs


def kill_terminal(path: str) -> None:
    """Force-kill the terminal whose executable path == `path` (and only it)."""
    # PS single-quoted strings treat backslashes literally, but a literal '
    # in the path would terminate the quote early (silent filter corruption /
    # injection into a Stop-Process pipeline) — escape it PS-style ('').
    safe_path = path.replace("'", "''")
    # Canonicalize BOTH sides (GetFullPath: slashes -> backslashes, resolves
    # . and ..) and compare case-insensitively (-ieq): a slash/case-variant DB
    # path (C:/… vs C:\…) under a raw -eq would match nothing — the wedged
    # terminal survives and recovery is dead. $_.Path can be $null (protected
    # process): guard it, GetFullPath($null) throws.
    ps = (f"$target = [System.IO.Path]::GetFullPath('{safe_path}'); "
          "Get-Process terminal64 -ErrorAction SilentlyContinue | "
          "Where-Object { $_.Path -and ([System.IO.Path]::GetFullPath($_.Path) -ieq $target) } | "
          "Stop-Process -Force")
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       capture_output=True, timeout=15)
    except Exception:
        logger.exception("kill_terminal failed for %s", path)


def _on_right_account(mt5, login: int) -> bool:
    ai = mt5.account_info()
    return bool(ai) and ai.login == login


def ensure_ready(mt5, path: str, login: int, password: str, server: str,
                 name: str) -> bool:
    """Attach to the terminal at `path`, connected and on the right account.
    Fallback: force-kill THIS terminal and relaunch programmatically with
    creds (mirrors mt5_sync's recovery — a relaunch without creds re-pops a
    stuck login dialog and re-wedges)."""
    ok = mt5.initialize(**init_kwargs(path, INIT_TIMEOUT_MS))
    if ok:
        ti = mt5.terminal_info()
        if ti and ti.connected and _on_right_account(mt5, login):
            return True
        logger.warning("[%s] terminal attached but not ready (connected=%s), restarting",
                       name, bool(ti and ti.connected))

    try:
        mt5.shutdown()
    except Exception:
        pass
    kill_terminal(path)
    time.sleep(2)

    for attempt in range(2):
        if mt5.initialize(**init_kwargs(path, RESTART_TIMEOUT_MS,
                                        login=login, password=password, server=server)):
            break
        logger.warning("[%s] initialize attempt %d failed: %s",
                       name, attempt + 1, mt5.last_error())
        time.sleep(3)
    else:
        logger.error("[%s] terminal restart failed: %s", name, mt5.last_error())
        return False

    ti = mt5.terminal_info()
    if not ti or not ti.connected:
        time.sleep(3)
        ti = mt5.terminal_info()
    if not ti or not ti.connected or not _on_right_account(mt5, login):
        logger.error("[%s] terminal not connected/wrong account after restart", name)
        return False
    logger.info("[%s] terminal ready after restart", name)
    return True
