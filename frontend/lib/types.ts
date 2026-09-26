export type AccountType = "real" | "demo" | "challenge" | "funded";
export type TradeDirection = "buy" | "sell";
export type TradeStatus = "open" | "closed" | "cancelled";

export interface Account {
  id: number;
  name: string;
  broker: string | null;
  account_type: AccountType;
  currency: string;
  initial_balance: number;
  current_balance: number | null;
  current_equity: number | null;
  is_active: boolean;
  prop_firm: string | null;
  max_drawdown: number | null;
  profit_target: number | null;
  mt5_login: number | null;
  mt5_server: string | null;
  bybit_api_key: string | null;
  bybit_testnet: boolean;
  binance_api_key: string | null;
  binance_testnet: boolean;
  ctrader_account_id: number | null;
  ctrader_broker_name: string | null;
  ctrader_needs_reauth: boolean;
  is_backtest: boolean;
  /** IANA timezone string, e.g. "UTC", "Europe/Athens". Used to display, edit
   *  and bucket every timestamp belonging to trades on this account. */
  timezone: string;
  created_at: string;
  trade_count: number;
}

export interface Tag {
  id: number;
  name: string;
  color: string;
}

export interface CheckItem {
  id: number;
  name: string;
  order_index: number;
}

export interface Confluence {
  id: number;
  name: string;
  description: string | null;
  color: string;
  created_at: string;
  check_items: CheckItem[];
}

export interface SetupCheckBulk {
  trade_id: number;
  check_item_id: number;
  followed: boolean;
}

export interface TradeImage {
  id: number;
  trade_id: number;
  file_path: string;
  caption: string | null;
  created_at: string;
}

export interface Trade {
  id: number;
  account_id: number;
  /** IANA TZ of the trade's account, denormalized so frontend can format
   *  timestamps without an accounts.find() at every call site. */
  account_timezone: string;
  symbol: string;
  direction: TradeDirection;
  status: TradeStatus;
  entry_price: number;
  exit_price: number | null;
  stop_loss: number | null;
  take_profit: number | null;
  lots: number;
  currency: string | null;
  profit_loss: number | null;
  profit_loss_pips: number | null;
  commission: number;
  swap: number;
  net_pnl: number | null;
  mfe: number | null;
  open_time: string;
  close_time: string | null;
  notes: string | null;
  setup: string | null;
  emotion: string | null;
  mt5_ticket: number | null;
  created_at: string;
  session: string | null;
  is_missed: boolean;
  missed_distance: MissedDistance | null;
  missed_entry_zone: MissedEntryZone | null;
  missed_outcome: MissedOutcome | null;
  tags: Tag[];
  confluences: Confluence[];
  images: TradeImage[];
}

export type MissedDistance = "close" | "normal" | "far";
export type MissedEntryZone = "early" | "mid" | "end";
export type MissedOutcome = "a" | "b" | "c" | "d" | "e" | "f";

export interface Rule {
  id: number;
  name: string;
  description: string | null;
  color: string;
  order_index: number;
  created_at: string;
}

export interface RuleCheck {
  id: number;
  trade_id: number;
  rule_id: number;
  followed: boolean;
  rule: Rule;
}

export interface RuleCheckBulk {
  trade_id: number;
  rule_id: number;
  followed: boolean;
}

export interface MentorMessage {
  id: number;
  question: string;
  answer: string;
  created_at: string;
}

export interface DailyNote {
  id: number;
  date: string;
  content: string;
  mood: number | null;
  tags: string[];
  created_at: string;
  updated_at: string | null;
}

export interface JournalSearchResult {
  date: string;
  preview: string;
  tags: string[];
}

export interface EquityPoint { date: string; equity: number; }
export interface SymbolPnl { symbol: string; pl: number; }
export interface ConfluenceStatItem {
  confluence_id: number; confluence_name: string; confluence_color: string;
  count: number; wins: number; losses: number;
  win_rate: number; total_pnl: number; avg_pnl: number; profit_factor: number;
}
export interface StreakData {
  max_win_streak: number; max_loss_streak: number;
  current_streak: number; is_current_win: boolean;
  max_drawdown_pct: number; avg_r: number | null;
  drawdown_series: { date: string; dd: number }[];
  r_distribution: { label: string; count: number }[];
}
export interface HourStat { hour: string; win_rate: number; trades: number; pnl: number; }
export interface DayStat { day: string; day_idx: number; win_rate: number; trades: number; pnl: number; }

export interface Analytics {
  total_trades: number;
  winning_trades: number;
  losing_trades: number;
  win_rate: number;
  total_profit_loss: number;
  avg_profit: number;
  avg_loss: number;
  profit_factor: number;
  best_trade: number;
  worst_trade: number;
  avg_rr: number | null;
  long_short: { long_win_rate: number | null; short_win_rate: number | null; long_pnl: number | null; short_pnl: number | null } | null;
  cancel_stats: { cancel_pct: number | null; avg_daily_cancel_pct: number | null } | null;
  equity_curve: EquityPoint[] | null;
  daily_pnl: { date: string; pnl: number; count?: number; wins?: number; rr_sum?: number; rr_count?: number }[] | null;
  today_stats: { pnl: number; count: number } | null;
  week_stats: { pnl: number; count: number } | null;
  time_perf: { time: number; pnl: number; win: boolean }[] | null;
  by_symbol: SymbolPnl[] | null;
  confluence_stats: ConfluenceStatItem[] | null;
  trade_grades: TradeGrade[] | null;
  streaks: StreakData | null;
  time_stats: { by_hour: HourStat[]; by_day: DayStat[] } | null;
  discipline: DisciplineStats | null;
  closed_pnls: number[] | null;
  pnl_heatmap: { day: number; hour: number; pnl: number; count: number }[] | null;
  duration_perf: { duration: number; pnl: number; win: boolean }[] | null;
  missed_stats: MissedStats | null;
  pnl_filter_excluded_count: number;
  /** Sum of in-scope account deposits; null/0 when no deposit set. Used to
   *  show return-on-deposit % next to total P&L. */
  initial_balance: number | null;
  /** Currency every money field above is in (the `currency` it was requested
   *  in — the server converts each trade into it). Pass it as the source when
   *  formatting: `format(v, a.currency)`. */
  currency: string;
}

export type MissedOutcomeClass = "worked" | "lost" | "stalled" | "unspecified";

export interface MissedSetupRow {
  setup: string;
  total: number;
  worked: number;
  lost: number;
  stalled: number;
  unspecified: number;
}

export interface MissedStats {
  total_missed: number;
  total_cancelled: number;
  summary: { stalled: number; worked: number; lost: number; unspecified: number };
  by_outcome: Record<"a" | "b" | "c" | "d" | "e" | "f", number>;
  by_setup: MissedSetupRow[];
  by_initial_reaction: Record<"small" | "to_tp" | "large", { worked: number; lost: number; stalled: number }>;
  by_distance: Record<string, Record<MissedOutcomeClass, number>>;
  by_entry_zone: Record<string, Record<MissedOutcomeClass, number>>;
}

export interface TradeGrade { combo: string; count: number; wins: number; losses: number; win_rate: number; total_pnl: number; avg_pnl: number; profit_factor: number; grade: string; }
export interface RuleSide { count: number; wins: number; win_rate: number; pnl: number; avg_pnl: number; }
export interface RuleStat { rule_id: number; rule_name: string; rule_color: string; followed: RuleSide; broken: RuleSide; }
export interface EmotionStat { emotion: string; count: number; wins: number; win_rate: number; total_pnl: number; avg_pnl: number; }
export interface EntryQualityStat { quality: string; count: number; wins: number; win_rate: number; total_pnl: number; avg_pnl: number; }
export interface SessionStat { session: string; count: number; wins: number; win_rate: number; total_pnl: number; avg_pnl: number; }
export interface DisciplineStats { by_rule: RuleStat[]; by_emotion: EmotionStat[]; by_entry_quality: EntryQualityStat[]; by_session: SessionStat[]; }

export interface AdminStats {
  total_users: number;
  verified_users: number;
  active_last_7d: number;
  active_last_30d: number;
  users_by_plan: { free: number; pro: number };
  total_accounts: number;
  total_trades: number;
  new_users_today: number;
  new_users_this_week: number;
  new_users_this_month: number;
  open_tickets: number;
  total_tickets: number;
}

export interface AdminUser {
  id: number;
  email: string;
  username: string;
  is_verified: boolean;
  is_active: boolean;
  is_admin: boolean;
  is_partner?: boolean;
  referral_code?: string | null;
  referrer_id?: number | null;
  commission_percent?: number;
  created_at: string;
  last_login_at: string | null;
  last_activity_at: string | null;
  account_count: number;
  account_platforms?: Array<"mt5" | "binance" | "bybit" | "ctrader" | "manual">;
  trade_count: number;
  active_days: number;
  plan: string;
  plan_start: string | null;
  plan_end: string | null;
  manual_override: boolean;
  payment_source: string | null;
}

// ─── Partner program ────────────────────────────────────────────────────────
export interface PartnerStats {
  referral_code: string | null;
  referral_link: string | null;
  commission_percent: number;
  total_earned: number;
  available: number;
  pending_amount: number;
  paid_out: number;
  cancelled_amount: number;
  referrals_count: number;
  paid_referrals_count: number;
  next_approve_at: string | null;
}

export interface Referral {
  id: number;
  masked_email: string;
  username: string;
  registered_at: string;
  has_active_subscription: boolean;
}

export interface PaginatedReferrals {
  items: Referral[];
  total: number;
  offset: number;
  limit: number;
}

export interface PartnerCommissionItem {
  id: number;
  referral_username: string;
  amount_paid: number;
  commission_amount: number;
  commission_percent_snapshot: number;
  payment_type: string;
  status: "pending" | "approved" | "cancelled" | "paid";
  created_at: string | null;
  approve_at: string | null;
  refunded_at: string | null;
  paid_at: string | null;
}

export interface PaginatedCommissions {
  items: PartnerCommissionItem[];
  total: number;
  offset: number;
  limit: number;
}

export type PayoutMethod = "usdt_trc20" | "usdt_erc20" | "other";
export type PayoutStatus = "pending" | "paid" | "rejected";

export interface PartnerPayout {
  id: number;
  amount: number;
  method: PayoutMethod;
  payout_details: string;
  status: PayoutStatus;
  requested_at: string;
  processed_at: string | null;
  admin_note: string | null;
}

export interface AdminPartnerPayout extends PartnerPayout {
  partner_user_id: number;
  partner_username: string;
  partner_email: string;
}

export interface PaginatedAdminUsers {
  items: AdminUser[];
  total: number;
  page: number;
  pages: number;
}

export interface SubscriptionOut {
  id: number;
  user_id: number;
  plan: string;
  status: string;
  current_period_start: string | null;
  current_period_end: string | null;
  payment_source: string | null;
  created_at: string | null;
}

export interface AdminFeatureRequest {
  id: number;
  user_id: number;
  username: string | null;
  title: string;
  description: string | null;
  status: string;
  created_at: string | null;
}

export interface TicketMessage {
  id: number;
  ticket_id: number;
  sender: "user" | "admin";
  sender_name: string | null;
  body: string;
  created_at: string | null;
}

export interface Ticket {
  id: number;
  user_id: number;
  subject: string;
  category: "support" | "feature";
  status: "open" | "in_progress" | "resolved" | "closed";
  created_at: string | null;
  updated_at: string | null;
  messages: TicketMessage[];
}

export interface TicketListItem {
  id: number;
  user_id: number;
  subject: string;
  category: "support" | "feature";
  status: "open" | "in_progress" | "resolved" | "closed";
  created_at: string | null;
  updated_at: string | null;
  message_count: number;
  last_message: string | null;
  unread: boolean;
}

export interface AdminTicketListItem extends TicketListItem {
  username: string | null;
}

export interface AdminTicketDetail {
  id: number;
  user_id: number;
  username: string | null;
  subject: string;
  category: string;
  status: string;
  created_at: string | null;
  updated_at: string | null;
  messages: TicketMessage[];
}

// ── Trade Replay / Simulator ────────────────────────────────────────────────
export type SimulatorTimeframe = "M1" | "M5" | "M15" | "H1" | "H4" | "D1" | "W1" | "MN1";
export type SimulatorAssetClass = "forex" | "metal" | "crypto" | "index";

export interface SimulatorInstrument {
  symbol: string;
  display_name: string;
  asset_class: SimulatorAssetClass;
}

export interface Candle {
  time: number;        // UNIX seconds (UTC)
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface CandlesResponse {
  symbol: string;
  timeframe: SimulatorTimeframe;
  candles: Candle[];
}

export interface ReplayResolveResult {
  raw: string;
  canonical: string | null;
  supported: boolean;
}

export interface EconomicEvent {
  id: number;
  title: string;
  currency: string;
  impact: "low" | "medium" | "high" | "holiday";
  event_time_utc: string; // ISO UTC
  actual: string | null;
  forecast: string | null;
  previous: string | null;
}
