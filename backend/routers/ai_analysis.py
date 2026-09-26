"""AI-powered trade analysis using Claude Haiku. Cached, rate-limited weekly, resets Saturday 00:00 UTC."""

import json
import logging
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import func

from ..config import settings
from ..database import get_db
from ..models import User, AIAnalysis
from ..auth import get_current_user, get_effective_user
from ..plan_utils import get_user_plan, PLAN_FREE
from ..currencies import normalize_display, symbol as currency_symbol

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ai-analysis", tags=["ai-analysis"])

MAX_PER_WEEK_STATS_PRO = 5    # Pro limit for trade analysis
MAX_PER_WEEK_DIARY_PRO = 5    # Pro limit for diary analysis
MAX_PER_WEEK_FREE = 1         # Free limit (stats analysis only — diary/mentor stay Pro-only)

# Sample-size guardrail for missed-trade AI insights — mirror the Missed analytics
# tab default (DEFAULT_MIN_TRADES = 5). A 100% would-win on 1 sample is hallucination
# fuel; gating per-setup rows below this threshold keeps the LLM honest.
#
# TODO: this is a hardcoded floor. The Missed analytics tab lets the user raise
# their threshold (localStorage `missed_verdict_min_trades`); a user who set
# theirs to 10 will still see AI insights drawn from 5-sample setups. If anyone
# complains, surface the threshold as either a server-side user setting or an
# extra query param sourced from localStorage on generate.
MISSED_MIN_SAMPLES = 5

# Counterfactual outcome groupings — kept in sync with backend/routers/trades.py
# missed_stats computation. Outcome semantics:
#   a       → price ran past TP without filling → "stalled"
#   b, c    → limit would have filled and hit SL → "would_lose"
#   d, e, f → limit would have filled and hit TP → "would_win"
_MISSED_WIN_OUTCOMES = {"d", "e", "f"}
_MISSED_LOSS_OUTCOMES = {"b", "c"}
_MISSED_STALLED_OUTCOMES = {"a"}


def _week_start() -> datetime:
    """Return the most recent Saturday 00:00 UTC (week resets Friday evening)."""
    now = datetime.now(timezone.utc)
    # weekday(): Monday=0 ... Saturday=5, Sunday=6
    days_since_saturday = (now.weekday() - 5) % 7
    saturday = now - timedelta(days=days_since_saturday)
    return saturday.replace(hour=0, minute=0, second=0, microsecond=0)


def _count_this_week(user_id: int, db: Session, analysis_type: str = "stats") -> int:
    since = _week_start()
    return db.query(func.count(AIAnalysis.id)).filter(
        AIAnalysis.user_id == user_id,
        AIAnalysis.created_at >= since,
        AIAnalysis.analysis_type == analysis_type,
    ).scalar() or 0


_MAX_ACCOUNT_IDS = 100


def _resolve_account_ids(
    db: Session,
    user: User,
    *,
    account_ids: str | None,
    account_id: int | None,
) -> list[int] | None:
    """Resolve the optional account-scope params into a validated list of owned IDs.

    Accepts either `account_ids` (csv, preferred) or legacy `account_id` (single int).
    Returns None when neither is supplied — collectors then fall back to all
    non-backtest accounts. When the caller *did* supply scope but none of the IDs
    parse or belong to the user, raises 400 / 403 — silent fallback to "all
    accounts" would be a confusing scope mismatch and (for crafted IDs) a way to
    distinguish whether a foreign account exists. Inputs are capped to defend
    against pathological CSVs.
    """
    if account_ids is None and account_id is None:
        return None

    raw_ids: list[int] = []
    if account_ids is not None:
        for part in account_ids.split(",")[:_MAX_ACCOUNT_IDS]:
            part = part.strip()
            if part.isdigit():
                raw_ids.append(int(part))
        if not raw_ids:
            raise HTTPException(status_code=400, detail="Invalid account_ids")
    elif account_id is not None:
        raw_ids = [account_id]

    from ..models import Account
    owned = {a.id for a in db.query(Account.id).filter(
        Account.user_id == user.id, Account.id.in_(raw_ids)
    )}
    result = [i for i in raw_ids if i in owned]
    if not result:
        raise HTTPException(status_code=403, detail="Account not found or not owned")
    return result


def _get_cached(user_id: int, db: Session, analysis_type: str = "stats") -> AIAnalysis | None:
    return db.query(AIAnalysis).filter(
        AIAnalysis.user_id == user_id,
        AIAnalysis.analysis_type == analysis_type,
    ).order_by(AIAnalysis.created_at.desc()).first()


def _collect_missed_block(
    db: Session,
    *,
    account_ids: list[int],
    date_from: str | None,
    date_to: str | None,
    symbol: str | None,
) -> dict | None:
    """Build a counterfactual `missed` block for the AI prompt.

    Missed trades are cancelled limit orders the user tagged with an outcome — they
    have no realized P&L, only "what would have happened if the limit stayed live".
    Returned shape is intentionally flatter than the full `missed_stats` payload
    used by the Missed analytics tab: the LLM needs interpretable rates, not raw
    6-bucket counts.

    Returns None when fewer than MISSED_MIN_SAMPLES trades match — gating noise.
    """
    from ..models import Trade, TradeConfluence
    from sqlalchemy.orm import subqueryload

    missed_filter = [Trade.account_id.in_(account_ids), Trade.is_missed.is_(True)]
    if date_from:
        missed_filter.append(Trade.open_time >= date_from)
    if date_to:
        missed_filter.append(Trade.open_time <= date_to + "T23:59:59")
    if symbol:
        sym_list = [s.strip() for s in symbol.split(",") if s.strip()]
        if len(sym_list) == 1:
            missed_filter.append(Trade.symbol == sym_list[0])
        elif sym_list:
            missed_filter.append(Trade.symbol.in_(sym_list))

    rows = (
        db.query(Trade)
        .options(subqueryload(Trade.confluences).subqueryload(TradeConfluence.confluence))
        .filter(*missed_filter)
        .all()
    )
    total = len(rows)
    if total < MISSED_MIN_SAMPLES:
        return None

    def _classify(oc: str | None) -> str | None:
        if oc in _MISSED_WIN_OUTCOMES:
            return "would_win"
        if oc in _MISSED_LOSS_OUTCOMES:
            return "would_lose"
        if oc in _MISSED_STALLED_OUTCOMES:
            return "stalled"
        return None

    overall = {"would_win": 0, "would_lose": 0, "stalled": 0}
    setup_buckets: dict[str, dict[str, int]] = {}
    distance_buckets: dict[str, dict[str, int]] = {}
    zone_buckets: dict[str, dict[str, int]] = {}

    for tr in rows:
        cls = _classify(tr.missed_outcome)
        if cls is None:
            continue  # outcome unspecified — exclude from rates entirely

        overall[cls] += 1

        # Setup grouping — confluences (multi-select). One trade contributes to
        # every confluence it touches, matching the Missed tab logic.
        conf_names = [
            tc.confluence.name for tc in tr.confluences if tc.confluence and tc.confluence.name
        ]
        for name in conf_names:
            b = setup_buckets.setdefault(name, {"total": 0, "would_win": 0, "would_lose": 0, "stalled": 0})
            b["total"] += 1
            b[cls] += 1

        if tr.missed_distance:
            b = distance_buckets.setdefault(tr.missed_distance, {"total": 0, "would_win": 0, "would_lose": 0, "stalled": 0})
            b["total"] += 1
            b[cls] += 1

        if tr.missed_entry_zone:
            b = zone_buckets.setdefault(tr.missed_entry_zone, {"total": 0, "would_win": 0, "would_lose": 0, "stalled": 0})
            b["total"] += 1
            b[cls] += 1

    classified_total = sum(overall.values())
    if classified_total < MISSED_MIN_SAMPLES:
        return None

    def _rates(b: dict[str, int]) -> dict:
        t = b["total"]
        return {
            "trades": t,
            "would_win_rate": round(b["would_win"] / t * 100, 1),
            "would_loss_rate": round(b["would_lose"] / t * 100, 1),
            "stalled_rate": round(b["stalled"] / t * 100, 1),
        }

    block: dict = {
        "total": classified_total,
        "would_win_rate": round(overall["would_win"] / classified_total * 100, 1),
        "would_loss_rate": round(overall["would_lose"] / classified_total * 100, 1),
        "stalled_rate": round(overall["stalled"] / classified_total * 100, 1),
    }

    qualifying_setups = {
        name: _rates(b) for name, b in setup_buckets.items() if b["total"] >= MISSED_MIN_SAMPLES
    }
    if qualifying_setups:
        block["by_setup"] = dict(
            sorted(qualifying_setups.items(), key=lambda kv: kv[1]["trades"], reverse=True)[:10]
        )

    # Same sample-size gate as `by_setup`. Distance/zone fields are tagged on
    # only some trades, so a user with 47 missed trades may still have only 1
    # tagged `distance="far"` — without this gate the AI would receive
    # `{far: {trades: 1, would_win_rate: 100.0}}` and quote it as signal.
    qualifying_distance = {
        k: _rates(v) for k, v in distance_buckets.items() if v["total"] >= MISSED_MIN_SAMPLES
    }
    if qualifying_distance:
        block["by_distance"] = qualifying_distance

    qualifying_zones = {
        k: _rates(v) for k, v in zone_buckets.items() if v["total"] >= MISSED_MIN_SAMPLES
    }
    if qualifying_zones:
        block["by_entry_zone"] = qualifying_zones

    return block


def _collect_stats(
    user: User,
    db: Session,
    *,
    account_ids: list[int] | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    symbol: str | None = None,
    include_missed: bool = True,
) -> dict | None:
    """Collect aggregated analytics for the AI prompt. Returns None if no trades."""
    from ..models import Trade, Account, Rule, TradeRuleCheck, Confluence, TradeConfluence
    from ..analytics_helpers import build_fx_scope
    from sqlalchemy import case

    if not account_ids:
        # AI insights skip backtest accounts — they'd dilute real-trading signal.
        account_ids = [a.id for a in db.query(Account.id).filter(
            Account.user_id == user.id, Account.is_backtest.is_(False)
        )]
    if not account_ids:
        return None

    # Every amount handed to the model is in the user's display currency — the
    # prompt says "amounts in {currency}", mixed-currency accounts included.
    fx = build_fx_scope(db, account_ids, normalize_display(user.base_currency))
    pnl_expr = fx.pnl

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

    # Core stats — total doubles as the pre-check, so no separate count query.
    row = db.query(
        func.count().label("total"),
        func.count(case((pnl_expr > 0, 1))).label("wins"),
        func.sum(pnl_expr).label("pnl"),
        func.avg(case((pnl_expr > 0, pnl_expr))).label("avg_win"),
        func.avg(case((pnl_expr < 0, pnl_expr))).label("avg_loss"),
        func.sum(case((pnl_expr > 0, pnl_expr), else_=0)).label("gp"),
        func.sum(case((pnl_expr < 0, -pnl_expr), else_=0)).label("gl"),
    ).filter(*pnl_filter).one()

    if not row.total or row.total < 5:
        return None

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

    # ── Auto-derived stats (no labeling needed) ─────────────────────────────

    # 1. By symbol — top instruments by trade count
    sym_rows = db.query(
        Trade.symbol,
        func.count().label("total"),
        func.count(case((pnl_expr > 0, 1))).label("wins"),
        func.sum(pnl_expr).label("pnl"),
        func.avg(Trade.lots).label("avg_lots"),
    ).filter(*pnl_filter).group_by(Trade.symbol).order_by(func.count().desc()).limit(10).all()

    if sym_rows:
        stats["by_symbol"] = {
            r.symbol: {"trades": r.total, "wr": round((r.wins or 0) / r.total * 100, 1),
                        "pnl": round(float(r.pnl or 0), 0), "avg_lots": round(float(r.avg_lots or 0), 3)}
            for r in sym_rows
        }

    # 2. By direction — long vs short
    dir_rows = db.query(
        Trade.direction,
        func.count().label("total"),
        func.count(case((pnl_expr > 0, 1))).label("wins"),
        func.sum(pnl_expr).label("pnl"),
    ).filter(*pnl_filter).group_by(Trade.direction).all()

    if dir_rows:
        stats["by_direction"] = {
            r.direction.value if hasattr(r.direction, 'value') else r.direction: {
                "trades": r.total, "wr": round((r.wins or 0) / r.total * 100, 1),
                "pnl": round(float(r.pnl or 0), 0)}
            for r in dir_rows
        }

    # 3. By day of week — bucket each trade in its own account's TZ so users
    # on non-UTC accounts see the right weekday (mirrors `analytics_endpoint`
    # which already does TZ-aware bucketing; the legacy `extract("dow", ...)`
    # SQL aggregate was UTC-blind and disagreed with /analytics for non-UTC
    # accounts).
    from datetime import timezone as _tz_utc
    from zoneinfo import ZoneInfo
    _tz_cache: dict[str, ZoneInfo] = {}
    def _tz(name: str) -> ZoneInfo:
        z = _tz_cache.get(name or "UTC")
        if z is None:
            try:
                z = ZoneInfo(name or "UTC")
            except Exception:
                z = ZoneInfo("UTC")
            _tz_cache[name or "UTC"] = z
        return z
    dow_rows = db.query(
        Trade.account_id, Trade.currency,
        Trade.open_time, Trade.profit_loss, Trade.commission, Trade.swap,
        Account.timezone.label("acct_tz"),
    ).join(Account, Account.id == Trade.account_id).filter(*pnl_filter).all()
    dow_buckets: dict[int, dict[str, float]] = {}
    for r in dow_rows:
        if r.open_time is None:
            continue
        ot = r.open_time
        if ot.tzinfo is None:
            ot = ot.replace(tzinfo=_tz_utc.utc)
        ot = ot.astimezone(_tz(r.acct_tz or "UTC"))
        # JS/Postgres-dow convention: Sun=0..Sat=6
        d = (ot.weekday() + 1) % 7
        pl = ((float(r.profit_loss) + float(r.commission or 0) + float(r.swap or 0))
              * fx.row_factor(r.currency, r.account_id))
        slot = dow_buckets.setdefault(d, {"trades": 0, "wins": 0, "pnl": 0.0})
        slot["trades"] += 1
        if pl > 0:
            slot["wins"] += 1
        slot["pnl"] += pl

    if dow_buckets:
        day_names = {0: "Sunday", 1: "Monday", 2: "Tuesday", 3: "Wednesday", 4: "Thursday", 5: "Friday", 6: "Saturday"}
        stats["by_day_of_week"] = {
            day_names[d]: {
                "trades": int(slot["trades"]),
                "wr": round(slot["wins"] / slot["trades"] * 100, 1),
                "pnl": round(slot["pnl"], 0),
            }
            for d, slot in sorted(dow_buckets.items())
        }

    # 4. Overtrading — performance by daily trade count buckets
    from sqlalchemy.orm import aliased
    from sqlalchemy import literal_column
    # Subquery: trades per day
    day_expr = func.date(Trade.open_time)
    daily_sub = db.query(
        day_expr.label("day"),
        func.count().label("daily_count"),
    ).filter(*pnl_filter).group_by(day_expr).subquery()

    ot_rows = db.query(
        case(
            (daily_sub.c.daily_count <= 3, "1-3"),
            (daily_sub.c.daily_count <= 6, "4-6"),
            else_="7+",
        ).label("bucket"),
        func.count().label("total"),
        func.count(case((pnl_expr > 0, 1))).label("wins"),
        func.sum(pnl_expr).label("pnl"),
    ).join(daily_sub, func.date(Trade.open_time) == daily_sub.c.day).filter(
        *pnl_filter
    ).group_by("bucket").all()

    if ot_rows:
        stats["by_trades_per_day"] = {
            r.bucket: {"trades": r.total, "wr": round((r.wins or 0) / r.total * 100, 1),
                        "pnl": round(float(r.pnl or 0), 0)}
            for r in ot_rows
        }

    # 6. Commission impact
    comm_row = db.query(
        func.sum(fx.scale(Trade.commission)).label("total_comm"),
        func.sum(fx.scale(Trade.swap)).label("total_swap"),
    ).filter(*pnl_filter).one()

    total_comm = float(comm_row.total_comm or 0)
    total_swap = float(comm_row.total_swap or 0)
    if total_comm != 0 or total_swap != 0:
        stats["commission_total"] = round(total_comm, 0)
        stats["swap_total"] = round(total_swap, 0)
        stats["fees_pct_of_pnl"] = round(abs(total_comm + total_swap) / max(abs(float(row.pnl or 1)), 1) * 100, 1)

    # ── User-labeled stats ─────────────────────────────────────────────────

    # By rule compliance
    rule_rows = db.query(
        Rule.name, TradeRuleCheck.followed,
        func.count().label("total"),
        func.count(case((pnl_expr > 0, 1))).label("wins"),
        func.avg(pnl_expr).label("avg_pnl"),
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
        func.count(case((pnl_expr > 0, 1))).label("wins"),
        func.sum(pnl_expr).label("pnl"),
    ).filter(*pnl_filter, Trade.emotion.isnot(None), Trade.emotion != "").group_by(Trade.emotion).all()

    if emo_rows:
        stats["by_emotion"] = {r.emotion: {"trades": r.total, "wr": round((r.wins or 0) / r.total * 100, 1), "pnl": round(float(r.pnl or 0), 0)} for r in emo_rows}

    # By session
    sess_rows = db.query(
        Trade.session,
        func.count().label("total"),
        func.count(case((pnl_expr > 0, 1))).label("wins"),
        func.sum(pnl_expr).label("pnl"),
    ).filter(*pnl_filter, Trade.session.isnot(None), Trade.session != "").group_by(Trade.session).all()

    if sess_rows:
        stats["by_session"] = {r.session: {"trades": r.total, "wr": round((r.wins or 0) / r.total * 100, 1), "pnl": round(float(r.pnl or 0), 0)} for r in sess_rows}

    # By setup/confluence
    conf_rows = db.query(
        Confluence.name,
        func.count().label("total"),
        func.count(case((pnl_expr > 0, 1))).label("wins"),
        func.sum(pnl_expr).label("pnl"),
        func.avg(pnl_expr).label("avg_pnl"),
    ).select_from(Trade).join(TradeConfluence, Trade.id == TradeConfluence.trade_id).join(
        Confluence, TradeConfluence.confluence_id == Confluence.id
    ).filter(*pnl_filter).group_by(Confluence.name).all()

    if conf_rows:
        stats["by_setup"] = {
            r.name: {"trades": r.total, "wr": round((r.wins or 0) / r.total * 100, 1),
                      "pnl": round(float(r.pnl or 0), 0), "avg_pnl": round(float(r.avg_pnl or 0), 0)}
            for r in conf_rows
        }

    # Missed (counterfactual) — separate axis from filled trades. Kept out of any
    # rate/PnL aggregate above; only attached when the user opts in *and* there
    # is enough data to be meaningful.
    if include_missed:
        missed_block = _collect_missed_block(
            db,
            account_ids=account_ids,
            date_from=date_from,
            date_to=date_to,
            symbol=symbol,
        )
        if missed_block:
            stats["missed"] = missed_block

    return stats


def _call_haiku(stats: dict, lang: str, currency: str = "USD") -> list[str]:
    """Call Claude Haiku and return a list of insight strings."""
    import anthropic

    cur_sym = currency_symbol(currency)

    lang_instruction = (
        "Отвечай ТОЛЬКО на русском языке. Обращайся к трейдеру на «вы»." if lang == "ru"
        else "Respond ONLY in English."
    )

    # Inject the missed-block rules only when the payload actually contains one.
    # On a typical call (no missed data) the prompt stays at its original length;
    # users with missed trades get a tight 2-line addendum, not a full section.
    missed_rules = (
        "\nIf a `missed` block is present: those are cancelled limit orders the trader tagged as missed — every rate is COUNTERFACTUAL (\"would have happened had the limit stayed live\"). Use only to advise on limit-cancellation discipline. Never fold into realized winrate or P&L; never claim \"you missed $X\"."
        if "missed" in stats else ""
    )

    system = f"""You are an expert trading coach giving personal advice to a trader based on their data.
Give exactly 3-5 specific, actionable insights. For each insight:
- Start with what the data shows (use concrete numbers)
- Then explain WHY it matters and WHAT to do about it
- Be direct and personal — speak as a coach, not a report generator
Each insight should be 2-3 sentences. Use concrete {currency} ({cur_sym}) amounts.
No generic advice like "keep a journal" or "manage risk" — only data-driven observations.
Never recommend specific trades, positions, or price targets. Never tell the user to buy, sell, open, or close specific instruments. You analyze past behavior and patterns — you do not predict future prices.
No introductions, no conclusions, no numbering — just the insights separated by newlines.

The data may include: by_symbol (per-instrument stats), by_direction (long vs short), by_day_of_week,
by_trades_per_day (overtrading patterns — does performance drop when taking many trades?),
commission/swap totals, and optionally by_setup (per-setup/confluence performance), by_rule, by_emotion, by_session if the trader has labeled their trades.{missed_rules}
{lang_instruction}"""

    user_msg = f"Here are the trader's aggregated statistics (currency: {currency}):\n\n{json.dumps(stats, ensure_ascii=False, indent=2)}"

    client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=1000,
        # anthropic>=1.0 dropped the `temperature` kwarg from create(); Haiku 4.5
        # still honours it, so it rides in extra_body (merged verbatim into the JSON).
        extra_body={"temperature": 0.4},
        system=system,
        messages=[{"role": "user", "content": user_msg}],
    )

    text = response.content[0].text.strip()
    insights = [line.strip() for line in text.split("\n") if line.strip()]
    return insights[:5]


def _parse_insights(raw: str) -> list[str]:
    """Tolerate corrupted rows so one bad insight doesn't break the whole response."""
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except (json.JSONDecodeError, TypeError):
        return []


@router.get("/")
def get_analysis(
    db: Session = Depends(get_db),
    user: User = Depends(get_effective_user),
):
    """Return cached AI analysis and usage info."""
    cached = _get_cached(user.id, db, "stats")
    used = _count_this_week(user.id, db, "stats")
    plan = get_user_plan(db, user.id)
    max_per_week = MAX_PER_WEEK_FREE if plan == PLAN_FREE else MAX_PER_WEEK_STATS_PRO
    return {
        "id": cached.id if cached else None,
        "insights": _parse_insights(cached.insights) if cached else None,
        "generated_at": cached.created_at.isoformat() if cached else None,
        "used_this_week": used,
        "max_per_week": max_per_week,
    }


@router.get("/history")
def get_analysis_history(
    analysis_type: str = Query("stats", alias="type", pattern="^(stats|diary)$"),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(get_effective_user),
):
    """Return past AI analyses for the user, newest first (capped)."""
    rows = db.query(AIAnalysis).filter(
        AIAnalysis.user_id == user.id,
        AIAnalysis.analysis_type == analysis_type,
    ).order_by(AIAnalysis.created_at.desc()).limit(limit).all()
    return [
        {
            "id": r.id,
            "generated_at": r.created_at.isoformat(),
            "insights": _parse_insights(r.insights),
        }
        for r in rows
    ]


@router.post("/generate")
def generate_analysis(
    lang: str = Query("ru"),
    account_id: int | None = Query(None),
    account_ids: str | None = Query(None),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    symbol: str | None = Query(None),
    include_missed: bool = Query(True),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Generate a new AI analysis. Rate-limited per plan (Free: 1/week, Pro: 3/week)."""
    # Check plan
    plan = get_user_plan(db, user.id)
    is_demo = user.username in ("demo", "demo_en")
    if is_demo:
        raise HTTPException(status_code=403, detail="Demo account is read-only")

    # Rate limit (plan-aware)
    max_per_week = MAX_PER_WEEK_FREE if plan == PLAN_FREE else MAX_PER_WEEK_STATS_PRO
    used = _count_this_week(user.id, db, "stats")
    if used >= max_per_week:
        raise HTTPException(status_code=429, detail=f"Limit reached ({max_per_week} per week)")

    # Collect stats (with optional filters)
    resolved_account_ids = _resolve_account_ids(db, user, account_ids=account_ids, account_id=account_id)
    stats = _collect_stats(
        user, db,
        account_ids=resolved_account_ids,
        date_from=date_from, date_to=date_to, symbol=symbol,
        include_missed=include_missed,
    )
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
        insights = _call_haiku(stats, lang, normalize_display(user.base_currency))
    except Exception as e:
        logger.error("AI analysis failed: %s", e)
        raise HTTPException(status_code=500, detail="AI analysis failed")

    # Save
    analysis = AIAnalysis(
        user_id=user.id,
        insights=json.dumps(insights, ensure_ascii=False),
        analysis_type="stats",
    )
    db.add(analysis)
    db.commit()
    db.refresh(analysis)

    return {
        "id": analysis.id,
        "insights": insights,
        "generated_at": analysis.created_at.isoformat(),
        "used_this_week": _count_this_week(user.id, db, "stats"),
        "max_per_week": MAX_PER_WEEK_STATS_PRO if plan != PLAN_FREE else MAX_PER_WEEK_FREE,
    }


# ── Diary & Notes AI Analysis ─────────────────────────────────────────────────

def _collect_diary_data(user: User, db: Session, *, account_ids: list[int] | None = None, date_from: str | None = None, date_to: str | None = None, symbol: str | None = None) -> dict | None:
    """Collect trade notes + diary entries for AI diary analysis."""
    import re
    from ..models import Trade, Account, DailyNote

    if not account_ids:
        account_ids = [a.id for a in db.query(Account.id).filter(
            Account.user_id == user.id, Account.is_backtest.is_(False)
        )]
    if not account_ids:
        return None

    # P&L in the user's display currency, like the stats payload.
    from ..analytics_helpers import build_fx_scope
    fx = build_fx_scope(db, account_ids, normalize_display(user.base_currency))

    # Trade notes
    trade_filter = [Trade.account_id.in_(account_ids), Trade.profit_loss.isnot(None), Trade.notes.isnot(None)]
    if date_from:
        trade_filter.append(Trade.open_time >= date_from)
    if date_to:
        trade_filter.append(Trade.open_time <= date_to + "T23:59:59")
    if symbol:
        sym_list = [s.strip() for s in symbol.split(",") if s.strip()]
        if len(sym_list) == 1:
            trade_filter.append(Trade.symbol == sym_list[0])
        elif sym_list:
            trade_filter.append(Trade.symbol.in_(sym_list))

    trades = db.query(Trade).filter(*trade_filter).order_by(Trade.open_time.desc()).limit(200).all()

    trade_notes = []
    for t in trades:
        note = (t.notes or "").strip()
        if len(note) < 10:
            continue
        words = note.split()[:150]
        trade_notes.append({
            "symbol": t.symbol,
            "direction": t.direction.value if hasattr(t.direction, "value") else t.direction,
            "entry": round(float(t.entry_price), 5),
            "exit": round(float(t.exit_price), 5) if t.exit_price else None,
            "sl": round(float(t.stop_loss), 5) if t.stop_loss else None,
            "tp": round(float(t.take_profit), 5) if t.take_profit else None,
            "pnl": round((float(t.profit_loss) + float(t.commission or 0) + float(t.swap or 0))
                         * fx.row_factor(t.currency, t.account_id), 2),
            "session": t.session,
            "note": " ".join(words),
        })
        if len(trade_notes) >= 100:
            break

    # Diary entries
    diary_filter = [DailyNote.user_id == user.id]
    if date_from:
        diary_filter.append(DailyNote.date >= date_from)
    if date_to:
        diary_filter.append(DailyNote.date <= date_to)

    diaries = db.query(DailyNote).filter(*diary_filter).order_by(DailyNote.date.desc()).limit(60).all()

    diary_entries = []
    for d in diaries:
        text = re.sub(r"<[^>]+>", " ", d.content or "").strip()
        if len(text) < 10:
            continue
        words = text.split()[:150]
        diary_entries.append({
            "date": str(d.date),
            "mood": d.mood,
            "text": " ".join(words),
        })

    if len(trade_notes) < 5 and len(diary_entries) < 3:
        return None

    return {"trade_notes": trade_notes, "diary_entries": diary_entries}


def _call_haiku_diary(data: dict, lang: str) -> list[str]:
    """Call Claude Haiku for diary/notes analysis."""
    import anthropic

    lang_instruction = (
        "Отвечай ТОЛЬКО на русском языке. Обращайся к трейдеру на «вы»." if lang == "ru"
        else "Respond ONLY in English."
    )

    system = f"""You are an expert trading coach analyzing a trader's journal entries and trade notes.
Based on the text content combined with trade data, provide insights in 3 sections:

1. ПАТТЕРНЫ ПОВЕДЕНИЯ (2-3 recurring behavioral patterns you find in the text)
2. СИЛЬНЫЕ СТОРОНЫ (1-2 things the trader does well based on their writing)
3. ПЛАН ДЕЙСТВИЙ (2-3 concrete action items based on patterns found)

Rules:
- Use specific quotes and references from their notes
- Be direct and personal — speak as a coach
- Each point should be 2-3 sentences with concrete examples from their entries
- Include trading insights when notes + trade data support them (e.g. stop placement, entry timing)
- Separate each section with a blank line and section header
- No introductions, no conclusions
- Never recommend specific trades, positions, or price targets. You analyze past behavior — you do not predict future prices.
{lang_instruction}"""

    user_msg = f"Trade notes and diary entries:\n\n{json.dumps(data, ensure_ascii=False, indent=2)}"

    client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=1500,
        # anthropic>=1.0 dropped the `temperature` kwarg from create(); Haiku 4.5
        # still honours it, so it rides in extra_body (merged verbatim into the JSON).
        extra_body={"temperature": 0.4},
        system=system,
        messages=[{"role": "user", "content": user_msg}],
    )

    text = response.content[0].text.strip()
    # Split into lines, keep non-empty
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    return lines


@router.get("/diary")
def get_diary_analysis(
    db: Session = Depends(get_db),
    user: User = Depends(get_effective_user),
):
    """Return cached diary AI analysis and usage info."""
    cached = _get_cached(user.id, db, "diary")
    used = _count_this_week(user.id, db, "diary")
    return {
        "id": cached.id if cached else None,
        "insights": _parse_insights(cached.insights) if cached else None,
        "generated_at": cached.created_at.isoformat() if cached else None,
        "used_this_week": used,
        "max_per_week": MAX_PER_WEEK_DIARY_PRO,
    }


@router.post("/diary/generate")
def generate_diary_analysis(
    lang: str = Query("ru"),
    account_id: int | None = Query(None),
    account_ids: str | None = Query(None),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    symbol: str | None = Query(None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Generate AI analysis from diary entries and trade notes."""
    plan = get_user_plan(db, user.id)
    is_demo = user.username in ("demo", "demo_en")
    if is_demo:
        raise HTTPException(status_code=403, detail="Demo account is read-only")
    if plan == PLAN_FREE:
        raise HTTPException(status_code=403, detail="Pro plan required")

    used = _count_this_week(user.id, db, "diary")
    if used >= MAX_PER_WEEK_DIARY_PRO:
        raise HTTPException(status_code=429, detail=f"Limit reached ({MAX_PER_WEEK_DIARY_PRO} per week)")

    resolved_account_ids = _resolve_account_ids(db, user, account_ids=account_ids, account_id=account_id)
    data = _collect_diary_data(user, db, account_ids=resolved_account_ids, date_from=date_from, date_to=date_to, symbol=symbol)
    if not data:
        raise HTTPException(status_code=400, detail="Not enough notes (minimum 5 trade notes or 3 diary entries)")

    if not settings.ANTHROPIC_API_KEY:
        raise HTTPException(status_code=500, detail="AI analysis not configured")

    try:
        insights = _call_haiku_diary(data, lang)
    except Exception as e:
        logger.error("AI diary analysis failed: %s", e)
        raise HTTPException(status_code=500, detail="AI analysis failed")

    analysis = AIAnalysis(
        user_id=user.id,
        insights=json.dumps(insights, ensure_ascii=False),
        analysis_type="diary",
    )
    db.add(analysis)
    db.commit()
    db.refresh(analysis)

    return {
        "id": analysis.id,
        "insights": insights,
        "generated_at": analysis.created_at.isoformat(),
        "used_this_week": _count_this_week(user.id, db, "diary"),
        "max_per_week": MAX_PER_WEEK_DIARY_PRO,
    }
