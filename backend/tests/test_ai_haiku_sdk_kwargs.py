"""The Haiku call sites must only pass kwargs the installed anthropic SDK accepts.

Regression for the 2026-09-06 prod incident: requirements.lock bumped ``anthropic``
to 1.x, whose ``Messages.create()`` dropped the ``temperature`` keyword, and every
AI-analysis / AI-mentor request died with
``TypeError: Messages.create() got an unexpected keyword argument 'temperature'``.
The existing tests mock the whole ``_call_haiku*`` helper, so nothing exercised the
SDK signature and CI stayed green.

Here the fake client binds the kwargs against the REAL installed SDK signature, so a
future SDK bump that removes another parameter fails in CI (which installs the lock)
instead of on prod.
"""

import inspect
from types import SimpleNamespace
from unittest.mock import patch

import anthropic
import pytest

from backend.routers import ai_analysis, ai_mentor

FAKE_TEXT = "First insight.\nSecond insight."


def _fake_anthropic(captured: dict):
    """Factory standing in for ``anthropic.Anthropic``; validates kwargs like the real SDK."""
    real_signature = inspect.signature(anthropic.resources.messages.Messages.create)

    def create(**kwargs):
        # Raises TypeError for any kwarg the installed SDK's create() doesn't accept —
        # exactly what the real client does before sending anything.
        real_signature.bind(None, **kwargs)
        captured.update(kwargs)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=FAKE_TEXT)])

    def factory(*args, **kwargs):
        return SimpleNamespace(messages=SimpleNamespace(create=create))

    return factory


@pytest.mark.parametrize(
    "call",
    [
        lambda: ai_analysis._call_haiku({"total_trades": 5, "winrate": 60.0}, "en", "USD"),
        lambda: ai_analysis._call_haiku_diary({"trade_notes": [], "diary_entries": []}, "ru"),
        lambda: ai_mentor._call_haiku_mentor("stats: ...", "Why do I lose on Fridays?", "en", "USD"),
    ],
    ids=["stats", "diary", "mentor"],
)
def test_haiku_call_passes_only_kwargs_the_installed_sdk_accepts(call):
    captured: dict = {}
    with patch("anthropic.Anthropic", _fake_anthropic(captured)):
        result = call()

    assert result, "response text must be parsed into insights"
    assert captured["model"].startswith("claude-haiku-4-5")
    # Sampling params are gone from the 1.x signature; the API itself still honours
    # them on Haiku 4.5, so the 0.4 setting travels in extra_body (merged verbatim
    # into the request JSON) rather than being dropped.
    assert "temperature" not in captured
    assert captured["extra_body"] == {"temperature": 0.4}
