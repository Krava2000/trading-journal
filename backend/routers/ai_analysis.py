"""AI-powered trade analysis using Claude Haiku. Cached, rate-limited to 3/week, resets Saturday 00:00 UTC."""

import json
import logging
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import func

from ..config import settings
from ..database import get_db
from ..models import User, AIAnalysis, Subscription
from ..auth import get_current_user, get_effective_user

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ai-analysis", tags=["ai-analysis"])

MAX_PER_WEEK = 3


def _week_start() -> datetime:
    """Return the most recent Saturday 00:00 UTC (week resets Friday evening)."""
    now = datetime.now(timezone.utc)
    # weekday(): Monday=0 ... Saturday=5, Sunday=6
    days_since_saturday = (now.weekday() - 5) % 7
    saturday = now - timedelta(days=days_since_saturday)
    return saturday.replace(hour=0, minute=0, second=0, microsecond=0)


def _count_this_week(user_id: int, db: Session) -> int:
    since = _week_start()
    return db.query(func.count(AIAnalysis.id)).filter(
        AIAnalysis.user_id == user_id,
        AIAnalysis.created_at >= since,
    ).scalar() or 0


def _get_cached(user_id: int, db: Session) -> AIAnalysis | None:
    return db.query(AIAnalysis).filter(
        AIAnalysis.user_id == user_id,
    ).order_by(AIAnalysis.created_at.desc()).first()


def _collect_stats(user: User, db: Session, *, date_from: str | None = None, date_to: str | None = None, symbol: str | None = None) -> dict | None:
    """Collect aggregated analytics for the AI prompt. Returns None if no trades."""
    from ..models import Trade, Account, Rule, TradeRuleCheck, Confluence, TradeConfluence
    from sqlalchemy import case

    account_ids = [a.id for a in db.query(Account.id).filter(Account.user_id == user.id)]
    if not account_ids:
        return None

    pnl_filter = [Trade.account_id.in_(account_ids), Trade.profit_loss.isnot(None)]
    if date_from:
        pnl_filter.append(Trade.open_time >= date_from)
    if date_to:
        pnl_filter.append(Trade.open_time <= date_to + "T23:59:59")
    if symbol:
        sym_list = [s.strip() for s in symbol.split(",") if s.strip()]
        if len(sym_list) == 1:
            pnl_filter.append(Trade.symbol == sym_list[0])
        elif sym_list:
            pnl_filter.append(Trade.symbol.in_(sym_list))

    total = db.query(func.count()).filter(*pnl_filter).scalar()
    if not total or total < 5:
        return None

    # Core stats
    row = db.query(
        func.count().label("total"),
        func.count(case((Trade.profit_loss > 0, 1))).label("wins"),
        func.sum(Trade.profit_loss).label("pnl"),
        func.avg(case((Trade.profit_loss > 0, Trade.profit_loss))).label("avg_win"),
        func.avg(case((Trade.profit_loss < 0, Trade.profit_loss))).label("avg_loss"),
        func.sum(case((Trade.profit_loss > 0, Trade.profit_loss), else_=0)).label("gp"),
        func.sum(case((Trade.profit_loss < 0, func.abs(Trade.profit_loss)), else_=0)).label("gl"),
    ).filter(*pnl_filter).one()

    wr = round((row.wins or 0) / row.total * 100, 1)
    pf = round(float(row.gp or 0) / float(row.gl), 2) if row.gl and float(row.gl) > 0 else 0

    stats: dict = {
        "total_trades": row.total,
        "win_rate": wr,
        "profit_factor": pf,
        "total_pnl": round(float(row.pnl or 0), 0),
        "avg_win": round(float(row.avg_win or 0), 0),
        "avg_loss": round(float(row.avg_loss or 0), 0),
    }

    # By classification
    class_rows = db.query(
        Trade.classification,
        func.count().label("total"),
        func.count(case((Trade.profit_loss > 0, 1))).label("wins"),
        func.sum(Trade.profit_loss).label("pnl"),
    ).filter(*pnl_filter, Trade.classification.isnot(None)).group_by(Trade.classification).all()

    if class_rows:
        stats["by_class"] = {r.classification: {"trades": r.total, "wr": round((r.wins or 0) / r.total * 100, 1), "pnl": round(float(r.pnl or 0), 0)} for r in class_rows}

    # By rule compliance
    rule_rows = db.query(
        Rule.name, TradeRuleCheck.followed,
        func.count().label("total"),
        func.count(case((Trade.profit_loss > 0, 1))).label("wins"),
        func.avg(Trade.profit_loss).label("avg_pnl"),
    ).select_from(Trade).join(TradeRuleCheck, Trade.id == TradeRuleCheck.trade_id).join(Rule, TradeRuleCheck.rule_id == Rule.id).filter(
        *pnl_filter
    ).group_by(Rule.name, TradeRuleCheck.followed).all()

    if rule_rows:
        rules: dict = {}
        for r in rule_rows:
            if r.name not in rules:
                rules[r.name] = {}
            side = "followed" if r.followed else "broken"
            rules[r.name][side] = {"trades": r.total, "wr": round((r.wins or 0) / r.total * 100, 1), "avg_pnl": round(float(r.avg_pnl or 0), 0)}
        stats["by_rule"] = rules

    # By emotion
    emo_rows = db.query(
        Trade.emotion,
        func.count().label("total"),
        func.count(case((Trade.profit_loss > 0, 1))).label("wins"),
        func.sum(Trade.profit_loss).label("pnl"),
    ).filter(*pnl_filter, Trade.emotion.isnot(None), Trade.emotion != "").group_by(Trade.emotion).all()

    if emo_rows:
        stats["by_emotion"] = {r.emotion: {"trades": r.total, "wr": round((r.wins or 0) / r.total * 100, 1), "pnl": round(float(r.pnl or 0), 0)} for r in emo_rows}

    # By session
    sess_rows = db.query(
        Trade.session,
        func.count().label("total"),
        func.count(case((Trade.profit_loss > 0, 1))).label("wins"),
        func.sum(Trade.profit_loss).label("pnl"),
    ).filter(*pnl_filter, Trade.session.isnot(None), Trade.session != "").group_by(Trade.session).all()

    if sess_rows:
        stats["by_session"] = {r.session: {"trades": r.total, "wr": round((r.wins or 0) / r.total * 100, 1), "pnl": round(float(r.pnl or 0), 0)} for r in sess_rows}

    # By entry quality
    eq_rows = db.query(
        Trade.entry_quality,
        func.count().label("total"),
        func.count(case((Trade.profit_loss > 0, 1))).label("wins"),
    ).filter(*pnl_filter, Trade.entry_quality.isnot(None), Trade.entry_quality != "").group_by(Trade.entry_quality).all()

    if eq_rows:
        stats["by_entry_quality"] = {r.entry_quality: {"trades": r.total, "wr": round((r.wins or 0) / r.total * 100, 1)} for r in eq_rows}

    return stats


def _call_haiku(stats: dict, lang: str, currency: str = "USD") -> list[str]:
    """Call Claude Haiku and return a list of insight strings."""
    import anthropic

    currency_symbols = {"USD": "$", "RUB": "₽", "EUR": "€", "GBP": "£"}
    cur_sym = currency_symbols.get(currency, "$")

    lang_instruction = (
        "Отвечай ТОЛЬКО на русском языке." if lang == "ru"
        else "Respond ONLY in English."
    )

    system = f"""You are an expert trading coach analyzing a trader's statistics.
Give exactly 3-5 specific, actionable insights based on the data.
Each insight should be 1-2 sentences with concrete numbers from the data.
All monetary values are in {currency} ({cur_sym}). Use {cur_sym} when referencing amounts.
No generic advice like "keep a journal" or "manage risk" — only data-driven observations.
No introductions, no conclusions, no numbering — just the insights separated by newlines.
{lang_instruction}"""

    user_msg = f"Here are the trader's aggregated statistics (currency: {currency}):\n\n{json.dumps(stats, ensure_ascii=False, indent=2)}"

    client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=600,
        system=system,
        messages=[{"role": "user", "content": user_msg}],
    )

    text = response.content[0].text.strip()
    insights = [line.strip() for line in text.split("\n") if line.strip()]
    return insights[:5]


@router.get("/")
def get_analysis(
    db: Session = Depends(get_db),
    user: User = Depends(get_effective_user),
):
    """Return cached AI analysis and usage info."""
    cached = _get_cached(user.id, db)
    used = _count_this_week(user.id, db)
    return {
        "insights": json.loads(cached.insights) if cached else None,
        "generated_at": cached.created_at.isoformat() if cached else None,
        "used_this_week": used,
        "max_per_week": MAX_PER_WEEK,
    }


@router.post("/generate")
def generate_analysis(
    lang: str = Query("ru"),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    symbol: str | None = Query(None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Generate a new AI analysis. Rate-limited to 3/week per user."""
    # Check plan
    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    plan = sub.plan if sub else "free"
    is_demo = user.username in ("demo", "demo_en")
    if is_demo:
        raise HTTPException(status_code=403, detail="Demo account is read-only")
    if plan == "free":
        raise HTTPException(status_code=403, detail="Pro plan required")

    # Rate limit
    used = _count_this_week(user.id, db)
    if used >= MAX_PER_WEEK:
        raise HTTPException(status_code=429, detail="Limit reached (3 per week)")

    # Collect stats (with optional filters)
    stats = _collect_stats(user, db, date_from=date_from, date_to=date_to, symbol=symbol)
    if not stats:
        raise HTTPException(status_code=400, detail="Not enough trades (minimum 5)")

    # Check API key
    if not settings.ANTHROPIC_API_KEY:
        raise HTTPException(status_code=500, detail="AI analysis not configured")

    # Add filter context to stats so AI knows the scope
    filter_desc = []
    if symbol:
        filter_desc.append(f"instrument: {symbol}")
    if date_from:
        filter_desc.append(f"from: {date_from}")
    if date_to:
        filter_desc.append(f"to: {date_to}")
    if filter_desc:
        stats["filter"] = ", ".join(filter_desc)

    # Call Haiku
    try:
        insights = _call_haiku(stats, lang, user.base_currency or "USD")
    except Exception as e:
        logger.error("AI analysis failed: %s", e)
        raise HTTPException(status_code=500, detail="AI analysis failed")

    # Save
    analysis = AIAnalysis(
        user_id=user.id,
        insights=json.dumps(insights, ensure_ascii=False),
    )
    db.add(analysis)
    db.commit()
    db.refresh(analysis)

    return {
        "insights": insights,
        "generated_at": analysis.created_at.isoformat(),
        "used_this_week": _count_this_week(user.id, db),
        "max_per_week": MAX_PER_WEEK,
    }
