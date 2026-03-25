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
  created_at: string;
  trade_count: number;
}

export interface Tag {
  id: number;
  name: string;
  color: string;
}

export interface Confluence {
  id: number;
  name: string;
  description: string | null;
  color: string;
  created_at: string;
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
  symbol: string;
  direction: TradeDirection;
  status: TradeStatus;
  entry_price: number;
  exit_price: number | null;
  stop_loss: number | null;
  take_profit: number | null;
  lots: number;
  profit_loss: number | null;
  profit_loss_pips: number | null;
  commission: number;
  swap: number;
  mfe: number | null;
  open_time: string;
  close_time: string | null;
  notes: string | null;
  setup: string | null;
  emotion: string | null;
  mt5_ticket: number | null;
  created_at: string;
  execution_score: number | null;
  timeframe: string | null;
  entry_quality: string | null;
  exit_reason: string | null;
  market_context: string | null;
  session: string | null;
  classification: string | null;
  status_class: string | null;
  source: string | null;
  tags: Tag[];
  confluences: Confluence[];
  images: TradeImage[];
}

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

export interface DailyNote {
  id: number;
  date: string;
  content: string;
  mood: number | null;
  created_at: string;
  updated_at: string | null;
}

export interface Goal {
  id: number;
  title: string;
  period: string;
  period_type: "monthly" | "weekly";
  target_type: "profit" | "winrate" | "trades" | "rr";
  target_value: number;
  account_id: number | null;
  created_at: string;
  current_value: number;
  progress_pct: number;
}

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
}
