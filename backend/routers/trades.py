import math
import csv
import io
import uuid
import shutil
import logging
from pathlib import Path
from datetime import datetime, timezone, timedelta, date as date_type
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Request
from sqlalchemy.orm import Session, joinedload, subqueryload
from sqlalchemy import func, case, Integer
from sqlalchemy.exc import IntegrityError
from typing import List, Optional
from ..database import get_db
from ..models import Trade, Account, Tag, TradeTag, TradeConfluence, TradeImage, User, Confluence, ImportTemplate
from ..schemas import TradeCreate, TradeUpdate, TradeOut, TradeImageOut, PaginatedTrades, AnalyticsSummary, ImportTemplateCreate, ImportTemplateOut
from ..text_budget import enforce_text_budget
from ..sync_common import calc_session as _calc_session
from ..db_utils import get_account_timezone
from ..auth import get_current_user, get_effective_user, check_not_demo
from ..plan_utils import enforce_trade_limit, enforce_import_limits, MAX_IMAGES_PER_TRADE
from ..rate_limit import (
    trade_create_limiter, trade_import_limiter, image_upload_limiter, heavy_read_limiter, preview_limiter,
    enforce_rate_limit, enforce_rate_limit_key, rate_limit_key,
)
from ..image_utils import compress_image  # ImageProcessingError → 400 via app handler

UPLOADS_DIR = Path(__file__).parent.parent / "uploads"
UPLOADS_DIR.mkdir(exist_ok=True)

# MAX_IMAGES_PER_TRADE is imported from plan_utils (shared with backup restore).

# Safety clamp for the setup-combination analytics below. The combo enumeration
# is O(2^N) in the number of distinct confluences on a single trade; capping N
# keeps a pathological trade (e.g. legacy rows, or before the ingest cap) from
# detonating ~2^N combinations and pegging/OOM-ing the worker. 2^8 = 256 combos.
_MAX_COMBO_CONFLUENCES = 8

# GET /trades/ page_size above this counts as a "heavy" bulk fetch and is
# rate-limited (see heavy_read_limiter). Normal paginated browsing (the trades
# table defaults to 15) stays unthrottled; the analytics/calendar/export pages
# that legitimately pull thousands of rows are bounded against scripted abuse.
_HEAVY_READ_PAGE_SIZE = 500


_tz_cache: dict[str, ZoneInfo] = {}
def _tz(name: Optional[str]) -> ZoneInfo:
    """Cached ZoneInfo lookup with safe fallback to UTC for unknown/empty names."""
    key = name or "UTC"
    z = _tz_cache.get(key)
    if z is None:
        try:
            z = ZoneInfo(key)
        except Exception:
            z = ZoneInfo("UTC")
        _tz_cache[key] = z
    return z


router = APIRouter(prefix="/trades", tags=["trades"])


from ..analytics_helpers import NET_PNL, FxScope, build_fx_scope  # noqa: E402  (after router for grouping)
from ..currencies import SUPPORTED, normalize_display  # noqa: E402


def _downsample(series: list, max_points: int) -> list:
    """Reduce a sequential series to at most ``max_points`` entries while
    preserving shape and always keeping the last point. Used for equity
    curve / drawdown / scatter payloads — aggregates like max_dd, streaks,
    and R-values are computed before this on the full data, so precision
    is preserved where it matters.
    """
    n = len(series)
    if n <= max_points:
        return series
    step = n / max_points
    out = [series[int(i * step)] for i in range(max_points)]
    if out[-1] is not series[-1]:
        out.append(series[-1])
    return out


def get_all_user_account_ids(
    user: User = Depends(get_effective_user),
    db: Session = Depends(get_db),
) -> list[int]:
    """Every account ID owned by the (possibly mentor-viewed) *effective* user,
    including backtest. READ-ONLY use: GET /trades/{id} and the list/analytics
    reads, where resolving the mentor-viewed student is intentional. Mutating
    endpoints must NOT use this — see get_own_account_ids."""
    return [a.id for a in db.query(Account.id).filter(Account.user_id == user.id).all()]


def get_own_account_ids(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[int]:
    """Every account ID owned by the AUTHENTICATED caller — resolved via
    get_current_user, NEVER get_effective_user. Mutating single-trade
    endpoints (PATCH/DELETE /trades/{id}) MUST scope by this: using
    get_all_user_account_ids on a write would let a mentor/admin edit or delete
    another user's trade via ?student_id= (mentor mode is read-only)."""
    return [a.id for a in db.query(Account.id).filter(Account.user_id == user.id).all()]


def _parse_account_ids_csv(raw: Optional[str]) -> Optional[list[int]]:
    """Parse `?account_id=12,15,18` CSV into a deduplicated list of ints.

    Returns None when the param is absent or yields no valid IDs. Silently
    drops non-integer tokens so a malformed CSV doesn't 500 — caller falls
    back to "all accounts" semantics, matching the empty-param behavior.
    Capped at 100 IDs to defend against pathological inputs."""
    if not raw:
        return None
    seen: set[int] = set()
    out: list[int] = []
    for token in raw.split(","):
        token = token.strip()
        if not token:
            continue
        try:
            v = int(token)
        except ValueError:
            continue
        if v in seen:
            continue
        seen.add(v)
        out.append(v)
        if len(out) >= 100:
            break
    return out or None


def _display_currency(requested: Optional[str], requester: User) -> str:
    """Currency every money value of the response is converted into: the
    explicit ``currency`` query param (422 unless supported), else the
    REQUESTER's base_currency — a mentor viewing a student reads in the
    mentor's own currency."""
    if requested:
        if requested not in SUPPORTED:
            raise HTTPException(status_code=422, detail=f"Unsupported currency: {requested}")
        return requested
    return normalize_display(requester.base_currency)


def get_user_account_ids(
    user: User = Depends(get_effective_user),
    db: Session = Depends(get_db),
    account_id: Optional[str] = Query(None),
    include_backtest: bool = Query(False),
) -> list[int]:
    """Account IDs owned by the user. By default backtest accounts are
    excluded so global aggregates (Trades table, analytics, calendar) only
    reflect real trading. Opt-ins reverse the filter:
      - ``account_id=<csv>`` — explicit scope (single or comma-separated).
        When set, returns *all* the user's accounts so the endpoint's own
        ``account_id`` filter can land on any of them, including backtest.
      - ``include_backtest=true`` — keep backtest in the global "all" scope."""
    parsed_ids = _parse_account_ids_csv(account_id)
    q = db.query(Account.id).filter(Account.user_id == user.id)
    if parsed_ids is None and not include_backtest:
        q = q.filter(Account.is_backtest.is_(False))
    return [a.id for a in q.all()]

def _check_account(account_id: int, user: User, db: Session) -> Account:
    account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    return account

_SORT_COLUMNS = {
    "symbol": Trade.symbol,
    "direction": Trade.direction,
    "entry_price": Trade.entry_price,
    "exit_price": Trade.exit_price,
    "lots": Trade.lots,
    # Sort by net P&L so the order matches what the trades table cell renders
    # (net_pnl ?? profit_loss). Sorting by gross would put fee-eaten winners
    # above net losers, contradicting the displayed value.
    "profit_loss": NET_PNL,
    "open_time": Trade.open_time,
    "setup": Trade.setup,
}

# Realised RR: (reward / risk) where direction flips the sign of `reward`.
# NULL when the trade is open, has no SL, or entry == SL — those rows sort to
# the end via nullslast() regardless of direction.
_RR_EXPR = case(
    (Trade.exit_price.is_(None), None),
    (Trade.stop_loss.is_(None), None),
    (Trade.entry_price == Trade.stop_loss, None),
    (
        Trade.direction == "buy",
        (Trade.exit_price - Trade.entry_price) / func.abs(Trade.entry_price - Trade.stop_loss),
    ),
    else_=(Trade.entry_price - Trade.exit_price) / func.abs(Trade.entry_price - Trade.stop_loss),
)

@router.get("/symbols", response_model=List[str])
def get_symbols(
    account_id: Optional[str] = Query(None),
    account_ids: list[int] = Depends(get_user_account_ids),
    db: Session = Depends(get_db),
):
    """Return all distinct symbols, optionally filtered by account scope (CSV)."""
    parsed = _parse_account_ids_csv(account_id)
    owned = set(account_ids)
    if parsed:
        ids = [i for i in parsed if i in owned] or account_ids
    else:
        ids = account_ids
    rows = db.query(Trade.symbol).filter(
        Trade.account_id.in_(ids),
    ).distinct().order_by(Trade.symbol).all()
    return [r[0] for r in rows]


@router.get("/", response_model=PaginatedTrades)
def get_trades(
    account_id: Optional[str] = Query(None),
    symbol: Optional[str] = Query(None),
    setup: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    is_missed: Optional[bool] = Query(None),
    include_cancelled: bool = Query(False),
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
    breakeven_threshold: float = Query(0.0, description="Hide closed trades with |NET_PNL| below this value. 0 = disabled."),
    min_pnl: Optional[float] = Query(None, description="Hide closed trades with NET_PNL below this value."),
    max_pnl: Optional[float] = Query(None, description="Hide closed trades with NET_PNL above this value."),
    currency: Optional[str] = Query(None, max_length=10, description="Display currency the P&L filters and the P&L sort compare in. Default: the requester's base_currency."),
    page: int = Query(1, ge=1, le=100000),
    page_size: int = Query(15, ge=1, le=5000),
    sort_by: str = Query("open_time"),
    sort_dir: str = Query("desc"),
    request: Request = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_effective_user),
    requester: User = Depends(get_current_user),
    user_account_ids: list[int] = Depends(get_user_account_ids),
):
    # Throttle only heavy bulk fetches; normal small-page browsing is unaffected.
    # Key on the REAL requester (not the effective/mentor-viewed user) so a
    # mentor can't exhaust a student's bucket; the shared demo identity is keyed
    # per client IP (rate_limit_key) so visitors stay independent but bounded.
    if page_size > _HEAVY_READ_PAGE_SIZE:
        enforce_rate_limit_key(heavy_read_limiter, rate_limit_key(requester, request))
    breakeven_threshold = max(0.0, breakeven_threshold)
    display_currency = _display_currency(currency, requester)

    # Base filter query (no relations loaded — for count + ID pagination)
    base_q = db.query(Trade).filter(Trade.account_id.in_(user_account_ids))
    parsed_account_ids = _parse_account_ids_csv(account_id)
    if parsed_account_ids:
        base_q = base_q.filter(Trade.account_id.in_(parsed_account_ids))
    if symbol:
        symbols = [s.strip() for s in symbol.split(",") if s.strip()]
        if len(symbols) == 1:
            base_q = base_q.filter(Trade.symbol.ilike(f"%{symbols[0]}%"))
        elif len(symbols) > 1:
            base_q = base_q.filter(Trade.symbol.in_(symbols))
    if setup:
        base_q = base_q.filter(Trade.setup.ilike(f"%{setup}%"))
    if from_date:
        try:
            base_q = base_q.filter(Trade.open_time >= datetime.fromisoformat(from_date))
        except ValueError:
            pass
    if to_date:
        try:
            base_q = base_q.filter(Trade.open_time <= datetime.fromisoformat(to_date + "T23:59:59"))
        except ValueError:
            pass
    if status:
        base_q = base_q.filter(Trade.status == status)
    elif not include_cancelled:
        # Missed trades stay visible in the normal view (subtype of cancelled,
        # but the trader still wants to see them for setup pattern context).
        base_q = base_q.filter((Trade.status != "cancelled") | (Trade.is_missed.is_(True)))

    if is_missed is not None:
        base_q = base_q.filter(Trade.is_missed.is_(is_missed))

    # Snapshot the query before PnL filters so we can count what they hide.
    pre_pnl_filter_q = base_q

    # The P&L filters and the P&L sort compare amounts converted into the
    # display currency, so a list mixing USD and CNY trades filters and orders
    # by real value. Built only when needed — a plain browse skips the FX lookups.
    pnl_filtering = breakeven_threshold > 0 or min_pnl is not None or max_pnl is not None
    pnl_expr = (build_fx_scope(db, user_account_ids, display_currency).pnl
                if pnl_filtering or sort_by == "profit_loss" else NET_PNL)

    if breakeven_threshold > 0:
        base_q = base_q.filter(
            Trade.profit_loss.is_(None) | (func.abs(pnl_expr) >= breakeven_threshold)
        )
    if min_pnl is not None:
        base_q = base_q.filter(
            Trade.profit_loss.is_(None) | (pnl_expr >= min_pnl)
        )
    if max_pnl is not None:
        base_q = base_q.filter(
            Trade.profit_loss.is_(None) | (pnl_expr <= max_pnl)
        )

    pnl_filter_excluded_count = 0
    if pnl_filtering:
        hide_clauses = []
        if breakeven_threshold > 0:
            hide_clauses.append(func.abs(pnl_expr) < breakeven_threshold)
        if min_pnl is not None:
            hide_clauses.append(pnl_expr < min_pnl)
        if max_pnl is not None:
            hide_clauses.append(pnl_expr > max_pnl)
        combined = hide_clauses[0]
        for c in hide_clauses[1:]:
            combined = combined | c
        pnl_filter_excluded_count = pre_pnl_filter_q.filter(
            Trade.profit_loss.isnot(None), combined
        ).count()

    total = base_q.count()

    if sort_by == "r_mfe":
        sort_col = _RR_EXPR
        direction = sort_col.asc() if sort_dir == "asc" else sort_col.desc()
        ordered = base_q.order_by(direction.nullslast(), Trade.id.desc())
    else:
        sort_col = pnl_expr if sort_by == "profit_loss" else _SORT_COLUMNS.get(sort_by, Trade.open_time)
        ordered = base_q.order_by(sort_col.asc() if sort_dir == "asc" else sort_col.desc())

    # Paginate by ID first, then load relations separately (avoids joinedload LIMIT bug)
    ids = [r.id for r in ordered.with_entities(Trade.id).offset((page - 1) * page_size).limit(page_size).all()]

    if not ids:
        return PaginatedTrades(
            items=[], total=total, page=page,
            pages=max(1, math.ceil(total / page_size)),
            pnl_filter_excluded_count=pnl_filter_excluded_count,
        )

    items = (
        db.query(Trade)
        .options(
            joinedload(Trade.account),
            subqueryload(Trade.tags).subqueryload(TradeTag.tag),
            subqueryload(Trade.confluences).subqueryload(TradeConfluence.confluence),
            subqueryload(Trade.images),
        )
        .filter(Trade.id.in_(ids))
        .order_by(sort_col.asc() if sort_dir == "asc" else sort_col.desc())
        .all()
    )

    return PaginatedTrades(
        items=items, total=total, page=page,
        pages=max(1, math.ceil(total / page_size)),
        pnl_filter_excluded_count=pnl_filter_excluded_count,
    )

def _idempotent_match(existing: Trade, data: TradeCreate) -> bool:
    """Is ``existing`` the same write the caller is trying to perform?

    The unique constraint ``(user_id, external_id)`` alone is too loose:
    (1) a user could reuse an ``external_id`` across two of their accounts —
    the existing row would match by external_id but belong to a different
    account, so silently returning it would mislead the caller; (2) on the
    post-rollback recovery path the violation might have been a *different*
    unique field (e.g. ``mt5_ticket``), in which case the row we just
    found by external_id is unrelated to the write that just failed.
    Verifying account + other dedup IDs match keeps the idempotent return
    semantically honest.
    """
    if existing.account_id != data.account_id:
        return False
    if data.mt5_ticket is not None and existing.mt5_ticket != data.mt5_ticket:
        return False
    return True


@router.post("/", response_model=TradeOut, status_code=201)
def create_trade(data: TradeCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    enforce_rate_limit(trade_create_limiter, user.id)
    account = _check_account(data.account_id, user, db)

    # Idempotency by ``(user_id, external_id)``. The backtest engine sends
    # ``external_id="bt-<positionId>"`` so a Cloudflare 504 (write succeeded,
    # response timed out) that triggers a client-side retry doesn't produce a
    # duplicate trade row. Returning the pre-existing row keeps the client's
    # view consistent without surfacing a 409 it can't act on.
    if data.external_id:
        existing = (
            db.query(Trade)
            .filter(Trade.user_id == user.id, Trade.external_id == data.external_id)
            .first()
        )
        if existing:
            if not _idempotent_match(existing, data):
                # Same external_id, different account / mt5_ticket — the
                # caller picked a key that's already in use for a row that
                # is *not* the one they're trying to write. Surface the
                # conflict explicitly so the caller knows to rename, rather
                # than silently giving them the wrong row.
                raise HTTPException(
                    status_code=409,
                    detail=f"external_id {data.external_id!r} already in use for a different trade",
                )
            _log.info(
                "trade idempotent return: user=%s external_id=%s trade_id=%s",
                user.id, data.external_id, existing.id,
            )
            return existing

    # Only enforce the trade-count cap once we know we're inserting a NEW
    # row — idempotent retries above must remain free-of-charge or a free
    # user near the cap would be unable to recover from Cloudflare 504s.
    enforce_trade_limit(db, user.id, adding=1)

    if data.notes:
        enforce_text_budget(db, user.id, 0, len(data.notes.encode("utf-8")))

    tag_ids = data.tag_ids or []
    confluence_ids = data.confluence_ids or []
    trade_data = data.model_dump(exclude={"tag_ids", "confluence_ids"})
    trade_data["session"] = _calc_session(trade_data.get("open_time"), account.timezone)
    trade = Trade(**trade_data, user_id=user.id)
    db.add(trade)
    try:
        db.flush()
    except IntegrityError:
        # Race: two concurrent POSTs with the same external_id both passed the
        # SELECT above, both INSERTed. The DB's unique constraint catches the
        # second one; recover by returning the row the winner wrote — but
        # only if the existing row genuinely matches this write (see
        # ``_idempotent_match``). If we find a row by external_id whose
        # account / mt5_ticket disagree, the constraint that actually fired
        # was a *different* unique field, and returning that row would be a
        # lie — surface a 409 instead.
        db.rollback()
        if data.external_id:
            existing = (
                db.query(Trade)
                .filter(Trade.user_id == user.id, Trade.external_id == data.external_id)
                .first()
            )
            if existing:
                if _idempotent_match(existing, data):
                    _log.warning(
                        "trade idempotent recovery from IntegrityError: user=%s external_id=%s trade_id=%s",
                        user.id, data.external_id, existing.id,
                    )
                    return existing
                raise HTTPException(
                    status_code=409,
                    detail=f"external_id {data.external_id!r} already in use for a different trade",
                )
        raise

    for tag_id in tag_ids:
        tag = db.query(Tag).filter(Tag.id == tag_id, Tag.user_id == user.id).first()
        if tag:
            db.add(TradeTag(trade_id=trade.id, tag_id=tag_id))
    for conf_id in confluence_ids:
        conf = db.query(Confluence).filter(Confluence.id == conf_id, Confluence.user_id == user.id).first()
        if conf:
            db.add(TradeConfluence(trade_id=trade.id, confluence_id=conf_id))

    db.commit()
    db.refresh(trade)
    return trade

def _time_series_aggregates(db, pnl_filter, scope_account_ids, fx: FxScope):
    """All per-trade, TZ-aware time-series aggregates computed in a single pass:
    equity curve, daily P&L, today/week, time-of-day scatter, by_hour/by_day,
    day×hour heatmap, duration scatter, Monte-Carlo P&Ls, drawdown and streaks.
    Each trade is bucketed in its own account's timezone. Extracted verbatim from
    get_analytics; returns a dict the orchestrator unpacks into AnalyticsSummary.

    ``scope_account_ids`` is the exact account set the trades come from (the
    ``user_account_ids`` dependency, narrowed by an explicit ``account_id``
    filter). The drawdown base is read from that same set — summing deposits
    over every account of the user put backtest/inactive capital into the
    denominator while their trades stayed out of the numerator.

    Money is converted into ``fx.currency`` as it is read: each row by
    ``fx.row_factor`` (its own currency, else its account's), each deposit by
    ``fx.account_factor``."""
    from ..models import Account as AccModel
    light_rows = db.query(
        Trade.account_id, Trade.currency, Trade.close_time, Trade.open_time, Trade.profit_loss,
        Trade.commission, Trade.swap,
        Trade.entry_price, Trade.stop_loss, Trade.exit_price, Trade.direction,
        AccModel.timezone.label("acct_tz"),
    ).join(AccModel, AccModel.id == Trade.account_id) \
     .filter(*pnl_filter, Trade.close_time.isnot(None)) \
     .order_by(Trade.close_time.asc()).all()

    # Deposit per in-scope account. The drawdown base is time-varying: an
    # account's capital enters the curve at that account's first closed trade,
    # not at the first trade of the whole scope — a 200k account funded in
    # September must not dilute January's drawdown five-fold. A deposit is not
    # a recovery either: it shifts the high-water mark by the same amount
    # instead of being counted as profit.
    acct_capital: dict[int, float] = {}
    if scope_account_ids:
        acct_capital = {
            aid: float(bal or 0) * fx.account_factor(aid)
            for aid, bal in db.query(AccModel.id, AccModel.initial_balance)
                              .filter(AccModel.id.in_(scope_account_ids)).all()
        }
    initial_balance = sum(acct_capital.values())

    equity_curve = []
    equity = 0.0
    capital = 0.0      # deposits of the accounts that have entered the curve so far
    peak = 0.0
    eq_abs = 0.0
    entered: set[int] = set()
    max_dd = 0.0
    dd_series = []
    r_values = []
    cur_streak = 0
    cur_type = None
    max_win_streak = 0
    max_loss_streak = 0

    # Per-day {pnl, count, wins}: pnl powers the daily chart; count/wins let the
    # frontend show win-rate and trade-count per day/week/month (summed client-side).
    daily_pnl_map: dict[str, dict] = {}
    time_perf_data = []
    today_pnl = 0.0
    today_count = 0
    week_pnl = 0.0
    week_count = 0
    # Server-computed aggregates that used to be re-derived on the client
    # from raw trades: Monte Carlo input, day×hour heatmap, duration scatter.
    # Populated in the same single pass as everything else.
    closed_pnls: list[float] = []
    heatmap_map: dict[tuple[int, int], dict] = {}
    duration_perf_data: list[dict] = []
    # by_hour / by_day buckets are populated in the same loop, replacing the
    # SQL aggregates that used to compute them without TZ-awareness.
    by_hour_map: dict[int, dict] = {}
    by_day_map: dict[int, dict] = {}
    # today/week_start are per-account-TZ; cache the pair by tz name so we
    # don't recompute datetime.now(tz) for every trade.
    _today_cache: dict[str, tuple[date_type, date_type]] = {}
    def _today_week(tz_name: str) -> tuple[date_type, date_type]:
        cached = _today_cache.get(tz_name)
        if cached is not None:
            return cached
        td = datetime.now(_tz(tz_name)).date()
        ws = td - timedelta(days=td.weekday())
        _today_cache[tz_name] = (td, ws)
        return td, ws

    for r in light_rows:
        pl = ((float(r.profit_loss) + float(r.commission or 0) + float(r.swap or 0))
              * fx.row_factor(r.currency, r.account_id))
        if r.account_id not in entered:
            entered.add(r.account_id)
            cap = acct_capital.get(r.account_id, 0.0)
            capital += cap
            eq_abs += cap
            peak += cap
        equity += pl
        eq_abs += pl
        tz_name = r.acct_tz or "UTC"
        tz = _tz(tz_name)
        # Convert UTC-stored timestamps to account-local wall-clock for all
        # downstream bucketing (date, hour, weekday). SQLite strips tzinfo on
        # DateTime(timezone=True), so values come back naive — re-attach UTC
        # before astimezone(), otherwise Python treats the naive value as local
        # and the conversion is wrong by the server's UTC offset.
        def _to_tz(dt):
            if dt is None:
                return None
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(tz)
        ct = _to_tz(r.close_time)
        ot = _to_tz(r.open_time)
        # ISO so the frontend can format ticks and tooltips with year info.
        # `DD.MM` alone caused chart ambiguity once data spanned >1 year.
        date_str = ct.strftime("%Y-%m-%d") if ct else ""
        date_key = ct.strftime("%m/%d/%y") if ct else ""

        equity_curve.append({"date": date_str, "equity": round(equity, 2)})

        # Daily P&L aggregation (+ trade count and win count for the chart's
        # win-rate / count metrics). A win is net pl > 0.
        db_day = daily_pnl_map.get(date_key)
        if db_day is None:
            daily_pnl_map[date_key] = {"pnl": round(pl, 2), "count": 1, "wins": 1 if pl > 0 else 0, "rr_sum": 0.0, "rr_count": 0}
        else:
            db_day["pnl"] = round(db_day["pnl"] + pl, 2)
            db_day["count"] += 1
            db_day["wins"] += 1 if pl > 0 else 0

        # Today / this week (per-TZ)
        if ct:
            cd = ct.date()
            today_local, week_start_local = _today_week(tz_name)
            if cd == today_local:
                today_pnl += pl
                today_count += 1
            if cd >= week_start_local:
                week_pnl += pl
                week_count += 1

        # Time performance scatter (hour:min → pnl), heatmap, by_hour, by_day
        if ot:
            time_perf_data.append({"time": ot.hour * 60 + ot.minute, "pnl": round(pl, 2), "win": pl >= 0})
            # Day×hour heatmap. Convert Python's weekday (Mon=0..Sun=6) to the
            # JS/Postgres-dow convention (Sun=0..Sat=6) so the day index lines
            # up with `time_stats.by_day` and frontend `date.getDay()`.
            day_idx = (ot.weekday() + 1) % 7
            key = (day_idx, ot.hour)
            cell = heatmap_map.get(key)
            if cell is None:
                heatmap_map[key] = {"day": day_idx, "hour": ot.hour, "pnl": round(pl, 2), "count": 1}
            else:
                cell["pnl"] = round(cell["pnl"] + pl, 2)
                cell["count"] += 1

            # by_hour bucket
            hslot = by_hour_map.get(ot.hour)
            if hslot is None:
                hslot = {"trades": 0, "wins": 0, "pnl": 0.0}
                by_hour_map[ot.hour] = hslot
            hslot["trades"] += 1
            if pl > 0:
                hslot["wins"] += 1
            hslot["pnl"] += pl

            # by_day bucket
            dslot = by_day_map.get(day_idx)
            if dslot is None:
                dslot = {"trades": 0, "wins": 0, "pnl": 0.0}
                by_day_map[day_idx] = dslot
            dslot["trades"] += 1
            if pl > 0:
                dslot["wins"] += 1
            dslot["pnl"] += pl

            # Duration-vs-pnl scatter (minutes between open and close)
            if ct:
                duration_min = max(1, int((ct - ot).total_seconds() // 60))
                duration_perf_data.append({
                    "duration": duration_min,
                    "pnl": round(pl, 2),
                    "win": pl >= 0,
                })

        # Monte Carlo input — array of P&Ls in order
        closed_pnls.append(round(pl, 2))

        # Drawdown — % of the capital deployed so far. With no deposit on any
        # entered account there is nothing to divide by: report 0 rather than
        # a % of the cumulative-P&L peak (which turned a 50 USD dip after a
        # 100 USD win into "50% drawdown").
        if eq_abs > peak:
            peak = eq_abs
        dd = ((peak - eq_abs) / peak * 100) if capital > 0 and peak > 0 else 0
        if dd > max_dd:
            max_dd = dd
        dd_series.append({"date": date_str, "dd": round(dd, 2)})

        # R-multiple (realized). Trades without a stop-loss/exit have no RR and
        # are skipped — both from the global avg and from the per-day RR tally
        # (rr_sum/rr_count) that powers the chart's "RR" metric.
        if r.stop_loss and r.exit_price and r.entry_price:
            risk = abs(float(r.entry_price) - float(r.stop_loss))
            if risk > 0:
                direction = str(r.direction).replace("TradeDirection.", "")
                reward = (float(r.exit_price) - float(r.entry_price)) if direction == "buy" else (float(r.entry_price) - float(r.exit_price))
                rv = reward / risk
                r_values.append(rv)
                day_entry = daily_pnl_map.get(date_key)
                if day_entry is not None:
                    day_entry["rr_sum"] += rv
                    day_entry["rr_count"] += 1

        # Streaks
        is_win = pl > 0
        if cur_type is None or is_win != cur_type:
            cur_type = is_win
            cur_streak = 1
        else:
            cur_streak += 1
        if is_win and cur_streak > max_win_streak:
            max_win_streak = cur_streak
        if not is_win and cur_streak > max_loss_streak:
            max_loss_streak = cur_streak

    daily_pnl = [{"date": k, "pnl": v["pnl"], "count": v["count"], "wins": v["wins"], "rr_sum": round(v["rr_sum"], 4), "rr_count": v["rr_count"]} for k, v in daily_pnl_map.items()]

    # Emit by_hour / by_day from the TZ-aware accumulators built during the loop.
    by_hour = [
        {
            "hour": f"{h}:00",
            "win_rate": round(slot["wins"] / slot["trades"] * 100, 1),
            "trades": slot["trades"],
            "pnl": round(slot["pnl"], 2),
        }
        for h, slot in sorted(by_hour_map.items())
        if slot["trades"] > 0
    ]
    _day_names = ["Вс", "Пн", "Вт", "Ср", "Чт", "Пт", "Сб"]
    by_day = [
        {
            "day": _day_names[d],
            "day_idx": d,
            "win_rate": round(slot["wins"] / slot["trades"] * 100, 1),
            "trades": slot["trades"],
            "pnl": round(slot["pnl"], 2),
        }
        for d, slot in sorted(by_day_map.items())
    ]

    # Downsample heavy per-trade series before sending over the wire. Full
    # precision is used above for aggregates (max_dd, streaks, r_values);
    # what leaves the server is purely for chart rendering. 1000 points is
    # well above display resolution on any screen.
    MAX_SERIES_POINTS = 1000
    equity_curve = _downsample(equity_curve, MAX_SERIES_POINTS)
    dd_series = _downsample(dd_series, MAX_SERIES_POINTS)
    time_perf_data = _downsample(time_perf_data, MAX_SERIES_POINTS)
    duration_perf_data = _downsample(duration_perf_data, MAX_SERIES_POINTS)
    # Monte Carlo samples with replacement, so a random 500-point window
    # preserves the input distribution without growing the response.
    closed_pnls_out = _downsample(closed_pnls, 500)
    pnl_heatmap = list(heatmap_map.values())

    # Current streak (from last trade backwards) — uses net pnl for win/loss
    def _net(r):
        return float(r.profit_loss) + float(r.commission or 0) + float(r.swap or 0)

    current_streak = 0
    if light_rows:
        last_win = _net(light_rows[-1]) > 0
        for r in reversed(light_rows):
            if (_net(r) > 0) == last_win:
                current_streak += 1
            else:
                break
        is_current_win = last_win
    else:
        is_current_win = True

    avg_r = round(sum(r_values) / len(r_values), 2) if r_values else None

    # R-distribution buckets
    r_buckets = {"<-2R": 0, "-2R~-1R": 0, "-1R~0": 0, "0~1R": 0, "1R~2R": 0, ">2R": 0}
    for rv in r_values:
        if rv < -2: r_buckets["<-2R"] += 1
        elif rv < -1: r_buckets["-2R~-1R"] += 1
        elif rv < 0: r_buckets["-1R~0"] += 1
        elif rv < 1: r_buckets["0~1R"] += 1
        elif rv < 2: r_buckets["1R~2R"] += 1
        else: r_buckets[">2R"] += 1
    r_distribution = [{"label": k, "count": v} for k, v in r_buckets.items()]

    streaks = {
        "max_win_streak": max_win_streak,
        "max_loss_streak": max_loss_streak,
        "current_streak": current_streak,
        "is_current_win": is_current_win,
        "max_drawdown_pct": round(max_dd, 2),
        "avg_r": avg_r,
        "drawdown_series": dd_series,
        "r_distribution": r_distribution,
    } if light_rows else None

    return {
        "equity_curve": equity_curve,
        "daily_pnl": daily_pnl,
        "today_stats": {"pnl": round(today_pnl, 2), "count": today_count},
        "week_stats": {"pnl": round(week_pnl, 2), "count": week_count},
        "time_perf": time_perf_data,
        "by_hour": by_hour,
        "by_day": by_day,
        "pnl_heatmap": pnl_heatmap,
        "duration_perf": duration_perf_data,
        "closed_pnls": closed_pnls_out,
        "streaks": streaks,
        "initial_balance": initial_balance,
    }


def _missed_stats(db, acct_filter, cancel_count):
    """Missed-trade analytics over the acct_filter scope: the trader categorises
    missed limit orders into 6 outcomes (a–f) plus optional distance / entry-zone
    tags. Computed once here so the frontend reads it without extra round-trips.
    Extracted verbatim from get_analytics."""
    # Only the columns the loop reads — not full Trade ORM rows (notes, every
    # column) plus an unused account join, materialized per missed trade on every
    # /analytics call.
    missed_rows = db.query(
        Trade.id,
        Trade.missed_outcome,
        Trade.missed_distance,
        Trade.missed_entry_zone,
        Trade.setup,
    ).filter(
        *acct_filter,
        Trade.is_missed.is_(True),
    ).all()
    missed_total = len(missed_rows)
    # Confluence names per missed trade in one join query (the loop groups each
    # trade into every confluence it touches), mirroring _trade_grades' pattern.
    missed_ids = [r.id for r in missed_rows]
    conf_by_trade: dict[int, list[str]] = {}
    if missed_ids:
        for trade_id, name in db.query(
            TradeConfluence.trade_id, Confluence.name
        ).join(
            Confluence, Confluence.id == TradeConfluence.confluence_id
        ).filter(
            TradeConfluence.trade_id.in_(missed_ids),
        ).all():
            if name:
                conf_by_trade.setdefault(trade_id, []).append(name)
    # PROFIT outcomes (would have hit TP if limit kept): d, e, f
    # SL outcomes (limit would have filled and hit SL): b, c
    # STALLED outcome (price ran past TP without filling): a
    PROFIT_OUTCOMES = {"d", "e", "f"}
    SL_OUTCOMES = {"b", "c"}
    STALLED_OUTCOMES = {"a"}
    # Initial reaction grouping the trader uses to read price action live:
    #   small reaction → c, d, f
    #   to-TP reaction → b, e
    #   large reaction → a
    INITIAL_SMALL = {"c", "d", "f"}
    INITIAL_TO_TP = {"b", "e"}
    INITIAL_LARGE = {"a"}

    by_outcome: dict[str, int] = {k: 0 for k in ["a", "b", "c", "d", "e", "f"]}
    unspecified_outcome = 0
    setup_buckets: dict[str, dict] = {}
    initial_buckets = {
        "small": {"worked": 0, "lost": 0, "stalled": 0},
        "to_tp": {"worked": 0, "lost": 0, "stalled": 0},
        "large": {"worked": 0, "lost": 0, "stalled": 0},
    }
    by_distance: dict[str, dict[str, int]] = {
        d: {k: 0 for k in ["worked", "lost", "stalled", "unspecified"]}
        for d in ["close", "normal", "far", "unspecified"]
    }
    by_entry_zone: dict[str, dict[str, int]] = {
        z: {k: 0 for k in ["worked", "lost", "stalled", "unspecified"]}
        for z in ["early", "mid", "end", "unspecified"]
    }

    for tr in missed_rows:
        oc = tr.missed_outcome
        if oc in by_outcome:
            by_outcome[oc] += 1
        else:
            unspecified_outcome += 1

        if oc in PROFIT_OUTCOMES:
            outcome_class = "worked"
        elif oc in SL_OUTCOMES:
            outcome_class = "lost"
        elif oc in STALLED_OUTCOMES:
            outcome_class = "stalled"
        else:
            outcome_class = "unspecified"

        # Per-setup. The trader's "setup" mental model lives in confluences
        # (multi-select), not the legacy `setup` string column. A trade with
        # multiple confluences contributes to each one's bucket independently
        # — that's the desired behaviour for setup analysis (a trade is part
        # of every confluence pattern it touches).
        conf_names = list(conf_by_trade.get(tr.id, []))
        if not conf_names:
            fallback = (tr.setup or "").strip() or "—"
            conf_names = [fallback]
        for setup_key in conf_names:
            bucket = setup_buckets.setdefault(setup_key, {
                "setup": setup_key,
                "total": 0, "worked": 0, "lost": 0, "stalled": 0, "unspecified": 0,
            })
            bucket["total"] += 1
            bucket[outcome_class] += 1

        # Initial reaction grouping (only meaningful when outcome is set)
        if oc in INITIAL_SMALL:
            initial_buckets["small"][outcome_class] += 1
        elif oc in INITIAL_TO_TP:
            initial_buckets["to_tp"][outcome_class] += 1
        elif oc in INITIAL_LARGE:
            initial_buckets["large"][outcome_class] += 1

        # Distance × outcome (Phase 2 surface, computed up-front)
        d_key = tr.missed_distance or "unspecified"
        if d_key not in by_distance:
            d_key = "unspecified"
        by_distance[d_key][outcome_class] += 1

        # Entry zone × outcome
        z_key = tr.missed_entry_zone or "unspecified"
        if z_key not in by_entry_zone:
            z_key = "unspecified"
        by_entry_zone[z_key][outcome_class] += 1

    # Setup table sorted by absolute count desc — biggest pockets first.
    by_setup = sorted(setup_buckets.values(), key=lambda x: x["total"], reverse=True)

    summary_counts = {
        "stalled": sum(by_outcome[k] for k in STALLED_OUTCOMES),
        "worked":  sum(by_outcome[k] for k in PROFIT_OUTCOMES),
        "lost":    sum(by_outcome[k] for k in SL_OUTCOMES),
        "unspecified": unspecified_outcome,
    }

    return {
        "total_missed": missed_total,
        "total_cancelled": cancel_count,
        "summary": summary_counts,
        "by_outcome": by_outcome,
        "by_setup": by_setup,
        "by_initial_reaction": initial_buckets,
        "by_distance": by_distance,
        "by_entry_zone": by_entry_zone,
    }


def _discipline_stats(db, pnl_filter, pnl_expr):
    """Discipline breakdowns over the shared pnl_filter scope: by rule
    compliance (followed vs broken), by emotion, by entry quality, by session.
    Each is an independent SQL group-by; extracted from get_analytics for
    readability — behavior is identical to the inline version."""
    from ..models import Rule as RuleModel, TradeRuleCheck as TRC

    # 8a. By rule compliance
    rule_rows = db.query(
        RuleModel.id, RuleModel.name, RuleModel.color,
        TRC.followed,
        func.count().label("total"),
        func.count(case((pnl_expr > 0, 1))).label("wins"),
        func.sum(pnl_expr).label("pnl"),
        func.avg(pnl_expr).label("avg_pnl"),
    ).select_from(Trade).join(TRC, Trade.id == TRC.trade_id).join(RuleModel, TRC.rule_id == RuleModel.id).filter(
        *pnl_filter
    ).group_by(RuleModel.id, RuleModel.name, RuleModel.color, TRC.followed).all()

    rules_map: dict = {}
    for r in rule_rows:
        key = r.id
        if key not in rules_map:
            rules_map[key] = {"rule_id": r.id, "rule_name": r.name, "rule_color": r.color,
                              "followed": {"count": 0, "wins": 0, "pnl": 0, "avg_pnl": 0},
                              "broken": {"count": 0, "wins": 0, "pnl": 0, "avg_pnl": 0}}
        side = "followed" if r.followed else "broken"
        rules_map[key][side] = {
            "count": r.total,
            "wins": r.wins or 0,
            "win_rate": round((r.wins or 0) / r.total * 100, 1) if r.total else 0,
            "pnl": round(float(r.pnl or 0), 2),
            "avg_pnl": round(float(r.avg_pnl or 0), 2),
        }
    by_rule = list(rules_map.values())

    # 8c. By emotion
    emo_rows = db.query(
        Trade.emotion,
        func.count().label("total"),
        func.count(case((pnl_expr > 0, 1))).label("wins"),
        func.sum(pnl_expr).label("pnl"),
        func.avg(pnl_expr).label("avg_pnl"),
    ).filter(*pnl_filter, Trade.emotion.isnot(None), Trade.emotion != "").group_by(Trade.emotion).all()

    by_emotion = sorted([{
        "emotion": r.emotion,
        "count": r.total,
        "wins": r.wins or 0,
        "win_rate": round((r.wins or 0) / r.total * 100, 1) if r.total else 0,
        "total_pnl": round(float(r.pnl or 0), 2),
        "avg_pnl": round(float(r.avg_pnl or 0), 2),
    } for r in emo_rows], key=lambda x: x["total_pnl"], reverse=True)

    # 8d. By entry quality
    eq_rows = db.query(
        Trade.entry_quality,
        func.count().label("total"),
        func.count(case((pnl_expr > 0, 1))).label("wins"),
        func.sum(pnl_expr).label("pnl"),
        func.avg(pnl_expr).label("avg_pnl"),
    ).filter(*pnl_filter, Trade.entry_quality.isnot(None), Trade.entry_quality != "").group_by(Trade.entry_quality).all()

    eq_order = {"exact": 0, "ok": 1, "early": 2, "late": 3}
    by_entry_quality = sorted([{
        "quality": r.entry_quality,
        "count": r.total,
        "wins": r.wins or 0,
        "win_rate": round((r.wins or 0) / r.total * 100, 1) if r.total else 0,
        "total_pnl": round(float(r.pnl or 0), 2),
        "avg_pnl": round(float(r.avg_pnl or 0), 2),
    } for r in eq_rows], key=lambda x: eq_order.get(x["quality"], 99))

    # 8e. By session
    sess_rows = db.query(
        Trade.session,
        func.count().label("total"),
        func.count(case((pnl_expr > 0, 1))).label("wins"),
        func.sum(pnl_expr).label("pnl"),
        func.avg(pnl_expr).label("avg_pnl"),
    ).filter(*pnl_filter, Trade.session.isnot(None), Trade.session != "").group_by(Trade.session).all()

    by_session = sorted([{
        "session": r.session,
        "count": r.total,
        "wins": r.wins or 0,
        "win_rate": round((r.wins or 0) / r.total * 100, 1) if r.total else 0,
        "total_pnl": round(float(r.pnl or 0), 2),
        "avg_pnl": round(float(r.avg_pnl or 0), 2),
    } for r in sess_rows], key=lambda x: x["total_pnl"], reverse=True)

    return {
        "by_rule": by_rule,
        "by_emotion": by_emotion,
        "by_entry_quality": by_entry_quality,
        "by_session": by_session,
    }


def _trade_grades(db, pnl_filter, pnl_expr):
    """Auto-grade trade setups (individual confluences AND their sub-combos) over
    the shared pnl_filter scope. Returns the grade rows sorted for display.
    Extracted verbatim from get_analytics — see the inline comments for the A+
    composite-rank rationale."""
    from ..models import Confluence as ConfModel, TradeConfluence as TC
    from collections import defaultdict
    from itertools import combinations

    tc_rows = (
        db.query(TC.trade_id, ConfModel.name, pnl_expr.label("net_pnl"))
        .select_from(Trade)
        .join(TC, Trade.id == TC.trade_id)
        .join(ConfModel, TC.confluence_id == ConfModel.id)
        .filter(*pnl_filter)
        .all()
    )

    trade_confs: dict[int, list[str]] = defaultdict(list)
    trade_pnl_map: dict[int, float] = {}
    for tc in tc_rows:
        trade_confs[tc.trade_id].append(tc.name)
        trade_pnl_map[tc.trade_id] = float(tc.net_pnl)

    # Group trades by individual setups AND all sub-combos
    setup_trades: dict[str, list[float]] = defaultdict(list)
    for tid, pnl in trade_pnl_map.items():
        names = trade_confs.get(tid)
        if not names:
            continue
        sorted_names = sorted(set(names))
        # Add to each individual setup (every distinct confluence still counts
        # toward its own single-setup stats — only the combo enumeration below
        # is clamped).
        for name in sorted_names:
            setup_trades[name].append(pnl)
        # Clamp before the O(2^N) sub-combo enumeration so a trade carrying many
        # confluences can't blow up CPU/memory (see _MAX_COMBO_CONFLUENCES).
        if len(sorted_names) > _MAX_COMBO_CONFLUENCES:
            sorted_names = sorted_names[:_MAX_COMBO_CONFLUENCES]
        # Add to all pair+ sub-combos (pairs, triples, etc.)
        for r in range(2, len(sorted_names) + 1):
            for combo in combinations(sorted_names, r):
                combo_key = " + ".join(combo)
                setup_trades[combo_key].append(pnl)

    # Calculate stats (min 3 trades to qualify)
    combo_stats_raw = []
    for key, pnls in setup_trades.items():
        if len(pnls) < 3:
            continue
        w = sum(1 for p in pnls if p > 0)
        l = sum(1 for p in pnls if p < 0)
        combo_gp = sum(p for p in pnls if p > 0)
        combo_gl = sum(abs(p) for p in pnls if p < 0)
        combo_pf = round(combo_gp / combo_gl, 2) if combo_gl > 0 else 99.0
        combo_stats_raw.append({
            "combo": key,
            "count": len(pnls),
            "wins": w,
            "losses": l,
            "win_rate": round(w / len(pnls) * 100, 1),
            "total_pnl": round(sum(pnls), 2),
            "avg_pnl": round(sum(pnls) / len(pnls), 2),
            "profit_factor": combo_pf,
            "grade": "",
        })

    # Grade thresholds (PF-based, absolute meaning):
    #   A+ — single best setup, must have >= A_PLUS_MIN_TRADES and PF >= 1.5
    #   A  — any other setup with PF >= 1.5
    #   B  — PF 1.0–1.5
    #   C  — PF < 1.0
    #
    # Why A+ has a higher trade minimum than A/B/C: A+ is the "your most proven
    # setup" callout. Picking it off 3 trades with no losses (PF caps at 99)
    # crowns a fluke. Other grades are descriptive buckets, not winner-takes-
    # all, so the noise tolerance is higher there.
    #
    # Composite score blends ordinal ranks of total_pnl and profit_factor
    # (60/40). It's used for two things:
    #   1. Picking A+ from PF-qualifying candidates — pure PF saturates at 99
    #      the moment a setup has no losses, so a 3-fluke and a 50-trade proven
    #      setup are indistinguishable by PF alone. PnL breaks the tie.
    #   2. Ordering rows within each grade band in the display — surfaces the
    #      setups that actually drove your account, not just the cleanest
    #      ratios. Grade letters stay PF-based so the cutoffs keep their
    #      industry-standard absolute meaning.
    A_PLUS_MIN_TRADES = 5
    A_PLUS_PF_CUTOFF = 1.5
    PNL_WEIGHT = 0.6
    PF_WEIGHT = 0.4

    # Ranks computed once over the full set; reused for A+ selection and the
    # final display sort. Ties broken by combo name (alphabetical) so the same
    # data produces the same A+ winner regardless of DB query plan — without
    # this, the tc_rows query order (no ORDER BY) seeded the stable-sort
    # tiebreak and identical data could pick different winners on
    # SQLite vs Postgres.
    pnl_sorted = sorted(combo_stats_raw, key=lambda x: (-x["total_pnl"], x["combo"]))
    pf_sorted = sorted(combo_stats_raw, key=lambda x: (-x["profit_factor"], x["combo"]))
    pnl_rank = {id(cs): i for i, cs in enumerate(pnl_sorted)}
    pf_rank = {id(cs): i for i, cs in enumerate(pf_sorted)}

    def _composite(cs: dict) -> float:
        return PNL_WEIGHT * pnl_rank[id(cs)] + PF_WEIGHT * pf_rank[id(cs)]

    a_plus_candidates = [
        cs for cs in combo_stats_raw
        if cs["count"] >= A_PLUS_MIN_TRADES and cs["profit_factor"] >= A_PLUS_PF_CUTOFF
    ]
    a_plus = min(a_plus_candidates, key=_composite) if a_plus_candidates else None

    for cs in combo_stats_raw:
        if cs is a_plus:
            cs["grade"] = "A+"
        elif cs["profit_factor"] >= A_PLUS_PF_CUTOFF:
            cs["grade"] = "A"
        elif cs["profit_factor"] >= 1.0:
            cs["grade"] = "B"
        else:
            cs["grade"] = "C"

    # Display: grade letter first (A+ → A → B → C), composite score within
    # each band so high-PnL setups float to the top of their group. Combo
    # name as final tiebreak for the same determinism reasons as the rank
    # sorts above.
    _GRADE_ORDER = {"A+": 0, "A": 1, "B": 2, "C": 3}
    combo_stats_raw.sort(key=lambda cs: (_GRADE_ORDER.get(cs["grade"], 99), _composite(cs), cs["combo"]))
    return combo_stats_raw


def _empty_analytics(pnl_filter_excluded_count, currency):
    """The zero-trade AnalyticsSummary returned when the filtered set is empty."""
    return AnalyticsSummary(
        total_trades=0, winning_trades=0, losing_trades=0,
        win_rate=0, total_profit_loss=0, avg_profit=0, avg_loss=0,
        profit_factor=0, best_trade=0, worst_trade=0, avg_rr=None,
        long_short={"long_win_rate": None, "short_win_rate": None, "long_pnl": None, "short_pnl": None},
        cancel_stats={"cancel_pct": None, "avg_daily_cancel_pct": None},
        equity_curve=[], by_symbol=[], confluence_stats=[],
        streaks=None, time_stats={"by_hour": [], "by_day": []},
        discipline=None,
        missed_stats={
            "total_missed": 0, "total_cancelled": 0,
            "summary": {"stalled": 0, "worked": 0, "lost": 0, "unspecified": 0},
            "by_outcome": {k: 0 for k in ["a", "b", "c", "d", "e", "f"]},
            "by_setup": [],
            "by_initial_reaction": {
                "small": {"worked": 0, "lost": 0, "stalled": 0},
                "to_tp": {"worked": 0, "lost": 0, "stalled": 0},
                "large": {"worked": 0, "lost": 0, "stalled": 0},
            },
            "by_distance": {},
            "by_entry_zone": {},
        },
        pnl_filter_excluded_count=pnl_filter_excluded_count,
        currency=currency,
    )


def _core_stats(db, pnl_filter, pnl_expr):
    """Headline aggregates over the shared pnl_filter scope: count/wins/losses,
    total & average P&L, profit factor, best/worst, average RR. Returns a dict;
    a ``total`` of 0 signals an empty result set to the caller."""
    row = db.query(
        func.count().label("total"),
        func.count(case((pnl_expr > 0, 1))).label("wins"),
        func.count(case((pnl_expr < 0, 1))).label("losses"),
        func.sum(pnl_expr).label("total_pnl"),
        # Sum of winners' net P&L and abs(sum of losers'). Named winners_sum /
        # losers_sum because the values are net of fees — the conventional
        # "gross profit / gross loss" labels would mislead.
        func.sum(case((pnl_expr > 0, pnl_expr), else_=0)).label("winners_sum"),
        func.sum(case((pnl_expr < 0, -pnl_expr), else_=0)).label("losers_sum"),
        func.max(pnl_expr).label("best"),
        func.min(pnl_expr).label("worst"),
        func.avg(case((pnl_expr > 0, pnl_expr))).label("avg_profit"),
        func.avg(case((pnl_expr < 0, pnl_expr))).label("avg_loss"),
    ).filter(*pnl_filter).one()

    total = row.total or 0
    if total == 0:
        return {"total": 0}

    wins = row.wins or 0
    winners_sum = float(row.winners_sum or 0)
    losers_sum = float(row.losers_sum or 0)
    # No gross loss but real gross profit → infinitely good; report the 99.0
    # sentinel used by the combo path instead of 0 (the worst value).
    pf = round(winners_sum / losers_sum, 2) if losers_sum > 0 else (99.0 if winners_sum > 0 else 0)

    rr_avg_q = db.query(
        func.avg(func.abs(Trade.take_profit - Trade.entry_price) / func.nullif(func.abs(Trade.entry_price - Trade.stop_loss), 0))
    ).filter(*pnl_filter, Trade.stop_loss.isnot(None), Trade.take_profit.isnot(None)).scalar()

    return {
        "total": total,
        "wins": wins,
        "losses_c": row.losses or 0,
        "total_pnl": round(float(row.total_pnl or 0), 2),
        "win_rate": round(wins / total * 100, 2),
        "pf": pf,
        "avg_profit": round(float(row.avg_profit or 0), 2),
        "avg_loss": round(float(row.avg_loss or 0), 2),
        "best": float(row.best or 0),
        "worst": float(row.worst or 0),
        "avg_rr": round(float(rr_avg_q), 2) if rr_avg_q else None,
    }


def _long_short_stats(db, pnl_filter, pnl_expr):
    """Win-rate and P&L split by direction (long vs short)."""
    ls_rows = db.query(
        Trade.direction,
        func.count().label("total"),
        func.count(case((pnl_expr > 0, 1))).label("wins"),
        func.sum(pnl_expr).label("pnl"),
    ).filter(*pnl_filter).group_by(Trade.direction).all()

    ls = {"long_win_rate": None, "short_win_rate": None, "long_pnl": None, "short_pnl": None}
    for r in ls_rows:
        d = str(r.direction).replace("TradeDirection.", "")
        if d == "buy":
            ls["long_win_rate"] = round((r.wins or 0) / r.total * 100, 1) if r.total else None
            ls["long_pnl"] = round(float(r.pnl or 0), 2)
        elif d == "sell":
            ls["short_win_rate"] = round((r.wins or 0) / r.total * 100, 1) if r.total else None
            ls["short_pnl"] = round(float(r.pnl or 0), 2)
    return ls


def _cancel_stats(db, acct_filter):
    """Returns (cancel_pct, cancel_count) over the acct_filter scope. cancel_count
    is also fed to _missed_stats as total_cancelled."""
    cancel_row = db.query(
        func.count().label("total"),
        func.count(case((Trade.status == "cancelled", 1))).label("cancelled"),
    ).filter(*acct_filter).one()
    cancel_total = cancel_row.total or 0
    cancel_count = cancel_row.cancelled or 0
    cancel_pct = round(cancel_count / cancel_total * 100, 1) if cancel_total > 0 else None
    return cancel_pct, cancel_count


def _avg_daily_cancel_pct(db, acct_filter):
    """Average of each calendar day's cancelled-order percentage."""
    day_expr = func.date(Trade.open_time)
    daily_sub = db.query(
        day_expr.label("day"),
        (func.count(case((Trade.status == "cancelled", 1))) * 100.0 / func.count()).label("day_pct"),
    ).filter(*acct_filter).group_by(day_expr).subquery()
    avg_daily = db.query(func.avg(daily_sub.c.day_pct)).scalar()
    return round(float(avg_daily), 1) if avg_daily else None


def _by_symbol_pnl(db, pnl_filter, pnl_expr):
    """Top-10 symbols by absolute net P&L over the shared pnl_filter scope."""
    symbol_rows = db.query(
        Trade.symbol,
        func.sum(pnl_expr).label("pnl"),
    ).filter(*pnl_filter).group_by(Trade.symbol).order_by(func.abs(func.sum(pnl_expr)).desc()).limit(10).all()
    return [{"symbol": r.symbol, "pl": round(float(r.pnl), 2)} for r in symbol_rows]


def _confluence_stats(db, pnl_filter, pnl_expr):
    """Per-confluence performance (count / win-rate / P&L / avg / PF) over the
    shared pnl_filter scope."""
    from ..models import Confluence as ConfModel, TradeConfluence as TC
    conf_rows = db.query(
        ConfModel.id, ConfModel.name, ConfModel.color,
        func.count().label("total"),
        func.count(case((pnl_expr > 0, 1))).label("wins"),
        func.count(case((pnl_expr < 0, 1))).label("losses"),
        func.sum(pnl_expr).label("pnl"),
        func.avg(pnl_expr).label("avg_pnl"),
        func.sum(case((pnl_expr > 0, pnl_expr), else_=0)).label("gp"),
        func.sum(case((pnl_expr < 0, -pnl_expr), else_=0)).label("gl"),
    ).join(TC, Trade.id == TC.trade_id).join(ConfModel, TC.confluence_id == ConfModel.id).filter(
        *pnl_filter
    ).group_by(ConfModel.id, ConfModel.name, ConfModel.color).all()

    return [{
        "confluence_id": r.id, "confluence_name": r.name, "confluence_color": r.color,
        "count": r.total, "wins": r.wins or 0, "losses": r.losses or 0,
        "win_rate": round((r.wins or 0) / r.total * 100, 1) if r.total else 0,
        "total_pnl": round(float(r.pnl or 0), 2),
        "avg_pnl": round(float(r.avg_pnl or 0), 2),
        "profit_factor": round(float(r.gp or 0) / float(r.gl), 2) if r.gl and float(r.gl) > 0 else (99.0 if float(r.gp or 0) > 0 else 0),
    } for r in conf_rows]


@router.get("/analytics", response_model=AnalyticsSummary)
def get_analytics(
    account_id: Optional[str] = Query(None),
    symbol: Optional[str] = Query(None),
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
    breakeven_threshold: float = Query(0.0, description="Trades with |NET_PNL| below this value are excluded from all analytics. 0 = disabled."),
    min_pnl: Optional[float] = Query(None, description="Trades with NET_PNL below this value are excluded from all analytics."),
    max_pnl: Optional[float] = Query(None, description="Trades with NET_PNL above this value are excluded from all analytics."),
    currency: Optional[str] = Query(None, max_length=10, description="Display currency every money field is converted into. Default: the requester's base_currency."),
    request: Request = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_effective_user),
    requester: User = Depends(get_current_user),
    user_account_ids: list[int] = Depends(get_user_account_ids),
):
    # Recomputes over the full closed-trade set on every call — rate-limit so a
    # tight scripted loop can't saturate DB/CPU. Key on the REAL requester (not
    # the mentor-viewed student); the shared demo identity is keyed per client
    # IP. Invisible to normal dashboard use.
    enforce_rate_limit_key(heavy_read_limiter, rate_limit_key(requester, request))
    breakeven_threshold = max(0.0, breakeven_threshold)
    display_currency = _display_currency(currency, requester)

    # ── Base filters ──────────────────────────────────────────────────────────
    acct_filter = [Trade.account_id.in_(user_account_ids)]
    parsed_account_ids = _parse_account_ids_csv(account_id)
    if parsed_account_ids:
        acct_filter.append(Trade.account_id.in_(parsed_account_ids))
    if symbol:
        symbols = [s.strip() for s in symbol.split(",") if s.strip()]
        if len(symbols) == 1:
            acct_filter.append(Trade.symbol.ilike(f"%{symbols[0]}%"))
        elif len(symbols) > 1:
            acct_filter.append(Trade.symbol.in_(symbols))
    if from_date:
        try:
            acct_filter.append(Trade.open_time >= datetime.fromisoformat(from_date))
        except ValueError:
            pass
    if to_date:
        try:
            acct_filter.append(Trade.open_time <= datetime.fromisoformat(to_date + "T23:59:59"))
        except ValueError:
            pass
    # Every money aggregate below reads this converted P&L, so the sums are in
    # display_currency even when the scope mixes USD and CNY accounts.
    fx = build_fx_scope(db, user_account_ids, display_currency)
    pnl_expr = fx.pnl
    pnl_filter = acct_filter + [Trade.profit_loss.isnot(None)]

    # Count trades the active PnL filter (any mode: breakeven band, min winner,
    # max loser, or range) hides from analytics. Computed against the same
    # account/symbol/date scope. 0 when no PnL filter is active.
    pnl_filter_excluded_count = 0
    if breakeven_threshold > 0 or min_pnl is not None or max_pnl is not None:
        hide_clauses = []
        if breakeven_threshold > 0:
            hide_clauses.append(func.abs(pnl_expr) < breakeven_threshold)
            pnl_filter.append(func.abs(pnl_expr) >= breakeven_threshold)
        if min_pnl is not None:
            hide_clauses.append(pnl_expr < min_pnl)
            pnl_filter.append(pnl_expr >= min_pnl)
        if max_pnl is not None:
            hide_clauses.append(pnl_expr > max_pnl)
            pnl_filter.append(pnl_expr <= max_pnl)
        combined = hide_clauses[0]
        for c in hide_clauses[1:]:
            combined = combined | c
        pnl_filter_excluded_count = db.query(func.count()).filter(
            *acct_filter,
            Trade.profit_loss.isnot(None),
            combined,
        ).scalar() or 0

    # ── 1. Core stats ─────────────────────────────────────────────────────────
    core = _core_stats(db, pnl_filter, pnl_expr)
    if core["total"] == 0:
        return _empty_analytics(pnl_filter_excluded_count, display_currency)

    # ── 2. Long/short stats ───────────────────────────────────────────────────
    ls = _long_short_stats(db, pnl_filter, pnl_expr)

    # ── 3. Cancel stats + 3b. Missed-trade analytics ──────────────────────────
    cancel_pct, cancel_count = _cancel_stats(db, acct_filter)
    missed_stats = _missed_stats(db, acct_filter, cancel_count)
    avg_daily_cancel = _avg_daily_cancel_pct(db, acct_filter)

    # ── 4. P&L by symbol (top 10) ────────────────────────────────────────────
    by_symbol = _by_symbol_pnl(db, pnl_filter, pnl_expr)

    # ── 5. Confluence stats ───────────────────────────────────────────────────
    confluence_stats = _confluence_stats(db, pnl_filter, pnl_expr)

    # ── 5b. Trade grades (by individual setups AND combos) ──────────────────────
    combo_stats_raw = _trade_grades(db, pnl_filter, pnl_expr)

    # ── 6+7. Time-series aggregates (per-trade loop, TZ-aware) ───────────────
    # The account set the trades actually come from — the drawdown base is
    # read from this same set (see _time_series_aggregates).
    if parsed_account_ids:
        _owned = set(user_account_ids)
        scope_account_ids = [i for i in parsed_account_ids if i in _owned]
    else:
        scope_account_ids = user_account_ids
    ts = _time_series_aggregates(db, pnl_filter, scope_account_ids, fx)

    # ── 8. Discipline stats ────────────────────────────────────────────────────
    discipline = _discipline_stats(db, pnl_filter, pnl_expr)

    return AnalyticsSummary(
        total_trades=core["total"],
        winning_trades=core["wins"],
        losing_trades=core["losses_c"],
        win_rate=core["win_rate"],
        total_profit_loss=core["total_pnl"],
        avg_profit=core["avg_profit"],
        avg_loss=core["avg_loss"],
        profit_factor=core["pf"],
        best_trade=core["best"],
        worst_trade=core["worst"],
        avg_rr=core["avg_rr"],
        long_short=ls,
        cancel_stats={"cancel_pct": cancel_pct, "avg_daily_cancel_pct": avg_daily_cancel},
        equity_curve=ts["equity_curve"],
        daily_pnl=ts["daily_pnl"],
        today_stats=ts["today_stats"],
        week_stats=ts["week_stats"],
        time_perf=ts["time_perf"],
        by_symbol=by_symbol,
        confluence_stats=confluence_stats,
        trade_grades=combo_stats_raw,
        streaks=ts["streaks"],
        time_stats={"by_hour": ts["by_hour"], "by_day": ts["by_day"]},
        discipline=discipline,
        closed_pnls=ts["closed_pnls"],
        pnl_heatmap=ts["pnl_heatmap"],
        duration_perf=ts["duration_perf"],
        missed_stats=missed_stats,
        pnl_filter_excluded_count=pnl_filter_excluded_count,
        initial_balance=ts["initial_balance"],
        currency=display_currency,
    )

# ─── Import templates (user-scoped column-mapping presets) ───────────────────
# NOTE: must be declared BEFORE the generic `/{trade_id}` catch-all below —
# FastAPI routes match in registration order, and without this `import-
# templates` falls through to `get_trade` and gets parsed as an int trade id.

def _import_template_to_schema(t: ImportTemplate) -> "ImportTemplateOut":
    import json
    return ImportTemplateOut(
        id=t.id,
        name=t.name,
        column_mapping=json.loads(t.column_mapping) if t.column_mapping else {},
        file_columns=json.loads(t.file_columns) if t.file_columns else None,
        created_at=t.created_at,
    )


@router.get("/import-templates", response_model=List[ImportTemplateOut])
def list_import_templates(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    rows = (
        db.query(ImportTemplate)
        .filter(ImportTemplate.user_id == user.id)
        # id.desc() is the tiebreaker — SQLite timestamps have second-level
        # precision, so two templates saved in the same second would otherwise
        # come back in arbitrary order.
        .order_by(ImportTemplate.created_at.desc(), ImportTemplate.id.desc())
        .all()
    )
    return [_import_template_to_schema(r) for r in rows]


@router.post("/import-templates", response_model=ImportTemplateOut, status_code=201)
def create_import_template(
    body: ImportTemplateCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    check_not_demo(user)
    import json
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Name required")
    existing = (
        db.query(ImportTemplate)
        .filter(ImportTemplate.user_id == user.id, ImportTemplate.name == name)
        .first()
    )
    if existing:
        existing.column_mapping = json.dumps(body.column_mapping)
        existing.file_columns = json.dumps(body.file_columns) if body.file_columns else None
        db.commit()
        db.refresh(existing)
        return _import_template_to_schema(existing)
    row = ImportTemplate(
        user_id=user.id,
        name=name,
        column_mapping=json.dumps(body.column_mapping),
        file_columns=json.dumps(body.file_columns) if body.file_columns else None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _import_template_to_schema(row)


@router.delete("/import-templates/{template_id}", status_code=204)
def delete_import_template(
    template_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    check_not_demo(user)
    row = (
        db.query(ImportTemplate)
        .filter(ImportTemplate.id == template_id, ImportTemplate.user_id == user.id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Template not found")
    db.delete(row)
    db.commit()


@router.get("/{trade_id}", response_model=TradeOut)
def get_trade(trade_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user), user_account_ids: list[int] = Depends(get_all_user_account_ids)):
    trade = db.query(Trade).options(
        joinedload(Trade.account),
        joinedload(Trade.tags).joinedload(TradeTag.tag),
        joinedload(Trade.confluences).joinedload(TradeConfluence.confluence),
        joinedload(Trade.images),
    ).filter(Trade.id == trade_id, Trade.account_id.in_(user_account_ids)).first()
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found")
    return trade

@router.patch("/{trade_id}", response_model=TradeOut)
def update_trade(trade_id: int, data: TradeUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user), user_account_ids: list[int] = Depends(get_own_account_ids)):
    check_not_demo(user)
    trade = db.query(Trade).filter(Trade.id == trade_id, Trade.account_id.in_(user_account_ids)).first()
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found")

    # `exclude_unset` keeps fields the client explicitly sent as null so the
    # user can clear a notes/setup/emotion/… value. `exclude_none` would
    # silently drop those and the cleared value would re-appear on reload.
    update_data = data.model_dump(exclude_unset=True)
    # Reassigning a trade to a different account is allowed from the edit
    # modal, but only to an account the caller owns — otherwise a user could
    # move a trade onto someone else's book.
    if "account_id" in update_data and update_data["account_id"] not in user_account_ids:
        raise HTTPException(status_code=404, detail="Account not found")
    if "notes" in update_data:
        old_bytes = len((trade.notes or "").encode("utf-8"))
        new_bytes = len((update_data["notes"] or "").encode("utf-8"))
        enforce_text_budget(db, user.id, old_bytes, new_bytes)
    tag_ids = update_data.pop("tag_ids", None)
    confluence_ids = update_data.pop("confluence_ids", None)

    for field, value in update_data.items():
        setattr(trade, field, value)

    if "open_time" in update_data or "account_id" in update_data:
        trade.session = _calc_session(trade.open_time, get_account_timezone(db, trade.account_id))

    if tag_ids is not None:
        db.query(TradeTag).filter(TradeTag.trade_id == trade.id).delete()
        for tag_id in tag_ids:
            tag = db.query(Tag).filter(Tag.id == tag_id, Tag.user_id == user.id).first()
            if tag:
                db.add(TradeTag(trade_id=trade.id, tag_id=tag_id))

    if confluence_ids is not None:
        db.query(TradeConfluence).filter(TradeConfluence.trade_id == trade.id).delete()
        for conf_id in confluence_ids:
            conf = db.query(Confluence).filter(Confluence.id == conf_id, Confluence.user_id == user.id).first()
            if conf:
                db.add(TradeConfluence(trade_id=trade.id, confluence_id=conf_id))

    db.commit()
    db.refresh(trade)
    return trade

@router.delete("/{trade_id}", status_code=204)
def delete_trade(trade_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user), user_account_ids: list[int] = Depends(get_own_account_ids)):
    check_not_demo(user)
    trade = db.query(Trade).filter(Trade.id == trade_id, Trade.account_id.in_(user_account_ids)).first()
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found")
    from .. import upload_cleanup
    image_files = upload_cleanup.trade_image_paths(db, [trade_id])
    db.delete(trade)
    db.commit()
    upload_cleanup.remove_files(image_files)


# ── CSV Import ─────────────────────────────────────────────────────────────────

def _parse_mt5_date(s: str) -> datetime | None:
    if not s or not s.strip():
        return None
    s = s.strip()
    for fmt in ("%Y.%m.%d %H:%M:%S", "%Y.%m.%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _norm(h: str) -> str:
    """Normalize header string to a simple key."""
    return h.strip().lower().replace(" ", "_").replace("/", "_").replace(".", "").replace("\\", "")


_HEADER_MAP = {
    # EN position format
    "position": "position", "symbol": "symbol", "type": "type",
    "volume": "volume", "open_price": "open_price", "open_time": "open_time",
    "close_time": "close_time", "close_price": "close_price",
    "s___l": "sl", "t___p": "tp", "s_l": "sl", "t_p": "tp",
    "commission": "commission", "swap": "swap", "profit": "profit", "comment": "comment",
    # EN deals format
    "time": "time", "deal": "deal", "direction": "direction",
    "price": "price", "order": "order", "balance": "balance",
    # RU position format
    "позиция": "position", "символ": "symbol", "тип": "type",
    "объём": "volume", "объем": "volume",
    "цена_открытия": "open_price", "время_открытия": "open_time",
    "время_закрытия": "close_time", "цена_закрытия": "close_price",
    "с_л": "sl", "т_п": "tp", "комиссия": "commission",
    "своп": "swap", "прибыль": "profit", "комментарий": "comment",
    # RU deals format
    "время": "time", "сделка": "deal", "направление": "direction",
    "цена": "price", "ордер": "order", "баланс": "balance",
}


def _map_headers(raw_headers: list[str]) -> dict[str, int]:
    """Returns {canonical_name: column_index}"""
    result = {}
    for i, h in enumerate(raw_headers):
        key = _HEADER_MAP.get(_norm(h))
        if key and key not in result:
            result[key] = i
    return result


def _detect_delimiter(text: str) -> str:
    first_line = text.split("\n")[0]
    return "\t" if first_line.count("\t") > first_line.count(",") else ","


def _parse_xlsx_mt5(content: bytes, account_id: int) -> list[dict]:
    """
    Parse MT5 xlsx history report (Отчет торговой истории).
    The file has multiple sections in one sheet: Позиции, Ордера, Сделки, etc.
    We import:
      - Позиции → closed trades (status=closed)
      - Ордера  → cancelled orders (status=cancelled), only 'canceled' state rows
    """
    import io as _io
    import openpyxl
    from ..models import TradeDirection, TradeStatus

    wb = openpyxl.load_workbook(_io.BytesIO(content), data_only=True)
    ws = wb.active
    all_rows = [[cell.value for cell in row] for row in ws.iter_rows()]

    def _val(v) -> str:
        return str(v).strip() if v is not None else ""

    def _flt(v) -> float | None:
        if v is None:
            return None
        try:
            return float(str(v).split("/")[0].strip().replace(",", "."))
        except (ValueError, AttributeError):
            return None

    def _dt(v) -> datetime | None:
        if v is None:
            return None
        if isinstance(v, datetime):
            return v.replace(tzinfo=timezone.utc)
        return _parse_mt5_date(str(v))

    # Find sections by scanning for single-cell rows with known section names
    # Maps both Russian and English titles to canonical keys
    SECTION_TITLE_MAP = {
        "позиции": "positions", "positions": "positions",
        "ордера": "orders", "orders": "orders",
        "сделки": "deals", "deals": "deals",
        "открытые позиции": "open_positions", "open positions": "open_positions",
        "рабочие ордера": "working_orders", "working orders": "working_orders",
    }

    sections: dict[str, int] = {}  # canonical_key -> row index of its header (columns row)
    for i, row in enumerate(all_rows):
        non_empty = [v for v in row if v is not None]
        if len(non_empty) == 1:
            title = str(non_empty[0]).strip().lower()
            canonical = SECTION_TITLE_MAP.get(title)
            if canonical and i + 1 < len(all_rows):
                sections[canonical] = i + 1  # header row index

    trades: list[dict] = []

    # ── Позиции (closed trades) ───────────────────────────────────────────────
    if "positions" in sections:
        hdr_idx = sections["positions"]
        # Columns by position index (duplicate headers "Время"/"Цена"):
        # 0:open_time 1:position 2:symbol 3:type 4:volume 5:open_price
        # 6:sl 7:tp 8:close_time 9:close_price 10:commission 11:swap 12:profit
        for row in all_rows[hdr_idx + 1:]:
            if not any(v is not None for v in row):
                break
            non_empty = [v for v in row if v is not None]
            if len(non_empty) <= 1:
                break  # next section title

            symbol = _val(row[2] if len(row) > 2 else None)
            if not symbol:
                continue

            type_raw = _val(row[3] if len(row) > 3 else None).lower()
            dir_val = "buy" if "buy" in type_raw or "покуп" in type_raw else "sell"

            pos_id = row[1] if len(row) > 1 else None
            mt5_ticket = int(pos_id) if pos_id and str(pos_id).isdigit() else None

            sl = _flt(row[6] if len(row) > 6 else None)
            tp = _flt(row[7] if len(row) > 7 else None)

            trades.append({
                "account_id": account_id,
                "symbol": symbol,
                "direction": TradeDirection(dir_val),
                "status": TradeStatus.closed,
                "open_time": _dt(row[0] if len(row) > 0 else None),
                "entry_price": _flt(row[5] if len(row) > 5 else None),
                "stop_loss": sl if sl and sl != 0 else None,
                "take_profit": tp if tp and tp != 0 else None,
                "lots": _flt(row[4] if len(row) > 4 else None),
                "close_time": _dt(row[8] if len(row) > 8 else None),
                "exit_price": _flt(row[9] if len(row) > 9 else None),
                "commission": _flt(row[10] if len(row) > 10 else None) or 0,
                "swap": _flt(row[11] if len(row) > 11 else None) or 0,
                "profit_loss": _flt(row[12] if len(row) > 12 else None),
                "mt5_ticket": mt5_ticket,
            })

    # ── Ордера (cancelled orders) ─────────────────────────────────────────────
    if "orders" in sections:
        hdr_idx = sections["orders"]
        # 0:open_time 1:order_id 2:symbol 3:type 4:volume 5:price 6:sl 7:tp 8:time 9:status ...
        ORDER_TYPE_MAP = {
            "buy limit": "Buy Limit", "sell limit": "Sell Limit",
            "buy stop": "Buy Stop", "sell stop": "Sell Stop",
            "buy stop limit": "Buy Stop Limit", "sell stop limit": "Sell Stop Limit",
        }
        for row in all_rows[hdr_idx + 1:]:
            if not any(v is not None for v in row):
                break
            non_empty = [v for v in row if v is not None]
            if len(non_empty) <= 1:
                break

            status_raw = _val(row[9] if len(row) > 9 else None).lower()
            if "cancel" not in status_raw and "отмен" not in status_raw:
                continue

            symbol = _val(row[2] if len(row) > 2 else None)
            if not symbol:
                continue

            type_raw = _val(row[3] if len(row) > 3 else None).lower()
            dir_val = "buy" if type_raw.startswith("buy") or "покуп" in type_raw else "sell"

            order_id = row[1] if len(row) > 1 else None
            mt5_ticket = int(order_id) if order_id and str(order_id).isdigit() else None

            sl = _flt(row[6] if len(row) > 6 else None)
            tp = _flt(row[7] if len(row) > 7 else None)

            trades.append({
                "account_id": account_id,
                "symbol": symbol,
                "direction": TradeDirection(dir_val),
                "status": TradeStatus.cancelled,
                "open_time": _dt(row[0] if len(row) > 0 else None),
                "entry_price": _flt(row[5] if len(row) > 5 else None),
                "stop_loss": sl if sl and sl != 0 else None,
                "take_profit": tp if tp and tp != 0 else None,
                "lots": _flt(row[4] if len(row) > 4 else None),
                "close_time": None,
                "exit_price": None,
                "commission": 0,
                "swap": 0,
                "profit_loss": None,
                "setup": ORDER_TYPE_MAP.get(type_raw, type_raw.title()),
                "mt5_ticket": mt5_ticket,
            })

    return trades


def _rows_from_html(content: bytes) -> list[list[str]]:
    """Parse MT5 HTML report — find the table with most columns (deals/positions table)."""
    from html.parser import HTMLParser

    class _P(HTMLParser):
        def __init__(self):
            super().__init__()
            self.tables: list[list[list[str]]] = []
            self._cur_table: list[list[str]] = []
            self._cur_row: list[str] = []
            self._cur_cell = ""
            self._in_cell = False
            self._depth = 0

        def handle_starttag(self, tag, attrs):
            if tag == "table":
                self._depth += 1
                if self._depth == 1:
                    self._cur_table = []
            elif tag == "tr":
                self._cur_row = []
            elif tag in ("td", "th"):
                self._in_cell = True
                self._cur_cell = ""

        def handle_endtag(self, tag):
            if tag == "table":
                if self._depth == 1 and self._cur_table:
                    self.tables.append(self._cur_table)
                self._depth -= 1
            elif tag == "tr":
                if self._cur_row:
                    self._cur_table.append(self._cur_row[:])
            elif tag in ("td", "th"):
                self._in_cell = False
                self._cur_row.append(self._cur_cell.strip())

        def handle_data(self, data):
            if self._in_cell:
                self._cur_cell += data

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1251", errors="replace")

    p = _P()
    p.feed(text)
    if not p.tables:
        return []
    # Pick the table with the most columns in its header row
    best = max(p.tables, key=lambda t: max((len(r) for r in t), default=0))
    return best


def _is_mt4_statement(content: bytes) -> bool:
    """Fingerprint a MetaTrader 4 account statement (real terminal or forex
    simulator export — the formats are byte-identical).

    MT4 differs from MT5 reports: one combined table with 'Closed Transactions'
    / 'Open Trades' / 'Working Orders' sections, an 'Item' column (not 'Symbol'),
    'Size' (not 'Volume'), and two 'Price' columns. The 'Closed Transactions'
    marker is the discriminator — MT5 reports use 'Positions'/'Deals' and never
    contain it, so this stays conservative and won't hijack MT5 HTML imports.
    """
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1251", errors="replace")
    low = text.lower()
    return (
        "metaquotes" in low
        and "closed transactions" in low
        and "item" in low
        and ("s / l" in low or "t / p" in low)
    )


def _rows_from_xml(content: bytes) -> list[list[str]]:
    """Parse MT5 SpreadsheetML XML (Open XML MS Office Excel 2007 export)."""
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return []

    # SpreadsheetML namespace
    ns = "urn:schemas-microsoft-com:office:spreadsheet"
    rows: list[list[str]] = []

    for row_el in root.iter(f"{{{ns}}}Row"):
        cells = []
        for cell_el in row_el.iter(f"{{{ns}}}Cell"):
            data_el = cell_el.find(f"{{{ns}}}Data")
            cells.append(data_el.text.strip() if data_el is not None and data_el.text else "")
        rows.append(cells)

    return rows


def _get(row: list[str], hmap: dict, key: str) -> str:
    idx = hmap.get(key)
    if idx is None or idx >= len(row):
        return ""
    return row[idx].strip()


def _parse_float(s: str) -> float | None:
    if not s:
        return None
    try:
        # Strip both ASCII space and non-breaking space (U+00A0) — MetaTrader
        # statements often use &nbsp; as the thousands separator ("1 062.60"),
        # which HTMLParser decodes to \xa0.
        return float(s.replace("\xa0", "").replace(" ", "").replace(",", "."))
    except ValueError:
        return None


def _parse_deals_format(rows: list[list[str]], hmap: dict, account_id: int) -> list[dict]:
    """
    MT5 Deals export: each row = one deal (buy/sell + in/out).
    Pairs in+out deals for same symbol FIFO to build complete trades.
    """
    from ..models import TradeDirection, TradeStatus

    # open_stack[symbol] = list of open deal rows (waiting for close)
    open_stack: dict[str, list] = {}
    trades = []

    for row in rows:
        direction_raw = _get(row, hmap, "direction").lower()
        symbol = _get(row, hmap, "symbol")
        if not symbol:
            continue

        if direction_raw == "in" or direction_raw == "вход":
            open_stack.setdefault(symbol, []).append(row)
        elif direction_raw == "out" or direction_raw == "выход":
            opens = open_stack.get(symbol)
            if not opens:
                continue  # no matching open
            open_row = opens.pop(0)  # FIFO

            type_raw = _get(open_row, hmap, "type").lower()
            dir_val = "buy" if ("buy" in type_raw or "покуп" in type_raw) else "sell"

            open_time = _parse_mt5_date(_get(open_row, hmap, "time"))
            close_time = _parse_mt5_date(_get(row, hmap, "time"))
            open_price = _parse_float(_get(open_row, hmap, "price"))
            close_price = _parse_float(_get(row, hmap, "price"))
            volume = _parse_float(_get(open_row, hmap, "volume"))
            commission = (_parse_float(_get(open_row, hmap, "commission")) or 0) + \
                         (_parse_float(_get(row, hmap, "commission")) or 0)
            swap = _parse_float(_get(row, hmap, "swap")) or 0
            profit = _parse_float(_get(row, hmap, "profit"))

            # Use open deal ID as mt5_ticket (position_id in MT5 == opening deal ticket)
            deal_id_str = _get(open_row, hmap, "deal")
            mt5_ticket = int(deal_id_str) if deal_id_str.isdigit() else None

            trades.append({
                "account_id": account_id,
                "symbol": symbol,
                "direction": TradeDirection(dir_val),
                "status": TradeStatus.closed,
                "entry_price": open_price,
                "exit_price": close_price,
                "lots": volume,
                "profit_loss": profit,
                "commission": commission,
                "swap": swap,
                "open_time": open_time,
                "close_time": close_time,
                "mt5_ticket": mt5_ticket,
            })

    return trades


def _parse_positions_format(rows: list[list[str]], hmap: dict, account_id: int) -> list[dict]:
    """
    MT5 Position history: each row = complete closed trade.
    Columns: Position, Symbol, Type, Volume, Open Price, Open Time, S/L, T/P,
             Close Time, Close Price, Commission, Swap, Profit
    """
    from ..models import TradeDirection, TradeStatus

    trades = []
    for row in rows:
        symbol = _get(row, hmap, "symbol")
        if not symbol:
            continue

        type_raw = _get(row, hmap, "type").lower()
        dir_val = "buy" if ("buy" in type_raw or "покуп" in type_raw) else "sell"

        position_str = _get(row, hmap, "position")
        mt5_ticket = int(position_str) if position_str.isdigit() else None

        sl_val = _parse_float(_get(row, hmap, "sl"))
        tp_val = _parse_float(_get(row, hmap, "tp"))

        trades.append({
            "account_id": account_id,
            "symbol": symbol,
            "direction": TradeDirection(dir_val),
            "status": TradeStatus.closed,
            "entry_price": _parse_float(_get(row, hmap, "open_price")),
            "exit_price": _parse_float(_get(row, hmap, "close_price")),
            "stop_loss": sl_val if sl_val and sl_val != 0 else None,
            "take_profit": tp_val if tp_val and tp_val != 0 else None,
            "lots": _parse_float(_get(row, hmap, "volume")),
            "profit_loss": _parse_float(_get(row, hmap, "profit")),
            "commission": _parse_float(_get(row, hmap, "commission")) or 0,
            "swap": _parse_float(_get(row, hmap, "swap")) or 0,
            "open_time": _parse_mt5_date(_get(row, hmap, "open_time")),
            "close_time": _parse_mt5_date(_get(row, hmap, "close_time")),
            "mt5_ticket": mt5_ticket,
        })

    return trades


def _parse_mt4_statement(content: bytes, account_id: int) -> tuple[list[dict], int]:
    """Parse the 'Closed Transactions' section of an MT4 HTML statement.

    The whole report is one <table> with several sections interleaved with a
    'balance' deposit row, '[tp]/[sl]' annotation sub-rows and totals rows.
    `_rows_from_html` does NOT expand colspan, so service rows come out short
    and are filtered by the ticket/type guards below.

    MT4 'Closed Transactions' column order (fixed across all builds):
      0 Ticket  1 Open Time  2 Type  3 Size  4 Item  5 Price(open)
      6 S/L  7 T/P  8 Close Time  9 Price(close)  10 Commission
      11 Taxes  12 Swap  13 Profit

    Returns (closed_trades, skipped) where `skipped` counts Open Trades +
    Working Orders rows that were intentionally not imported.
    """
    from ..models import TradeDirection, TradeStatus

    rows = _rows_from_html(content)
    if not rows:
        return [], 0

    def _section_of(row: list[str]) -> str | None:
        joined = " ".join(c.strip().lower() for c in row if c.strip())
        if joined.startswith("closed transactions"):
            return "closed"
        if joined.startswith("open trades"):
            return "open"
        if joined.startswith("working orders"):
            return "working"
        if joined.startswith("summary") or joined.startswith("details"):
            return "end"
        return None

    trades: list[dict] = []
    skipped = 0
    section: str | None = None

    for row in rows:
        sec = _section_of(row)
        if sec is not None:
            section = sec
            continue
        if section == "end":
            break
        if section not in ("closed", "open", "working"):
            continue  # account-header rows before the first section

        ticket_str = row[0].strip() if row else ""
        if not ticket_str.isdigit():
            continue  # column-header row, annotation sub-row, totals, blanks
        type_raw = row[2].strip().lower() if len(row) > 2 else ""
        if not type_raw or type_raw == "balance":
            continue  # initial-deposit balance row

        if section in ("open", "working"):
            skipped += 1
            continue

        # ── Closed trade ──
        if type_raw not in ("buy", "sell") or len(row) < 14:
            continue
        sl = _parse_float(row[6])
        tp = _parse_float(row[7])
        commission = (_parse_float(row[10]) or 0.0) + (_parse_float(row[11]) or 0.0)
        trades.append({
            "account_id": account_id,
            "symbol": row[4].strip().upper(),
            "direction": TradeDirection(type_raw),
            "status": TradeStatus.closed,
            "open_time": _parse_mt5_date(row[1]),
            "entry_price": _parse_float(row[5]),
            "stop_loss": sl if sl and sl != 0 else None,
            "take_profit": tp if tp and tp != 0 else None,
            "lots": _parse_float(row[3]),
            "close_time": _parse_mt5_date(row[8]),
            "exit_price": _parse_float(row[9]),
            "commission": commission,
            "swap": _parse_float(row[12]) or 0.0,
            "profit_loss": _parse_float(row[13]),
            "mt4_ticket": int(ticket_str),
        })

    return trades, skipped


# ── Binance Futures CSV/Excel import ──────────────────────────────────────────

_log = logging.getLogger(__name__)

_BINANCE_HEADERS = {"uid", "time", "symbol", "side", "price", "quantity",
                    "realized profit", "trade id", "order id"}

_BYBIT_HEADERS = {"currency", "contract", "type", "direction", "quantity",
                  "filled price", "fee paid", "cash flow", "action", "orderid", "time"}

# TradingView-style "analytics" CSV export. Common headers seen in the wild
# include the typo `initalSL` and the rPnL/uPnL pair — fingerprint enough that
# accidental matches are unlikely. Pair values look like "OANDA:XAUUSD" with
# an exchange prefix.
_TV_ANALYTICS_HEADERS = {"id", "datestart", "dateend", "pair", "side",
                         "entryprice", "avgcloseprice", "rpnl", "amount",
                         "idealtp"}


def _is_binance_csv(header_row: list[str]) -> bool:
    """Check if CSV header matches Binance Futures Trade History format."""
    lower = {h.strip().lower() for h in header_row}
    return _BINANCE_HEADERS.issubset(lower)


def _is_bybit_csv(header_row: list[str]) -> bool:
    """Check if CSV header matches Bybit UM Transaction Log format."""
    lower = {h.strip().lower() for h in header_row}
    return _BYBIT_HEADERS.issubset(lower)


def _is_tv_analytics_csv(header_row: list[str]) -> bool:
    """Check if CSV header matches TradingView-style analytics export."""
    lower = {h.strip().lower() for h in header_row}
    return _TV_ANALYTICS_HEADERS.issubset(lower)


def _is_ctrader_statement_csv(preview: str) -> bool:
    """cTrader Statement CSV starts with a lone "Deals" section marker; the
    next non-empty line is the Deals header with "Opening Direction" and
    "Closing Time" columns.
    """
    lines = [l.strip() for l in preview.split("\n") if l.strip()]
    if not lines or lines[0].strip().strip(",").lower() != "deals":
        return False
    for l in lines[1:4]:
        cols = [c.strip().lower() for c in l.split(",")]
        if "opening direction" in cols and any(c.startswith("closing time") for c in cols):
            return True
    return False


# ─── QUIK parser ─────────────────────────────────────────────────────────────

_QUIK_COLUMN_MAP = {
    "дата сделки": "date", "дата": "date",
    "время сделки": "time", "время": "time",
    "код инструмента": "symbol", "инструмент": "symbol", "код бумаги": "symbol",
    "код класса": "class_code",
    "операция": "side",
    "цена": "price",
    "кол-во": "quantity", "количество": "quantity",
    "объем": "volume", "объём": "volume",
    "комиссия": "commission", "комиссия биржи": "commission",
    "комиссия брокера": "commission_broker",
    "счёт": "account", "торговый счёт": "account", "тс": "account",
    "номер сделки": "trade_num", "номер": "trade_num",
}

_QUIK_BUY = {"купля", "купить", "buy", "b", "покупка"}
_QUIK_SELL = {"продажа", "продать", "sell", "s"}


def _is_quik_csv(header_row: list[str]) -> bool:
    """Check if header row contains known QUIK Russian column names."""
    lower = {h.strip().lower() for h in header_row}
    mapped = sum(1 for h in lower if h in _QUIK_COLUMN_MAP)
    return mapped >= 3


def _is_quik_lua(lines: list[str]) -> bool:
    """Check if file is Lua 'Хранитель сделок' format (no header, 9 fields, B/S in field[5])."""
    for line in lines[:5]:
        parts = line.split(";")
        if len(parts) >= 8 and parts[5].strip().upper() in ("B", "S"):
            return True
    return False


def _parse_quik_date(s: str) -> datetime:
    """Parse QUIK date formats: DD.MM.YYYY, YYYY.MM.DD, YYYY-MM-DD, YYYYMMDD."""
    s = s.strip()
    for fmt in ("%d.%m.%Y", "%Y.%m.%d", "%Y-%m-%d", "%Y%m%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    raise ValueError(f"Cannot parse QUIK date: {s}")


def _parse_quik_time(s: str) -> tuple[int, int, int]:
    """Parse time: HH:MM:SS or HHMMSS."""
    s = s.strip()
    if ":" in s:
        parts = s.split(":")
        return int(parts[0]), int(parts[1]), int(parts[2]) if len(parts) > 2 else 0
    if len(s) == 6:
        return int(s[:2]), int(s[2:4]), int(s[4:6])
    return 0, 0, 0


def _parse_quik_side(s: str) -> str:
    """Map QUIK operation to buy/sell."""
    s = s.strip().lower()
    if s in _QUIK_BUY:
        return "buy"
    if s in _QUIK_SELL:
        return "sell"
    raise ValueError(f"Unknown QUIK side: {s}")


def _parse_quik_executions(content: bytes) -> list[dict]:
    """Parse QUIK file into individual executions (fills)."""
    # Decode: try UTF-8 first, then cp1251
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1251", errors="replace")

    lines = [l.strip() for l in text.split("\n") if l.strip()]
    if not lines:
        return []

    # Check for Lua format (no header)
    if _is_quik_lua(lines):
        return _parse_quik_lua_lines(lines)

    # Detect delimiter: semicolon, tab, comma
    first_line = lines[0]
    if first_line.count(";") >= 2:
        delimiter = ";"
    elif first_line.count("\t") >= 2:
        delimiter = "\t"
    else:
        delimiter = ","

    # Parse with csv reader
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    all_rows = [r for r in reader if any(c.strip() for c in r)]
    if not all_rows:
        return []

    # Map headers
    header_row = all_rows[0]
    col_map: dict[str, int] = {}
    for i, h in enumerate(header_row):
        key = h.strip().lower()
        if key in _QUIK_COLUMN_MAP:
            field = _QUIK_COLUMN_MAP[key]
            if field not in col_map:
                col_map[field] = i

    if len(col_map) < 3:
        return []

    executions = []
    for row in all_rows[1:]:
        if not any(c.strip() for c in row):
            continue
        try:
            ex = _parse_quik_row(row, col_map)
            if ex:
                executions.append(ex)
        except (ValueError, IndexError):
            continue

    return executions


def _parse_quik_row(row: list[str], col_map: dict[str, int]) -> dict | None:
    """Parse a single QUIK data row into an execution dict."""
    def _get(field: str) -> str:
        idx = col_map.get(field)
        if idx is not None and idx < len(row):
            return row[idx].strip()
        return ""

    symbol = _get("symbol")
    side_str = _get("side")
    price_str = _get("price")
    qty_str = _get("quantity")
    date_str = _get("date")

    if not symbol or not side_str or not price_str or not date_str:
        return None

    side = _parse_quik_side(side_str)
    price = float(price_str.replace(",", ".").replace(" ", ""))
    qty = float(qty_str.replace(",", ".").replace(" ", "")) if qty_str else 1.0

    dt = _parse_quik_date(date_str)
    time_str = _get("time")
    if time_str:
        h, m, s = _parse_quik_time(time_str)
        dt = dt.replace(hour=h, minute=m, second=s)

    commission = 0.0
    comm_str = _get("commission")
    if comm_str:
        try:
            commission += float(comm_str.replace(",", ".").replace(" ", ""))
        except ValueError:
            pass
    comm_broker_str = _get("commission_broker")
    if comm_broker_str:
        try:
            commission += float(comm_broker_str.replace(",", ".").replace(" ", ""))
        except ValueError:
            pass

    trade_num = _get("trade_num")

    return {
        "symbol": symbol,
        "side": side,
        "price": price,
        "quantity": qty,
        "datetime": dt,
        "commission": commission,
        "trade_num": trade_num or None,
        "class_code": _get("class_code") or None,
    }


def _parse_quik_lua_lines(lines: list[str]) -> list[dict]:
    """Parse Lua 'Хранитель сделок' format: Account;SecCode;TradeNum;YYYYMMDD;HHMMSS;B/S;Lots;Price;Tooltip"""
    executions = []
    for line in lines:
        parts = line.split(";")
        if len(parts) < 8:
            continue
        side_raw = parts[5].strip().upper()
        if side_raw not in ("B", "S"):
            continue
        try:
            symbol = parts[1].strip()
            trade_num = parts[2].strip()
            dt = _parse_quik_date(parts[3].strip())
            h, m, s = _parse_quik_time(parts[4].strip())
            dt = dt.replace(hour=h, minute=m, second=s)
            side = "buy" if side_raw == "B" else "sell"
            qty = float(parts[6].strip().replace(",", "."))
            price = float(parts[7].strip().replace(",", "."))
            executions.append({
                "symbol": symbol,
                "side": side,
                "price": price,
                "quantity": qty,
                "datetime": dt,
                "commission": 0.0,
                "trade_num": trade_num or None,
                "class_code": None,
            })
        except (ValueError, IndexError):
            continue
    return executions


def _group_quik_executions(executions: list[dict], account_id: int) -> list[dict]:
    """Group QUIK executions into trades by matching buys with sells (same symbol, same date)."""
    from collections import defaultdict

    # Group by symbol + date
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for ex in executions:
        key = (ex["symbol"], ex["datetime"].strftime("%Y-%m-%d"))
        groups[key].append(ex)

    trades = []
    for (symbol, _date_str), fills in groups.items():
        buys = sorted([f for f in fills if f["side"] == "buy"], key=lambda f: f["datetime"])
        sells = sorted([f for f in fills if f["side"] == "sell"], key=lambda f: f["datetime"])

        if buys and sells:
            # Matched trade: entry = buys, exit = sells (or vice versa)
            # Direction = side of first fill
            if buys[0]["datetime"] <= sells[0]["datetime"]:
                # Long: bought first, sold later
                direction = "buy"
                entry_fills, exit_fills = buys, sells
            else:
                # Short: sold first, bought later
                direction = "sell"
                entry_fills, exit_fills = sells, buys

            entry_qty = sum(f["quantity"] for f in entry_fills)
            exit_qty = sum(f["quantity"] for f in exit_fills)
            entry_price = sum(f["price"] * f["quantity"] for f in entry_fills) / entry_qty if entry_qty else 0
            exit_price = sum(f["price"] * f["quantity"] for f in exit_fills) / exit_qty if exit_qty else 0
            total_commission = sum(f["commission"] for f in fills)

            matched_qty = min(entry_qty, exit_qty)
            if direction == "buy":
                pnl = (exit_price - entry_price) * matched_qty
            else:
                pnl = (entry_price - exit_price) * matched_qty

            # Collect trade_nums for dedup key
            trade_nums = sorted(set(f["trade_num"] for f in fills if f["trade_num"]))
            quik_key = ";".join(trade_nums) if trade_nums else None

            trades.append({
                "account_id": account_id,
                "symbol": symbol,
                "direction": direction,
                "status": "closed",
                "entry_price": round(entry_price, 6),
                "exit_price": round(exit_price, 6),
                "lots": matched_qty,
                "profit_loss": round(pnl, 2),
                "commission": -round(abs(total_commission), 2),
                "swap": 0.0,
                "open_time": entry_fills[0]["datetime"],
                "close_time": exit_fills[-1]["datetime"],
                "quik_trade_num": quik_key,
                "source": "import",
            })
        else:
            # Only buys or only sells — open position
            side_fills = buys or sells
            direction = side_fills[0]["side"]
            total_qty = sum(f["quantity"] for f in side_fills)
            avg_price = sum(f["price"] * f["quantity"] for f in side_fills) / total_qty if total_qty else 0
            total_commission = sum(f["commission"] for f in side_fills)
            trade_nums = sorted(set(f["trade_num"] for f in side_fills if f["trade_num"]))
            quik_key = ";".join(trade_nums) if trade_nums else None

            trades.append({
                "account_id": account_id,
                "symbol": symbol,
                "direction": direction,
                "status": "open",
                "entry_price": round(avg_price, 6),
                "exit_price": None,
                "lots": total_qty,
                "profit_loss": None,
                "commission": -round(abs(total_commission), 2),
                "swap": 0.0,
                "open_time": side_fills[0]["datetime"],
                "close_time": None,
                "quik_trade_num": quik_key,
                "source": "import",
            })

    return trades


def _parse_quik_ungrouped(executions: list[dict], account_id: int) -> list[dict]:
    """Convert individual QUIK executions into separate trade records (no grouping)."""
    trades = []
    for ex in executions:
        trades.append({
            "account_id": account_id,
            "symbol": ex["symbol"],
            "direction": ex["side"],
            "status": "closed",
            "entry_price": ex["price"],
            "exit_price": ex["price"],
            "lots": ex["quantity"],
            "profit_loss": 0.0,
            "commission": -abs(ex["commission"]),
            "swap": 0.0,
            "open_time": ex["datetime"],
            "close_time": ex["datetime"],
            "quik_trade_num": ex["trade_num"],
            "source": "import",
        })
    return trades


def _parse_binance_time(s: str, tz_offset_hours: int = 0) -> datetime:
    """Parse Binance time format and convert to UTC.

    Times in Binance CSV are in the user's local timezone (indicated by filename).
    We parse them and subtract the offset to get UTC.
    """
    s = s.strip()
    try:
        dt = datetime.strptime(s, "%y-%m-%d %H:%M:%S")
    except ValueError:
        dt = datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
    # Convert from local time to UTC
    dt = dt - timedelta(hours=tz_offset_hours)
    return dt.replace(tzinfo=timezone.utc)


def _extract_binance_xlsx_as_csv(content: bytes) -> bytes | None:
    """Try to read an xlsx as Binance Futures Trade History → return CSV bytes or None."""
    try:
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
        ws = wb[wb.sheetnames[0]]

        # Find header row containing Binance columns
        header_row_idx = None
        headers = []
        for i, row in enumerate(ws.iter_rows(min_row=1, max_row=20, values_only=True)):
            cells = [str(c).strip() if c else "" for c in row]
            lower = {c.lower() for c in cells if c}
            if _BINANCE_HEADERS.issubset(lower):
                header_row_idx = i + 1  # 1-based
                headers = cells
                break

        if header_row_idx is None:
            wb.close()
            return None

        # Build CSV from data rows
        out = io.StringIO()
        # Write clean header (strip empty cols)
        clean_headers = [h for h in headers if h]
        writer = csv.writer(out)
        writer.writerow(clean_headers)

        col_indices = [j for j, h in enumerate(headers) if h]
        for row in ws.iter_rows(min_row=header_row_idx + 1, values_only=True):
            vals = [str(row[j]) if j < len(row) and row[j] is not None else "" for j in col_indices]
            if any(v.strip() for v in vals):
                writer.writerow(vals)

        wb.close()
        return out.getvalue().encode("utf-8-sig")
    except Exception as e:
        _log.debug(f"Not a Binance xlsx: {e}")
        return None


def _extract_tz_offset(filename: str) -> int:
    """Extract timezone offset from Binance filename like '...(UTC+1).csv' → 1."""
    import re
    m = re.search(r"\(UTC([+-]\d{1,2})\)", filename, re.IGNORECASE)
    if m:
        return int(m.group(1))
    return 0


def _parse_binance_fee(fee_str: str) -> float:
    """Parse fee like '13.84 USDT' or '0.012 BNB' → USD value.

    Stablecoins (USDT, USDC, BUSD, FDUSD) and BNFCR (voucher) are used as-is.
    BNB is converted using a rough estimate (~$600) since we don't have historical prices.
    """
    if not fee_str or not fee_str.strip():
        return 0.0
    parts = fee_str.strip().split()
    try:
        amount = float(parts[0])
        currency = parts[1].upper() if len(parts) > 1 else "USDT"

        # Stablecoins and Binance credits — use directly
        if currency in ("USDT", "USDC", "BUSD", "FDUSD", "BNFCR"):
            return amount

        # BNB — approximate conversion (rough estimate, better than raw BNB amount)
        if currency == "BNB":
            return amount * 600  # ~$600 per BNB as rough estimate

        # Unknown currency — use raw value with warning
        _log.debug(f"Unknown fee currency '{currency}', using raw value: {amount}")
        return amount
    except (ValueError, IndexError):
        return 0.0


def _parse_binance_csv(content: bytes, account_id: int, tz_offset: int = 0) -> list[dict]:
    """
    Parse Binance Futures Trade History CSV into trade dicts.

    Reconstructs closed positions from individual fills:
    - Closing fills have Realized Profit != 0
    - Opening fills have Realized Profit == 0
    - Group closing fills by Order ID to form trades
    - Match opening fills chronologically for open_time

    tz_offset: hours offset from UTC (e.g. 1 for UTC+1), extracted from filename.
    """
    from ..models import TradeDirection, TradeStatus

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("utf-8", errors="replace")

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return []

    # Normalize field names
    field_map = {f.strip().lower(): f for f in reader.fieldnames}

    def g(row, key):
        return row.get(field_map.get(key, ""), "").strip()

    # Parse all fills
    opening_fills = []   # Realized Profit == 0
    closing_fills = []   # Realized Profit != 0

    for row in reader:
        try:
            pnl = float(g(row, "realized profit") or "0")
        except ValueError:
            continue

        try:
            fill = {
                "time": _parse_binance_time(g(row, "time"), tz_offset),
                "symbol": g(row, "symbol"),
                "side": g(row, "side").upper(),
                "price": float(g(row, "price") or "0"),
                "qty": float(g(row, "quantity") or "0"),
                "fee": _parse_binance_fee(g(row, "fee")),
                "pnl": pnl,
                "trade_id": g(row, "trade id"),
                "order_id": g(row, "order id"),
            }
        except (ValueError, KeyError) as e:
            _log.debug(f"Skipping bad row: {e}")
            continue

        if fill["qty"] <= 0 or fill["price"] <= 0:
            continue

        if pnl == 0:
            opening_fills.append(fill)
        else:
            closing_fills.append(fill)

    if not closing_fills:
        return []

    # Group closing fills by Order ID → one trade per closing order
    from collections import defaultdict
    close_groups = defaultdict(list)
    for f in closing_fills:
        close_groups[f["order_id"]].append(f)

    # Prepare opening fills per symbol, sorted chronologically for matching
    opens_by_symbol = defaultdict(list)
    for f in opening_fills:
        opens_by_symbol[f["symbol"]].append(f)
    for sym in opens_by_symbol:
        opens_by_symbol[sym].sort(key=lambda x: x["time"])

    # Track consumed opening fills
    open_consumed = defaultdict(float)  # order_id → consumed qty

    trades = []

    # Sort close groups by time (earliest close first)
    sorted_groups = sorted(close_groups.items(),
                           key=lambda kv: min(f["time"] for f in kv[1]))

    for order_id, fills in sorted_groups:
        symbol = fills[0]["symbol"]
        close_side = fills[0]["side"]  # BUY or SELL

        # Aggregate closing fills
        total_qty = sum(f["qty"] for f in fills)
        total_pnl = sum(f["pnl"] for f in fills)
        total_fee = sum(f["fee"] for f in fills)
        close_time = max(f["time"] for f in fills)

        # Weighted average exit price
        exit_price = sum(f["price"] * f["qty"] for f in fills) / total_qty if total_qty > 0 else 0

        # Direction: opposite of closing side
        # Closing SELL → was long (buy). Closing BUY → was short (sell).
        direction = "buy" if close_side == "SELL" else "sell"

        # Calculate entry price from P&L formula
        if total_qty > 0:
            if direction == "buy":
                # Long: pnl = (exit - entry) * qty → entry = exit - pnl/qty
                entry_price = exit_price - (total_pnl / total_qty)
            else:
                # Short: pnl = (entry - exit) * qty → entry = exit + pnl/qty
                entry_price = exit_price + (total_pnl / total_qty)
            entry_price = round(entry_price, 8)
        else:
            entry_price = exit_price

        # Find open_time from matching opening fills
        open_time = close_time  # fallback
        open_side = "BUY" if direction == "buy" else "SELL"

        remaining_qty = total_qty
        for of in opens_by_symbol.get(symbol, []):
            if of["side"] != open_side:
                continue
            if of["time"] >= close_time:
                continue
            avail = of["qty"] - open_consumed.get(id(of), 0)
            if avail <= 0:
                continue
            # This opening fill contributes to our position
            if remaining_qty >= total_qty:  # first match
                open_time = of["time"]
            consume = min(avail, remaining_qty)
            open_consumed[id(of)] = open_consumed.get(id(of), 0) + consume
            remaining_qty -= consume
            if remaining_qty <= 1e-10:
                break

        # Skip micro trades (noise)
        if abs(total_pnl) < 0.01 and total_qty < 0.0001:
            continue

        trades.append({
            "account_id": account_id,
            "symbol": symbol,
            "direction": TradeDirection(direction),
            "status": TradeStatus.closed,
            "entry_price": round(entry_price, 8),
            "exit_price": round(exit_price, 8),
            "lots": round(total_qty, 8),
            "profit_loss": round(total_pnl, 2),
            "commission": -round(abs(total_fee), 2),
            "swap": 0.0,
            "open_time": open_time,
            "close_time": close_time,
            "binance_trade_id": f"f_ord_{order_id}",
            "source": "import",
        })

    _log.info(f"[Binance CSV] Parsed {len(trades)} trades from {len(closing_fills)} closing fills")
    return trades


def _fuzzy_match_exists(db, user_id: int, trade: dict) -> bool:
    """Check if a similar trade already exists anywhere under the same user.

    Dedup is user-scoped (not account-scoped): re-importing the same file
    against a different account of the same user must not duplicate. Match
    criteria: symbol + close_time ±120s + P&L within 5% or $1.

    For bulk imports prefer ``_build_fuzzy_matcher`` — this one-shot variant
    issues a DB query per call and becomes N+1 on large CSVs.
    """
    close_time = trade["close_time"]
    pnl = trade["profit_loss"]
    window = timedelta(seconds=120)

    existing = (
        db.query(Trade.profit_loss)
        .filter(
            Trade.user_id == user_id,
            Trade.symbol == trade["symbol"],
            Trade.close_time >= close_time - window,
            Trade.close_time <= close_time + window,
        )
        .all()
    )

    for ex in existing:
        if ex.profit_loss is None:
            continue
        diff = abs(ex.profit_loss - pnl)
        # Use 5% of the LARGER P&L to avoid matching $0 with $0.50
        threshold = max(1.0, max(abs(pnl), abs(ex.profit_loss)) * 0.05)
        if diff <= threshold:
            return True

    return False


def _dedup_by_external_id(trades: list[dict]) -> list[dict]:
    """Collapse rows that share an ``external_id``, keeping the last occurrence.

    ``upsert`` emits a single ``INSERT ... ON CONFLICT DO UPDATE``; PostgreSQL
    refuses when one statement proposes two rows for the same conflict target
    (cardinality violation) and aborts the whole import — a file with a repeated
    or mis-mapped ID would 500 and save nothing. SQLite silently merges but then
    over-counts inserts. Deduping up front makes both backends behave the same.
    Insertion order is preserved (dict keeps the first position; the value is
    overwritten by the latest fill state).
    """
    deduped: dict = {}
    for t in trades:
        deduped[t["external_id"]] = t
    return list(deduped.values())


def _build_fuzzy_matcher(db, user_id: int, trades: list[dict]):
    """Prefetch existing candidates once and return a matcher(trade) -> bool.

    Batched version of ``_fuzzy_match_exists``: pulls all of the user's
    trades whose (symbol, close_time) overlaps the import's range in a
    single query, then matches in memory. Replaces N per-trade round trips
    with one.
    """
    from collections import defaultdict as _dd

    # DB datetimes may be tz-aware (Postgres TIMESTAMPTZ) while CSV-parsed
    # trades are typically naive — normalize both sides to naive UTC so the
    # in-memory comparison doesn't raise TypeError.
    def _naive(dt):
        if dt is None:
            return None
        if dt.tzinfo is not None:
            return dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt

    window = timedelta(seconds=120)
    symbols: set = set()
    min_ct = None
    max_ct = None
    for t in trades:
        ct = _naive(t.get("close_time"))
        if not ct:
            continue
        symbols.add(t["symbol"])
        if min_ct is None or ct < min_ct:
            min_ct = ct
        if max_ct is None or ct > max_ct:
            max_ct = ct

    if not symbols or min_ct is None:
        return lambda _t: False

    rows = (
        db.query(Trade.symbol, Trade.close_time, Trade.profit_loss)
        .filter(
            Trade.user_id == user_id,
            Trade.symbol.in_(symbols),
            Trade.close_time >= min_ct - window,
            Trade.close_time <= max_ct + window,
        )
        .all()
    )

    by_symbol: dict[str, list] = _dd(list)
    for r in rows:
        if r.profit_loss is None or r.close_time is None:
            continue
        by_symbol[r.symbol].append((_naive(r.close_time), float(r.profit_loss)))

    def matcher(trade: dict) -> bool:
        ct = _naive(trade.get("close_time"))
        if not ct:
            return False
        candidates = by_symbol.get(trade["symbol"])
        if not candidates:
            return False
        pnl = trade["profit_loss"]
        lo = ct - window
        hi = ct + window
        for ex_ct, ex_pnl in candidates:
            if ex_ct < lo or ex_ct > hi:
                continue
            diff = abs(ex_pnl - pnl)
            threshold = max(1.0, max(abs(pnl), abs(ex_pnl)) * 0.05)
            if diff <= threshold:
                return True
        return False

    return matcher


def _build_ticketless_dupe_matcher(db, user_id: int, trades: list[dict]):
    """Stricter duplicate matcher for ticketless MT5 rows, which have no broker id
    to dedup on. Like _build_fuzzy_matcher (symbol + close_time±120s + pnl±5%) but
    ALSO requires direction and lot size to agree, so two genuinely distinct
    trades that merely close near each other with similar P&L are NOT collapsed
    (that would silently drop a real trade). A re-imported identical report —
    where direction, lots, close_time and pnl all match — still dedups."""
    from collections import defaultdict as _dd

    def _naive(dt):
        if dt is None:
            return None
        return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt

    def _dirval(v):
        return getattr(v, "value", v)

    window = timedelta(seconds=120)
    symbols: set = set()
    min_ct = max_ct = None
    for t in trades:
        ct = _naive(t.get("close_time"))
        if not ct:
            continue
        symbols.add(t["symbol"])
        min_ct = ct if min_ct is None or ct < min_ct else min_ct
        max_ct = ct if max_ct is None or ct > max_ct else max_ct
    if not symbols or min_ct is None:
        return lambda _t: False

    rows = (
        db.query(Trade.symbol, Trade.close_time, Trade.profit_loss, Trade.direction, Trade.lots)
        .filter(
            Trade.user_id == user_id,
            Trade.symbol.in_(symbols),
            Trade.close_time >= min_ct - window,
            Trade.close_time <= max_ct + window,
        )
        .all()
    )
    by_symbol: dict[str, list] = _dd(list)
    for r in rows:
        if r.profit_loss is None or r.close_time is None:
            continue
        by_symbol[r.symbol].append(
            (_naive(r.close_time), float(r.profit_loss), _dirval(r.direction), r.lots)
        )

    def matcher(trade: dict) -> bool:
        ct = _naive(trade.get("close_time"))
        if not ct:
            return False
        candidates = by_symbol.get(trade["symbol"])
        if not candidates:
            return False
        pnl = trade["profit_loss"]
        t_dir = _dirval(trade.get("direction"))
        t_lots = trade.get("lots")
        lo, hi = ct - window, ct + window
        for ex_ct, ex_pnl, ex_dir, ex_lots in candidates:
            if ex_ct < lo or ex_ct > hi:
                continue
            if ex_dir != t_dir:
                continue
            if t_lots is not None and ex_lots is not None and abs(float(ex_lots) - float(t_lots)) > 1e-6:
                continue
            threshold = max(1.0, max(abs(pnl), abs(ex_pnl)) * 0.05)
            if abs(ex_pnl - pnl) <= threshold:
                return True
        return False

    return matcher


def _insert_ticketless_dedup(db, user_id: int, without_ticket: list[dict]) -> int:
    """Insert MT5 rows that carry no broker ticket, skipping duplicates of
    already-persisted trades so re-importing the same report is idempotent. The
    ticket-based upsert can't cover these rows because mt5_ticket is None, so a
    stricter fuzzy match (symbol + direction + lots + close_time±120s + pnl±5%)
    stands in. Returns the number of rows actually inserted.

    Caveat: rows without a close_time AND P&L can't be fuzzy-matched and are
    always inserted, so a ticketless *cancelled* order (both None) still
    duplicates on re-import — rare, since real cancelled orders carry an order
    ticket and go through the upsert path instead."""
    if not without_ticket:
        return 0
    from ..models import Trade as TradeModel
    match = _build_ticketless_dupe_matcher(db, user_id, without_ticket)
    inserted = 0
    for t in without_ticket:
        # The matcher needs both close_time and a numeric pnl; rows lacking
        # either can't be matched and are always inserted.
        if t.get("close_time") and t.get("profit_loss") is not None and match(t):
            continue
        db.add(TradeModel(**t))
        inserted += 1
    return inserted


@router.post("/import-csv")
def import_csv(
    account_id: int,
    currency: Optional[str] = Query(None, max_length=10),
    tz_offset: Optional[int] = Query(None, ge=-14, le=14),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Импорт сделок из MT5 (xlsx/HTML/XML/CSV) или Binance/Bybit Futures (CSV)."""
    check_not_demo(user)
    enforce_rate_limit(trade_import_limiter, user.id)
    account = _check_account(account_id, user, db)
    acct_tz = account.timezone
    # Backtest accounts get their trades from the Backtest workspace's
    # replay engine — mixing them with imported broker trades would break
    # both the equity math and the user's mental model. The frontend
    # filters them out of the picker but a hand-crafted POST would slip
    # through without this gate.
    if account.is_backtest:
        raise HTTPException(status_code=400, detail="Cannot import trades into a backtest account")
    import_currency = currency or account.currency or "USD"

    content = file.file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large (max 10MB)")
    original_fname = file.filename or ""
    fname = original_fname.lower()
    if fname.endswith(".zip"):
        raise HTTPException(status_code=400, detail="ZIP files are not supported. Please upload CSV or XLSX.")

    # ── Binance / Bybit / QUIK CSV detection ────────────────────────────────
    if fname.endswith(".csv") or fname.endswith(".txt"):
        try:
            preview = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                preview = content.decode("cp1251")
            except UnicodeDecodeError:
                preview = content.decode("utf-8", errors="replace")
        first_line = preview.split("\n", 1)[0]
        header_cols = [c.strip() for c in first_line.split(",")]
        if _is_binance_csv(header_cols):
            offset = tz_offset if tz_offset is not None else _extract_tz_offset(original_fname)
            return _import_binance_csv(db, content, account_id, import_currency, offset)
        if _is_bybit_csv(header_cols):
            return _import_bybit_csv(db, content, account_id, import_currency)
        if _is_tv_analytics_csv(header_cols):
            return _import_tv_analytics_csv(db, content, account_id, import_currency)
        if _is_ctrader_statement_csv(preview):
            return _import_ctrader_csv(db, content, account_id, import_currency)
        # QUIK: try semicolon and tab headers, or Lua format
        lines = [l.strip() for l in preview.split("\n") if l.strip()]
        if lines:
            semi_cols = [c.strip() for c in first_line.split(";")]
            tab_cols = [c.strip() for c in first_line.split("\t")]
            if _is_quik_csv(semi_cols) or _is_quik_csv(tab_cols) or _is_quik_lua(lines):
                return _import_quik(db, content, account_id, import_currency)

    # ── xlsx — try Binance format first, then MT5 ──────────────────────────
    if fname.endswith(".xlsx") or fname.endswith(".xls"):
        binance_csv = _extract_binance_xlsx_as_csv(content)
        if binance_csv is not None:
            offset = tz_offset if tz_offset is not None else _extract_tz_offset(original_fname)
            return _import_binance_csv(db, binance_csv, account_id, import_currency, offset)
        trades = _parse_xlsx_mt5(content, account_id)
        if not trades:
            raise HTTPException(status_code=400, detail="Не найдено сделок в файле")
        from ..db_utils import upsert, count_existing, get_account_user_id
        from ..models import Trade as TradeModel
        user_id = get_account_user_id(db, account_id)
        enforce_import_limits(db, user_id, len(trades))
        for t in trades:
            t["currency"] = import_currency
            t["user_id"] = user_id
            t.setdefault("source", "import")
            t["session"] = _calc_session(t.get("open_time"), acct_tz)
        with_ticket = [t for t in trades if t.get("mt5_ticket")]
        without_ticket = [t for t in trades if not t.get("mt5_ticket")]
        inserted = 0
        if with_ticket:
            from sqlalchemy import and_
            existing = (
                db.query(TradeModel)
                .filter(and_(TradeModel.user_id == user_id,
                             TradeModel.mt5_ticket.in_([t["mt5_ticket"] for t in with_ticket])))
                .count()
            )
            upsert(db, TradeModel, with_ticket, ["user_id", "mt5_ticket"],
                   ["exit_price", "close_time", "profit_loss", "commission", "swap", "status"])
            inserted += len(with_ticket) - existing
        inserted += _insert_ticketless_dedup(db, user_id, without_ticket)
        db.commit()
        return {"ok": True, "imported": inserted, "total": len(trades)}

    # ── MT4 HTML statement (real terminal or forex-simulator export) ────────
    # Detected by fingerprint, not extension, since simulators name the file
    # freely. Only Closed Transactions are imported; Open/Working rows are
    # reported via `skipped`.
    if _is_mt4_statement(content):
        trades, skipped = _parse_mt4_statement(content, account_id)
        # Drop rows missing any NOT NULL column so a malformed row can't 500 the
        # INSERT — mirrors the generic MT5 path below.
        required = ("symbol", "direction", "entry_price", "lots", "open_time")
        trades = [t for t in trades if all(t.get(k) is not None for k in required)]
        if not trades:
            raise HTTPException(status_code=400, detail="Не найдено сделок в файле")
        from ..db_utils import upsert, get_account_user_id
        from ..models import Trade as TradeModel
        user_id = get_account_user_id(db, account_id)
        enforce_import_limits(db, user_id, len(trades))
        for t in trades:
            t["currency"] = import_currency
            t["user_id"] = user_id
            t.setdefault("source", "import")
            t["session"] = _calc_session(t.get("open_time"), acct_tz)
        with_ticket = [t for t in trades if t.get("mt4_ticket")]
        without_ticket = [t for t in trades if not t.get("mt4_ticket")]
        inserted = 0
        if with_ticket:
            from sqlalchemy import and_
            existing = (
                db.query(TradeModel)
                .filter(and_(TradeModel.user_id == user_id,
                             TradeModel.mt4_ticket.in_([t["mt4_ticket"] for t in with_ticket])))
                .count()
            )
            upsert(db, TradeModel, with_ticket, ["user_id", "mt4_ticket"],
                   ["exit_price", "close_time", "profit_loss", "commission", "swap", "status"])
            inserted += len(with_ticket) - existing
        inserted += _insert_ticketless_dedup(db, user_id, without_ticket)
        db.commit()
        return {"ok": True, "imported": inserted, "total": len(trades), "skipped": skipped}

    if fname.endswith(".html") or fname.endswith(".htm") or content.lstrip()[:5].lower() in (b"<html", b"<!doc"):
        all_rows = _rows_from_html(content)
    elif fname.endswith(".xml") or content.lstrip()[:5] == b"<?xml":
        all_rows = _rows_from_xml(content)
    else:
        # CSV / TSV fallback
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("cp1251", errors="replace")
        delimiter = _detect_delimiter(text)
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        all_rows = [r for r in reader if any(c.strip() for c in r)]

    all_rows = [r for r in all_rows if any(c.strip() for c in r)]

    if not all_rows:
        raise HTTPException(status_code=400, detail="Файл пустой")

    # Find header row — skip comment/metadata rows at top
    header_idx = 0
    hmap: dict = {}
    for i, row in enumerate(all_rows):
        hmap = _map_headers(row)
        if len(hmap) >= 3:
            header_idx = i
            break

    if len(hmap) < 3:
        raise HTTPException(status_code=400, detail="Не удалось распознать заголовки. Поддерживаются форматы MT5: HTML отчёт и XML (Excel).")

    data_rows = all_rows[header_idx + 1:]
    data_rows = [r for r in data_rows if any(c.strip() for c in r)]

    is_deals = "deal" in hmap and "direction" in hmap
    if is_deals:
        trades = _parse_deals_format(data_rows, hmap, account_id)
    else:
        trades = _parse_positions_format(data_rows, hmap, account_id)

    if not trades:
        raise HTTPException(status_code=400, detail="Не найдено сделок в файле")

    # Drop rows that lack any of the NOT NULL columns — otherwise the INSERT
    # blows up with a 500 and the frontend can't recover. If this leaves zero
    # rows, surface a 400 so the UI can fall back to manual column mapping.
    required = ("symbol", "direction", "entry_price", "lots", "open_time")
    trades = [t for t in trades if all(t.get(k) is not None for k in required)]
    if not trades:
        raise HTTPException(status_code=400, detail="Не удалось распознать заголовки. Поддерживаются форматы MT5: HTML отчёт и XML (Excel).")

    from ..db_utils import upsert, insert_ignore, get_account_user_id
    from ..models import Trade as TradeModel
    user_id = get_account_user_id(db, account_id)
    enforce_import_limits(db, user_id, len(trades))

    for t in trades:
        t["currency"] = import_currency
        t["user_id"] = user_id
        t.setdefault("source", "import")
        t["session"] = _calc_session(t.get("open_time"), acct_tz)

    # Separate trades with and without mt5_ticket
    with_ticket = [t for t in trades if t.get("mt5_ticket")]
    without_ticket = [t for t in trades if not t.get("mt5_ticket")]

    inserted = 0
    if with_ticket:
        from sqlalchemy import and_
        existing = (
            db.query(TradeModel)
            .filter(and_(TradeModel.user_id == user_id,
                         TradeModel.mt5_ticket.in_([t["mt5_ticket"] for t in with_ticket])))
            .count()
        )
        upsert(db, TradeModel, with_ticket, ["user_id", "mt5_ticket"],
               ["exit_price", "close_time", "profit_loss", "commission", "swap", "status"])
        inserted += len(with_ticket) - existing

    inserted += _insert_ticketless_dedup(db, user_id, without_ticket)

    db.commit()
    return {"ok": True, "imported": inserted, "total": len(trades)}


def _import_binance_csv(db, content: bytes, account_id: int, import_currency: str, tz_offset: int = 0) -> dict:
    """Handle Binance Futures CSV import with dedup."""
    from ..db_utils import upsert, get_account_user_id
    from ..models import Trade as TradeModel
    from sqlalchemy import and_

    acct_tz = get_account_timezone(db, account_id)
    trades = _parse_binance_csv(content, account_id, tz_offset)
    if not trades:
        raise HTTPException(status_code=400, detail="Не найдено закрытых сделок в файле Binance")

    user_id = get_account_user_id(db, account_id)
    enforce_import_limits(db, user_id, len(trades))
    for t in trades:
        t["currency"] = import_currency
        t["user_id"] = user_id
        t["session"] = _calc_session(t.get("open_time"), acct_tz)

    # Phase 1: filter out trades that fuzzy-match existing API-synced trades
    match = _build_fuzzy_matcher(db, user_id, trades)
    new_trades = []
    skipped = 0
    for t in trades:
        if match(t):
            skipped += 1
        else:
            new_trades.append(t)

    if not new_trades:
        return {"ok": True, "imported": 0, "total": len(trades), "skipped": skipped}

    # Phase 2: upsert by (user_id, binance_trade_id) — same ticket across two
    # of the user's accounts won't duplicate, and different users are isolated.
    trade_ids = [t["binance_trade_id"] for t in new_trades]
    existing = (
        db.query(TradeModel)
        .filter(and_(TradeModel.user_id == user_id,
                     TradeModel.binance_trade_id.in_(trade_ids)))
        .count()
    )
    upsert(db, TradeModel, new_trades, ["user_id", "binance_trade_id"],
           ["exit_price", "close_time", "profit_loss", "commission", "status"])
    db.commit()

    inserted = len(new_trades) - existing
    return {"ok": True, "imported": inserted, "total": len(trades), "skipped": skipped}


# ── Bybit UM Transaction Log CSV import ───────────────────────────────────────


def _parse_bybit_csv(content: bytes, account_id: int) -> list[dict]:
    """
    Parse Bybit UM Transaction Log CSV into trade dicts.

    Filters Type=TRADE rows, groups CLOSE fills by OrderId.
    Cash Flow = realized P&L per fill. Fee Paid is negative (cost).
    Times are already in UTC.
    """
    from ..models import TradeDirection, TradeStatus

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("utf-8", errors="replace")

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return []

    field_map = {f.strip().lower(): f for f in reader.fieldnames}

    def g(row, key):
        return row.get(field_map.get(key, ""), "").strip()

    opening_fills = []
    closing_fills = []

    for row in reader:
        if g(row, "type") != "TRADE":
            continue
        action = g(row, "action")
        contract = g(row, "contract")
        if not contract:
            continue

        try:
            fill = {
                "time": datetime.strptime(g(row, "time").split(".")[0], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc),
                "symbol": contract,
                "side": g(row, "direction").upper(),
                "price": float(g(row, "filled price") or "0"),
                "qty": float(g(row, "quantity") or "0"),
                "fee": abs(float(g(row, "fee paid") or "0")),
                "pnl": float(g(row, "cash flow") or "0"),
                "order_id": g(row, "orderid"),
                "trade_id": g(row, "tradeid"),
            }
        except (ValueError, KeyError) as e:
            _log.debug(f"Skipping bad Bybit row: {e}")
            continue

        if fill["qty"] <= 0 or fill["price"] <= 0:
            continue

        if action == "OPEN":
            opening_fills.append(fill)
        elif action == "CLOSE":
            closing_fills.append(fill)

    if not closing_fills:
        return []

    from collections import defaultdict
    close_groups = defaultdict(list)
    for f in closing_fills:
        close_groups[f["order_id"]].append(f)

    # Opening fills per symbol for open_time matching
    opens_by_symbol = defaultdict(list)
    for f in opening_fills:
        opens_by_symbol[f["symbol"]].append(f)
    for sym in opens_by_symbol:
        opens_by_symbol[sym].sort(key=lambda x: x["time"])

    open_consumed = defaultdict(float)
    trades = []

    sorted_groups = sorted(close_groups.items(),
                           key=lambda kv: min(f["time"] for f in kv[1]))

    for order_id, fills in sorted_groups:
        symbol = fills[0]["symbol"]
        close_side = fills[0]["side"]

        total_qty = sum(f["qty"] for f in fills)
        total_pnl = sum(f["pnl"] for f in fills)
        total_fee = sum(f["fee"] for f in fills)
        close_time = max(f["time"] for f in fills)

        exit_price = sum(f["price"] * f["qty"] for f in fills) / total_qty if total_qty > 0 else 0

        # Direction: opposite of close side
        direction = "buy" if close_side == "SELL" else "sell"

        if total_qty > 0:
            if direction == "buy":
                entry_price = exit_price - (total_pnl / total_qty)
            else:
                entry_price = exit_price + (total_pnl / total_qty)
            entry_price = round(entry_price, 8)
        else:
            entry_price = exit_price

        # Find open_time
        open_time = close_time
        open_side = "BUY" if direction == "buy" else "SELL"
        remaining_qty = total_qty
        for of in opens_by_symbol.get(symbol, []):
            if of["side"] != open_side or of["time"] >= close_time:
                continue
            avail = of["qty"] - open_consumed.get(id(of), 0)
            if avail <= 0:
                continue
            if remaining_qty >= total_qty:
                open_time = of["time"]
            consume = min(avail, remaining_qty)
            open_consumed[id(of)] = open_consumed.get(id(of), 0) + consume
            remaining_qty -= consume
            if remaining_qty <= 1e-10:
                break

        if abs(total_pnl) < 0.01 and total_qty < 0.0001:
            continue

        trades.append({
            "account_id": account_id,
            "symbol": symbol,
            "direction": TradeDirection(direction),
            "status": TradeStatus.closed,
            "entry_price": round(entry_price, 8),
            "exit_price": round(exit_price, 8),
            "lots": round(total_qty, 8),
            "profit_loss": round(total_pnl, 2),
            "commission": -round(abs(total_fee), 2),
            "swap": 0.0,
            "open_time": open_time,
            "close_time": close_time,
            "bybit_order_id": order_id,
            "source": "import",
        })

    _log.info(f"[Bybit CSV] Parsed {len(trades)} trades from {len(closing_fills)} closing fills")
    return trades


def _import_quik(db, content: bytes, account_id: int, import_currency: str) -> dict:
    """Handle QUIK terminal CSV/TXT import with dedup."""
    from ..db_utils import upsert, get_account_user_id
    from ..models import Trade as TradeModel
    from sqlalchemy import and_

    executions = _parse_quik_executions(content)
    if not executions:
        raise HTTPException(status_code=400, detail="Не найдено сделок в файле QUIK")

    trades = _group_quik_executions(executions, account_id)
    if not trades:
        raise HTTPException(status_code=400, detail="Не удалось сгруппировать сделки QUIK")

    user_id = get_account_user_id(db, account_id)
    acct_tz = get_account_timezone(db, account_id)
    enforce_import_limits(db, user_id, len(trades))
    for t in trades:
        t["currency"] = import_currency
        t["user_id"] = user_id
        t["session"] = _calc_session(t.get("open_time"), acct_tz)

    # Phase 1: fuzzy dedup against existing trades (user-scoped)
    match = _build_fuzzy_matcher(db, user_id, trades)
    new_trades = []
    skipped = 0
    for t in trades:
        if match(t):
            skipped += 1
        else:
            new_trades.append(t)

    if not new_trades:
        return {"ok": True, "imported": 0, "total": len(trades), "skipped": skipped}

    # Phase 2: upsert by (user_id, quik_trade_num)
    with_key = [t for t in new_trades if t.get("quik_trade_num")]
    without_key = [t for t in new_trades if not t.get("quik_trade_num")]

    inserted = 0
    if with_key:
        trade_nums = [t["quik_trade_num"] for t in with_key]
        existing = (
            db.query(TradeModel)
            .filter(and_(TradeModel.user_id == user_id,
                         TradeModel.quik_trade_num.in_(trade_nums)))
            .count()
        )
        upsert(db, TradeModel, with_key, ["user_id", "quik_trade_num"],
               ["exit_price", "close_time", "profit_loss", "commission", "status"])
        inserted += len(with_key) - existing

    for t in without_key:
        db.add(TradeModel(**t))
        inserted += 1

    db.commit()
    return {"ok": True, "imported": inserted, "total": len(trades), "skipped": skipped}


# ─── TradingView-style analytics CSV ─────────────────────────────────────────

def _parse_tv_analytics_csv(content: bytes, account_id: int) -> list[dict]:
    """Parse a TV-style analytics CSV: one row per trade with rPnL / entryPrice
    / avgClosePrice / dateStart / dateEnd / pair / side / amount and similar
    columns. Symbols come prefixed (e.g. ``OANDA:XAUUSD``) — the prefix is
    stripped so the trade stores the bare instrument symbol.
    """
    from ..models import TradeDirection, TradeStatus

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("utf-8", errors="replace")

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return []
    field_map = {f.strip().lower(): f for f in reader.fieldnames}

    def g(row, key):
        return (row.get(field_map.get(key, ""), "") or "").strip()

    def _flt(v):
        if not v:
            return None
        v = v.replace(",", ".").replace(" ", "")
        try:
            return float(v)
        except ValueError:
            return None

    def _dt(v):
        v = v.strip()
        if not v:
            return None
        for fmt in ("%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S",
                    "%Y/%m/%d %H:%M",    "%Y-%m-%d %H:%M",
                    "%Y/%m/%d",          "%Y-%m-%d"):
            try:
                return datetime.strptime(v, fmt).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
        return None

    # buy/sell + long/short synonyms. The source ships side as "buy"/"sell" in
    # practice, but TV-flavored exports occasionally surface long/short — accept
    # both so we don't silently drop rows the user expected to import.
    _DIRECTION_MAP = {"buy": "buy", "long": "buy", "sell": "sell", "short": "sell"}

    trades = []
    for row in reader:
        symbol_raw = g(row, "pair")
        if not symbol_raw:
            continue
        # OANDA:XAUUSD → XAUUSD. rsplit defends against future formats with
        # nested namespaces (EXCHANGE:GROUP:SYMBOL → SYMBOL).
        symbol = symbol_raw.rsplit(":", 1)[-1] if ":" in symbol_raw else symbol_raw

        direction = _DIRECTION_MAP.get(g(row, "side").lower())
        if direction is None:
            continue

        entry = _flt(g(row, "entryprice"))
        exit_p = _flt(g(row, "avgcloseprice"))
        lots = _flt(g(row, "amount"))
        pnl = _flt(g(row, "rpnl"))
        # `initalSL` is the source's own typo — kept verbatim. If a future
        # export ever fixes it to `initialSL`, fall through to that.
        sl = _flt(g(row, "initalsl") or g(row, "initialsl"))
        tp = _flt(g(row, "idealtp"))
        open_time = _dt(g(row, "datestart"))
        close_time = _dt(g(row, "dateend"))
        deal_id = g(row, "id") or None

        if not entry or not lots or not open_time:
            continue

        # Source has no explicit status column — infer from completion fields.
        # A row with exit price, P&L, or close time is treated as closed; this
        # may misclassify rare rows where dateEnd is set on a still-open trade,
        # but the source never produces such rows in practice.
        status = "closed" if (exit_p is not None or pnl is not None or close_time) else "open"

        trades.append({
            "account_id": account_id,
            "symbol": symbol,
            "direction": TradeDirection(direction),
            "status": TradeStatus(status),
            "entry_price": entry,
            "exit_price": exit_p,
            "stop_loss": sl,
            "take_profit": tp,
            "lots": lots,
            "profit_loss": pnl,
            "commission": 0.0,
            "swap": 0.0,
            "open_time": open_time,
            "close_time": close_time,
            "external_id": deal_id,
            "source": "import",
        })
    return trades


def _import_tv_analytics_csv(db, content: bytes, account_id: int, import_currency: str) -> dict:
    """Handle TV-style analytics CSV import. Dedup by (user_id, external_id)
    when the row carries an id; fall back to fuzzy match otherwise."""
    from ..db_utils import upsert, get_account_user_id
    from ..models import Trade as TradeModel
    from sqlalchemy import and_

    acct_tz = get_account_timezone(db, account_id)
    trades = _parse_tv_analytics_csv(content, account_id)
    if not trades:
        raise HTTPException(status_code=400, detail="Не найдено сделок в файле")

    user_id = get_account_user_id(db, account_id)
    enforce_import_limits(db, user_id, len(trades))
    for t in trades:
        t["currency"] = import_currency
        t["user_id"] = user_id
        t["session"] = _calc_session(t.get("open_time"), acct_tz)

    with_ext = _dedup_by_external_id([t for t in trades if t.get("external_id")])
    without_ext = [t for t in trades if not t.get("external_id")]

    inserted = 0
    skipped = 0

    if with_ext:
        ext_ids = [t["external_id"] for t in with_ext]
        existing = (
            db.query(TradeModel)
            .filter(and_(TradeModel.user_id == user_id,
                         TradeModel.external_id.in_(ext_ids)))
            .count()
        )
        upsert(db, TradeModel, with_ext, ["user_id", "external_id"],
               ["exit_price", "close_time", "profit_loss", "commission", "swap",
                "stop_loss", "take_profit", "lots", "entry_price", "session", "status"])
        inserted += len(with_ext) - existing
        skipped += existing

    if without_ext:
        match = _build_fuzzy_matcher(db, user_id, [t for t in without_ext if t.get("close_time")])
        for t in without_ext:
            if t.get("close_time") and match(t):
                skipped += 1
                continue
            db.add(TradeModel(**t))
            inserted += 1

    db.commit()
    return {"ok": True, "imported": inserted, "total": len(trades), "skipped": skipped}


_CTRADER_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def _parse_ctrader_datetime(s: str, tz_offset_hours: int) -> Optional[datetime]:
    """Parse "16 Apr 2026 23:32:32.768" → aware UTC datetime.

    cTrader statements timestamp in the user's platform timezone (e.g. UTC+1)
    and advertise it in the column header. We subtract the offset to store UTC.
    """
    parts = s.strip().split()
    if len(parts) < 4:
        return None
    try:
        day = int(parts[0])
        month = _CTRADER_MONTHS.get(parts[1][:3].lower())
        year = int(parts[2])
        if month is None:
            return None
        t = parts[3]
        hms, _, frac = t.partition(".")
        h, m, sec = (int(x) for x in hms.split(":"))
        micro = int((frac + "000000")[:6]) if frac else 0
        naive = datetime(year, month, day, h, m, sec, micro)
        return (naive - timedelta(hours=tz_offset_hours)).replace(tzinfo=timezone.utc)
    except (ValueError, KeyError):
        return None


def _parse_ctrader_number(s: str) -> Optional[float]:
    """cTrader numbers use space as thousand separator: "99 868.67" → 99868.67."""
    if s is None:
        return None
    cleaned = s.replace("\u00a0", "").replace(" ", "").replace(",", "").strip()
    if not cleaned or cleaned == "—":
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _parse_ctrader_quantity(s: str) -> Optional[float]:
    """cTrader quantities look like "1 Lots" / "0.07 Lots"."""
    if not s:
        return None
    parts = s.strip().split()
    try:
        return float(parts[0].replace(",", ""))
    except (ValueError, IndexError):
        return None


def _parse_ctrader_statement(content: bytes) -> tuple[list[dict], str]:
    from ..models import TradeDirection, TradeStatus  # noqa
    """Parse cTrader Statement CSV's ``Deals`` section.

    Returns ``(trade_dicts, statement_currency)`` — the currency is pulled
    from the "Net XXX" column header so the caller can flag a mismatch
    against the account's base currency.
    """
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1251", errors="replace")

    reader = csv.reader(io.StringIO(text))
    rows = [r for r in reader if r and any(c.strip() for c in r)]

    # Find "Deals" marker, then header row, then data until next section.
    i = 0
    while i < len(rows) and rows[i][0].strip().lower() != "deals":
        i += 1
    if i >= len(rows):
        return [], "USD"
    i += 1
    if i >= len(rows):
        return [], "USD"
    header = [c.strip() for c in rows[i]]
    lower = [c.lower() for c in header]
    try:
        col_symbol = lower.index("symbol")
        col_dir = lower.index("opening direction")
        col_close_time = next(k for k, c in enumerate(lower) if c.startswith("closing time"))
        col_entry = lower.index("entry price")
        col_exit = lower.index("closing price")
        col_qty = lower.index("closing quantity")
        col_net = next(k for k, c in enumerate(lower) if c.startswith("net "))
    except (ValueError, StopIteration):
        return [], "USD"

    # Extract tz offset from "Closing Time (UTC+1)" header.
    tz_offset = 0
    import re
    m = re.search(r"UTC([+-]\d+)", header[col_close_time])
    if m:
        try:
            tz_offset = int(m.group(1))
        except ValueError:
            tz_offset = 0

    # Currency from "Net USD" / "Net EUR" header.
    currency = header[col_net].split()[-1].upper() if " " in header[col_net] else "USD"

    trades: list[dict] = []
    i += 1
    while i < len(rows):
        row = rows[i]
        first = row[0].strip() if row else ""
        if not first or first.lower() in ("transactions", "summary", "balance"):
            break
        # Skip the totals row (leading blank symbol cell, just a net sum).
        if not first and any(c.strip() for c in row):
            i += 1
            continue
        try:
            symbol = row[col_symbol].strip()
            raw_dir = row[col_dir].strip().lower()
            close_time = _parse_ctrader_datetime(row[col_close_time], tz_offset)
            entry = _parse_ctrader_number(row[col_entry])
            exit_price = _parse_ctrader_number(row[col_exit])
            lots = _parse_ctrader_quantity(row[col_qty])
            pnl = _parse_ctrader_number(row[col_net])
        except IndexError:
            i += 1
            continue

        if not symbol or close_time is None or entry is None or lots is None:
            i += 1
            continue

        direction = "buy" if raw_dir.startswith("b") else "sell"
        trades.append({
            "symbol": symbol,
            "direction": TradeDirection(direction),
            "status": TradeStatus.closed,
            "entry_price": entry,
            "exit_price": exit_price,
            "lots": lots,
            "profit_loss": pnl if pnl is not None else 0.0,
            "commission": 0.0,   # cTrader statement's Net is already net of fees
            "swap": 0.0,
            "open_time": close_time,   # statement has no open time; use close
            "close_time": close_time,
            "source": "import",
        })
        i += 1

    return trades, currency


def _import_ctrader_csv(db, content: bytes, account_id: int, import_currency: str) -> dict:
    """Import cTrader Statement CSV. Dedups against API-synced trades via the
    existing fuzzy matcher (symbol + close_time ± 120s + pnl ± 5%), since the
    statement doesn't expose deal/order IDs.
    """
    from ..db_utils import get_account_user_id
    from ..models import Trade as TradeModel

    acct_tz = get_account_timezone(db, account_id)
    trades, stmt_currency = _parse_ctrader_statement(content)
    if not trades:
        raise HTTPException(status_code=400, detail="Не найдено сделок в cTrader Statement")

    user_id = get_account_user_id(db, account_id)
    enforce_import_limits(db, user_id, len(trades))
    for t in trades:
        t["account_id"] = account_id
        t["user_id"] = user_id
        t["currency"] = import_currency
        t["session"] = _calc_session(t.get("open_time"), acct_tz)

    match = _build_fuzzy_matcher(db, user_id, trades)
    skipped = 0
    inserted = 0
    for t in trades:
        if match(t):
            skipped += 1
            continue
        db.add(TradeModel(**t))
        inserted += 1
    db.commit()
    return {
        "ok": True,
        "imported": inserted,
        "total": len(trades),
        "skipped": skipped,
        "statement_currency": stmt_currency,
    }


def _import_bybit_csv(db, content: bytes, account_id: int, import_currency: str) -> dict:
    """Handle Bybit UM Transaction Log CSV import with dedup."""
    from ..db_utils import upsert, get_account_user_id
    from ..models import Trade as TradeModel
    from sqlalchemy import and_

    acct_tz = get_account_timezone(db, account_id)
    trades = _parse_bybit_csv(content, account_id)
    if not trades:
        raise HTTPException(status_code=400, detail="Не найдено закрытых сделок в файле Bybit")

    user_id = get_account_user_id(db, account_id)
    enforce_import_limits(db, user_id, len(trades))
    for t in trades:
        t["currency"] = import_currency
        t["user_id"] = user_id
        t["session"] = _calc_session(t.get("open_time"), acct_tz)

    # Phase 1: fuzzy dedup against existing API-synced trades (user-scoped)
    match = _build_fuzzy_matcher(db, user_id, trades)
    new_trades = []
    skipped = 0
    for t in trades:
        if match(t):
            skipped += 1
        else:
            new_trades.append(t)

    if not new_trades:
        return {"ok": True, "imported": 0, "total": len(trades), "skipped": skipped}

    # Phase 2: upsert by (user_id, bybit_order_id)
    order_ids = [t["bybit_order_id"] for t in new_trades]
    existing = (
        db.query(TradeModel)
        .filter(and_(TradeModel.user_id == user_id,
                     TradeModel.bybit_order_id.in_(order_ids)))
        .count()
    )
    upsert(db, TradeModel, new_trades, ["user_id", "bybit_order_id"],
           ["exit_price", "close_time", "profit_loss", "commission", "status"])
    db.commit()

    inserted = len(new_trades) - existing
    return {"ok": True, "imported": inserted, "total": len(trades), "skipped": skipped}


# ── Manual column mapping import ──────────────────────────────────────────────

def _read_file_rows(content: bytes, fname: str) -> list[list[str]]:
    """Read CSV/XLSX/TSV into a list of string rows (header + data)."""
    if fname.endswith(".xlsx") or fname.endswith(".xls"):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
        ws = wb[wb.sheetnames[0]]
        rows = []
        for row in ws.iter_rows(values_only=True):
            cells = [str(c).strip() if c is not None else "" for c in row]
            if any(cells):
                rows.append(cells)
        wb.close()
        return rows
    # CSV/TSV
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1251", errors="replace")
    delimiter = _detect_delimiter(text)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    return [r for r in reader if any(c.strip() for c in r)]


@router.post("/preview-csv")
def preview_csv(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Parse file headers and return sample rows for manual column mapping."""
    # Read-only, but it parses the whole file in memory (openpyxl inflates an
    # XLSX fully) — bound it so a scripted loop (incl. a demo session) can't
    # burn CPU/RAM for free.
    enforce_rate_limit_key(preview_limiter, rate_limit_key(user, request))
    content = file.file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large (max 10MB)")
    fname = (file.filename or "").lower()
    if fname.endswith(".zip"):
        raise HTTPException(status_code=400, detail="ZIP files are not supported. Please upload CSV or XLSX.")

    rows = _read_file_rows(content, fname)
    if not rows:
        raise HTTPException(status_code=400, detail="Empty file")

    # Find the header row — first row with 3+ non-empty cells
    header_idx = 0
    for i, row in enumerate(rows):
        non_empty = sum(1 for c in row if c.strip())
        if non_empty >= 3:
            header_idx = i
            break

    headers = [c.strip() for c in rows[header_idx]]
    data_rows = rows[header_idx + 1:]
    sample = data_rows[:5]  # first 5 data rows for preview
    total = len(data_rows)

    # For each column we return up to 5 distinct non-empty values (preview for
    # enum-like columns like `direction`), plus two flags that let the UI:
    #   - warn when a column is clearly not enum-like (truncated),
    #   - warn when a column has repeated values — relevant for Trade ID
    #     mapping, where Order ID repeats across fills and would silently
    #     merge rows via the composite unique index.
    # Case-insensitive dedup, original casing of the first occurrence wins.
    _UNIQUE_CAP = 5
    unique_values: list[list[str]] = []
    unique_values_truncated: list[bool] = []
    unique_values_has_duplicates: list[bool] = []
    for col_i in range(len(headers)):
        seen: set[str] = set()
        preview_values: list[str] = []
        has_duplicates = False
        for row in data_rows:
            if col_i >= len(row):
                continue
            v = row[col_i].strip()
            if not v:
                continue
            key = v.lower()
            if key in seen:
                has_duplicates = True
                continue
            seen.add(key)
            if len(preview_values) < _UNIQUE_CAP:
                preview_values.append(v)
        unique_values.append(preview_values)
        unique_values_truncated.append(len(seen) > _UNIQUE_CAP)
        unique_values_has_duplicates.append(has_duplicates)

    return {
        "headers": headers,
        "sample_rows": sample,
        "row_count": total,
        "unique_values": unique_values,
        "unique_values_truncated": unique_values_truncated,
        "unique_values_has_duplicates": unique_values_has_duplicates,
    }


# Mappable trade fields with user-friendly labels
_MAPPABLE_FIELDS = [
    {"key": "symbol", "label": "Symbol", "required": True},
    {"key": "direction", "label": "Direction (buy/sell)", "required": True},
    {"key": "entry_price", "label": "Entry Price", "required": True},
    {"key": "exit_price", "label": "Exit Price", "required": False},
    {"key": "lots", "label": "Lots / Volume", "required": True},
    {"key": "profit_loss", "label": "Profit / Loss", "required": False},
    {"key": "commission", "label": "Commission", "required": False},
    {"key": "swap", "label": "Swap", "required": False},
    {"key": "open_time", "label": "Open Time", "required": True},
    {"key": "close_time", "label": "Close Time", "required": False},
    {"key": "stop_loss", "label": "Stop Loss", "required": False},
    {"key": "take_profit", "label": "Take Profit", "required": False},
    # Optional broker/exchange trade ID. When mapped, enables exact dedup on
    # re-import (upsert by (user_id, external_id)) instead of fuzzy matching.
    {"key": "external_id", "label": "Trade ID", "required": False},
]


@router.get("/mappable-fields")
def get_mappable_fields(user: User = Depends(get_current_user)):
    """Return the list of trade fields available for manual mapping."""
    return _MAPPABLE_FIELDS


@router.post("/import-mapped")
def import_mapped(
    account_id: int,
    currency: str = Query("USD", max_length=10),
    file: UploadFile = File(...),
    mapping: str = "{}",
    direction_values: str = "{}",
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Import trades using a user-defined column mapping.

    ``direction_values`` is a JSON map ``{raw_value: "buy"|"sell"}`` applied
    case-insensitively when ``direction`` is mapped to a column. Required
    whenever direction is mapped to a real column — every distinct value in
    that column must appear here, otherwise the row is rejected.
    """
    import json as _json
    check_not_demo(user)
    enforce_rate_limit(trade_import_limiter, user.id)
    account = _check_account(account_id, user, db)
    acct_tz = account.timezone
    # Mirror the same backtest-account gate as /import-csv. Backtest accounts
    # are populated by the replay engine; importing through mapped-CSV would
    # corrupt their equity math.
    if account.is_backtest:
        raise HTTPException(status_code=400, detail="Cannot import trades into a backtest account")
    import_currency = currency or account.currency or "USD"

    try:
        col_map = _json.loads(mapping)  # {our_field: "their_column_name"}
    except _json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid mapping JSON")

    try:
        raw_dir_values = _json.loads(direction_values)
    except _json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid direction_values JSON")
    dir_value_map: dict[str, str] = {}
    for k, v in raw_dir_values.items():
        if v not in ("buy", "sell"):
            raise HTTPException(status_code=400, detail=f"direction_values must map to 'buy' or 'sell', got {v!r}")
        dir_value_map[str(k).strip().lower()] = v

    # Validate required fields
    for f in _MAPPABLE_FIELDS:
        if f["required"] and f["key"] not in col_map:
            raise HTTPException(status_code=400, detail=f"Missing required mapping: {f['label']}")

    content = file.file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large (max 10MB)")
    fname = (file.filename or "").lower()
    if fname.endswith(".zip"):
        raise HTTPException(status_code=400, detail="ZIP files are not supported. Please upload CSV or XLSX.")
    rows = _read_file_rows(content, fname)
    if not rows:
        raise HTTPException(status_code=400, detail="Empty file")

    # Find header row
    header_idx = 0
    for i, row in enumerate(rows):
        non_empty = sum(1 for c in row if c.strip())
        if non_empty >= 3:
            header_idx = i
            break

    headers = [c.strip() for c in rows[header_idx]]
    data_rows = rows[header_idx + 1:]

    # Build column index: our_field → column_index
    col_idx = {}
    for our_field, their_col in col_map.items():
        if their_col.startswith("__"):  # special values like __all_buy__, __all_sell__
            continue
        try:
            col_idx[our_field] = headers.index(their_col)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Column '{their_col}' not found in file")

    def _cell(row, field):
        idx = col_idx.get(field)
        if idx is None or idx >= len(row):
            return None
        v = row[idx].strip()
        return v if v else None

    def _float(row, field):
        v = _cell(row, field)
        if v is None:
            return None
        # Clean common formatting
        v = v.replace(",", ".").replace(" ", "").replace("$", "").replace("€", "").replace("₽", "")
        try:
            return float(v)
        except ValueError:
            return None

    def _parse_dt(v):
        if not v:
            return None
        v = v.strip()
        for fmt in [
            "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y.%m.%d %H:%M:%S",
            "%Y/%m/%d %H:%M:%S",
            "%d.%m.%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%m/%d/%Y %H:%M:%S",
            "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M",
            "%d.%m.%Y %H:%M", "%Y-%m-%d", "%Y/%m/%d", "%d.%m.%Y",
            "%y-%m-%d %H:%M:%S",
        ]:
            try:
                return datetime.strptime(v, fmt).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
        return None

    def _direction_from_column(raw: str | None) -> str | None:
        """Resolve a direction column cell via the user-supplied value map.
        Returns 'buy'/'sell' or None if the value is missing or unmapped —
        in which case the row should be skipped."""
        if not raw:
            return None
        return dir_value_map.get(raw.strip().lower())

    from ..models import Trade as TradeModel, TradeDirection, TradeStatus

    trades = []
    skipped = 0
    for row in data_rows:
        if not any(c.strip() for c in row):
            continue

        symbol = _cell(row, "symbol")
        entry = _float(row, "entry_price")
        lots = 1.0 if col_map.get("lots") == "__all_one__" else _float(row, "lots")
        if col_map.get("open_time") == "__now__":
            open_time = datetime.now(timezone.utc)
        else:
            open_time = _parse_dt(_cell(row, "open_time"))

        if not symbol or not entry or not lots or not open_time:
            skipped += 1
            continue

        dir_val = col_map.get("direction", "")
        if dir_val == "__all_buy__":
            direction = "buy"
        elif dir_val == "__all_sell__":
            direction = "sell"
        else:
            direction = _direction_from_column(_cell(row, "direction"))
            if direction is None:
                skipped += 1
                continue
        exit_price = _float(row, "exit_price")
        pl = _float(row, "profit_loss")
        sl = _float(row, "stop_loss")
        tp = _float(row, "take_profit")
        close_time = _parse_dt(_cell(row, "close_time"))
        # Stored negative (cost) so net PnL = profit_loss + commission + swap
        # works — broker files usually list the fee as a positive number.
        # Swap stays verbatim: positive swap is legitimate income.
        commission = -abs(_float(row, "commission") or 0)
        swap = _float(row, "swap") or 0

        status = "closed" if (exit_price or pl is not None or close_time) else "open"

        trades.append({
            "account_id": account_id,
            "user_id": user.id,
            "symbol": symbol,
            "direction": TradeDirection(direction),
            "status": TradeStatus(status),
            "entry_price": entry,
            "exit_price": exit_price,
            "stop_loss": sl if sl and sl != 0 else None,
            "take_profit": tp if tp and tp != 0 else None,
            "lots": lots,
            "profit_loss": round(pl, 2) if pl is not None else None,
            "commission": round(commission, 2),
            "swap": round(swap, 2),
            "open_time": open_time,
            "close_time": close_time,
            "currency": import_currency,
            "source": "import",
            "session": _calc_session(open_time, acct_tz),
            "notes": _cell(row, "notes"),
            "setup": _cell(row, "setup"),
            "timeframe": _cell(row, "timeframe"),
            "external_id": _cell(row, "external_id"),
        })

    if not trades:
        raise HTTPException(status_code=400, detail=f"No valid trades found ({skipped} rows skipped due to missing data)")

    enforce_import_limits(db, user.id, len(trades))

    # Split by whether external_id is present. Trades with an ID get exact
    # upsert semantics — re-importing the same file produces zero new rows.
    # Trades without still use the fuzzy (close_time + P&L) heuristic.
    from ..db_utils import upsert as _upsert
    from sqlalchemy import and_

    with_ext = _dedup_by_external_id([t for t in trades if t.get("external_id")])
    without_ext = [t for t in trades if not t.get("external_id")]

    imported = 0
    if with_ext:
        ext_ids = [t["external_id"] for t in with_ext]
        existing = (
            db.query(TradeModel)
            .filter(and_(TradeModel.user_id == user.id,
                         TradeModel.external_id.in_(ext_ids)))
            .count()
        )
        _upsert(db, TradeModel, with_ext, ["user_id", "external_id"],
                ["exit_price", "close_time", "profit_loss", "commission",
                 "swap", "status"])
        imported += len(with_ext) - existing

    dedup_skipped = 0
    match = _build_fuzzy_matcher(db, user.id, [t for t in without_ext if t.get("close_time")])
    for t in without_ext:
        if t.get("close_time") and match(t):
            dedup_skipped += 1
            continue
        db.add(TradeModel(**t))
        imported += 1

    db.commit()
    return {
        "ok": True,
        "imported": imported,
        "total": len(trades),
        "skipped": dedup_skipped,
        "parse_skipped": skipped,
    }


# ── Trade Images ───────────────────────────────────────────────────────────────

def _get_trade_for_user(trade_id: int, user: User, db: Session) -> Trade:
    user_account_ids = [a.id for a in db.query(Account.id).filter(Account.user_id == user.id).all()]
    trade = db.query(Trade).filter(Trade.id == trade_id, Trade.account_id.in_(user_account_ids)).first()
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found")
    return trade


@router.post("/{trade_id}/images", response_model=List[TradeImageOut])
def upload_trade_images(
    trade_id: int,
    files: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    check_not_demo(user)
    enforce_rate_limit(image_upload_limiter, user.id)
    _get_trade_for_user(trade_id, user, db)

    # Cap images per trade. Enforced as "how many more may be added" against the
    # current count, so a trade that already holds more than MAX_IMAGES_PER_TRADE
    # (e.g. created before this cap) keeps its existing images — it just can't
    # grow. This also bounds files-per-request, closing the unbounded-file-list
    # disk-fill vector.
    existing = db.query(TradeImage).filter(TradeImage.trade_id == trade_id).count()
    remaining = MAX_IMAGES_PER_TRADE - existing
    if remaining <= 0:
        raise HTTPException(
            status_code=400,
            detail=f"Maximum {MAX_IMAGES_PER_TRADE} images per trade reached",
        )
    if len(files) > remaining:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Can add only {remaining} more image(s) "
                f"(max {MAX_IMAGES_PER_TRADE} per trade)"
            ),
        )

    from ..config import settings
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024

    saved = []
    for file in files:
        if not file.content_type or not file.content_type.startswith("image/"):
            raise HTTPException(status_code=400, detail=f"Only images allowed, got {file.content_type}")
        # Reject oversize uploads BEFORE pulling the whole (disk-spooled) part
        # into memory. Starlette populates .size from the parsed multipart part;
        # the len(data) check stays as a fallback if .size is unavailable.
        if file.size is not None and file.size > max_bytes:
            raise HTTPException(status_code=400, detail=f"File too large (max {settings.MAX_UPLOAD_SIZE_MB}MB)")
        data = file.file.read()
        if len(data) > max_bytes:
            raise HTTPException(status_code=400, detail=f"File too large (max {settings.MAX_UPLOAD_SIZE_MB}MB)")
        data, ext = compress_image(data)
        filename = f"{trade_id}_{uuid.uuid4().hex}{ext}"
        dest = UPLOADS_DIR / filename
        dest.write_bytes(data)
        img = TradeImage(trade_id=trade_id, file_path=filename)
        db.add(img)
        db.flush()
        saved.append(img)

    db.commit()
    for img in saved:
        db.refresh(img)
    return saved


@router.delete("/{trade_id}/images/{image_id}", status_code=204)
def delete_trade_image(
    trade_id: int,
    image_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    check_not_demo(user)
    _get_trade_for_user(trade_id, user, db)
    img = db.query(TradeImage).filter(TradeImage.id == image_id, TradeImage.trade_id == trade_id).first()
    if not img:
        raise HTTPException(status_code=404, detail="Image not found")
    file_path = UPLOADS_DIR / img.file_path
    if file_path.exists():
        file_path.unlink()
    db.delete(img)
    db.commit()


# (import-templates endpoints moved above the `/{trade_id}` catch-all)
