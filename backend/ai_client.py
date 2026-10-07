"""The one Claude call behind AI analysis (stats/diary) and the AI mentor."""

import logging

from .config import settings

logger = logging.getLogger(__name__)

AI_MODEL = "claude-haiku-5-5"

# Thinking tokens count toward max_tokens, and the newer tokenizer spends ~30% more
# tokens on the same text than Haiku 4.5 did (more still on Cyrillic). This is only a
# safety net — the prompts ask for short answers and billing is per token used.
MAX_TOKENS = 16000


class AIResponseError(RuntimeError):
    """Claude declined the request or returned no text; callers treat it as a failed call."""


def ask_claude(system: str, user_msg: str, *, effort: str) -> str:
    """Single-turn request; returns the reply text.

    Haiku 5.5 thinks adaptively by default and `effort` is the only depth control:
    it rejects a non-default temperature/top_p/top_k with a 400, so none are sent.
    """
    import anthropic

    client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
    response = client.messages.create(
        model=AI_MODEL,
        max_tokens=MAX_TOKENS,
        output_config={"effort": effort},
        system=system,
        messages=[{"role": "user", "content": user_msg}],
    )

    if response.stop_reason == "refusal":
        category = getattr(getattr(response, "stop_details", None), "category", None)
        raise AIResponseError(f"Claude declined the request (category={category})")

    # The reply can open with thinking blocks — pick text blocks by type, never content[0].
    text = "".join(block.text for block in response.content if block.type == "text").strip()
    if not text:
        raise AIResponseError(f"Claude returned no text (stop_reason={response.stop_reason})")
    if response.stop_reason == "max_tokens":
        logger.warning("Claude reply hit max_tokens=%s and is truncated", MAX_TOKENS)
    return text
