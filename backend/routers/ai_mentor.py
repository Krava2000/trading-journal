"""AI Mentor — free-form Q&A about the trader's data. Pro only, 5 questions/week."""

import json
import logging
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy import func

from ..config import settings
from ..database import get_db
from ..models import User, AIMentorMessage
from ..plan_utils import get_user_plan, is_pro
from ..auth import get_current_user, get_effective_user, check_not_demo
from ..currencies import normalize_display, symbol as currency_symbol

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ai-mentor", tags=["ai-mentor"])

MAX_PER_WEEK = 5  # 5 questions/week


def _week_start() -> datetime:
    now = datetime.now(timezone.utc)
    days_since_saturday = (now.weekday() - 5) % 7
    saturday = now - timedelta(days=days_since_saturday)
    return saturday.replace(hour=0, minute=0, second=0, microsecond=0)


def _count_this_week(user_id: int, db: Session) -> int:
    since = _week_start()
    return db.query(func.count(AIMentorMessage.id)).filter(
        AIMentorMessage.user_id == user_id,
        AIMentorMessage.created_at >= since,
    ).scalar() or 0


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=1500)
    account_id: int | None = None
    account_ids: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    symbol: str | None = None
    include_missed: bool = True


class MentorMessageOut(BaseModel):
    id: int
    question: str
    answer: str
    created_at: datetime

    model_config = {"from_attributes": True}


@router.get("/history", response_model=list[MentorMessageOut])
def get_history(db: Session = Depends(get_db), user: User = Depends(get_effective_user)):
    return (
        db.query(AIMentorMessage)
        .filter(AIMentorMessage.user_id == user.id, AIMentorMessage.is_visible == True)
        .order_by(AIMentorMessage.created_at.desc())
        .limit(50)
        .all()
    )


@router.delete("/{message_id}", status_code=204)
def delete_message(message_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    msg = db.query(AIMentorMessage).filter(AIMentorMessage.id == message_id, AIMentorMessage.user_id == user.id, AIMentorMessage.is_visible == True).first()
    if not msg:
        raise HTTPException(404, "Message not found")
    msg.is_visible = False
    db.commit()


@router.get("/remaining")
def get_remaining(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    used = _count_this_week(user.id, db)
    return {"used": used, "remaining": MAX_PER_WEEK - used, "limit": MAX_PER_WEEK}


@router.post("/ask", response_model=MentorMessageOut)
def ask_mentor(
    body: AskRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    check_not_demo(user)

    # Pro check
    if not is_pro(get_user_plan(db, user.id)):
        raise HTTPException(403, "Pro plan required")

    # Rate limit
    used = _count_this_week(user.id, db)
    if used >= MAX_PER_WEEK:
        raise HTTPException(429, "Weekly limit reached")

    # Collect context
    from .ai_analysis import _collect_stats, _collect_diary_data, _resolve_account_ids
    resolved_account_ids = _resolve_account_ids(db, user, account_ids=body.account_ids, account_id=body.account_id)
    stats = _collect_stats(
        user, db,
        account_ids=resolved_account_ids,
        date_from=body.date_from, date_to=body.date_to, symbol=body.symbol,
        include_missed=body.include_missed,
    )
    diary = _collect_diary_data(user, db, account_ids=resolved_account_ids, date_from=body.date_from, date_to=body.date_to, symbol=body.symbol)

    if not stats and not diary:
        raise HTTPException(400, "Not enough data for AI analysis. Add more trades first.")

    # Build context
    context_parts = []
    if stats:
        context_parts.append(f"Trade statistics:\n{json.dumps(stats, ensure_ascii=False, indent=2)}")
    if diary:
        context_parts.append(f"Trade notes and diary:\n{json.dumps(diary, ensure_ascii=False, indent=2)}")

    context = "\n\n".join(context_parts)

    # Detect language
    lang = "ru"
    try:
        from ..models import User as _U
        lang = "ru" if any(ord(c) > 127 for c in body.question[:50]) else "en"
    except Exception:
        pass

    has_missed = bool(stats and "missed" in stats)
    answer = _call_haiku_mentor(context, body.question, lang, normalize_display(user.base_currency), has_missed=has_missed)

    msg = AIMentorMessage(user_id=user.id, question=body.question, answer=answer)
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return msg


def _call_haiku_mentor(context: str, question: str, lang: str, currency: str = "USD", *, has_missed: bool = False) -> str:
    import anthropic

    cur_sym = currency_symbol(currency)

    lang_instruction = (
        "Отвечай ТОЛЬКО на русском языке. Обращайся к трейдеру на «вы»." if lang == "ru"
        else "Respond ONLY in English."
    )

    # Same conditional approach as the stats prompt: only spend tokens on missed
    # rules when the context actually contains a `missed` block.
    missed_rules = (
        "\n- The `missed` block in the statistics is COUNTERFACTUAL (cancelled limits — what would have happened if kept live). Use only for limit-cancellation discipline; never fold into realized winrate or P&L; never claim \"you missed $X\"."
        if has_missed else ""
    )

    system = f"""You are an expert trading coach (AI Mentor) answering a trader's question based on their actual data.

Rules:
- Answer specifically using the trader's data — cite concrete numbers, symbols, dates
- Be direct and personal — speak as a coach, not a report generator
- Keep the answer concise — 100-150 words maximum. Focus on the single most important finding. No lists unless the question asks for multiple items.
- Use {currency} ({cur_sym}) for amounts
- No generic advice — only data-driven observations relevant to the question
- Never recommend specific trades, positions, or price targets. Never tell the user to buy, sell, open, or close specific instruments. You analyze past behavior and patterns — you do not predict future prices.
- If the data doesn't contain enough information to answer, say so honestly{missed_rules}
{lang_instruction}"""

    user_msg = f"""TRADER'S DATA:
{context}

TRADER'S QUESTION:
{question}"""

    client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        # Headroom so answers never truncate mid-sentence. The prompt still asks
        # for a concise 100-150 words, so normal replies stay short; this cap is
        # a safety net. 700 was too low for Russian (Cyrillic is ~2-3x more
        # tokens/word), which cut answers off. Matches the diary endpoint.
        max_tokens=1500,
        # anthropic>=1.0 dropped the `temperature` kwarg from create(); Haiku 4.5
        # still honours it, so it rides in extra_body (merged verbatim into the JSON).
        extra_body={"temperature": 0.4},
        system=system,
        messages=[{"role": "user", "content": user_msg}],
    )

    return response.content[0].text.strip()
