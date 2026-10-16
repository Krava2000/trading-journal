from sqlalchemy import (
    Column, Integer, BigInteger, String, Float, DateTime, Date, Boolean,
    ForeignKey, Text, Enum, UniqueConstraint, Index, text
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import enum
from .database import Base
from .encryption import EncryptedString


class AccountType(str, enum.Enum):
    real = "real"
    demo = "demo"
    challenge = "challenge"
    funded = "funded"


class TradeDirection(str, enum.Enum):
    buy = "buy"
    sell = "sell"


class TradeStatus(str, enum.Enum):
    open = "open"
    closed = "closed"
    cancelled = "cancelled"


# ─── Пользователи ────────────────────────────────────────────────────────────

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    username = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    is_active = Column(Boolean, default=True)
    is_verified = Column(Boolean, default=False, server_default=text("false"))
    is_admin = Column(Boolean, default=False, server_default=text("false"))
    is_partner = Column(Boolean, default=False, nullable=False, server_default=text("false"))
    referral_code = Column(String(16), unique=True, index=True, nullable=True)
    referrer_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    commission_percent = Column(Float, default=30.0, nullable=False, server_default=text("30.0"))
    stripe_customer_id = Column(String, nullable=True, unique=True)
    password_changed_at = Column(DateTime(timezone=True), nullable=True)
    last_login_at = Column(DateTime(timezone=True), nullable=True)
    last_activity_at = Column(DateTime(timezone=True), nullable=True)
    base_currency = Column(String, default="USD", server_default="USD")
    has_viewed_tutorial = Column(Boolean, default=False, server_default=text("false"))
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    accounts = relationship("Account", back_populates="owner")
    referrer = relationship("User", remote_side=[id], foreign_keys=[referrer_id])


class UserActiveDay(Base):
    """One row per (user, UTC calendar day) the user touched any authenticated
    endpoint. Powers the "Active days" column in the admin panel. Written
    once per user per day from `get_current_user` (cheap upsert via
    `insert_ignore`). Started from rollout — no backfill, so very-long-term
    users will show a count that lags their registration date by a few weeks."""

    __tablename__ = "user_active_days"
    __table_args__ = (UniqueConstraint("user_id", "date", name="uq_user_active_day"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    date = Column(Date, nullable=False)


# ─── Торговые счета ───────────────────────────────────────────────────────────

class Account(Base):
    __tablename__ = "accounts"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)

    name = Column(String, nullable=False)              # Название: "ICMarkets Real", "FTMO Challenge"
    broker = Column(String, nullable=True)             # Брокер: "ICMarkets", "FTMO", "Funded Next"
    account_type = Column(Enum(AccountType), default=AccountType.real)
    currency = Column(String, default="USD")
    initial_balance = Column(Float, nullable=False)    # Начальный баланс
    current_balance = Column(Float, nullable=True)     # Текущий баланс
    current_equity = Column(Float, nullable=True)      # Текущий эквити
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Для проп фирм
    prop_firm = Column(String, nullable=True)          # "FTMO", "Funded Next", "My Forex Funds"
    max_drawdown = Column(Float, nullable=True)        # Максимальная просадка %
    profit_target = Column(Float, nullable=True)       # Цель по прибыли %

    # MT5 credentials (опционально — для автологина).
    # `mt5_password` is transparently Fernet-encrypted via EncryptedString:
    # application code reads/writes plaintext, the cipher only exists in DB.
    mt5_login = Column(Integer, nullable=True)
    mt5_password = Column(EncryptedString, nullable=True)
    mt5_server = Column(String, nullable=True)

    # Bybit API credentials (опционально — для авто-синка через Bybit API).
    # Both fields auto-encrypted via EncryptedString.
    bybit_api_key = Column(EncryptedString, nullable=True)
    bybit_api_secret = Column(EncryptedString, nullable=True)
    bybit_testnet = Column(Boolean, default=False, server_default=text("false"))

    # Binance API credentials. Both fields auto-encrypted via EncryptedString.
    binance_api_key = Column(EncryptedString, nullable=True)
    binance_api_secret = Column(EncryptedString, nullable=True)
    binance_testnet = Column(Boolean, default=False, server_default=text("false"))

    # cTrader Open API (OAuth 2.0 + protobuf). Access/refresh tokens are
    # Fernet-encrypted via EncryptedString. `ctrader_account_id` is
    # Spotware's numeric ctidTraderAccountId (one DB row per trading account
    # under the OAuth session). `needs_reauth` is flipped to True when a token
    # refresh fails — the sync loop skips the account until the user reconnects.
    ctrader_account_id = Column(BigInteger, nullable=True)
    ctrader_access_token = Column(EncryptedString, nullable=True)
    ctrader_refresh_token = Column(EncryptedString, nullable=True)
    ctrader_token_expires_at = Column(DateTime(timezone=True), nullable=True)
    ctrader_broker_name = Column(String, nullable=True)
    ctrader_needs_reauth = Column(Boolean, default=False, server_default=text("false"))
    ctrader_is_live = Column(Boolean, default=False, server_default=text("false"))

    # Backtest accounts are isolated from real analytics. Created Pro-only;
    # excluded from global trade aggregates by default (see `include_backtest`
    # query param on /trades/* endpoints) and from the account-count limit.
    is_backtest = Column(Boolean, nullable=False, default=False, server_default="false")

    # IANA timezone string (e.g. "UTC", "Europe/Athens", "America/New_York").
    # All trade timestamps stored in DB are UTC; this controls how they are
    # displayed, accepted as user input, and bucketed in aggregations for this
    # account. Default 'UTC' keeps display unchanged for accounts created
    # before the per-account TZ feature.
    timezone = Column(String, nullable=False, default="UTC", server_default="UTC")

    owner = relationship("User", back_populates="accounts")
    trades = relationship("Trade", back_populates="account", cascade="all, delete-orphan")


# ─── Сделки ───────────────────────────────────────────────────────────────────

class Trade(Base):
    __tablename__ = "trades"

    id = Column(Integer, primary_key=True, index=True)
    account_id = Column(Integer, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    # Denormalized — copy of accounts.user_id. Scopes dedup to a user so two
    # users can hold the same exchange ticket, and one user's trade imported
    # to two of their own accounts still dedups. Always populated on insert.
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)

    # Основные данные сделки
    symbol = Column(String, nullable=False, index=True)
    direction = Column(Enum(TradeDirection), nullable=False)
    status = Column(Enum(TradeStatus), default=TradeStatus.closed, index=True)

    # Цены
    entry_price = Column(Float, nullable=False)
    exit_price = Column(Float, nullable=True)
    stop_loss = Column(Float, nullable=True)
    take_profit = Column(Float, nullable=True)

    # Объём и результат
    lots = Column(Float, nullable=False)
    currency = Column(String, nullable=True)           # Валюта P&L (если отличается от счёта)
    profit_loss = Column(Float, nullable=True)         # В валюте счёта
    profit_loss_pips = Column(Float, nullable=True)    # В пипсах
    commission = Column(Float, default=0.0)
    swap = Column(Float, default=0.0)
    mfe = Column(Float, nullable=True)           # Maximum Favorable Excursion (R)

    # Время
    open_time = Column(DateTime(timezone=True), nullable=False, index=True)
    close_time = Column(DateTime(timezone=True), nullable=True, index=True)

    # Exchange-specific IDs. Uniqueness is enforced composite with user_id
    # via __table_args__ (see below), NOT at the column level — two users can
    # legitimately hold the same broker ticket.
    mt5_ticket = Column(BigInteger, nullable=True)       # MT5 deal/position ticket
    mt4_ticket = Column(BigInteger, nullable=True)       # MT4 statement ticket — separate from mt5_ticket: MT4/MT5 ticket spaces overlap (both small ints), so sharing one column would collide
    bybit_order_id = Column(String, nullable=True)       # Bybit order ID
    binance_trade_id = Column(String, nullable=True)     # Binance trade ID
    quik_trade_num = Column(String, nullable=True)       # QUIK trade num
    ctrader_deal_id = Column(String, nullable=True)      # cTrader deal ID (closing deal)
    ctrader_order_id = Column(String, nullable=True)     # cTrader order ID (used to dedup cancelled orders that never filled)
    # User-supplied ID column for imports from brokers we don't natively
    # support (mapped manually via the column-mapping UI).
    external_id = Column(String, nullable=True, index=True)

    # Заметки и теги
    notes = Column(Text, nullable=True)
    setup = Column(String, nullable=True)              # Название сетапа: "Breakout", "Reversal"
    emotion = Column(String, nullable=True)            # Эмоциональное состояние
    execution_score = Column(Integer, nullable=True)   # Оценка исполнения 1-5

    # Контекст для анализа / бота
    timeframe      = Column(String, nullable=True)     # M1 M5 M15 M30 H1 H4 D1 W1
    entry_quality  = Column(String, nullable=True)     # exact | ok | late | early
    exit_reason    = Column(String, nullable=True)     # hit_tp | hit_sl | manual_profit | manual_fear | manual_other
    market_context = Column(String, nullable=True)     # trend | flat | reversal | breakout
    session        = Column(String, nullable=True)     # night | morning | day | evening (auto from open_time)
    classification = Column(String, nullable=True)     # A+ | A | B
    status_class   = Column(String, nullable=True)     # miss_delivered | miss_breached | cancel_delivered | cancel_breached
    source         = Column(String, nullable=True)     # ai | manual | ai_manual

    # "Missed" — a subtype of cancelled. Trader cancelled the limit because
    # price reacted before reaching entry; we still want to track these for
    # setup analysis. is_missed implies status == cancelled.
    is_missed         = Column(Boolean, default=False, nullable=False, server_default=text("false"))
    missed_distance   = Column(String, nullable=True)  # "close" | "normal" | "far" — how far price reacted relative to entry/TP
    missed_entry_zone = Column(String, nullable=True)  # "early" | "mid" | "end" — where in the entry zone the limit was placed
    missed_outcome    = Column(String, nullable=True)  # "a" | "b" | "c" | "d" | "e" | "f"

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    account = relationship("Account", back_populates="trades")

    @property
    def account_timezone(self) -> str:
        """IANA timezone of the owning account. Falls back to 'UTC' if the
        relationship is not loaded or the account has been deleted (which
        shouldn't normally happen — FK is CASCADE — but defends serialization)."""
        try:
            return (self.account.timezone if self.account else None) or "UTC"
        except Exception:
            return "UTC"

    @property
    def account_currency(self) -> str:
        """Currency of the owning account — the P&L currency of this trade when
        its own ``currency`` is NULL ("same as the account"). 'USD' fallback,
        same defensive shape as account_timezone."""
        try:
            return (self.account.currency if self.account else None) or "USD"
        except Exception:
            return "USD"

    tags = relationship("TradeTag", back_populates="trade", cascade="all, delete-orphan")
    images = relationship("TradeImage", back_populates="trade", cascade="all, delete-orphan")
    confluences = relationship("TradeConfluence", back_populates="trade", cascade="all, delete-orphan")
    rule_checks = relationship("TradeRuleCheck", back_populates="trade", cascade="all, delete-orphan")
    setup_checks = relationship("TradeSetupCheck", back_populates="trade", cascade="all, delete-orphan")

    __table_args__ = (
        # Per-user dedup-ключи. На проде это UNIQUE INDEX (main.py создавал их
        # через CREATE UNIQUE INDEX), поэтому в моделях — Index(unique=True),
        # а не UniqueConstraint: иначе baseline-автоген и прод разойдутся по типу
        # объекта. NULL в Postgres и SQLite остаётся различным → не-синканные
        # строки без ID не конфликтуют.
        Index("uq_trades_user_mt5_ticket",       "user_id", "mt5_ticket",       unique=True),
        Index("uq_trades_user_mt4_ticket",       "user_id", "mt4_ticket",       unique=True),
        Index("uq_trades_user_bybit_order_id",   "user_id", "bybit_order_id",   unique=True),
        Index("uq_trades_user_binance_trade_id", "user_id", "binance_trade_id", unique=True),
        Index("uq_trades_user_quik_trade_num",   "user_id", "quik_trade_num",   unique=True),
        Index("uq_trades_user_ctrader_deal_id",  "user_id", "ctrader_deal_id",  unique=True),
        Index("uq_trades_user_ctrader_order_id", "user_id", "ctrader_order_id", unique=True),
        Index("uq_trades_user_external_id",      "user_id", "external_id",      unique=True),
        # Составные индексы под аналитику и fuzzy-dedup (раньше создавались сырым
        # SQL в main.py:498-503, в моделях не были объявлены).
        Index("ix_trades_account_close",     "account_id", "close_time"),
        Index("ix_trades_account_status_pl", "account_id", "status", "profit_loss"),
        Index("ix_trades_user_close",        "user_id", "close_time"),
        Index("ix_trades_user_symbol_close", "user_id", "symbol", "close_time"),
    )


# ─── Теги ─────────────────────────────────────────────────────────────────────

class Tag(Base):
    __tablename__ = "tags"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    name = Column(String, nullable=False)
    color = Column(String, default="#3B82F6")

    user = relationship("User")
    # delete-orphan: deleting a tag must remove its trade_tags link rows, not try
    # to NULL the NOT-NULL tag_id. Same fix/rationale as Confluence.trade_links.
    trades = relationship("TradeTag", back_populates="tag", cascade="all, delete-orphan")


class TradeTag(Base):
    __tablename__ = "trade_tags"

    id = Column(Integer, primary_key=True, index=True)
    trade_id = Column(Integer, ForeignKey("trades.id", ondelete="CASCADE"), nullable=False, index=True)
    tag_id = Column(Integer, ForeignKey("tags.id", ondelete="CASCADE"), nullable=False, index=True)

    trade = relationship("Trade", back_populates="tags")
    tag = relationship("Tag", back_populates="trades")


# ─── Конфлюэнсы ──────────────────────────────────────────────────────────────

class Confluence(Base):
    __tablename__ = "confluences"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    name = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    color = Column(String, default="#3B82F6")
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User")
    # delete-orphan so deleting a confluence makes the ORM emit explicit DELETEs
    # for its trade_confluences link rows instead of trying to NULL the NOT-NULL
    # confluence_id. NB: no passive_deletes — older prod DBs were created before
    # the model gained ondelete="CASCADE" and there is no FK migration, so we must
    # NOT rely on a DB-level cascade. Mirrors the proven check_items pattern below.
    trade_links = relationship("TradeConfluence", back_populates="confluence", cascade="all, delete-orphan")
    check_items = relationship("ConfluenceCheckItem", back_populates="confluence", cascade="all, delete-orphan", order_by="[ConfluenceCheckItem.order_index, ConfluenceCheckItem.id]")


class TradeConfluence(Base):
    __tablename__ = "trade_confluences"

    id = Column(Integer, primary_key=True, index=True)
    trade_id = Column(Integer, ForeignKey("trades.id", ondelete="CASCADE"), nullable=False, index=True)
    confluence_id = Column(Integer, ForeignKey("confluences.id", ondelete="CASCADE"), nullable=False, index=True)

    trade = relationship("Trade", back_populates="confluences")
    confluence = relationship("Confluence", back_populates="trade_links")


class ConfluenceCheckItem(Base):
    __tablename__ = "confluence_check_items"

    id = Column(Integer, primary_key=True, index=True)
    confluence_id = Column(Integer, ForeignKey("confluences.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String, nullable=False)
    order_index = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    confluence = relationship("Confluence", back_populates="check_items")
    trade_checks = relationship("TradeSetupCheck", back_populates="check_item", cascade="all, delete-orphan")


class TradeSetupCheck(Base):
    __tablename__ = "trade_setup_checks"

    id = Column(Integer, primary_key=True, index=True)
    trade_id = Column(Integer, ForeignKey("trades.id", ondelete="CASCADE"), nullable=False, index=True)
    check_item_id = Column(Integer, ForeignKey("confluence_check_items.id", ondelete="CASCADE"), nullable=False, index=True)
    followed = Column(Boolean, nullable=False, default=True)

    trade = relationship("Trade", back_populates="setup_checks")
    check_item = relationship("ConfluenceCheckItem", back_populates="trade_checks")


# ─── Скриншоты к сделкам ─────────────────────────────────────────────────────

class TradeImage(Base):
    __tablename__ = "trade_images"

    id = Column(Integer, primary_key=True, index=True)
    trade_id = Column(Integer, ForeignKey("trades.id", ondelete="CASCADE"), nullable=False, index=True)
    # Indexed: the /api/uploads file-serving endpoint looks an image up by
    # file_path to authorize each screenshot request (one lookup per <img>).
    file_path = Column(String, nullable=False, index=True)
    caption = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    trade = relationship("Trade", back_populates="images")


# ─── Дневник ──────────────────────────────────────────────────────────────────

class DailyNote(Base):
    __tablename__ = "daily_notes"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    date = Column(String, nullable=False, index=True)              # "2026-03-18"
    content = Column(Text, nullable=False, default="")
    mood = Column(Integer, nullable=True)              # 1-5
    tags = Column(Text, nullable=True)                 # JSON array: '["education","psychology"]'
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    user = relationship("User")


class CustomEmotion(Base):
    __tablename__ = "custom_emotions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String, nullable=False)

    user = relationship("User")


class JournalTemplate(Base):
    __tablename__ = "journal_templates"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    content = Column(Text, nullable=False, default="")
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User")


# ─── Правила ──────────────────────────────────────────────────────────────────

class Rule(Base):
    __tablename__ = "rules"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    color = Column(String, default="#3B82F6")
    order_index = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User")
    # Same cascade rationale as Confluence.trade_links: the ORM deletes the link
    # rows rather than NULL the NOT-NULL rule_id when a rule is removed. No
    # passive_deletes — must not depend on a DB-level cascade that prod may lack.
    trade_checks = relationship("TradeRuleCheck", back_populates="rule", cascade="all, delete-orphan")


class TradeRuleCheck(Base):
    __tablename__ = "trade_rule_checks"

    id = Column(Integer, primary_key=True, index=True)
    trade_id = Column(Integer, ForeignKey("trades.id", ondelete="CASCADE"), nullable=False, index=True)
    rule_id = Column(Integer, ForeignKey("rules.id", ondelete="CASCADE"), nullable=False, index=True)
    followed = Column(Boolean, nullable=False, default=True)

    trade = relationship("Trade", back_populates="rule_checks")
    rule = relationship("Rule", back_populates="trade_checks")


# ─── Подписки ────────────────────────────────────────────────────────────────

class Subscription(Base):
    __tablename__ = "subscriptions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    plan = Column(String, default="free")  # "free" | "pro"
    status = Column(String, default="active")  # "active" | "cancelled" | "past_due"
    current_period_start = Column(DateTime(timezone=True), nullable=True)
    current_period_end = Column(DateTime(timezone=True), nullable=True)
    manual_override = Column(Boolean, default=False, server_default=text("false"))  # legacy, use payment_source
    payment_source = Column(String, nullable=True)    # "stripe" | "crypto" | "admin" | null (legacy)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    user = relationship("User")


# ─── Crypto Payments ────────────────────────────────────────────────────────

class CryptoPayment(Base):
    __tablename__ = "crypto_payments"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    amount = Column(Float, nullable=False)          # e.g. 129.0
    currency = Column(String, default="USDT")       # USDT
    network = Column(String, default="TRC-20")      # TRC-20
    tx_hash = Column(String, unique=True, nullable=False)
    status = Column(String, default="pending")       # pending | confirmed | rejected
    plan = Column(String, default="pro")             # plan to activate on confirm
    plan_duration_days = Column(Integer, default=365) # 365 for annual
    admin_note = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    confirmed_at = Column(DateTime(timezone=True), nullable=True)

    user = relationship("User")


# ─── Партнёрская программа ────────────────────────────────────────────────────

class PartnerCommission(Base):
    """Начисленная комиссия партнёру за платёж его реферала.

    Жизненный цикл: pending → approved (через 14 дней hold-периода) → paid
    (когда админ помечает PartnerPayout как выплаченный). Из pending/approved
    может уйти в cancelled при `charge.refunded`. `stripe_charge_id` UNIQUE —
    защита от двойного начисления при ретрансляции webhook.
    """
    __tablename__ = "partner_commissions"

    id = Column(Integer, primary_key=True, index=True)
    partner_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    referral_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    stripe_charge_id = Column(String, unique=True, nullable=False, index=True)  # для крипты — "crypto:<id>"
    payment_type = Column(String, default="stripe")  # "stripe" | "crypto"
    amount_paid = Column(Float, nullable=False)               # сумма платежа в USD
    commission_amount = Column(Float, nullable=False)         # наша часть в USD
    commission_percent_snapshot = Column(Float, nullable=False)  # ставка на момент начисления
    status = Column(String, default="pending", index=True)    # pending | approved | cancelled | paid
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    approve_at = Column(DateTime(timezone=True), nullable=False)  # created_at + 14 days
    refunded_at = Column(DateTime(timezone=True), nullable=True)
    paid_at = Column(DateTime(timezone=True), nullable=True)
    payout_id = Column(Integer, ForeignKey("partner_payouts.id", ondelete="SET NULL"), nullable=True, index=True)

    partner = relationship("User", foreign_keys=[partner_user_id])
    referral = relationship("User", foreign_keys=[referral_user_id])
    payout = relationship("PartnerPayout", foreign_keys=[payout_id], back_populates="commissions")


class PartnerPayout(Base):
    """Запрос партнёра на вывод средств. Создаётся партнёром, обрабатывается
    админом вручную (внешний перевод USDT/карта/etc). При `paid` соответствующие
    PartnerCommission получают `payout_id` и переходят в статус `paid`."""
    __tablename__ = "partner_payouts"

    id = Column(Integer, primary_key=True, index=True)
    partner_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    amount = Column(Float, nullable=False)
    method = Column(String, nullable=False)        # usdt_trc20 | usdt_erc20 | card | other
    payout_details = Column(Text, nullable=False)  # реквизиты (адрес/карта/IBAN/etc)
    status = Column(String, default="pending", index=True)  # pending | paid | rejected
    requested_at = Column(DateTime(timezone=True), server_default=func.now())
    processed_at = Column(DateTime(timezone=True), nullable=True)
    admin_note = Column(Text, nullable=True)

    partner = relationship("User", foreign_keys=[partner_user_id])
    commissions = relationship("PartnerCommission", foreign_keys="PartnerCommission.payout_id", back_populates="payout")

    # «Один pending-вывод на партнёра» — частичный уникальный индекс, как на
    # проде (раньше создавался сырым SQL в main.py).
    __table_args__ = (
        Index(
            "uq_one_pending_payout", "partner_user_id", unique=True,
            postgresql_where=text("status='pending'"),
            sqlite_where=text("status='pending'"),
        ),
    )


# ─── Feature Requests ────────────────────────────────────────────────────────

# ─── Support Tickets ────────────────────────────────────────────────────────

class SupportTicket(Base):
    __tablename__ = "support_tickets"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    subject = Column(String, nullable=False)
    category = Column(String, default="support", server_default="support")  # support | feature
    status = Column(String, default="open")  # open | in_progress | resolved | closed
    user_read_at = Column(DateTime(timezone=True), nullable=True)
    # Shared by all admins: the last time any admin opened/answered the ticket.
    # A user message after it makes the ticket unread in the admin panel.
    admin_read_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    user = relationship("User")
    messages = relationship("TicketMessage", back_populates="ticket", cascade="all, delete-orphan", order_by="TicketMessage.created_at")


class TicketMessage(Base):
    __tablename__ = "ticket_messages"

    id = Column(Integer, primary_key=True, index=True)
    ticket_id = Column(Integer, ForeignKey("support_tickets.id", ondelete="CASCADE"), nullable=False, index=True)
    sender = Column(String, nullable=False)  # "user" | "admin"
    sender_name = Column(String, nullable=True)
    body = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    ticket = relationship("SupportTicket", back_populates="messages")


# ─── Feature Requests ────────────────────────────────────────────────────────

class FeatureRequest(Base):
    __tablename__ = "feature_requests"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    status = Column(String, default="new")  # new | reviewed | planned | done
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User")


# ─── Менторство ──────────────────────────────────────────────────────────────

class MentorLink(Base):
    __tablename__ = "mentor_links"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True)
    token = Column(String, unique=True, nullable=False, index=True)
    hashed_password = Column(String, nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", foreign_keys=[user_id])


class MentorConnection(Base):
    __tablename__ = "mentor_connections"

    id = Column(Integer, primary_key=True, index=True)
    mentor_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    student_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    connected_at = Column(DateTime(timezone=True), server_default=func.now())

    mentor = relationship("User", foreign_keys=[mentor_user_id])
    student = relationship("User", foreign_keys=[student_user_id])


# ─── AI Analysis cache ────────────────────────────────────────────────────────
class AIAnalysis(Base):
    __tablename__ = "ai_analyses"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    insights = Column(Text, nullable=False)       # JSON array of insight strings
    analysis_type = Column(String, default="stats", server_default="stats")  # "stats" | "diary"
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User")


# ─── AI Mentor Q&A ───────────────────────────────────────────────────────────
class AIMentorMessage(Base):
    __tablename__ = "ai_mentor_messages"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    question = Column(Text, nullable=False)
    answer = Column(Text, nullable=False)
    is_visible = Column(Boolean, default=True, server_default=text("true"))
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User")


# ─── Saved column-mapping templates for manual CSV/XLSX import ────────────────
class ImportTemplate(Base):
    """Reusable column mapping for the manual CSV import flow.

    Saved per-user. `column_mapping` is JSON: `{<trade_field>: <file_header>}`
    with the same keys the backend accepts in POST /trades/import-mapped.
    `file_columns` is the header list of the file the template was built
    against — used to auto-suggest the best template when the user uploads a
    new file with an overlapping header set.
    """
    __tablename__ = "import_templates"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String, nullable=False)
    column_mapping = Column(Text, nullable=False)     # JSON
    file_columns = Column(Text, nullable=True)        # JSON: list[str]
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User")

    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_import_templates_user_name"),
    )


# ─── Economic Calendar ────────────────────────────────────────────────────────

class EconomicEvent(Base):
    """Global (not per-user) economic calendar event ingested from the
    ForexFactory weekly JSON feed. Times are stored UTC; dedup is by a
    stable hash of (currency, title, event_time_utc)."""
    __tablename__ = "economic_events"

    id = Column(Integer, primary_key=True, index=True)
    event_key = Column(String, unique=True, nullable=False, index=True)
    title = Column(String, nullable=False)            # English, from feed
    currency = Column(String(8), nullable=False)      # e.g. "USD"
    impact = Column(String(16), nullable=False)       # low|medium|high|holiday
    event_time_utc = Column(DateTime(timezone=True), nullable=False)
    actual = Column(String, nullable=True)
    forecast = Column(String, nullable=True)
    previous = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("ix_econ_event_time_impact", "event_time_utc", "impact"),
        Index("ix_econ_currency", "currency"),
    )


# ─── Admin trade copier (master → slaves mirror) ─────────────────────────────
# Admin-only tooling; no user_id scoping. Backend and the copier daemon
# communicate exclusively through these tables (config / commands / status /
# log) — no HTTP or IPC between them.

class CopierNode(Base):
    """One account in the copy tree. parent_id NULL = root (investor pw,
    read-only source). Non-root = trade pw; risk_pct is relative to the
    direct parent and compounds down the chain."""
    __tablename__ = "copier_nodes"
    __table_args__ = (Index("ix_copier_nodes_parent", "parent_id"),)

    id = Column(Integer, primary_key=True)
    # RESTRICT: the DB refuses to delete a node that still has children; the
    # router returns a friendly 400 first (delete-guard). Never CASCADE — a
    # stray delete must not silently drop a whole subtree's config.
    parent_id = Column(Integer, ForeignKey("copier_nodes.id", ondelete="RESTRICT"),
                       nullable=True)
    name = Column(String, nullable=False)
    terminal_path = Column(String, nullable=False)
    login = Column(BigInteger, nullable=False)
    server = Column(String, nullable=False)
    # Investor (read-only) pw for a root, trade pw for a non-root. Capability is
    # verified at connect (executor/router), not by the column.
    password = Column(EncryptedString, nullable=False)
    risk_pct = Column(Integer, default=100, nullable=False, server_default=text("100"))
    deviation_points = Column(Integer, default=20, nullable=False, server_default=text("20"))
    enabled = Column(Boolean, default=False, nullable=False, server_default=text("false"))
    auto_close_orphans = Column(Boolean, default=False, nullable=False, server_default=text("false"))
    margin_mode = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class CopierControl(Base):
    """Singleton (id=1) global arm switch. armed=false freezes the whole
    daemon: no node applies incoming events and no node emits to children.
    Replaces the old master.enabled global stop."""
    __tablename__ = "copier_control"

    id = Column(Integer, primary_key=True)
    armed = Column(Boolean, default=False, nullable=False, server_default=text("false"))
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class CopierSymbolMap(Base):
    __tablename__ = "copier_symbol_map"
    __table_args__ = (UniqueConstraint("node_id", "parent_symbol", name="uq_copier_symmap"),)

    id = Column(Integer, primary_key=True)
    node_id = Column(Integer, ForeignKey("copier_nodes.id", ondelete="CASCADE"), nullable=False)
    parent_symbol = Column(String, nullable=False)   # symbol as seen on the parent
    local_symbol = Column(String, nullable=False)    # symbol on this node's broker
    source = Column(String, default="manual", nullable=False, server_default="manual")
    # Translate this edge's pending prices + SL/TP into the node broker's quote
    # basis (indices quote on different bases across brokers). Per-edge flag.
    normalize_price = Column(Boolean, default=False, nullable=False, server_default=text("false"))
    # Manual per-edge entry shift for child pendings (spread compensation).
    # Mirror semantics: X>0 = easier fill — executor applies +X to buys,
    # -X to sells. Entry price + stoplimit only; never SL/TP or market copies.
    entry_offset = Column(Float, default=0.0, nullable=False, server_default=text("0"))


class CopierPositionMap(Base):
    """Per-node mirror memory relative to its parent.
    state: open | closed | orphan (parent side gone) | missed (on the parent,
    no live copy on this node — never copied OR closed on this node only) |
    dismissed (closed/deleted by hand from the admin Positions panel — never
    flagged missed, never re-copied)."""
    __tablename__ = "copier_position_map"
    __table_args__ = (
        UniqueConstraint("node_id", "parent_ticket", "kind", name="uq_copier_posmap"),
        Index("ix_copier_posmap_state", "state"),
    )

    id = Column(Integer, primary_key=True)
    parent_ticket = Column(BigInteger, nullable=False, index=True)
    node_id = Column(Integer, ForeignKey("copier_nodes.id", ondelete="CASCADE"), nullable=False)
    node_ticket = Column(BigInteger, nullable=True)
    kind = Column(String, nullable=False)
    state = Column(String, default="open", nullable=False, server_default="open")
    symbol = Column(String, nullable=True)
    parent_volume = Column(Float, nullable=True)
    node_volume = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class CopierLog(Base):
    __tablename__ = "copier_log"
    __table_args__ = (Index("ix_copier_log_created", "created_at"),)

    id = Column(Integer, primary_key=True)
    event = Column(String, nullable=False)
    parent_ticket = Column(BigInteger, nullable=True, index=True)
    node_id = Column(Integer, nullable=True, index=True)
    symbol = Column(String, nullable=True)
    action = Column(String, nullable=True)
    request = Column(Text, nullable=True)
    retcode = Column(Integer, nullable=True)
    error = Column(Text, nullable=True)
    latency_ms = Column(Integer, nullable=True)
    clamped = Column(Boolean, default=False, nullable=False, server_default=text("false"))
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class CopierCommand(Base):
    """Admin UI → daemon queue. status: pending | running | done | error."""
    __tablename__ = "copier_commands"

    id = Column(Integer, primary_key=True)
    cmd = Column(String, nullable=False)                      # test_connection | close_orphans | resync_node | copy_missed | order_action
    args = Column(Text, nullable=True)                        # JSON, e.g. {"node_id": 3}
    status = Column(String, default="pending", nullable=False, server_default="pending")
    result = Column(Text, nullable=True)                      # JSON
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class CopierStatus(Base):
    """Heartbeat per daemon component: 'node_<id>' or 'supervisor'."""
    __tablename__ = "copier_status"

    id = Column(Integer, primary_key=True)
    component = Column(String, unique=True, nullable=False)
    state = Column(String, default="starting", nullable=False, server_default="starting")  # ok | error | starting | stopped
    detail = Column(Text, nullable=True)                      # JSON: connected, equity, open count, last latency...
    last_beat = Column(DateTime(timezone=True), server_default=func.now())
