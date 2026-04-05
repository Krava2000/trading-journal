"""
Seed a demo user with realistic trading data so visitors can explore the app.
All values are deterministic — no random calls — so the demo is consistent.
"""

from datetime import datetime, timezone, timedelta
from sqlalchemy.orm import Session

from .models import (
    User, Account, AccountType, Trade, TradeDirection, TradeStatus,
    Confluence, TradeConfluence, Rule, TradeRuleCheck, Goal,
    DailyNote, TradeImage, Subscription,
)
from .auth import hash_password

DEMO_USERNAME = "demo"
DEMO_EMAIL = "demo@tradelens.app"
DEMO_PASSWORD = "demo1234"


def _dt(year: int, month: int, day: int, hour: int = 9, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


# ── Trade definitions ────────────────────────────────────────────────────────
# Each tuple: (symbol, direction, lots, entry, exit, sl, tp, profit, pips,
#              open_time, close_time, status, commission, swap,
#              classification, session, execution_score, setup, notes,
#              timeframe, entry_quality, exit_reason, market_context, emotion)

_TRADES = [
    # ── February 2026 ──────────────────────────────────────────────
    ("XAUUSD", "buy",  1.0,  2012.50, 2028.70, 2005.00, 2030.00,  1620.0,  162.0, _dt(2026,2,2,8,15),  _dt(2026,2,2,14,40),  "closed", -7.0,  0.0,  "A",  "london",   5, "Breakout",  "Clean breakout above Asian range. Strong momentum.", "H1", "exact", "hit_tp", "breakout", "confident"),
    ("XAUUSD", "sell", 0.5,  2035.20, 2042.80, 2045.00, 2020.00,  -380.0,  -76.0, _dt(2026,2,3,9,30),  _dt(2026,2,3,11,15),  "closed", -3.5,  0.0,  "B",  "london",   3, "Reversal",  "Premature short. Should have waited for confirmation.", "M15", "early", "hit_sl", "trend", "impatient"),
    ("EURUSD", "buy",  2.0,  1.0832,  1.0871,  1.0810,  1.0880,    780.0,   39.0, _dt(2026,2,4,14,0),  _dt(2026,2,4,19,30),  "closed", -5.0,  0.0,  "A",  "new_york", 4, "Trend cont", "NY session continuation of London move. Great entry.", "H1", "ok", "manual_profit", "trend", "calm"),
    ("XAUUSD", "buy",  0.8,  2041.00, 2057.30, 2033.00, 2060.00,  1304.0,  163.0, _dt(2026,2,5,8,45),  _dt(2026,2,5,16,0),   "closed", -5.6,  0.0,  "A",  "london",   5, "Key Level",  "Bounce off weekly support. Textbook setup.", "H4", "exact", "hit_tp", "reversal", "confident"),
    ("XAUUSD", "sell", 0.3,  2055.00, 2061.40, 2065.00, 2040.00,  -192.0,  -64.0, _dt(2026,2,6,10,0),  _dt(2026,2,6,12,30),  "closed", -2.1,  0.0,  None, "london",   3, "Counter-trend", "Fought the trend. Bad idea.", "M15", "late", "hit_sl", "trend", "frustrated"),
    ("US500.cash", "buy", 0.5, 5945.00, 5982.00, 5920.00, 5990.00, 185.0, 37.0, _dt(2026,2,7,15,30), _dt(2026,2,7,20,0), "closed", -4.0, 0.0, "A", "new_york", 4, "Pullback", "Bought the dip at rising trendline support.", "H1", "ok", "manual_profit", "trend", "calm"),
    ("XAUUSD", "buy",  1.0,  2048.50, 2063.90, 2040.00, 2065.00,  1540.0,  154.0, _dt(2026,2,10,9,0),  _dt(2026,2,10,15,20), "closed", -7.0,  0.0,  "A",  "london",   5, "Fibo retracement", "Entry at 61.8% fib of previous swing.", "H1", "exact", "hit_tp", "trend", "confident"),
    ("BTCUSD", "buy",  0.2,  87500.0, 89200.0, 86000.0, 90000.0,   340.0,  170.0, _dt(2026,2,10,20,0), _dt(2026,2,11,8,0),  "closed", -8.0,  0.0,  "B",  "new_york", 3, "Breakout",  "BTC broke above consolidation range overnight.", "H4", "ok", "manual_profit", "breakout", "calm"),
    ("XAUUSD", "sell", 0.5,  2070.00, 2058.30, 2080.00, 2055.00,   585.0,  117.0, _dt(2026,2,11,9,15), _dt(2026,2,11,14,0),  "closed", -3.5,  0.0,  "A",  "london",   4, "Reversal",  "Double top on H1. Clean rejection.", "H1", "ok", "hit_tp", "reversal", "calm"),
    ("EURUSD", "sell", 1.5,  1.0905,  1.0878,  1.0930,  1.0870,    405.0,   27.0, _dt(2026,2,12,14,30), _dt(2026,2,12,18,45), "closed", -4.0,  0.0,  None, "new_york", 4, "Trend cont", "Dollar strength after CPI. Followed momentum.", "M30", "ok", "manual_profit", "trend", "focused"),
    ("XAUUSD", "buy",  0.5,  2055.00, 2049.80, 2045.00, 2075.00,  -260.0,  -52.0, _dt(2026,2,13,8,30), _dt(2026,2,13,10,45), "closed", -3.5,  0.0,  "B",  "london",   3, "Key Level",  "Anticipated bounce that never came. Cut early.", "M15", "late", "manual_fear", "flat", "anxious"),
    ("XAUUSD", "sell", 1.0,  2062.00, 2072.50, 2075.00, 2045.00,  -1050.0, -105.0, _dt(2026,2,14,9,0),  _dt(2026,2,14,11,30), "closed", -7.0,  0.0,  "C",  "london",   2, "Counter-trend", "Revenge trade after morning loss. Terrible.", "M5", "early", "hit_sl", "trend", "angry"),
    ("XAUUSD", "buy",  0.8,  2075.00, 2091.20, 2065.00, 2095.00,  1296.0,  162.0, _dt(2026,2,17,8,15), _dt(2026,2,17,16,30), "closed", -5.6,  0.0,  "A",  "london",   5, "Trend cont", "Continuation after pullback to 20 EMA.", "H1", "exact", "hit_tp", "trend", "confident"),
    ("US500.cash", "sell", 0.3, 6050.00, 6020.00, 6075.00, 6010.00, 90.0, 30.0, _dt(2026,2,18,15,0), _dt(2026,2,18,19,30), "closed", -2.5, 0.0, None, "new_york", 4, "Reversal", "Short at resistance after failed breakout.", "H1", "ok", "manual_profit", "reversal", "calm"),
    ("XAUUSD", "buy",  0.5,  2088.00, 2079.50, 2078.00, 2100.00,  -425.0,  -85.0, _dt(2026,2,19,9,30), _dt(2026,2,19,11,0),  "closed", -3.5,  0.0,  "B",  "london",   3, "Fibo retracement", "Stopped out by a few pips before reversing.", "M30", "ok", "hit_sl", "flat", "frustrated"),
    ("EURUSD", "buy",  1.0,  1.0845,  1.0882,  1.0820,  1.0890,    370.0,   37.0, _dt(2026,2,20,14,0), _dt(2026,2,20,19,0),  "closed", -3.0,  0.0,  "A",  "new_york", 4, "Pullback",  "Pulled back to previous resistance turned support.", "H1", "ok", "manual_profit", "trend", "calm"),
    ("XAUUSD", "sell", 0.3,  2095.00, 2089.20, 2102.00, 2080.00,   174.0,   58.0, _dt(2026,2,21,10,0), _dt(2026,2,21,13,30), "closed", -2.1,  0.0,  None, "london",   3, "Scalp",     "Quick scalp at round number resistance.", "M15", "ok", "manual_profit", "flat", "calm"),
    ("BTCUSD", "sell", 0.1,  91500.0, 93200.0, 94000.0, 89000.0,  -170.0, -170.0, _dt(2026,2,24,16,0), _dt(2026,2,24,22,0),  "closed", -5.0,  0.0,  "C",  "new_york", 2, "Counter-trend", "Tried to short the rally. Stopped out.", "H1", "early", "hit_sl", "trend", "greedy"),
    ("XAUUSD", "buy",  1.0,  2082.00, 2098.50, 2072.00, 2100.00,  1650.0,  165.0, _dt(2026,2,25,8,0),  _dt(2026,2,25,15,45), "closed", -7.0,  0.0,  "A",  "london",   5, "Breakout",  "London session breakout. Perfect execution.", "H1", "exact", "hit_tp", "breakout", "confident"),
    ("XAUUSD", "sell", 0.5,  2100.00, 2106.80, 2110.00, 2085.00,  -340.0,  -68.0, _dt(2026,2,26,9,30), _dt(2026,2,26,11,0),  "closed", -3.5,  0.0,  "B",  "london",   3, "Reversal",  "Too early on the reversal call.", "M15", "early", "hit_sl", "trend", "impatient"),
    ("XAUUSD", "buy",  0.8,  2095.00, 2108.40, 2087.00, 2110.00,  1072.0,  134.0, _dt(2026,2,27,8,30), _dt(2026,2,27,16,0),  "closed", -5.6,  0.0,  "A",  "london",   4, "Trend cont", "Pullback entry in strong uptrend.", "H1", "ok", "hit_tp", "trend", "focused"),

    # ── March 2026 ──────────────────────────────────────────────────
    ("XAUUSD", "buy",  1.0,  2105.00, 2118.30, 2095.00, 2120.00,  1330.0,  133.0, _dt(2026,3,2,8,15),  _dt(2026,3,2,14,0),   "closed", -7.0,  0.0,  "A",  "london",   5, "Key Level",  "Bounce off weekly pivot. Clean entry.", "H1", "exact", "hit_tp", "trend", "confident"),
    ("EURUSD", "sell", 1.0,  1.0920,  1.0895,  1.0945,  1.0890,    250.0,   25.0, _dt(2026,3,3,14,30), _dt(2026,3,3,18,0),   "closed", -3.0,  0.0,  None, "new_york", 4, "Trend cont", "Dollar bid on NFP day. Followed the flow.", "M30", "ok", "manual_profit", "trend", "calm"),
    ("XAUUSD", "sell", 0.5,  2122.00, 2110.50, 2132.00, 2108.00,   575.0,  115.0, _dt(2026,3,4,9,0),   _dt(2026,3,4,14,30),  "closed", -3.5,  0.0,  "A",  "london",   4, "Reversal",  "Bearish engulfing at resistance zone.", "H4", "ok", "hit_tp", "reversal", "focused"),
    ("XAUUSD", "buy",  0.3,  2108.00, 2101.50, 2098.00, 2125.00,  -195.0,  -65.0, _dt(2026,3,5,10,0),  _dt(2026,3,5,11,45),  "closed", -2.1,  0.0,  "B",  "london",   3, "Pullback",  "Bought too early into the pullback.", "M15", "early", "hit_sl", "flat", "anxious"),
    ("US500.cash", "buy", 0.5, 6010.00, 6055.00, 5985.00, 6060.00, 225.0, 45.0, _dt(2026,3,6,15,30), _dt(2026,3,6,20,0), "closed", -4.0, 0.0, "A", "new_york", 4, "Key Level", "Bought at double bottom support.", "H1", "ok", "hit_tp", "reversal", "calm"),
    ("XAUUSD", "buy",  1.0,  2098.00, 2085.30, 2083.00, 2115.00,  -1270.0, -127.0, _dt(2026,3,9,8,30),  _dt(2026,3,9,10,15),  "closed", -7.0,  0.0,  "C",  "london",   2, "Breakout",  "False breakout. Got trapped.", "M15", "late", "hit_sl", "flat", "frustrated"),
    ("XAUUSD", "sell", 0.5,  2088.00, 2074.60, 2098.00, 2070.00,   670.0,  134.0, _dt(2026,3,10,9,0),  _dt(2026,3,10,15,0),  "closed", -3.5,  0.0,  "A",  "london",   5, "Trend cont", "Shorted the new downtrend. Held patiently.", "H1", "exact", "hit_tp", "trend", "patient"),
    ("BTCUSD", "buy",  0.2,  88500.0, 91300.0, 87000.0, 92000.0,   560.0,  280.0, _dt(2026,3,11,20,0), _dt(2026,3,12,10,0),  "closed", -8.0,  0.0,  "B",  "new_york", 3, "Breakout",  "BTC broke resistance. Held overnight.", "H4", "ok", "manual_profit", "breakout", "calm"),
    ("XAUUSD", "buy",  0.8,  2070.00, 2086.80, 2060.00, 2090.00,  1344.0,  168.0, _dt(2026,3,12,8,15), _dt(2026,3,12,16,30), "closed", -5.6,  0.0,  "A",  "london",   5, "Fibo retracement", "Perfect 61.8 fib entry. Great R:R.", "H1", "exact", "hit_tp", "trend", "confident"),
    ("EURUSD", "buy",  1.5,  1.0860,  1.0842,  1.0830,  1.0900,   -270.0,  -18.0, _dt(2026,3,13,14,0), _dt(2026,3,13,16,30), "closed", -4.0,  0.0,  "B",  "new_york", 3, "Trend cont", "Failed to account for FOMC positioning.", "M30", "ok", "hit_sl", "flat", "anxious"),
    ("XAUUSD", "sell", 1.0,  2090.00, 2098.20, 2100.00, 2075.00,  -820.0,  -82.0, _dt(2026,3,16,9,0),  _dt(2026,3,16,11,30), "closed", -7.0,  0.0,  None, "london",   3, "Counter-trend", "Tried to catch the top. Bad timing.", "M15", "early", "hit_sl", "trend", "impatient"),
    ("XAUUSD", "buy",  0.5,  2095.00, 2112.70, 2085.00, 2115.00,   885.0,  177.0, _dt(2026,3,17,8,30), _dt(2026,3,17,15,0),  "closed", -3.5,  0.0,  "A",  "london",   5, "Key Level",  "Strong bounce off ascending trendline.", "H1", "exact", "hit_tp", "trend", "confident"),
    ("XAUUSD", "sell", 0.3,  2115.00, 2108.40, 2122.00, 2100.00,   198.0,   66.0, _dt(2026,3,18,10,0), _dt(2026,3,18,13,0),  "closed", -2.1,  0.0,  None, "london",   4, "Scalp",     "Quick intraday scalp at resistance.", "M15", "ok", "manual_profit", "flat", "calm"),
    ("US500.cash", "sell", 0.3, 6085.00, 6098.00, 6100.00, 6060.00, -39.0, -13.0, _dt(2026,3,19,15,30), _dt(2026,3,19,17,0), "closed", -2.5, 0.0, "B", "new_york", 3, "Reversal", "Tight stop got clipped.", "M30", "ok", "hit_sl", "trend", "frustrated"),
    ("XAUUSD", "buy",  1.0,  2100.00, 2118.50, 2090.00, 2120.00,  1850.0,  185.0, _dt(2026,3,20,8,0),  _dt(2026,3,20,16,0),  "closed", -7.0,  0.0,  "A",  "london",   5, "Trend cont", "Best trade of the month. Perfect patience.", "H1", "exact", "hit_tp", "trend", "confident"),
    ("BTCUSD", "sell", 0.1,  93500.0, 92100.0, 95000.0, 91000.0,   140.0,  140.0, _dt(2026,3,23,16,0), _dt(2026,3,23,22,30), "closed", -5.0,  0.0,  None, "new_york", 3, "Reversal",  "Short at double top. Closed early.", "H1", "ok", "manual_profit", "reversal", "calm"),
    ("XAUUSD", "sell", 0.5,  2120.00, 2128.40, 2130.00, 2105.00,  -420.0,  -84.0, _dt(2026,3,24,9,30), _dt(2026,3,24,11,0),  "closed", -3.5,  0.0,  "B",  "london",   3, "Counter-trend", "Another premature reversal attempt.", "M15", "early", "hit_sl", "trend", "impatient"),
    ("XAUUSD", "buy",  0.8,  2115.00, 2130.20, 2105.00, 2135.00,  1216.0,  152.0, _dt(2026,3,25,8,15), _dt(2026,3,25,15,30), "closed", -5.6,  0.0,  "A",  "london",   5, "Breakout",  "London breakout. Strong follow-through.", "H1", "exact", "hit_tp", "breakout", "confident"),
    # Two open trades
    ("XAUUSD", "buy",  0.5,  2128.00, None,    2118.00, 2145.00,   None,    None,  _dt(2026,3,26,9,0),  None,                 "open",   0.0,   0.0,  None, "london",   None, "Trend cont", "Continuation entry. Let it run.", "H1", "ok", None, "trend", "calm"),
    ("EURUSD", "sell", 1.0,  1.0935,  None,    1.0960,  1.0900,    None,    None,  _dt(2026,3,26,14,30), None,                "open",   0.0,   0.0,  None, "new_york", None, "Trend cont", "Dollar strength play. Watching FOMC.", "H1", "ok", None, "trend", "focused"),
]

# Indices (0-based) of trades that get confluence "Key Level"
_CONF_KEY_LEVEL = [0, 3, 10, 21, 25, 32]
# Indices that get confluence "Fibo Major"
_CONF_FIBO = [6, 14, 29]
# Indices that get rule check "Follow the plan" — True means followed
_RULE_FOLLOWED = {0: True, 2: True, 3: True, 6: True, 8: True, 12: True, 18: True, 20: True, 21: True, 24: True, 27: True, 29: True, 35: True, 38: True}
_RULE_BROKEN   = {1: False, 4: False, 11: False, 17: False, 26: False, 31: False, 37: False}


def seed_demo_user(db: Session):
    """Create or refresh the demo user with pre-seeded data."""
    user = db.query(User).filter(User.username == DEMO_USERNAME).first()

    if user:
        # Demo user exists — return as-is (data already seeded)
        return user

    # ── Create user ───────────────────────────────────────────────
    user = User(
        username=DEMO_USERNAME,
        email=DEMO_EMAIL,
        hashed_password=hash_password(DEMO_PASSWORD),
    )
    db.add(user)
    db.flush()

    # ── Subscription ─────────────────────────────────────────────
    sub = Subscription(user_id=user.id, plan="free", status="active")
    db.add(sub)
    db.flush()

    # ── Account ───────────────────────────────────────────────────
    account = Account(
        user_id=user.id,
        name="Demo MT5 Account",
        broker="ICMarkets",
        account_type=AccountType.real,
        currency="USD",
        initial_balance=10000.0,
        current_balance=None,  # Will be computed by analytics
        is_active=True,
    )
    db.add(account)
    db.flush()

    # ── Confluences ───────────────────────────────────────────────
    conf_key = Confluence(user_id=user.id, name="Key Level", color="#3b82f6")
    conf_fibo = Confluence(user_id=user.id, name="Fibo Major", color="#f59e0b")
    db.add_all([conf_key, conf_fibo])
    db.flush()

    # ── Rule ──────────────────────────────────────────────────────
    rule = Rule(user_id=user.id, name="Follow the plan", color="#22c55e", description="Enter only when your checklist is complete.")
    db.add(rule)
    db.flush()

    # ── Goal ──────────────────────────────────────────────────────
    goal = Goal(
        user_id=user.id,
        account_id=account.id,
        title="March 2026",
        period="2026-03",
        period_type="monthly",
        target_type="profit",
        target_value=2000.0,
    )
    db.add(goal)

    # ── Trades ────────────────────────────────────────────────────
    trades = []
    for i, t in enumerate(_TRADES):
        (symbol, direction, lots, entry, exit_p, sl, tp, pnl, pips,
         open_t, close_t, status, comm, swap,
         classification, session, exec_score, setup, notes,
         timeframe, entry_quality, exit_reason, market_context, emotion) = t

        trade = Trade(
            account_id=account.id,
            symbol=symbol,
            direction=TradeDirection(direction),
            status=TradeStatus(status),
            entry_price=entry,
            exit_price=exit_p,
            stop_loss=sl,
            take_profit=tp,
            lots=lots,
            profit_loss=pnl,
            profit_loss_pips=pips,
            commission=comm,
            swap=swap,
            open_time=open_t,
            close_time=close_t,
            classification=classification,
            session=session,
            execution_score=exec_score,
            setup=setup,
            notes=notes,
            timeframe=timeframe,
            entry_quality=entry_quality,
            exit_reason=exit_reason,
            market_context=market_context,
            emotion=emotion,
            source="manual",
        )
        db.add(trade)
        db.flush()
        trades.append(trade)

    # ── Trade-Confluence links ────────────────────────────────────
    for idx in _CONF_KEY_LEVEL:
        if idx < len(trades):
            db.add(TradeConfluence(trade_id=trades[idx].id, confluence_id=conf_key.id))
    for idx in _CONF_FIBO:
        if idx < len(trades):
            db.add(TradeConfluence(trade_id=trades[idx].id, confluence_id=conf_fibo.id))

    # ── Trade-Rule checks ─────────────────────────────────────────
    for idx, followed in {**_RULE_FOLLOWED, **_RULE_BROKEN}.items():
        if idx < len(trades):
            db.add(TradeRuleCheck(trade_id=trades[idx].id, rule_id=rule.id, followed=followed))

    # ── Journal entries ───────────────────────────────────────────
    journals = [
        DailyNote(
            user_id=user.id,
            date="2026-02-14",
            mood=2,
            content="Rough day. Took a revenge trade after the morning stop-out and paid for it. "
                    "Need to step away from the screen after a loss instead of trying to make it back immediately. "
                    "The first trade was fine — the setup was there but the market just didn't cooperate. "
                    "The second trade was pure emotion. Adding a rule: no trading for 30 minutes after a loss.",
        ),
        DailyNote(
            user_id=user.id,
            date="2026-02-25",
            mood=5,
            content="Perfect execution day. London breakout played out exactly as planned. "
                    "Waited for the consolidation to form, entered on the break with confirmation, "
                    "and held to target. This is how every trade should feel — calm, methodical, no second-guessing. "
                    "The preparation last night reviewing key levels made all the difference.",
        ),
        DailyNote(
            user_id=user.id,
            date="2026-03-20",
            mood=5,
            content="Best trade of the month. Entry was right at the key level with a tight stop. "
                    "Let the position run all day without touching it. The temptation to close early was there "
                    "around 2110 but I stuck to the plan and it paid off. "
                    "Monthly target is within reach now — just need to stay disciplined for the last 10 days.",
        ),
    ]
    db.add_all(journals)

    # ── Trade images (DB records only, no files) ──────────────────
    images = [
        TradeImage(trade_id=trades[0].id, file_path="demo/xauusd_breakout_feb2.png", caption="London breakout — clean move above Asian range"),
        TradeImage(trade_id=trades[18].id, file_path="demo/xauusd_breakout_feb25.png", caption="Perfect breakout entry with volume confirmation"),
    ]
    db.add_all(images)

    db.commit()
    db.refresh(user)
    return user
