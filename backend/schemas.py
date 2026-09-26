from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator
from typing import Optional, List, Literal
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from .models import AccountType, TradeDirection, TradeStatus
from .currencies import effective_currency


def _validate_iana_tz(v: Optional[str]) -> Optional[str]:
    """Validate that `v` is a known IANA timezone (e.g. "Europe/Athens"). None passes through."""
    if v is None:
        return v
    try:
        ZoneInfo(v)
        return v
    except ZoneInfoNotFoundError:
        raise ValueError(f"Invalid IANA timezone: {v!r}")


# ─── Auth ─────────────────────────────────────────────────────────────────────

class UserCreate(BaseModel):
    email: EmailStr = Field(max_length=254)
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=8, max_length=128)
    referral_code: Optional[str] = Field(default=None, pattern=r"^[A-Za-z0-9_-]{4,16}$")

class UserOut(BaseModel):
    id: int
    email: str
    username: str
    is_verified: bool = False
    is_admin: bool = False
    is_partner: bool = False
    base_currency: str = "USD"
    has_viewed_tutorial: bool = False
    created_at: datetime

    model_config = {"from_attributes": True}

class UserUpdate(BaseModel):
    base_currency: Optional[str] = Field(None, max_length=10)

class Token(BaseModel):
    access_token: str
    token_type: str

class LoginRequest(BaseModel):
    # Deliberately uncapped: existing accounts may have long usernames/passwords
    # (registration historically had no cap), and enforcing a length here would
    # lock them out. Login-payload abuse is bounded by the login rate limiter.
    username: str
    password: str


# ─── Accounts ─────────────────────────────────────────────────────────────────

class AccountCreate(BaseModel):
    name: str = Field(max_length=200)
    broker: Optional[str] = Field(None, max_length=200)
    account_type: AccountType = AccountType.real
    currency: str = Field("USD", max_length=10)
    initial_balance: float = 0
    prop_firm: Optional[str] = Field(None, max_length=200)
    max_drawdown: Optional[float] = None
    profit_target: Optional[float] = None
    mt5_login: Optional[int] = None
    mt5_password: Optional[str] = None
    mt5_server: Optional[str] = Field(None, max_length=128)
    bybit_api_key: Optional[str] = None
    bybit_api_secret: Optional[str] = None
    bybit_testnet: bool = False
    binance_api_key: Optional[str] = None
    binance_api_secret: Optional[str] = None
    binance_testnet: bool = False
    is_backtest: bool = False
    timezone: str = "UTC"

    _v_tz = field_validator("timezone")(_validate_iana_tz)

class AccountUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=200)
    broker: Optional[str] = Field(None, max_length=200)
    initial_balance: Optional[float] = None
    current_balance: Optional[float] = None
    current_equity: Optional[float] = None
    is_active: Optional[bool] = None
    prop_firm: Optional[str] = Field(None, max_length=200)
    max_drawdown: Optional[float] = None
    profit_target: Optional[float] = None
    mt5_login: Optional[int] = None
    mt5_password: Optional[str] = None
    mt5_server: Optional[str] = Field(None, max_length=128)
    bybit_api_key: Optional[str] = None
    bybit_api_secret: Optional[str] = None
    bybit_testnet: Optional[bool] = None
    binance_api_key: Optional[str] = None
    binance_api_secret: Optional[str] = None
    binance_testnet: Optional[bool] = None
    timezone: Optional[str] = None

    _v_tz = field_validator("timezone")(_validate_iana_tz)

class AccountOut(BaseModel):
    id: int
    name: str
    broker: Optional[str]
    account_type: AccountType
    currency: str
    initial_balance: float
    current_balance: Optional[float]
    current_equity: Optional[float]
    is_active: bool
    prop_firm: Optional[str]
    max_drawdown: Optional[float]
    profit_target: Optional[float]
    mt5_login: Optional[int]
    mt5_server: Optional[str]
    # mt5_password намеренно не возвращается
    bybit_api_key: Optional[str]
    bybit_testnet: bool = False
    # bybit_api_secret намеренно не возвращается
    binance_api_key: Optional[str] = None
    binance_testnet: bool = False
    # binance_api_secret намеренно не возвращается
    # cTrader — tokens are never exposed; only account metadata + state.
    ctrader_account_id: Optional[int] = None
    ctrader_broker_name: Optional[str] = None
    ctrader_needs_reauth: bool = False
    is_backtest: bool = False
    timezone: str = "UTC"
    created_at: datetime
    trade_count: int = 0

    model_config = {"from_attributes": True}


# ─── Confluences ──────────────────────────────────────────────────────────────

class ConfluenceCreate(BaseModel):
    name: str = Field(max_length=100)
    description: Optional[str] = Field(None, max_length=5_000)
    color: str = Field("#3B82F6", max_length=32)

class ConfluenceUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=100)
    description: Optional[str] = Field(None, max_length=5_000)
    color: Optional[str] = Field(None, max_length=32)

class CheckItemOut(BaseModel):
    id: int
    name: str
    order_index: int

    model_config = {"from_attributes": True}

class ConfluenceOut(BaseModel):
    id: int
    name: str
    description: Optional[str]
    color: str
    created_at: datetime
    check_items: List[CheckItemOut] = []

    model_config = {"from_attributes": True}


# ─── Tags ─────────────────────────────────────────────────────────────────────

class TagOut(BaseModel):
    id: int
    name: str
    color: str

    model_config = {"from_attributes": True}


# ─── Trades ───────────────────────────────────────────────────────────────────

class TradeCreate(BaseModel):
    account_id: int
    symbol: str = Field(max_length=50)
    direction: TradeDirection
    entry_price: float = Field(gt=0)
    exit_price: Optional[float] = Field(None, gt=0)
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    lots: float = Field(gt=0)
    currency: Optional[str] = Field(None, max_length=10)
    profit_loss: Optional[float] = None
    profit_loss_pips: Optional[float] = None
    commission: float = 0.0
    swap: float = 0.0
    mfe: Optional[float] = None
    open_time: datetime
    close_time: Optional[datetime] = None
    status: TradeStatus = TradeStatus.closed
    notes: Optional[str] = Field(None, max_length=20_000)
    setup: Optional[str] = Field(None, max_length=200)
    emotion: Optional[str] = Field(None, max_length=100)
    mt5_ticket: Optional[int] = None
    external_id: Optional[str] = Field(None, max_length=100)
    tag_ids: Optional[List[int]] = []
    confluence_ids: Optional[List[int]] = Field(default=[], max_length=50)

    @field_validator("stop_loss", "take_profit")
    @classmethod
    def validate_price_positive(cls, v):
        if v is not None and v <= 0:
            raise ValueError("Price must be positive")
        return v

class TradeUpdate(BaseModel):
    # The edit modal lets the user change every core field, not just the
    # outcome columns. These were historically absent here, so Pydantic
    # silently dropped them and edits to account/symbol/direction/entry/
    # lots/open_time never persisted (the close_time edit worked because it
    # was the one field that happened to be declared).
    account_id: Optional[int] = None
    symbol: Optional[str] = Field(None, max_length=50)
    direction: Optional[TradeDirection] = None
    entry_price: Optional[float] = Field(None, gt=0)
    lots: Optional[float] = Field(None, gt=0)
    open_time: Optional[datetime] = None
    exit_price: Optional[float] = None
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    currency: Optional[str] = Field(None, max_length=10)
    profit_loss: Optional[float] = None
    profit_loss_pips: Optional[float] = None
    commission: Optional[float] = None
    swap: Optional[float] = None
    mfe: Optional[float] = None
    close_time: Optional[datetime] = None
    status: Optional[TradeStatus] = None
    notes: Optional[str] = Field(None, max_length=20_000)
    setup: Optional[str] = Field(None, max_length=200)
    emotion: Optional[str] = Field(None, max_length=100)
    tag_ids: Optional[List[int]] = None
    confluence_ids: Optional[List[int]] = Field(default=None, max_length=50)
    is_missed: Optional[bool] = None
    missed_distance: Optional[str] = Field(None, max_length=500)
    missed_entry_zone: Optional[str] = Field(None, max_length=500)
    missed_outcome: Optional[str] = Field(None, max_length=500)

class TradeImageOut(BaseModel):
    id: int
    trade_id: int
    file_path: str
    caption: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


class TradeOut(BaseModel):
    id: int
    account_id: int
    # IANA TZ of the trade's account, denormalized so the frontend can format
    # timestamps without an accounts.find() join at every call site.
    account_timezone: str = "UTC"
    # Currency of the trade's account. ``currency`` below is replaced with the
    # EFFECTIVE P&L currency (own, else this) by _fill_currency, so clients
    # convert from the right source without an accounts join.
    account_currency: str = "USD"
    symbol: str
    direction: TradeDirection
    status: TradeStatus
    entry_price: float
    exit_price: Optional[float]
    stop_loss: Optional[float]
    take_profit: Optional[float]
    lots: float
    currency: Optional[str] = None
    profit_loss: Optional[float]
    profit_loss_pips: Optional[float]
    commission: float
    swap: float
    # Net of commission and swap (None for non-closed trades). Computed from
    # the signed columns: commission/swap are stored negative when they are
    # costs, so addition gives the realized PnL the user actually saw.
    net_pnl: Optional[float] = None
    mfe: Optional[float]
    open_time: datetime
    close_time: Optional[datetime]
    notes: Optional[str]
    setup: Optional[str]
    emotion: Optional[str]
    session: Optional[str]
    mt5_ticket: Optional[int]
    ctrader_deal_id: Optional[str] = None
    external_id: Optional[str] = None
    is_missed: bool = False
    missed_distance: Optional[str] = None
    missed_entry_zone: Optional[str] = None
    missed_outcome: Optional[str] = None
    created_at: datetime
    tags: List[TagOut] = []
    confluences: List[ConfluenceOut] = []
    images: List[TradeImageOut] = []

    model_config = {"from_attributes": True}

    @model_validator(mode="after")
    def _fill_net_pnl(self):
        if self.profit_loss is None:
            self.net_pnl = None
        else:
            self.net_pnl = round(
                self.profit_loss + (self.commission or 0) + (self.swap or 0), 2
            )
        return self

    @model_validator(mode="after")
    def _fill_currency(self):
        self.currency = effective_currency(self.currency, self.account_currency)
        return self

    @field_validator("tags", mode="before")
    @classmethod
    def extract_tags(cls, v):
        result = []
        for item in v:
            if hasattr(item, "tag") and item.tag:
                result.append(item.tag)
            elif hasattr(item, "name"):
                result.append(item)
        return result

    @field_validator("confluences", mode="before")
    @classmethod
    def extract_confluences(cls, v):
        result = []
        for item in v:
            if hasattr(item, "confluence") and item.confluence:
                result.append(item.confluence)
            elif hasattr(item, "name"):
                result.append(item)
        return result


# ─── Paginated Trades ─────────────────────────────────────────────────────────

class PaginatedTrades(BaseModel):
    items: List[TradeOut]
    total: int
    page: int
    pages: int
    # Count of closed trades hidden by the PnL filter (breakeven_threshold,
    # min_pnl, max_pnl) within the same account/symbol/date/status scope as
    # the main query. 0 when no PnL filter is active.
    pnl_filter_excluded_count: int = 0


# ─── Analytics ────────────────────────────────────────────────────────────────

class AnalyticsSummary(BaseModel):
    total_trades: int
    # winning_trades / losing_trades / win_rate / total_profit_loss /
    # avg_profit / avg_loss / profit_factor / best_trade / worst_trade are all
    # net of commission and swap. Field names kept for API stability.
    winning_trades: int
    losing_trades: int
    win_rate: float
    total_profit_loss: float
    avg_profit: float
    avg_loss: float
    profit_factor: float
    best_trade: float
    worst_trade: float
    avg_rr: Optional[float]
    # Extended analytics (all optional for backward compat)
    long_short: Optional[dict] = None
    cancel_stats: Optional[dict] = None
    equity_curve: Optional[List[dict]] = None
    daily_pnl: Optional[List[dict]] = None
    today_stats: Optional[dict] = None
    week_stats: Optional[dict] = None
    time_perf: Optional[List[dict]] = None
    by_symbol: Optional[List[dict]] = None
    confluence_stats: Optional[List[dict]] = None
    trade_grades: Optional[List[dict]] = None
    streaks: Optional[dict] = None
    time_stats: Optional[dict] = None
    discipline: Optional[dict] = None
    # Arrays that used to be re-derived on the client from raw trade lists:
    # Monte Carlo PnL samples, day×hour P&L heatmap cells, duration scatter.
    closed_pnls: Optional[List[float]] = None
    pnl_heatmap: Optional[List[dict]] = None
    duration_perf: Optional[List[dict]] = None
    # Aggregates over trades flagged as missed (subtype of cancelled). The
    # MVP UI uses total_*, by_setup and by_initial_reaction; the rest is
    # exposed so future analytics views (distance/entry-zone heatmaps, the
    # 6-bar distribution) can land without backend changes.
    missed_stats: Optional[dict] = None
    # Count of closed trades hidden by the active PnL filter (any mode:
    # breakeven band, min winner, max loser, or range). 0 when no PnL
    # filter is active.
    pnl_filter_excluded_count: int = 0
    # Sum of each in-scope account's deposit (initial_balance). Lets the
    # frontend show return-on-deposit (% = total_profit_loss / initial_balance).
    # None/0 when no deposit is set on any in-scope account.
    initial_balance: Optional[float] = None
    # The currency every money field above is in: the ``currency`` query param,
    # else the requester's base_currency. Trades are converted into it one by
    # one before aggregating (analytics_helpers.build_fx_scope).
    currency: str = "USD"


# ─── Admin ──────────────────────────────────────────────────────────────────

class UserAdminOut(BaseModel):
    id: int
    email: str
    username: str
    is_verified: bool
    is_active: bool
    is_admin: bool
    is_partner: bool = False
    referral_code: Optional[str] = None
    referrer_id: Optional[int] = None
    commission_percent: float = 30.0
    created_at: datetime
    last_login_at: Optional[datetime] = None
    last_activity_at: Optional[datetime] = None
    account_count: int = 0
    trade_count: int = 0

    model_config = {"from_attributes": True}


class UserAdminUpdate(BaseModel):
    is_verified: Optional[bool] = None
    is_active: Optional[bool] = None
    is_admin: Optional[bool] = None
    is_partner: Optional[bool] = None
    commission_percent: Optional[float] = Field(default=None, ge=0, le=100)


# ─── Subscription ────────────────────────────────────────────────────────────

class SubscriptionOut(BaseModel):
    id: int
    user_id: int
    plan: str
    status: str
    current_period_start: Optional[datetime] = None
    current_period_end: Optional[datetime] = None
    payment_source: Optional[str] = None
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}

class SubscriptionUpdate(BaseModel):
    plan: Optional[str] = None
    status: Optional[str] = None
    current_period_end: Optional[datetime] = None
    manual_override: Optional[bool] = None


# ─── Support Tickets ─────────────────────────────────────────────────────────

class TicketCreate(BaseModel):
    subject: str = Field(min_length=1, max_length=300)
    message: str = Field(min_length=1, max_length=20_000)
    category: Optional[str] = Field("support", max_length=50)  # support | feature

class TicketMessageCreate(BaseModel):
    body: str = Field(min_length=1, max_length=20_000)

class TicketMessageOut(BaseModel):
    id: int
    ticket_id: int
    sender: str
    sender_name: Optional[str] = None
    body: str
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}

class TicketOut(BaseModel):
    id: int
    user_id: int
    subject: str
    category: str = "support"
    status: str
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    messages: List[TicketMessageOut] = []

    model_config = {"from_attributes": True}

class TicketListItem(BaseModel):
    id: int
    user_id: int
    subject: str
    category: str = "support"
    status: str
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    message_count: int = 0
    last_message: Optional[str] = None
    unread: bool = False

    model_config = {"from_attributes": True}

class AdminTicketListItem(BaseModel):
    id: int
    user_id: int
    username: Optional[str] = None
    subject: str
    category: str = "support"
    status: str
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    message_count: int = 0
    last_message: Optional[str] = None


# ─── Mentor ──────────────────────────────────────────────────────────────────

class MentorLinkOut(BaseModel):
    token: str
    is_active: bool
    created_at: datetime
    connected_mentors: list = []

class MentorLinkGenerated(BaseModel):
    token: str
    password: str

class MentorConnectRequest(BaseModel):
    token: str
    password: str

class MentorStudentOut(BaseModel):
    student_user_id: int
    username: str
    connected_at: datetime
    plan: str = "free"


# ─── Import templates (manual CSV mapping presets) ───────────────────────────

class ImportTemplateCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    column_mapping: dict[str, str] = Field(..., description="Trade-field → file-header")
    file_columns: Optional[list[str]] = None


class ImportTemplateOut(BaseModel):
    id: int
    name: str
    column_mapping: dict[str, str]
    file_columns: Optional[list[str]] = None
    created_at: datetime

    class Config:
        from_attributes = True


# ─── Partner program ─────────────────────────────────────────────────────────

class PartnerStatsOut(BaseModel):
    referral_code: Optional[str] = None
    referral_link: Optional[str] = None
    commission_percent: float = 30.0
    total_earned: float = 0.0
    available: float = 0.0
    pending_amount: float = 0.0
    paid_out: float = 0.0
    cancelled_amount: float = 0.0
    referrals_count: int = 0
    paid_referrals_count: int = 0
    # Дата ближайшего перехода pending → approved (earliest approve_at среди
    # pending комиссий). null если pending-комиссий нет.
    next_approve_at: Optional[datetime] = None


class ReferralOut(BaseModel):
    id: int
    masked_email: str
    username: str
    registered_at: datetime
    has_active_subscription: bool = False


class PartnerCommissionOut(BaseModel):
    """Денормализованный вид: referral_username джойнится в роутере."""
    id: int
    referral_username: str
    amount_paid: float
    commission_amount: float
    commission_percent_snapshot: float
    payment_type: str
    status: str
    created_at: Optional[datetime] = None
    approve_at: Optional[datetime] = None
    refunded_at: Optional[datetime] = None
    paid_at: Optional[datetime] = None


class PaginatedCommissionsOut(BaseModel):
    items: list[PartnerCommissionOut]
    total: int
    offset: int
    limit: int


class PaginatedReferralsOut(BaseModel):
    items: list[ReferralOut]
    total: int
    offset: int
    limit: int


class PartnerPayoutOut(BaseModel):
    id: int
    amount: float
    method: str
    payout_details: str
    status: str
    requested_at: datetime
    processed_at: Optional[datetime] = None
    admin_note: Optional[str] = None

    model_config = {"from_attributes": True}


class PartnerPayoutCreate(BaseModel):
    amount: float = Field(gt=0)
    method: str = Field(pattern=r"^(usdt_trc20|usdt_erc20|other)$")
    payout_details: str = Field(min_length=4, max_length=500)


class PartnerPayoutAdminUpdate(BaseModel):
    status: str = Field(pattern=r"^(paid|rejected)$")
    admin_note: Optional[str] = Field(default=None, max_length=500)


class PartnerPayoutAdminOut(BaseModel):
    id: int
    partner_user_id: int
    partner_username: str
    partner_email: str
    amount: float
    method: str
    payout_details: str
    status: str
    requested_at: datetime
    processed_at: Optional[datetime] = None
    admin_note: Optional[str] = None


# ─── Economic Calendar ────────────────────────────────────────────────────────

class EconomicEventOut(BaseModel):
    id: int
    title: str
    currency: str
    impact: str
    event_time_utc: datetime
    actual: str | None = None
    forecast: str | None = None
    previous: str | None = None
    model_config = {"from_attributes": True}


# ─── Admin trade copier ──────────────────────────────────────────────────────

class CopierNodeIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    terminal_path: str = Field(min_length=1)
    login: int = Field(ge=1)               # MT5 account number; 0/negative is a typo
    server: str = Field(min_length=1)
    password: str | None = None                 # required on create (router 400s)
    parent_id: int | None = None                # None = root
    risk_pct: int = Field(default=100, ge=1, le=1000)
    deviation_points: int = Field(default=20, ge=0, le=1000)
    auto_close_orphans: bool = False


class CopierNodeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    terminal_path: str | None = Field(default=None, min_length=1)
    login: int | None = Field(default=None, ge=1)
    server: str | None = Field(default=None, min_length=1)
    password: str | None = None
    parent_id: int | None = None                # note: cannot distinguish "set root" from "unchanged"; see router
    risk_pct: int | None = Field(default=None, ge=1, le=1000)
    deviation_points: int | None = Field(default=None, ge=0, le=1000)
    enabled: bool | None = None
    auto_close_orphans: bool | None = None


class CopierNodeOut(BaseModel):
    id: int
    parent_id: int | None
    name: str
    terminal_path: str
    login: int
    server: str
    risk_pct: int
    deviation_points: int
    enabled: bool
    auto_close_orphans: bool
    margin_mode: str | None
    has_password: bool

    model_config = {"from_attributes": True}


class CopierTreeNodeOut(BaseModel):
    id: int
    parent_id: int | None
    name: str
    login: int
    server: str
    enabled: bool
    risk_pct: int
    margin_mode: str | None

    model_config = {"from_attributes": True}


class CopierControlOut(BaseModel):
    armed: bool

    model_config = {"from_attributes": True}


class CopierArmIn(BaseModel):
    armed: bool


class CopierSymbolMapIn(BaseModel):
    node_id: int
    parent_symbol: str = Field(min_length=1, max_length=32)
    local_symbol: str = Field(min_length=1, max_length=32)
    normalize_price: bool = False
    # Mirror-semantics entry shift (X>0 = easier fill: buys +X, sells -X).
    entry_offset: float = Field(default=0.0, ge=-1e6, le=1e6, allow_inf_nan=False)


class CopierCommandIn(BaseModel):
    cmd: Literal["test_connection", "close_orphans", "resync_node", "copy_missed"]
    args: dict = {}


class CopierOrderActionIn(BaseModel):
    """Manual order action on a non-root node's own terminal (admin Positions
    panel). Modify fields: absent = keep the live value (the UI sends only what
    the admin changed); sl/tp 0 = remove. A live order's volume cannot be
    modified (MT5) — volume is for position_close only."""
    action: Literal["pending_modify", "pending_delete", "position_modify", "position_close"]
    ticket: int = Field(ge=1)
    price: float | None = Field(default=None, gt=0, le=1e9, allow_inf_nan=False)
    stoplimit: float | None = Field(default=None, gt=0, le=1e9, allow_inf_nan=False)
    sl: float | None = Field(default=None, ge=0, le=1e9, allow_inf_nan=False)
    tp: float | None = Field(default=None, ge=0, le=1e9, allow_inf_nan=False)
    volume: float | None = Field(default=None, gt=0, le=1e6, allow_inf_nan=False)

    @model_validator(mode="after")
    def _fields_fit_action(self):
        allowed = {
            "pending_modify": {"price", "stoplimit", "sl", "tp"},
            "pending_delete": set(),
            "position_modify": {"sl", "tp"},
            "position_close": {"volume"},
        }[self.action]
        given = {f for f in ("price", "stoplimit", "sl", "tp", "volume")
                 if getattr(self, f) is not None}
        if given - allowed:
            raise ValueError(f"{', '.join(sorted(given - allowed))} not allowed for {self.action}")
        if self.action == "pending_modify" and not given:
            raise ValueError("pending_modify needs at least one of price, stoplimit, sl, tp")
        if self.action == "position_modify" and self.sl is None and self.tp is None:
            raise ValueError("sl or tp is required for position_modify")
        return self


