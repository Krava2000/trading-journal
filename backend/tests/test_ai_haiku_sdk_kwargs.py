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

Since the move to Claude Haiku 5.5 the fake also answers the way that model does: a
``thinking`` block before the text (adaptive thinking is on by default), and the API
400s on a non-default temperature/top_p/top_k, so none may be sent at all.
"""

import inspect
from types import SimpleNamespace
from unittest.mock import patch

import anthropic
import pytest

from backend import ai_client
from backend.routers import ai_analysis, ai_mentor

FAKE_TEXT = "First insight.\nSecond insight."
THINKING = SimpleNamespace(type="thinking", thinking="", signature="sig")


def _fake_anthropic(captured: dict, *, content=None, stop_reason="end_turn", stop_details=None):
    """Factory standing in for ``anthropic.Anthropic``; validates kwargs like the real SDK."""
    real_signature = inspect.signature(anthropic.resources.messages.Messages.create)
    if content is None:
        content = [THINKING, SimpleNamespace(type="text", text=FAKE_TEXT)]

    def create(**kwargs):
        # Raises TypeError for any kwarg the installed SDK's create() doesn't accept —
        # exactly what the real client does before sending anything.
        real_signature.bind(None, **kwargs)
        captured.update(kwargs)
        return SimpleNamespace(content=content, stop_reason=stop_reason, stop_details=stop_details)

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

    # The leading thinking block is skipped: the answer comes from the text block.
    assert result in (FAKE_TEXT, ["First insight.", "Second insight."])
    assert captured["model"] == "claude-haiku-5-5"
    assert captured["output_config"]["effort"] in ("low", "medium", "high")
    sent = {**captured, **captured.get("extra_body", {})}
    assert not {"temperature", "top_p", "top_k"} & sent.keys()


def test_refusal_raises_instead_of_returning_empty_text():
    factory = _fake_anthropic(
        {}, content=[], stop_reason="refusal", stop_details=SimpleNamespace(category="general_harms"),
    )
    with patch("anthropic.Anthropic", factory):
        with pytest.raises(ai_client.AIResponseError, match="general_harms"):
            ai_client.ask_claude("system", "question", effort="low")


def test_reply_cut_off_inside_thinking_raises():
    # Thinking tokens count toward max_tokens: a reply can end before any text block.
    factory = _fake_anthropic({}, content=[THINKING], stop_reason="max_tokens")
    with patch("anthropic.Anthropic", factory):
        with pytest.raises(ai_client.AIResponseError, match="max_tokens"):
            ai_client.ask_claude("system", "question", effort="low")
