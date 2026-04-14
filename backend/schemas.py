from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator
from typing import Optional, List
from datetime import datetime
from .models import AccountType, TradeDirection, TradeStatus


# ─── Auth ─────────────────────────────────────────────────────────────────────

class UserCreate(BaseModel):
    email: EmailStr
    username: str = Field(min_length=3)
    password: str = Field(min_length=8)

class UserOut(BaseModel):
    id: int
    email: str
    username: str
    is_verified: bool = False
    is_admin: bool = False
    base_currency: str = "USD"
    has_viewed_tutorial: bool = False
    created_at: datetime

    model_config = {"from_attributes": True}

class UserUpdate(BaseModel):
    base_currency: Optional[str] = None

class Token(BaseModel):
    access_token: str
    token_type: str

class LoginRequest(BaseModel):
    username: str
    password: str


# ─── Accounts ─────────────────────────────────────────────────────────────────

class AccountCreate(BaseModel):
    name: str
    broker: Optional[str] = None
    account_type: AccountType = AccountType.real
    currency: str = "USD"
    initial_balance: float = 0
    prop_firm: Optional[str] = None
    max_drawdown: Optional[float] = None
    profit_target: Optional[float] = None
    mt5_login: Optional[int] = None
    mt5_password: Optional[str] = None
    mt5_server: Optional[str] = None
    bybit_api_key: Optional[str] = None
    bybit_api_secret: Optional[str] = None
    bybit_testnet: bool = False
    binance_api_key: Optional[str] = None
    binance_api_secret: Optional[str] = None
    binance_testnet: bool = False

class AccountUpdate(BaseModel):
    name: Optional[str] = None
    broker: Optional[str] = None
    current_balance: Optional[float] = None
    current_equity: Optional[float] = None
    is_active: Optional[bool] = None
    prop_firm: Optional[str] = None
    max_drawdown: Optional[float] = None
    profit_target: Optional[float] = None
    mt5_login: Optional[int] = None
    mt5_password: Optional[str] = None
    mt5_server: Optional[str] = None
    bybit_api_key: Optional[str] = None
    bybit_api_secret: Optional[str] = None
    bybit_testnet: Optional[bool] = None
    binance_api_key: Optional[str] = None
    binance_api_secret: Optional[str] = None
    binance_testnet: Optional[bool] = None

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
    created_at: datetime
    trade_count: int = 0

    model_config = {"from_attributes": True}


# ─── Confluences ──────────────────────────────────────────────────────────────

class ConfluenceCreate(BaseModel):
    name: str
    description: Optional[str] = None
    color: str = "#3B82F6"

class ConfluenceUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    color: Optional[str] = None

class ConfluenceOut(BaseModel):
    id: int
    name: str
    description: Optional[str]
    color: str
    created_at: datetime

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
    symbol: str
    direction: TradeDirection
    entry_price: float = Field(gt=0)
    exit_price: Optional[float] = Field(None, gt=0)
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    lots: float = Field(gt=0)
    currency: Optional[str] = None
    profit_loss: Optional[float] = None
    profit_loss_pips: Optional[float] = None
    commission: float = 0.0
    swap: float = 0.0
    mfe: Optional[float] = None
    open_time: datetime
    close_time: Optional[datetime] = None
    status: TradeStatus = TradeStatus.closed
    notes: Optional[str] = None
    setup: Optional[str] = None
    emotion: Optional[str] = None
    execution_score: Optional[int] = None
    timeframe: Optional[str] = None
    entry_quality: Optional[str] = None
    exit_reason: Optional[str] = None
    market_context: Optional[str] = None
    session: Optional[str] = None
    classification: Optional[str] = None
    status_class: Optional[str] = None
    source: Optional[str] = None
    mt5_ticket: Optional[int] = None
    external_id: Optional[str] = None
    tag_ids: Optional[List[int]] = []
    confluence_ids: Optional[List[int]] = []

    @field_validator("stop_loss", "take_profit")
    @classmethod
    def validate_price_positive(cls, v):
        if v is not None and v <= 0:
            raise ValueError("Price must be positive")
        return v

class TradeUpdate(BaseModel):
    exit_price: Optional[float] = None
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    currency: Optional[str] = None
    profit_loss: Optional[float] = None
    profit_loss_pips: Optional[float] = None
    commission: Optional[float] = None
    swap: Optional[float] = None
    mfe: Optional[float] = None
    close_time: Optional[datetime] = None
    status: Optional[TradeStatus] = None
    notes: Optional[str] = None
    setup: Optional[str] = None
    emotion: Optional[str] = None
    execution_score: Optional[int] = None
    timeframe: Optional[str] = None
    entry_quality: Optional[str] = None
    exit_reason: Optional[str] = None
    market_context: Optional[str] = None
    session: Optional[str] = None
    classification: Optional[str] = None
    status_class: Optional[str] = None
    source: Optional[str] = None
    tag_ids: Optional[List[int]] = None
    confluence_ids: Optional[List[int]] = None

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
    mfe: Optional[float]
    open_time: datetime
    close_time: Optional[datetime]
    notes: Optional[str]
    setup: Optional[str]
    emotion: Optional[str]
    execution_score: Optional[int]
    timeframe: Optional[str]
    entry_quality: Optional[str]
    exit_reason: Optional[str]
    market_context: Optional[str]
    session: Optional[str]
    classification: Optional[str]
    status_class: Optional[str]
    source: Optional[str]
    mt5_ticket: Optional[int]
    ctrader_deal_id: Optional[str] = None
    external_id: Optional[str] = None
    created_at: datetime
    tags: List[TagOut] = []
    confluences: List[ConfluenceOut] = []
    images: List[TradeImageOut] = []

    model_config = {"from_attributes": True}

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


# ─── Analytics ────────────────────────────────────────────────────────────────

class AnalyticsSummary(BaseModel):
    total_trades: int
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


# ─── Admin ──────────────────────────────────────────────────────────────────

class UserAdminOut(BaseModel):
    id: int
    email: str
    username: str
    is_verified: bool
    is_active: bool
    is_admin: bool
    created_at: datetime
    account_count: int = 0
    trade_count: int = 0

    model_config = {"from_attributes": True}


class UserAdminUpdate(BaseModel):
    is_verified: Optional[bool] = None
    is_active: Optional[bool] = None
    is_admin: Optional[bool] = None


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
    subject: str = Field(min_length=1)
    message: str = Field(min_length=1)
    category: Optional[str] = "support"  # support | feature

class TicketMessageCreate(BaseModel):
    body: str = Field(min_length=1)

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
