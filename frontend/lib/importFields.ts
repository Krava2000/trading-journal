// Mappable fields for the manual CSV/XLSX import — must match backend
// _MAPPABLE_FIELDS (backend/routers/trades.py). The backend assigns mapped
// price columns to Trade.entry_price / Trade.exit_price VERBATIM, with no
// direction-based swap — so the labels for these two fields must speak
// entry/exit ("вход/выход") language, never transaction-side ("покупка/
// продажа") language. A buy/sell label promises "for a short, buy = exit"
// semantics the backend does not implement (support ticket: short imported
// with inverted entry/exit).
export const MAPPABLE_FIELDS = [
  { key: "symbol", labelKey: "trades.fieldSymbol", hintKey: "trades.hintSymbol", required: true },
  { key: "direction", labelKey: "trades.fieldDirection", hintKey: "trades.hintDirection", required: true },
  { key: "entry_price", labelKey: "trades.fieldEntryPrice", hintKey: "trades.hintEntryPrice", required: true },
  { key: "exit_price", labelKey: "trades.fieldExitPrice", hintKey: "trades.hintExitPrice", required: false },
  { key: "lots", labelKey: "trades.fieldLots", hintKey: "trades.hintLots", required: true },
  { key: "profit_loss", labelKey: "trades.fieldPnL", hintKey: "trades.hintPnL", required: false },
  { key: "commission", labelKey: "trades.fieldCommission", hintKey: "trades.hintCommission", required: false },
  { key: "swap", labelKey: "trades.fieldSwap", hintKey: "trades.hintSwap", required: false },
  { key: "open_time", labelKey: "trades.fieldOpenTime", hintKey: "trades.hintOpenTime", required: true },
  { key: "close_time", labelKey: "trades.fieldCloseTime", hintKey: "trades.hintCloseTime", required: false },
  { key: "stop_loss", labelKey: "trades.fieldStopLoss", hintKey: "trades.hintStopLoss", required: false },
  { key: "take_profit", labelKey: "trades.fieldTakeProfit", hintKey: "trades.hintTakeProfit", required: false },
  { key: "external_id", labelKey: "trades.fieldExternalId", hintKey: "trades.hintExternalId", required: false },
];
