"""Regression: mt5_sync._kill_mt5 must scope its force-kill to the user-sync
terminal (by MT5_TERMINAL_PATH), so a sync recovery never kills the admin
trade-copier's portable terminals running alongside on the same box.

Found on prod 2026-07-12: with the copier's 2 terminals open, a user MT5 sync
hit the recovery path and `taskkill /IM terminal64.exe /T` nuked the copier's
terminals too. The copier kills only by path; the old user-sync recovery did
not, so this closes the reverse direction.
"""
from unittest.mock import patch

from backend import mt5_sync


def test_kill_mt5_scopes_by_path_not_image(monkeypatch):
    monkeypatch.setattr(mt5_sync.settings, "MT5_TERMINAL_PATH",
                        r"C:\Program Files\MetaTrader 5\terminal64.exe")
    calls = []
    with patch("subprocess.run", side_effect=lambda a, **k: calls.append(a)):
        mt5_sync._kill_mt5()
    assert len(calls) == 1
    cmd = " ".join(calls[0])
    assert calls[0][0].lower() == "powershell"          # path-scoped PS kill
    assert "MetaTrader 5" in cmd                          # only the user-sync path
    assert "/IM" not in cmd                               # NEVER kill by image name
    assert "GetFullPath" in cmd                           # normalized (slash/case) compare
    assert "C:\\mt5_copier" not in cmd                    # copier terminals untouched


def test_kill_mt5_fallback_when_no_path(monkeypatch):
    """Legacy single-terminal boxes (no MT5_TERMINAL_PATH) keep the old
    image-name kill — acceptable because the copier isn't expected there."""
    monkeypatch.setattr(mt5_sync.settings, "MT5_TERMINAL_PATH", "")
    calls = []
    with patch("subprocess.run", side_effect=lambda a, **k: calls.append(a)):
        mt5_sync._kill_mt5()
    assert calls and calls[0][:4] == ["taskkill", "/F", "/IM", "terminal64.exe"]
