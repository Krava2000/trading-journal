"use client";
import { useState, useMemo, memo, useRef, useEffect, Suspense } from "react";
import { format } from "date-fns";
import { fmtTradeTime } from "@/lib/tradeTime";
import { Plus, Search, ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight, ChevronDown, ArrowUp, ArrowDown, ArrowUpDown, Download, Upload, CheckCircle, AlertCircle, Columns3, Check, HelpCircle, Info, SlidersHorizontal } from "lucide-react";
import { useReactTable, getCoreRowModel, flexRender, ColumnDef, SortingState } from "@tanstack/react-table";
import TradeModal from "@/components/TradeModal";
import api from "@/lib/api";
import { useTrades, useAccounts, useDeleteTrade, useSaveTrade, useSymbols } from "@/lib/queries";
import { PnlFilter, pnlFilterToParams, DEFAULT_PNL_FILTER, type PnlFilterState } from "@/components/PnlFilter";
import { AccountMultiSelect } from "@/components/AccountMultiSelect";
import { useQueryClient } from "@tanstack/react-query";
import { Trade } from "@/lib/types";
import { tradePnL } from "@/lib/pnl";
import { useT } from "@/lib/useT";
import { useRouter, useSearchParams } from "next/navigation";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { consumePendingImport } from "@/lib/pendingImport";
import { MAPPABLE_FIELDS } from "@/lib/importFields";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Tooltip, TooltipTrigger, TooltipContent, TooltipProvider } from "@/components/ui/tooltip";
import { DatePicker } from "@/components/ui/date-picker";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { useCurrency } from "@/lib/useCurrency";
import { fmtPrice, fmtQty } from "@/lib/utils";
import { useMentorStore } from "@/store/mentor";
import { PnLBadge } from "@/components/PnLBadge";
import { getErrorMessage } from "@/lib/errors";
import { CURRENCIES, currencyLabel } from "@/lib/currencies";

const PAGE_SIZES = [10, 15, 25, 50] as const;

type SortKey = "symbol" | "direction" | "entry_price" | "exit_price" | "lots" | "profit_loss" | "open_time" | "r_mfe";
type SortDir = "asc" | "desc";

// Column IDs that can be toggled (actions column is always visible)
const ALL_COLUMN_IDS = [
  "symbol", "direction", "entry_price", "exit_price", "stop_loss", "take_profit",
  "lots", "profit_loss", "commission", "swap",
  "open_time", "close_time", "r_mfe",
  "confluences",
  "emotion", "notes", "mt5_ticket",
] as const;

const DEFAULT_VISIBLE = new Set<string>([
  "symbol", "direction", "entry_price", "exit_price", "lots",
  "profit_loss", "open_time", "r_mfe",
  "confluences",
]);

function loadVisibleColumns(): Set<string> {
  try {
    const saved = localStorage.getItem("trades_columns");
    if (saved) return new Set(JSON.parse(saved));
  } catch { /* ignore */ }
  return new Set(DEFAULT_VISIBLE);
}

function saveVisibleColumns(cols: Set<string>) {
  localStorage.setItem("trades_columns", JSON.stringify([...cols]));
}

const SortIcon = memo(function SortIcon({ col, sortKey, sortDir }: { col: SortKey; sortKey: SortKey; sortDir: SortDir }) {
  if (col !== sortKey) return <ArrowUpDown size={12} className="ml-1 opacity-30" />;
  return sortDir === "asc"
    ? <ArrowUp size={12} className="ml-1 text-blue-400" />
    : <ArrowDown size={12} className="ml-1 text-blue-400" />;
});

function exportToCsv(trades: Trade[], from: string, to: string) {
  const fromDate = from ? new Date(from) : null;
  const toDate = to ? new Date(to + "T23:59:59") : null;

  const filtered = trades.filter((t) => {
    // Absolute UTC instant compared against the user-picked UTC date range —
    // this is a range filter, not a display, so it does NOT go through the
    // account-TZ helper.
    const d = new Date(t.open_time);
    if (fromDate && d < fromDate) return false;
    if (toDate && d > toDate) return false;
    return true;
  });

  if (filtered.length === 0) return 0;

  const escape = (v: unknown) => {
    const s = v == null ? "" : String(v);
    return s.includes(",") || s.includes('"') || s.includes("\n")
      ? `"${s.replace(/"/g, '""')}"`
      : s;
  };

  const headers = [
    "ID", "Account ID", "MT5 Ticket", "Symbol", "Direction", "Status",
    "Entry Price", "Exit Price", "Stop Loss", "Take Profit",
    "Lots", "P&L ($)", "R-Multiple", "P&L (pips)", "Commission", "Swap",
    "Open Time", "Close Time",
    "Emotion",
    "Notes", "Tags", "Confluences",
  ];

  const rows = filtered.map((t) => {
    const rMultiple = (() => {
      if (!t.stop_loss || !t.exit_price) return "";
      const risk = Math.abs(t.entry_price - t.stop_loss);
      if (!risk) return "";
      const reward = t.direction === "buy" ? t.exit_price - t.entry_price : t.entry_price - t.exit_price;
      return (reward / risk).toFixed(3);
    })();
    return [
      t.id,
      t.account_id,
      t.mt5_ticket ?? "",
      t.symbol,
      t.direction,
      t.status,
      t.entry_price,
      t.exit_price ?? "",
      t.stop_loss ?? "",
      t.take_profit ?? "",
      t.lots,
      t.profit_loss ?? "",
      rMultiple,
      t.profit_loss_pips ?? "",
      t.commission,
      t.swap,
      fmtTradeTime(t, "dd.MM.yyyy HH:mm"),
      fmtTradeTime(t, "dd.MM.yyyy HH:mm", "close"),
      t.emotion ?? "",
      t.notes ?? "",
      t.tags.map((tag) => tag.name).join("; "),
      t.confluences.map((c) => c.name).join("; "),
    ];
  });

  const csv = [headers, ...rows].map((row) => row.map(escape).join(",")).join("\n");
  const blob = new Blob(["\uFEFF" + csv], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `trades_${from || "all"}_${to || "all"}.csv`;
  a.click();
  URL.revokeObjectURL(url);
  return filtered.length;
}

function ExportModal({ accountId, symbol, showCancelled, open, onOpenChange }: {
  accountId?: string; symbol?: string; showCancelled: boolean; open: boolean; onOpenChange: (open: boolean) => void;
}) {
  const t = useT();
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleExport() {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (accountId) params.set("account_id", accountId);
      if (symbol) params.set("symbol", symbol);
      if (showCancelled) params.set("include_cancelled", "true");
      if (from) params.set("from_date", from);
      if (to) params.set("to_date", to);
      params.set("page", "1");
      params.set("page_size", "5000");
      params.set("sort_by", "open_time");
      params.set("sort_dir", "desc");
      const res = await api.get<{ items: Trade[] }>(`/trades/?${params}`);
      const count = exportToCsv(res.data.items, "", "");
      if (count > 0) onOpenChange(false);
    } finally {
      setLoading(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("trades.exportTitle")}</DialogTitle>
        </DialogHeader>
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label className="text-xs text-muted-foreground mb-1">{t("trades.from")}</Label>
              <DatePicker value={from} onChange={setFrom} placeholder={t("trades.exportFrom")} />
            </div>
            <div>
              <Label className="text-xs text-muted-foreground mb-1">{t("trades.to")}</Label>
              <DatePicker value={to} onChange={setTo} placeholder={t("trades.exportTo")} />
            </div>
          </div>
          <p className="text-xs text-muted-foreground">
            {t("trades.exportHint")}
          </p>
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            {t("trades.exportCancel")}
          </Button>
          <Button
            onClick={handleExport}
            disabled={loading}
          >
            <Download size={15} /> {loading ? t("trades.exportLoading") : t("trades.exportDownload")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// Known direction synonyms → auto-fills the buy/sell picker so the user only
// has to resolve unusual values. Case-insensitive; includes RU/EN variants.
const DIRECTION_SYNONYMS: Record<string, "buy" | "sell"> = {
  buy: "buy", b: "buy", long: "buy", l: "buy", "1": "buy", bull: "buy",
  bullish: "buy", "buy open": "buy", "open buy": "buy",
  покупка: "buy", купить: "buy", куплю: "buy", лонг: "buy",
  sell: "sell", s: "sell", short: "sell", "-1": "sell", bear: "sell",
  bearish: "sell", "sell open": "sell", "open sell": "sell",
  продажа: "sell", продать: "sell", продам: "sell", шорт: "sell",
};

function guessDirection(value: string): "buy" | "sell" | null {
  const v = value.trim().toLowerCase();
  if (!v) return null;
  if (DIRECTION_SYNONYMS[v]) return DIRECTION_SYNONYMS[v];
  // Substring fallback for composites like "Buy Market", "Close Short"
  if (/\b(buy|long|bull)\b/i.test(v) || /покуп|купить|лонг/i.test(v)) return "buy";
  if (/\b(sell|short|bear)\b/i.test(v) || /продаж|продать|шорт/i.test(v)) return "sell";
  return null;
}

// Mappable fields — must match backend _MAPPABLE_FIELDS.
// Extracted to lib/importFields.ts so tests can assert label semantics.

type ImportStep = "upload" | "mapping" | "done";

function ImportModal({ accounts, open, onOpenChange, onDone, initialAccountId, initialFile, initialCurrency }: {
  accounts: { id: number; name: string; currency?: string; is_backtest?: boolean; binance_api_key?: string | null; bybit_api_key?: string | null; mt5_login?: number | null }[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onDone: () => void;
  // When set, the modal opens with this account preselected — used by the
  // ?openImport=N redirect from the accounts page after a format-not-
  // recognized auto-import failure.
  initialAccountId?: string;
  // When the accounts page hands the original file over (universal-account
  // creation + auto-detect failure), preload it and jump straight to mapping.
  initialFile?: File | null;
  initialCurrency?: string;
}) {
  const t = useT();
  const defaultId = initialAccountId || (accounts[0]?.id?.toString() ?? "");
  const [accountId, setAccountId] = useState(defaultId);

  // Init runs once per open transition (false→true). `initFiredRef` guards
  // against re-running when accounts.length changes mid-open — that would
  // reset step/file and blow away in-progress mapping. The accountId gets
  // its own effect below so a late-arriving accounts list still updates the
  // selector when the user hasn't picked yet.
  const initFiredRef = useRef(false);
  useEffect(() => {
    if (!open) { initFiredRef.current = false; return; }
    if (initFiredRef.current) return;
    initFiredRef.current = true;
    const id = initialAccountId || (accounts[0]?.id?.toString() ?? "");
    setAccountId(id);
    setStep("upload");
    setResult(null);
    setError("");
    setAutoFallback(false);
    setPickedCurrency(null);
    if (initialFile) {
      setFile(initialFile);
      if (initialCurrency) setPickedCurrency(initialCurrency);
      setAutoFallback(true);
      setAutoPreviewPending(true);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // Late-arriving accounts: if the modal opened before useAccounts resolved
  // and the user hasn't touched the selector yet, default it to the first
  // account once the list lands.
  useEffect(() => {
    if (!open || initialAccountId || accountId) return;
    const fallback = accounts[0]?.id?.toString() ?? "";
    if (fallback) setAccountId(fallback);
  }, [open, accounts.length, initialAccountId, accountId, accounts]);

  // null = follow the selected account's currency (the usual case: a CSV of a
  // CNY account is in CNY). A click on a currency button, or the currency the
  // accounts page hands over, pins an explicit choice.
  const [pickedCurrency, setPickedCurrency] = useState<string | null>(null);
  const [tzOffset, setTzOffset] = useState("auto");
  const [file, setFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<{ imported: number; total: number; skipped?: number } | null>(null);
  const [error, setError] = useState("");
  const [step, setStep] = useState<ImportStep>("upload");

  // Mapping state
  const [fileHeaders, setFileHeaders] = useState<string[]>([]);
  const [sampleRows, setSampleRows] = useState<string[][]>([]);
  const [uniqueValues, setUniqueValues] = useState<string[][]>([]);
  const [uniqueValuesTruncated, setUniqueValuesTruncated] = useState<boolean[]>([]);
  const [uniqueValuesHasDuplicates, setUniqueValuesHasDuplicates] = useState<boolean[]>([]);
  const [rowCount, setRowCount] = useState(0);
  const [mapping, setMapping] = useState<Record<string, string>>({});

  // Saved column-mapping templates — per-user presets. Loaded once on mount
  // and refetched whenever the user creates/deletes one from this modal.
  type ImportTemplate = { id: number; name: string; column_mapping: Record<string, string>; file_columns?: string[] | null; created_at: string };
  const [templates, setTemplates] = useState<ImportTemplate[]>([]);
  const [selectedTemplateId, setSelectedTemplateId] = useState<number | null>(null);
  // Fields whose header from the selected template isn't present in the
  // current file — we surface them as amber warnings so the user knows
  // what was silently skipped.
  const [missingFromTemplate, setMissingFromTemplate] = useState<string[]>([]);
  // Save-template mini-dialog — replaces window.prompt with a styled modal.
  const [saveTemplateOpen, setSaveTemplateOpen] = useState(false);
  const [saveTemplateName, setSaveTemplateName] = useState("");
  const confirm = useConfirm();
  // True when we land in the mapping step because auto-detect failed, not
  // because the user clicked "Ручной маппинг" themselves.
  const [autoFallback, setAutoFallback] = useState(false);
  // Set when the modal opens with a preloaded file from the accounts page —
  // we auto-run preview once `file` state lands, skipping the file picker.
  const [autoPreviewPending, setAutoPreviewPending] = useState(false);
  // Per-value buy/sell assignment for the direction column. Keys are the raw
  // cell values exactly as returned by /preview-csv (original casing preserved).
  const [directionValues, setDirectionValues] = useState<Record<string, "buy" | "sell">>({});

  // Unique values of the column currently mapped to `direction` (if any).
  // Empty array if direction is unset, using a sentinel, or the column is absent.
  const directionColValues: string[] = useMemo(() => {
    const header = mapping.direction;
    if (!header || header.startsWith("__")) return [];
    const idx = fileHeaders.indexOf(header);
    if (idx < 0) return [];
    return uniqueValues[idx] ?? [];
  }, [mapping.direction, fileHeaders, uniqueValues]);

  // True when user mapped external_id to a column whose values aren't unique
  // per row — almost always means they picked Order ID instead of Trade ID,
  // which would silently merge different fills together on upsert.
  const externalIdHasDuplicates = useMemo(() => {
    const header = mapping.external_id;
    if (!header || header.startsWith("__")) return false;
    const idx = fileHeaders.indexOf(header);
    if (idx < 0) return false;
    return uniqueValuesHasDuplicates[idx] ?? false;
  }, [mapping.external_id, fileHeaders, uniqueValuesHasDuplicates]);

  const directionColTruncated = useMemo(() => {
    const header = mapping.direction;
    if (!header || header.startsWith("__")) return false;
    const idx = fileHeaders.indexOf(header);
    if (idx < 0) return false;
    return uniqueValuesTruncated[idx] ?? false;
  }, [mapping.direction, fileHeaders, uniqueValuesTruncated]);

  // Whenever the user changes the direction column, reset the value-map and
  // pre-fill known synonyms. Values that don't resolve stay unset — the user
  // must pick buy/sell explicitly before import is allowed.
  useEffect(() => {
    if (directionColValues.length === 0) {
      setDirectionValues({});
      return;
    }
    setDirectionValues((prev) => {
      const next: Record<string, "buy" | "sell"> = {};
      for (const v of directionColValues) {
        next[v] = prev[v] ?? guessDirection(v) ?? ("" as "buy" | "sell");
      }
      // Drop sentinels so they are treated as unset
      for (const k of Object.keys(next)) {
        if (next[k] !== "buy" && next[k] !== "sell") delete next[k];
      }
      return next;
    });
  }, [directionColValues]);

  const directionValuesComplete =
    directionColValues.length === 0 ||
    directionColValues.every((v) => directionValues[v] === "buy" || directionValues[v] === "sell");

  const selectedAccount = accounts.find((a) => String(a.id) === accountId);
  const isBinanceAccount = !!selectedAccount?.binance_api_key;
  const importCurrency = pickedCurrency ?? selectedAccount?.currency ?? "USD";

  // Auto-import (existing formats: MT5, Binance, Bybit)
  async function handleAutoImport() {
    if (!file || !accountId) return;
    setLoading(true);
    setError("");
    setResult(null);
    try {
      const form = new FormData();
      form.append("file", file);
      let url = `/trades/import-csv?account_id=${accountId}&currency=${importCurrency}`;
      if (isBinanceAccount && tzOffset !== "auto") {
        url += `&tz_offset=${tzOffset}`;
      }
      const res = await api.post(url, form, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      setResult(res.data);
      setStep("done");
      onDone();
    } catch (e: unknown) {
      const err = e as { response?: { data?: { detail?: string }; status?: number } };
      const detail = err?.response?.data?.detail ?? "";
      const status = err?.response?.status;
      // Hard-block errors that manual mapping can't recover from — show as-is.
      const blockers = ["too large", "ZIP", "Empty file", "Файл пустой", "not found", "permission"];
      const isBlocker = blockers.some((b) => detail.toLowerCase().includes(b.toLowerCase()));
      // Any other 400 means auto-detect couldn't parse the file; fall through
      // to the manual column mapper so the user still gets a way to import.
      if (status === 400 && !isBlocker) {
        setError("");
        setAutoFallback(true);
        handlePreview();
      } else {
        setError(getErrorMessage(e, "trades.importError"));
      }
    } finally {
      setLoading(false);
    }
  }

  // Preview file for manual mapping
  async function handlePreview() {
    if (!file) return;
    setLoading(true);
    setError("");
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await api.post("/trades/preview-csv", form, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      const { headers, sample_rows, row_count, unique_values, unique_values_truncated, unique_values_has_duplicates } = res.data;
      setFileHeaders(headers);
      setSampleRows(sample_rows);
      setUniqueValues(unique_values ?? []);
      setUniqueValuesTruncated(unique_values_truncated ?? []);
      setUniqueValuesHasDuplicates(unique_values_has_duplicates ?? []);
      setRowCount(row_count);
      // Auto-map by matching names
      const autoMap: Record<string, string> = {};
      for (const field of MAPPABLE_FIELDS) {
        const match = headers.find((h: string) => {
          const hl = h.toLowerCase().replace(/[_\s-]/g, "");
          const fl = field.key.replace(/_/g, "");
          return hl === fl || hl.includes(fl) || fl.includes(hl);
        });
        if (match) autoMap[field.key] = match;
      }
      // Load user's saved templates and auto-pick the best match if any.
      let loadedTemplates: ImportTemplate[] = [];
      try {
        const tr = await api.get<ImportTemplate[]>("/trades/import-templates");
        loadedTemplates = tr.data || [];
        setTemplates(loadedTemplates);
      } catch { /* templates are optional — failure shouldn't block import */ }
      const best = pickBestTemplate(loadedTemplates, headers);
      if (best) {
        const applied = applyTemplateMapping(best, headers);
        setMapping(applied.mapping);
        setSelectedTemplateId(best.id);
        setMissingFromTemplate(applied.missing);
      } else {
        setMapping(autoMap);
        setSelectedTemplateId(null);
        setMissingFromTemplate([]);
      }
      setStep("mapping");
    } catch (e: unknown) {
      setError(getErrorMessage(e, "trades.importError"));
    } finally {
      setLoading(false);
    }
  }

  // Auto-run preview when the modal opens with a preloaded file (universal-
  // account fallback flow). We wait for both file and accountId to land in
  // state before firing — handlePreview reads `file` from closure.
  useEffect(() => {
    if (autoPreviewPending && file && accountId) {
      setAutoPreviewPending(false);
      handlePreview();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoPreviewPending, file, accountId]);

  // ── Template helpers ────────────────────────────────────────────────────────

  // Returns the template whose `file_columns` overlap most with the headers
  // we just parsed. Breaks ties by most-recently-created. Returns null when
  // overlap is too weak to matter (< 60% of template's declared columns).
  function pickBestTemplate(tpls: ImportTemplate[], headers: string[]): ImportTemplate | null {
    if (tpls.length === 0) return null;
    const headerSet = new Set(headers.map((h) => h.toLowerCase().trim()));
    let best: { tpl: ImportTemplate; score: number } | null = null;
    for (const tpl of tpls) {
      const cols = tpl.file_columns || Object.values(tpl.column_mapping || {});
      if (cols.length === 0) continue;
      let hit = 0;
      for (const c of cols) if (headerSet.has(c.toLowerCase().trim())) hit++;
      const score = hit / cols.length;
      if (score < 0.6) continue;
      if (!best || score > best.score) best = { tpl, score };
    }
    return best?.tpl ?? null;
  }

  // Apply a template's mapping against the current file's headers.
  // Missing headers are skipped (left unmapped) and returned as warnings.
  function applyTemplateMapping(tpl: ImportTemplate, headers: string[]): {
    mapping: Record<string, string>;
    missing: string[];
  } {
    const nextMapping: Record<string, string> = {};
    const missing: string[] = [];
    const normalized = new Map(headers.map((h) => [h.toLowerCase().trim(), h]));
    for (const [fieldKey, headerFromTpl] of Object.entries(tpl.column_mapping || {})) {
      // Preserve sentinel values like __all_buy__ / __now__ / __all_one__
      if (headerFromTpl.startsWith("__") && headerFromTpl.endsWith("__")) {
        nextMapping[fieldKey] = headerFromTpl;
        continue;
      }
      const match = normalized.get(headerFromTpl.toLowerCase().trim());
      if (match) {
        nextMapping[fieldKey] = match;
      } else {
        missing.push(fieldKey);
      }
    }
    return { mapping: nextMapping, missing };
  }

  async function handleApplyTemplate(templateId: number | null) {
    if (templateId === null) {
      setSelectedTemplateId(null);
      setMissingFromTemplate([]);
      return;
    }
    const tpl = templates.find((x) => x.id === templateId);
    if (!tpl) return;
    const applied = applyTemplateMapping(tpl, fileHeaders);
    setMapping(applied.mapping);
    setSelectedTemplateId(templateId);
    setMissingFromTemplate(applied.missing);
  }

  function handleSaveTemplate() {
    // Preselect the currently active template's name when overwriting, so
    // the user just has to hit Enter to update in place.
    const current = templates.find((x) => x.id === selectedTemplateId);
    setSaveTemplateName(current?.name ?? "");
    setSaveTemplateOpen(true);
  }

  async function handleConfirmSaveTemplate() {
    const name = saveTemplateName.trim();
    if (!name) return;
    try {
      const res = await api.post<ImportTemplate>("/trades/import-templates", {
        name,
        column_mapping: mapping,
        file_columns: fileHeaders,
      });
      setTemplates((prev) => [res.data, ...prev.filter((x) => x.id !== res.data.id)]);
      setSelectedTemplateId(res.data.id);
      setMissingFromTemplate([]);
      setSaveTemplateOpen(false);
      setSaveTemplateName("");
    } catch (e: unknown) {
      setError(getErrorMessage(e, "trades.importError"));
    }
  }

  async function handleDeleteTemplate() {
    if (selectedTemplateId === null) return;
    const ok = await confirm({
      title: t("trades.importTemplateDeleteConfirm") || "Удалить этот шаблон?",
      description: templates.find((x) => x.id === selectedTemplateId)?.name || "",
      variant: "destructive",
    });
    if (!ok) return;
    try {
      await api.delete(`/trades/import-templates/${selectedTemplateId}`);
      setTemplates((prev) => prev.filter((x) => x.id !== selectedTemplateId));
      setSelectedTemplateId(null);
      setMissingFromTemplate([]);
    } catch (e: unknown) {
      setError(getErrorMessage(e, "trades.importError"));
    }
  }

  // Import with manual mapping
  async function handleMappedImport() {
    if (!file || !accountId) return;
    // Check required fields
    const missing = MAPPABLE_FIELDS.filter((f) => f.required && !mapping[f.key]);
    if (missing.length) {
      setError(`${t("trades.importMapMissing")}: ${missing.map((f) => t(f.labelKey)).join(", ")}`);
      return;
    }
    if (!directionValuesComplete) {
      setError(t("trades.importDirectionValuesMissing"));
      return;
    }
    setLoading(true);
    setError("");
    setResult(null);
    try {
      const form = new FormData();
      form.append("file", file);
      const dirValuesParam = encodeURIComponent(JSON.stringify(directionValues));
      const res = await api.post(
        `/trades/import-mapped?account_id=${accountId}&currency=${importCurrency}&mapping=${encodeURIComponent(JSON.stringify(mapping))}&direction_values=${dirValuesParam}`,
        form,
        { headers: { "Content-Type": "multipart/form-data" } },
      );
      setResult(res.data);
      setStep("done");
      onDone();
    } catch (e: unknown) {
      setError(getErrorMessage(e, "trades.importError"));
    } finally {
      setLoading(false);
    }
  }

  function updateMapping(fieldKey: string, headerValue: string) {
    setMapping((prev) => {
      const next = { ...prev };
      if (headerValue === "__none__") {
        delete next[fieldKey];
      } else {
        next[fieldKey] = headerValue;
      }
      return next;
    });
    // User diverged from the preset — drop the selection highlight so the
    // dropdown doesn't lie about which template is active.
    setSelectedTemplateId(null);
    setMissingFromTemplate([]);
  }

  // ── Upload step ────────────────────────────────────────────────────────────
  if (step === "mapping") {
    const mappedCount = Object.keys(mapping).length;
    const requiredMapped = MAPPABLE_FIELDS.filter((f) => f.required && mapping[f.key]).length;
    const requiredTotal = MAPPABLE_FIELDS.filter((f) => f.required).length;
    return (
      <TooltipProvider delay={120}>
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent className="sm:max-w-2xl max-h-[85vh] flex flex-col">
          <DialogHeader>
            <DialogTitle>{t("trades.importMapping") || "Column Mapping"}</DialogTitle>
          </DialogHeader>
          <div className="space-y-4 overflow-y-auto flex-1">
            {/* Saved column-mapping template picker. Appears above the actual
                mapping fields so users can one-click apply a preset. */}
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-xs font-medium text-muted-foreground shrink-0">
                {t("trades.importTemplateLabel") || "Шаблон"}
              </span>
              <select
                value={selectedTemplateId ?? "__none__"}
                onChange={(e) => handleApplyTemplate(e.target.value === "__none__" ? null : Number(e.target.value))}
                className="flex-1 min-w-[180px] text-xs bg-card border border-border rounded px-2 py-1.5 text-foreground"
              >
                <option value="__none__">— {t("trades.importTemplateNone") || "без шаблона"} —</option>
                {templates.map((tpl) => (
                  <option key={tpl.id} value={tpl.id}>{tpl.name}</option>
                ))}
              </select>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleSaveTemplate}
                disabled={Object.keys(mapping).length === 0}
              >
                {t("trades.importTemplateSave") || "Сохранить"}
              </Button>
              {selectedTemplateId !== null && (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={handleDeleteTemplate}
                  className="text-destructive hover:text-destructive"
                >
                  {t("trades.importTemplateDelete") || "Удалить"}
                </Button>
              )}
            </div>
            {missingFromTemplate.length > 0 && (
              <div className="flex items-start gap-2 text-xs text-amber-300 bg-amber-500/10 border border-amber-500/30 rounded-lg p-3">
                <AlertCircle size={13} className="mt-0.5 shrink-0" />
                <span>
                  {t("trades.importTemplateMissing") || "В файле не найдены колонки из шаблона"}:{" "}
                  <code className="text-[11px]">
                    {missingFromTemplate.map((k) => t(MAPPABLE_FIELDS.find((f) => f.key === k)?.labelKey || k)).join(", ")}
                  </code>
                </span>
              </div>
            )}
            {autoFallback && (
              <div className="flex items-start gap-2 text-sm text-foreground bg-muted/40 border border-border rounded-lg p-3">
                <Info size={15} className="mt-0.5 shrink-0 text-muted-foreground" />
                <span>{t("trades.importAutoFallback")}</span>
              </div>
            )}
            {!mapping.external_id && (
              <p className="text-[11px] text-muted-foreground bg-muted/40 border border-border rounded px-2 py-1.5">
                {t("trades.importExternalIdTip")}
              </p>
            )}

            {/* Sample data preview */}
            {sampleRows.length > 0 && (
              <div className="overflow-x-auto rounded-lg border border-border">
                <table className="text-[10px] w-full">
                  <thead>
                    <tr className="bg-muted/50">
                      {fileHeaders.map((h, i) => (
                        <th key={i} className="px-2 py-1 text-left font-medium text-muted-foreground whitespace-nowrap">{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {sampleRows.slice(0, 3).map((row, ri) => (
                      <tr key={ri} className="border-t border-border/50">
                        {fileHeaders.map((_, ci) => (
                          <td key={ci} className="px-2 py-0.5 text-muted-foreground whitespace-nowrap max-w-[120px] truncate">{row[ci] || ""}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {/* Mapping selectors */}
            <div className="grid grid-cols-2 gap-2">
              {MAPPABLE_FIELDS.map((field) => (
                <div key={field.key} className={field.key === "external_id" ? "col-span-2 space-y-1" : ""}>
                  <div className="flex items-center gap-2">
                    <span className={`text-xs w-32 shrink-0 ${field.required ? "font-medium text-foreground" : "text-muted-foreground"}`}>
                      {t(field.labelKey)}{field.required ? " *" : ""}
                      <Tooltip>
                        <TooltipTrigger
                          className="ml-1 align-middle text-muted-foreground/60 hover:text-foreground transition-colors"
                          aria-label={t(field.labelKey)}
                        >
                          <HelpCircle size={12} />
                        </TooltipTrigger>
                        <TooltipContent side="top">{t(field.hintKey)}</TooltipContent>
                      </Tooltip>
                    </span>
                    <select
                      value={mapping[field.key] || "__none__"}
                      onChange={(e) => updateMapping(field.key, e.target.value)}
                      className="flex-1 text-xs bg-card border border-border rounded px-2 py-1.5 text-foreground"
                    >
                      <option value="__none__">— {t("trades.importSkip") || "skip"} —</option>
                      {field.key === "direction" && (
                        <>
                          <option value="__all_buy__">Buy ({t("trades.importAllRows")})</option>
                          <option value="__all_sell__">Sell ({t("trades.importAllRows")})</option>
                        </>
                      )}
                      {field.key === "open_time" && (
                        <option value="__now__">{t("trades.importNow") || "Now (current time)"}</option>
                      )}
                      {field.key === "lots" && (
                        <option value="__all_one__">{t("trades.importAllOne")}</option>
                      )}
                      {fileHeaders.filter((h) => {
                        if (!h) return false;
                        const usedBy = Object.entries(mapping).find(([, v]) => v === h);
                        return !usedBy || usedBy[0] === field.key;
                      }).map((h, i) => (
                        <option key={`${h}-${i}`} value={h}>{h}</option>
                      ))}
                    </select>
                  </div>
                  {field.key === "external_id" && mapping.external_id && (
                    <p className="text-[11px] text-muted-foreground pl-[8.5rem]">
                      {t("trades.importExternalIdHint")}
                    </p>
                  )}
                  {field.key === "external_id" && externalIdHasDuplicates && (
                    <div className="flex items-start gap-2 text-[11px] text-amber-300 bg-amber-500/10 border border-amber-500/30 rounded px-2 py-1.5 ml-[8.5rem]">
                      <AlertCircle size={13} className="mt-0.5 shrink-0" />
                      <span>{t("trades.importExternalIdDuplicates")}</span>
                    </div>
                  )}
                </div>
              ))}
            </div>

            {directionColValues.length > 0 && (
              <div className="rounded-lg border border-border bg-muted/30 p-3 space-y-2">
                <div className="text-xs font-medium">{t("trades.importDirectionValues")}</div>
                <p className="text-[11px] text-muted-foreground">
                  {t("trades.importDirectionValuesHint")}
                </p>
                {directionColTruncated && (
                  <div className="flex items-start gap-2 text-[11px] text-amber-300 bg-amber-500/10 border border-amber-500/30 rounded px-2 py-1.5">
                    <AlertCircle size={13} className="mt-0.5 shrink-0" />
                    <span>{t("trades.importDirectionTooManyValues")}</span>
                  </div>
                )}
                <div className="space-y-1.5">
                  {directionColValues.map((val) => (
                    <div key={val} className="flex items-center gap-2">
                      <code className="text-xs bg-card border border-border rounded px-2 py-1 flex-1 truncate">{val}</code>
                      <span className="text-xs text-muted-foreground">→</span>
                      <div className="flex gap-1">
                        {(["buy", "sell"] as const).map((side) => (
                          <button
                            key={side}
                            type="button"
                            onClick={() => setDirectionValues((p) => ({ ...p, [val]: side }))}
                            className={`text-xs px-2.5 py-1 rounded border transition ${
                              directionValues[val] === side
                                ? side === "buy"
                                  ? "bg-green-500/20 border-green-500/50 text-green-300"
                                  : "bg-red-500/20 border-red-500/50 text-red-300"
                                : "border-border text-muted-foreground hover:text-foreground"
                            }`}
                          >
                            {side === "buy" ? "Buy" : "Sell"}
                          </button>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <p className="text-[10px] text-muted-foreground">
              {t("trades.importMappingStatus")}: {mappedCount} ({requiredMapped}/{requiredTotal} {t("trades.importRequired")})
            </p>

            {error && (
              <div className="flex items-start gap-2 text-red-400 text-sm bg-red-500/10 rounded-lg p-3">
                <AlertCircle size={15} className="mt-0.5 shrink-0" />{error}
              </div>
            )}
          </div>
          <DialogFooter className="sm:justify-between">
            <a
              href="/blog/zagruzka-csv-xlsx"
              target="_blank"
              rel="noopener noreferrer"
              className="text-xs text-muted-foreground hover:text-foreground transition-colors"
            >
              {t("trades.importHelp")}
            </a>
            <div className="flex gap-2">
              <Button variant="ghost" onClick={() => { setStep("upload"); setError(""); }}>
                {t("trades.importBack") || "Back"}
              </Button>
              <Button
                onClick={handleMappedImport}
                disabled={loading || requiredMapped < requiredTotal || !directionValuesComplete}
              >
                <Upload size={15} /> {loading ? t("trades.importLoading") : `${t("trades.importBtn")} (${rowCount})`}
              </Button>
            </div>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Styled replacement for window.prompt — name entry for a new/updated
          column-mapping template. */}
      <Dialog open={saveTemplateOpen} onOpenChange={setSaveTemplateOpen}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>{t("trades.importTemplateSavePrompt") || "Название шаблона"}</DialogTitle>
          </DialogHeader>
          <Input
            autoFocus
            value={saveTemplateName}
            onChange={(e) => setSaveTemplateName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && saveTemplateName.trim()) {
                e.preventDefault();
                handleConfirmSaveTemplate();
              }
            }}
            placeholder={t("trades.importTemplateNamePlaceholder") || "напр. FTMO MT5"}
          />
          <DialogFooter className="gap-2">
            <Button variant="ghost" onClick={() => setSaveTemplateOpen(false)}>
              {t("common.cancel") || "Отмена"}
            </Button>
            <Button
              onClick={handleConfirmSaveTemplate}
              disabled={!saveTemplateName.trim()}
            >
              {t("common.save") || "Сохранить"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      </TooltipProvider>
    );
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("trades.importTitle")}</DialogTitle>
        </DialogHeader>
        <div className="space-y-4">
          <div>
            <Label className="text-xs text-muted-foreground mb-1">{t("trades.importAccount")}</Label>
            <Select value={accountId} onValueChange={(v) => setAccountId(v ?? "")}>
              <SelectTrigger className="w-full">
                <SelectValue placeholder={t("trades.importSelectAccount")}>{(value: string) => {
                  const a = accounts.find(x => String(x.id) === value);
                  if (!a) return t("trades.importSelectAccount");
                  return a.is_backtest ? `${a.name} (${t("backtest.typeLabel")})` : a.name;
                }}</SelectValue>
              </SelectTrigger>
              <SelectContent>
                {/* Backtest accounts are filtered out — CSV import into a
                    replay-mode account would mix synthetic and imported
                    trades and break the workspace's reset/equity tracking.
                    Backend also rejects (see /trades/import-csv). */}
                {accounts.filter((a) => !a.is_backtest).map((a) => (
                  <SelectItem key={a.id} value={String(a.id)} label={a.name}>{a.name}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div>
            <Label className="text-xs text-muted-foreground mb-1">{t("trades.importCsvFile")}</Label>
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => {
                  const input = document.createElement("input");
                  input.type = "file";
                  input.accept = ".xlsx,.xls,.html,.htm,.xml,.csv,.tsv,.txt";
                  input.onchange = () => { setFile(input.files?.[0] ?? null); setResult(null); setError(""); setStep("upload"); };
                  input.click();
                }}
              >
                <Upload size={14} /> {t("trades.importChooseFile")}
              </Button>
              {file && <span className="text-xs text-muted-foreground truncate max-w-[200px]">{file.name}</span>}
            </div>
          </div>
          <div>
            <Label className="text-xs text-muted-foreground mb-1">{t("trades.importCurrency")}</Label>
            <div className="flex flex-wrap gap-2">
              {CURRENCIES.map(({ code }) => (
                <button
                  key={code}
                  type="button"
                  onClick={() => setPickedCurrency(code)}
                  className={`flex-1 px-3 py-1.5 rounded-lg text-sm border transition-colors ${importCurrency === code ? "border-primary bg-primary/10 font-medium" : "border-border hover:bg-accent"}`}
                >
                  {currencyLabel(code)}
                </button>
              ))}
            </div>
          </div>
          {isBinanceAccount && (
            <div>
              <Label className="text-xs text-muted-foreground mb-1">UTC {t("trades.importTimezone") || "timezone"}</Label>
              <div className="flex gap-1.5 flex-wrap">
                {["auto", ...Array.from({ length: 25 }, (_, i) => String(i - 12))].map((tz) => (
                  <button
                    key={tz}
                    type="button"
                    onClick={() => setTzOffset(tz)}
                    className={`px-2 py-1 rounded text-xs border transition-colors ${tzOffset === tz ? "border-primary bg-primary/10 font-medium" : "border-border hover:bg-accent"}`}
                  >
                    {tz === "auto" ? "Auto" : `${Number(tz) >= 0 ? "+" : ""}${tz}`}
                  </button>
                ))}
              </div>
              <p className="text-[10px] text-muted-foreground mt-1">{t("trades.importTzHint") || "Select the UTC offset you used when exporting from Binance"}</p>
            </div>
          )}
          <p className="text-xs text-muted-foreground">
            {t("trades.importHint")}<br />
            {t("trades.importHint2")}
          </p>
          <a
            href="/blog/zagruzka-csv-xlsx"
            target="_blank"
            rel="noopener noreferrer"
            className="text-xs text-muted-foreground hover:text-foreground transition-colors block"
          >
            {t("trades.importHelp")}
          </a>
          {error && (
            <div className="flex items-start gap-2 text-red-400 text-sm bg-red-500/10 rounded-lg p-3">
              <AlertCircle size={15} className="mt-0.5 shrink-0" />{error}
            </div>
          )}
          {result && (
            <div className="flex items-center gap-2 text-green-400 text-sm bg-green-500/10 rounded-lg p-3">
              <CheckCircle size={15} />
              <span>
                {t("trades.importSuccess").replace("{imported}", String(result.imported)).replace("{total}", String(result.total))}
                {result.skipped ? ` (${result.skipped} skipped — already synced)` : ""}
              </span>
            </div>
          )}
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            {result ? t("trades.importClose") : t("trades.importCancel")}
          </Button>
          {file && !result && (
            <Button variant="outline" onClick={() => { setAutoFallback(false); handlePreview(); }} disabled={loading}>
              {t("trades.importManualMapping") || "Manual mapping"}
            </Button>
          )}
          <Button
            onClick={result ? () => { setResult(null); setError(""); setStep("upload"); } : handleAutoImport}
            disabled={!result && (!file || !accountId || loading)}
            variant={result ? "outline" : "default"}
          >
            <Upload size={15} /> {result ? (t("trades.importMore")) : loading ? t("trades.importLoading") : t("trades.importBtn")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function SymbolMultiSelect({ allSymbols, selected, onChange }: { allSymbols: string[]; selected: Set<string>; onChange: (s: Set<string>) => void }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    function handler(e: MouseEvent) { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); }
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);
  function toggle(sym: string) {
    const next = new Set(selected);
    if (next.has(sym)) next.delete(sym); else next.add(sym);
    onChange(next);
  }
  const label = selected.size === 0 ? t("trades.allInstruments") : selected.size <= 2 ? [...selected].join(", ") : `${selected.size} ${t("trades.instruments")}`;
  return (
    <div className="relative" ref={ref}>
      <Button variant="outline" size="sm" onClick={() => setOpen((v) => !v)} className="w-[180px] justify-between text-xs font-normal">
        <span className="truncate">{label}</span>
        <ChevronDown className="w-3 h-3 ml-1 shrink-0" />
      </Button>
      {open && (
        <div className="absolute top-full mt-1 left-0 z-50 w-52 max-h-64 overflow-y-auto rounded-lg border border-border bg-popover shadow-xl p-1">
          {allSymbols.length === 0 && <p className="text-xs text-muted-foreground px-2 py-1">{t("trades.noData")}</p>}
          {allSymbols.map((sym) => (
            <label key={sym} className="flex items-center gap-2 px-2 py-1.5 rounded-md text-sm hover:bg-accent cursor-pointer transition-colors">
              <input type="checkbox" checked={selected.has(sym)} onChange={() => toggle(sym)} className="accent-primary" />
              {sym}
            </label>
          ))}
        </div>
      )}
    </div>
  );
}

function TradesPageContent() {
  const t = useT();
  const confirm = useConfirm();
  const router = useRouter();
  const isMentorView = !!useMentorStore((s) => s.viewingStudentId);
  const { symbol: currSym, formatNoSign: fmtAbs, convert } = useCurrency();
  const [symbolFilter, setSymbolFilter] = useState<Set<string>>(new Set());
  const [accountFilters, setAccountFilters] = useState<Set<string>>(new Set());
  // Empty-state link from analytics → /dashboard/trades?cancelled=1 pre-opens
  // cancelled view so the user can flag promahs without an extra click. We
  // read once at mount and ignore later URL changes — toggling the checkbox
  // afterwards shouldn't fight with the param.
  const searchParams = useSearchParams();
  const [showCancelled, setShowCancelled] = useState(() => searchParams?.get("cancelled") === "1");
  const [showModal, setShowModal] = useState(false);
  const [showExport, setShowExport] = useState(false);
  const [showImport, setShowImport] = useState(false);
  const [importForAccountId, setImportForAccountId] = useState<string | undefined>(undefined);
  const [pendingImportFile, setPendingImportFile] = useState<File | null>(null);
  const [pendingImportCurrency, setPendingImportCurrency] = useState<string | undefined>(undefined);
  const [editTrade, setEditTrade] = useState<Trade | null>(null);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState<number>(15);
  const [sortKey, setSortKey] = useState<SortKey>("open_time");
  const [sortDir, setSortDir] = useState<SortDir>("desc");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [visibleCols, setVisibleCols] = useState<Set<string>>(new Set(DEFAULT_VISIBLE));
  const [colsLoaded, setColsLoaded] = useState(false);

  useEffect(() => {
    setVisibleCols(loadVisibleColumns());
    setColsLoaded(true);
  }, []);

  // Accounts page redirects here with ?openImport=N when auto-import fails
  // on a newly-created manual account — so the user can finish via the
  // column mapper without losing the account they just created. We peel
  // the param off the URL after consuming it so reloads don't keep
  // re-opening the modal.
  useEffect(() => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    const v = params.get("openImport");
    if (!v) return;
    setImportForAccountId(v);
    // If the accounts page handed off the original file, jump straight to
    // the column mapper instead of making the user re-pick file + account.
    const pending = consumePendingImport();
    if (pending && String(pending.accountId) === v) {
      setPendingImportFile(pending.file);
      setPendingImportCurrency(pending.currency);
    }
    setShowImport(true);
    params.delete("openImport");
    const clean = params.toString();
    const url = window.location.pathname + (clean ? `?${clean}` : "");
    window.history.replaceState({}, "", url);
  }, []);
  const [showColPicker, setShowColPicker] = useState(false);
  const colPickerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!showColPicker) return;
    function handler(e: MouseEvent) { if (colPickerRef.current && !colPickerRef.current.contains(e.target as Node)) setShowColPicker(false); }
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [showColPicker]);

  function toggleCol(id: string) {
    setVisibleCols((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      saveVisibleColumns(next);
      return next;
    });
  }
  const [pnlFilter, setPnlFilter] = useState<PnlFilterState>(DEFAULT_PNL_FILTER);
  const [showHidden, setShowHidden] = useState(false);
  // Mobile-only: filter controls (SymbolMultiSelect, AccountMultiSelect, date
  // range, PnlFilter, …) move into this bottom sheet below md. Desktop keeps
  // the inline row and never touches this flag.
  const [showFilters, setShowFilters] = useState(false);

  const symbolFilterStr = symbolFilter.size > 0 ? [...symbolFilter].join(",") : undefined;
  const qc = useQueryClient();
  const filterParams = showHidden ? {} : pnlFilterToParams(pnlFilter);
  const { data, refetch } = useTrades({
    accountId: accountFilters.size > 0 ? [...accountFilters].join(",") : undefined,
    symbol: symbolFilterStr,
    page,
    pageSize,
    sortBy: sortKey,
    sortDir,
    includeCancelled: showCancelled,
    fromDate: fromDate || undefined,
    toDate: toDate || undefined,
    breakevenThreshold: filterParams.breakevenThreshold,
    minPnl: filterParams.minPnl,
    maxPnl: filterParams.maxPnl,
  });
  const trades = data?.items ?? [];
  const totalPages = data?.pages ?? 1;
  const totalCount = data?.total ?? 0;
  const { data: accounts = [] } = useAccounts();
  const { data: symbolsData } = useSymbols(accountFilters.size > 0 ? [...accountFilters].join(",") : undefined);
  const allSymbols = symbolsData ?? [];
  const deleteMutation = useDeleteTrade();
  const saveTrade = useSaveTrade();

  // Returns true if it's safe to proceed (the user has at least one account).
  // When the user has none, we show a confirm dialog and route them to the
  // accounts page on accept; either way the caller should bail.
  async function guardNoAccounts(): Promise<boolean> {
    if (accounts.length > 0) return true;
    const ok = await confirm({
      title: t("trades.noAccountTitle"),
      description: t("trades.noAccountDesc"),
      confirmLabel: t("trades.noAccountConfirm"),
      cancelLabel: t("trades.noAccountCancel"),
    });
    if (ok) router.push("/dashboard/accounts");
    return false;
  }

  function load() {
    refetch();
    qc.invalidateQueries({ queryKey: ["analytics"] });
  }

  function openEdit(trade: Trade) {
    setEditTrade(trade);
    setShowModal(true);
  }

  async function deleteTrade(id: number) {
    const ok = await confirm({ description: t("trades.confirmDelete"), variant: "destructive" });
    if (!ok) return;
    deleteMutation.mutate(id);
  }

  // -- TanStack Table: sorting state bridged to server-side sort --
  const sorting: SortingState = useMemo(
    () => [{ id: sortKey, desc: sortDir === "desc" }],
    [sortKey, sortDir]
  );

  function onSortingChange(updaterOrValue: SortingState | ((old: SortingState) => SortingState)) {
    const next = typeof updaterOrValue === "function" ? updaterOrValue(sorting) : updaterOrValue;
    if (next.length === 0) {
      // reset
      setSortKey("open_time");
      setSortDir("desc");
    } else {
      const col = next[0];
      setSortKey(col.id as SortKey);
      setSortDir(col.desc ? "desc" : "asc");
    }
    setPage(1);
  }

  // -- Column definitions --
  const columns: ColumnDef<Trade, unknown>[] = useMemo(() => [
    {
      accessorKey: "symbol",
      header: t("trades.symbol"),
      enableSorting: true,
      cell: ({ row }) => {
        const tr = row.original;
        return (
          <span className={`font-medium ${tr.status === "cancelled" && !tr.is_missed ? "line-through text-muted-foreground" : ""}`}>
            {tr.symbol}
          </span>
        );
      },
      meta: { align: "left" },
    },
    {
      accessorKey: "direction",
      header: t("trades.direction"),
      enableSorting: true,
      cell: ({ row }) => {
        const tr = row.original;
        // Cancelled badge toggles `is_missed`. Toggling is only possible when
        // the user is viewing cancelled trades (otherwise plain-cancelled rows
        // are hidden and there is no way to clear an accidental flag).
        const onToggleMissed = (e: React.MouseEvent) => {
          e.stopPropagation();
          if (!showCancelled) return;
          saveTrade.mutate({ id: tr.id, data: { is_missed: !tr.is_missed } });
        };
        return (
          <div className="flex items-center gap-1">
            <Badge className={
              tr.direction === "buy" ? "bg-green-900 text-green-300 border-transparent" : "bg-red-900 text-red-300 border-transparent"
            }>
              {tr.direction === "buy" ? t("trades.buy") : t("trades.sell")}
            </Badge>
            {tr.status === "cancelled" && (
              tr.is_missed ? (
                <Badge
                  onClick={onToggleMissed}
                  className={`bg-amber-500/15 text-amber-300 border-amber-500/40 ${showCancelled ? "cursor-pointer ring-1 ring-transparent hover:ring-amber-300/60 hover:bg-amber-500/25 transition-shadow" : ""}`}
                  title={showCancelled ? t("trades.missedBadgeHint") : undefined}
                >
                  {t("trades.missedBadge")}
                </Badge>
              ) : (
                <Badge
                  onClick={onToggleMissed}
                  variant="secondary"
                  className={showCancelled ? "cursor-pointer ring-1 ring-transparent hover:ring-amber-300/60 hover:bg-amber-500/15 hover:text-amber-300 transition-colors" : ""}
                  title={showCancelled ? t("trades.cancelledBadgeHint") : undefined}
                >
                  {t("trades.cancelledBadge")}
                </Badge>
              )
            )}
          </div>
        );
      },
      meta: { align: "left" },
    },
    {
      accessorKey: "entry_price",
      header: t("trades.entry"),
      enableSorting: true,
      cell: ({ row }) => (
        <span className="text-muted-foreground">{fmtPrice(row.original.entry_price)}</span>
      ),
      meta: { align: "right" },
    },
    {
      accessorKey: "exit_price",
      header: t("trades.exit"),
      enableSorting: true,
      cell: ({ row }) => (
        <span className="text-muted-foreground">{fmtPrice(row.original.exit_price)}</span>
      ),
      meta: { align: "right" },
    },
    {
      accessorKey: "lots",
      header: t("trades.lots"),
      enableSorting: true,
      cell: ({ row }) => (
        <span className="text-muted-foreground">{fmtQty(row.original.lots)}</span>
      ),
      meta: { align: "right" },
    },
    {
      accessorKey: "profit_loss",
      header: t("trades.pnl"),
      enableSorting: true,
      cell: ({ row }) => (
        <PnLBadge
          value={tradePnL(row.original)}
          sourceCurrency={row.original.currency}
          noSign
          className="font-medium"
        />
      ),
      meta: { align: "right" },
    },
    {
      accessorKey: "open_time",
      header: t("trades.date"),
      enableSorting: true,
      cell: ({ row }) => (
        <span className="text-muted-foreground text-xs">
          {fmtTradeTime(row.original, "dd.MM.yy HH:mm")}
        </span>
      ),
      meta: { align: "left" },
    },
    {
      id: "r_mfe",
      header: "RR",
      enableSorting: true,
      // TanStack Table's getCanSort() requires column.accessorFn — without
      // one the header isn't clickable. Sort runs server-side via
      // manualSorting, so the value here is unused; null is fine.
      accessorFn: () => null,
      cell: ({ row }) => {
        const tr = row.original;
        if (!tr.stop_loss || !tr.exit_price) return <span className="text-muted-foreground">{"\u2014"}</span>;
        const risk = Math.abs(tr.entry_price - tr.stop_loss);
        if (risk === 0) return <span className="text-muted-foreground">{"\u2014"}</span>;
        const reward = tr.direction === "buy" ? tr.exit_price - tr.entry_price : tr.entry_price - tr.exit_price;
        const r = reward / risk;
        return (
          <span className={`text-xs font-medium ${r >= 0 ? "text-green-400" : "text-red-400"}`}>
            {r >= 0 ? "+" : ""}{r.toFixed(2)}R
          </span>
        );
      },
      meta: { align: "right" },
    },
    {
      id: "confluences",
      header: t("trades.confluences"),
      enableSorting: false,
      cell: ({ row }) => {
        const confluences = row.original.confluences;
        if (!confluences || confluences.length === 0) return <span className="text-muted-foreground text-xs">{"\u2014"}</span>;
        return (
          <div className="flex flex-wrap gap-1">
            {confluences.map((c, i) => (
              <Badge
                key={`${c.id}-${i}`}
                variant="outline"
                className="gap-1 px-2 py-0.5 text-xs font-medium"
                style={{ backgroundColor: c.color + "33", color: c.color, borderColor: c.color + "55" }}
              >
                <span className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: c.color }} />
                {c.name}
              </Badge>
            ))}
          </div>
        );
      },
      meta: { align: "left" },
    },
    {
      accessorKey: "stop_loss",
      header: t("trades.colSl"),
      enableSorting: false,
      cell: ({ row }) => <span className="text-muted-foreground">{fmtPrice(row.original.stop_loss)}</span>,
      meta: { align: "right" },
    },
    {
      accessorKey: "take_profit",
      header: t("trades.colTp"),
      enableSorting: false,
      cell: ({ row }) => <span className="text-muted-foreground">{fmtPrice(row.original.take_profit)}</span>,
      meta: { align: "right" },
    },
    {
      accessorKey: "commission",
      header: t("trades.colCommission"),
      enableSorting: false,
      cell: ({ row }) => <span className="text-muted-foreground text-xs">{row.original.commission ? `${currSym}${convert(row.original.commission, row.original.currency).toFixed(2)}` : "\u2014"}</span>,
      meta: { align: "right" },
    },
    {
      accessorKey: "swap",
      header: t("trades.colSwap"),
      enableSorting: false,
      cell: ({ row }) => <span className="text-muted-foreground text-xs">{row.original.swap ? `${currSym}${convert(row.original.swap, row.original.currency).toFixed(2)}` : "\u2014"}</span>,
      meta: { align: "right" },
    },
    {
      accessorKey: "close_time",
      header: t("trades.colClose"),
      enableSorting: false,
      cell: ({ row }) => (
        <span className="text-muted-foreground text-xs">
          {row.original.close_time ? fmtTradeTime(row.original, "dd.MM.yy HH:mm", "close") : "\u2014"}
        </span>
      ),
      meta: { align: "left" },
    },
    {
      accessorKey: "emotion",
      header: t("trades.colEmotion"),
      enableSorting: false,
      cell: ({ row }) => <span className="text-muted-foreground text-xs">{row.original.emotion ?? "\u2014"}</span>,
      meta: { align: "left" },
    },
    {
      id: "notes",
      accessorKey: "notes",
      header: t("trades.colNotes"),
      enableSorting: false,
      cell: ({ row }) => {
        const n = row.original.notes;
        if (!n) return <span className="text-muted-foreground text-xs">{"\u2014"}</span>;
        return <span className="text-muted-foreground text-xs max-w-[150px] truncate block">{n}</span>;
      },
      meta: { align: "left" },
    },
    {
      accessorKey: "mt5_ticket",
      header: t("trades.colMt5Ticket"),
      enableSorting: false,
      cell: ({ row }) => <span className="text-muted-foreground text-xs">{row.original.mt5_ticket ?? "\u2014"}</span>,
      meta: { align: "center" },
    },
    {
      id: "actions",
      header: "",
      enableSorting: false,
      cell: ({ row }) => !isMentorView ? (
        <Button
          variant="ghost"
          size="xs"
          onClick={(e) => { e.stopPropagation(); deleteTrade(row.original.id); }}
          className="text-muted-foreground hover:text-destructive"
        >
          {t("trades.delete")}
        </Button>
      ) : null,
      meta: { align: "left" },
    },
  // eslint-disable-next-line react-hooks/exhaustive-deps
  ], [t]);

  const filteredColumns = useMemo(
    () => columns.filter((col) => {
      const id = (col as { accessorKey?: string }).accessorKey || (col as { id?: string }).id;
      if (id === "actions") return true; // always show
      return !id || visibleCols.has(id);
    }),
    [columns, visibleCols]
  );

  // Column labels for picker
  const colLabels: Record<string, string> = useMemo(() => ({
    symbol: t("trades.symbol"),
    direction: t("trades.direction"),
    entry_price: t("trades.entry"),
    exit_price: t("trades.exit"),
    stop_loss: t("trades.colSl"),
    take_profit: t("trades.colTp"),
    lots: t("trades.lots"),
    profit_loss: t("trades.pnl"),
    commission: t("trades.colCommission"),
    swap: t("trades.colSwap"),
    open_time: t("trades.date"),
    close_time: t("trades.colClose"),
    r_mfe: "RR",
    confluences: t("trades.confluences"),
    emotion: t("trades.colEmotion"),
    notes: t("trades.colNotes"),
    mt5_ticket: t("trades.colMt5Ticket"),
  }), [t]);

  const table = useReactTable({
    data: trades,
    columns: filteredColumns,
    state: {
      sorting,
      pagination: {
        pageIndex: page - 1,
        pageSize,
      },
    },
    onSortingChange,
    manualSorting: true,
    manualPagination: true,
    pageCount: totalPages,
    getCoreRowModel: getCoreRowModel(),
  });

  // Filter controls — shared JSX rendered inline on md+ (desktop row) and
  // inside a bottom Sheet below md (mobile). The column picker is NOT part
  // of this — it configures the desktop table's columns only and has no
  // meaning against the mobile card list, so it stays in the desktop row.
  const filterControls = (
    <>
      <SymbolMultiSelect
        allSymbols={allSymbols}
        selected={symbolFilter}
        onChange={(s) => { setSymbolFilter(s); setPage(1); }}
      />
      {/* Backtest accounts are selectable here. When nothing is picked the
          backend defaults to "all real accounts"; ticking a backtest account
          scopes the query to it (and any others picked). */}
      <AccountMultiSelect
        accounts={accounts}
        selected={accountFilters}
        onChange={(s) => { setAccountFilters(s); setSymbolFilter(new Set()); setPage(1); }}
        className="w-[140px] sm:w-[200px] max-md:w-full"
      />
      <label className="flex items-center gap-2 cursor-pointer select-none text-sm text-muted-foreground hover:text-foreground transition-colors">
        <input
          type="checkbox"
          checked={showCancelled}
          onChange={(e) => { setShowCancelled(e.target.checked); setPage(1); }}
          className="w-4 h-4 rounded accent-blue-500"
        />
        {t("trades.cancelled")}
      </label>
      <div className="flex items-center gap-2 max-md:w-full">
        <DatePicker value={fromDate} onChange={(v) => { setFromDate(v); setPage(1); }} placeholder={t("trades.from")} className="w-36 max-md:flex-1" />
        <span className="text-muted-foreground text-sm">—</span>
        <DatePicker value={toDate} onChange={(v) => { setToDate(v); setPage(1); }} placeholder={t("trades.to")} className="w-36 max-md:flex-1" />
        {(fromDate || toDate) && (
          <Button variant="ghost" size="sm" onClick={() => { setFromDate(""); setToDate(""); setPage(1); }}>
            ✕
          </Button>
        )}
      </div>
      <PnlFilter
        state={pnlFilter}
        onChange={(next) => {
          if (next.mode !== pnlFilter.mode) setShowHidden(false);
          setPnlFilter(next);
          setPage(1);
        }}
      />
      {(sortKey !== "open_time" || sortDir !== "desc") && (
        <Button
          variant="outline"
          size="sm"
          onClick={() => { setSortKey("open_time"); setSortDir("desc"); setPage(1); }}
        >
          {t("common.reset")}
        </Button>
      )}
    </>
  );

  return (
    <div className="p-3 sm:p-6">
      <div className="flex items-center justify-between mb-4 sm:mb-5">
        <div>
          <h2 className="text-lg sm:text-xl font-bold">{t("trades.title")}</h2>
          <p className="text-xs sm:text-sm text-muted-foreground">{totalCount} {t("trades.count")}</p>
        </div>
        {!isMentorView && (
        <div className="flex gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => setShowExport(true)}
          >
            <Upload size={15} /> <span className="hidden sm:inline">{t("trades.export")}</span>
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={async () => {
              if (!(await guardNoAccounts())) return;
              setShowImport(true);
            }}
          >
            <Download size={15} /> <span className="hidden sm:inline">{t("trades.importMt5")}</span>
          </Button>
          <Button
            size="sm"
            onClick={async () => {
              if (!(await guardNoAccounts())) return;
              setEditTrade(null);
              setShowModal(true);
            }}
          >
            <Plus size={16} /> <span className="hidden sm:inline">{t("trades.add")}</span>
          </Button>
        </div>
        )}
      </div>

      {/* Filters — inline row on md+, bottom sheet on phones */}
      <div className="hidden md:flex gap-2 sm:gap-3 mb-4 flex-wrap items-center">
        {filterControls}
        {/* Column picker — desktop-only (configures table columns) */}
        <div className="relative ml-auto" ref={colPickerRef}>
          <Button variant="outline" size="sm" onClick={() => setShowColPicker((v) => !v)} className="gap-1.5">
            <Columns3 size={14} />
          </Button>
          {showColPicker && (
            <div className="absolute top-full right-0 mt-1 z-50 w-48 max-h-72 overflow-y-auto rounded-lg border border-border bg-popover shadow-xl p-1">
              {ALL_COLUMN_IDS.map((id) => (
                <button
                  key={id}
                  onClick={() => toggleCol(id)}
                  className="flex items-center gap-2 w-full px-2 py-1.5 rounded-md text-sm hover:bg-accent transition-colors text-left"
                >
                  <span className={`w-4 h-4 rounded border flex items-center justify-center shrink-0 ${visibleCols.has(id) ? "bg-primary border-primary" : "border-muted-foreground/30"}`}>
                    {visibleCols.has(id) && <Check size={12} className="text-primary-foreground" />}
                  </span>
                  {colLabels[id] || id}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
      <div className="md:hidden mb-3">
        <Button variant="outline" size="sm" onClick={() => setShowFilters(true)} className="gap-1.5">
          <SlidersHorizontal size={14} /> {t("trades.filters")}
        </Button>
      </div>
      <Sheet open={showFilters} onOpenChange={setShowFilters}>
        <SheetContent title={t("trades.filters")}>
          <div className="flex flex-col gap-3">{filterControls}</div>
        </SheetContent>
      </Sheet>

      {/* Table — desktop only; the column picker configures this view */}
      <div className="hidden md:block border border-border rounded-xl overflow-hidden bg-background">
        <div className="max-h-[calc(100vh-280px)] sm:max-h-[calc(100vh-240px)] overflow-auto">
        <Table>
          <TableHeader>
            {table.getHeaderGroups().map((headerGroup) => (
              <TableRow key={headerGroup.id} className="border-border">
                {headerGroup.headers.map((header) => {
                  const align = (header.column.columnDef.meta as { align?: string })?.align ?? "left";
                  const canSort = header.column.getCanSort();
                  const colId = header.column.id as SortKey;
                  return (
                    <TableHead
                      key={header.id}
                      suppressHydrationWarning
                      onClick={canSort ? header.column.getToggleSortingHandler() : undefined}
                      className={`px-2 sm:px-4 py-2 sm:py-3 ${canSort ? "cursor-pointer hover:text-foreground" : ""} select-none transition-colors text-[10px] sm:text-xs uppercase text-muted-foreground whitespace-nowrap ${
                        align === "right" ? "text-right" : align === "center" ? "text-center" : "text-left"
                      } ${sortKey === colId ? "text-foreground" : ""}`}
                    >
                      <span className={`inline-flex items-center ${align === "right" ? "flex-row-reverse" : ""}`}>
                        {header.isPlaceholder
                          ? null
                          : flexRender(header.column.columnDef.header, header.getContext())}
                        {canSort && <SortIcon col={colId} sortKey={sortKey} sortDir={sortDir} />}
                      </span>
                    </TableHead>
                  );
                })}
              </TableRow>
            ))}
          </TableHeader>
          <TableBody>
            {table.getRowModel().rows.length === 0 ? (
              <TableRow>
                <TableCell colSpan={columns.length} className="text-center py-12 text-muted-foreground">
                  {t("trades.noTrades")}
                </TableCell>
              </TableRow>
            ) : (
              table.getRowModel().rows.map((row) => {
                const tr = row.original;
                return (
                  <TableRow
                    key={row.id}
                    className={`border-border/50 hover:bg-muted/30 cursor-pointer transition-colors ${
                      tr.status === "cancelled" ? (tr.is_missed ? "opacity-70" : "opacity-50") : ""
                    }`}
                    onClick={() => openEdit(tr)}
                  >
                    {row.getVisibleCells().map((cell) => {
                      const align = (cell.column.columnDef.meta as { align?: string })?.align ?? "left";
                      return (
                        <TableCell
                          key={cell.id}
                          className={`px-2 sm:px-4 py-2 sm:py-3 text-xs whitespace-nowrap ${
                            align === "right" ? "text-right" : align === "center" ? "text-center" : "text-left"
                          }`}
                        >
                          {flexRender(cell.column.columnDef.cell, cell.getContext())}
                        </TableCell>
                      );
                    })}
                  </TableRow>
                );
              })
            )}
          </TableBody>
        </Table>
        </div>
      </div>

      {/* Mobile card list (fixed field set; the column picker governs the table only) */}
      <div className="md:hidden space-y-2">
        {trades.length === 0 ? (
          <p className="text-center py-12 text-muted-foreground text-sm">{t("trades.noTrades")}</p>
        ) : (
          trades.map((tr) => {
            const pnl = tradePnL(tr);
            return (
              <button
                key={tr.id}
                type="button"
                onClick={() => openEdit(tr)}
                className={`w-full text-left border border-border rounded-xl bg-background p-3 active:bg-muted/40 transition-colors ${
                  tr.status === "cancelled" ? (tr.is_missed ? "opacity-70" : "opacity-50") : ""
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-sm flex items-center gap-2">
                    {tr.symbol}
                    <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded ${
                      tr.direction === "buy" ? "bg-blue-500/15 text-blue-400" : "bg-red-500/15 text-red-400"
                    }`}>
                      {tr.direction === "buy" ? t("trades.buy") : t("trades.sell")}
                    </span>
                  </span>
                  <span className={`font-bold text-sm ${
                    pnl == null ? "text-muted-foreground" : pnl >= 0 ? "text-green-400" : "text-red-400"
                  }`}>
                    {pnl != null ? fmtAbs(pnl, tr.currency) : "—"}
                  </span>
                </div>
                <div className="flex items-center justify-between mt-1 text-xs text-muted-foreground">
                  <span>{fmtTradeTime(tr, "dd.MM.yy HH:mm")}</span>
                  <span>{fmtQty(tr.lots)}{tr.status === "open" ? ` · ${t("common.open")}` : ""}</span>
                </div>
              </button>
            );
          })
        )}
      </div>

      {pnlFilter.mode !== "off" && (showHidden || (data?.pnl_filter_excluded_count ?? 0) > 0) && (
        <div className="mt-2 text-xs text-muted-foreground">
          <button
            type="button"
            className="underline hover:no-underline"
            onClick={() => setShowHidden((v) => !v)}
          >
            {showHidden
              ? t("trades.pnlFilterShown")
              : t("trades.pnlFilterHidden").replace("{count}", String(data?.pnl_filter_excluded_count ?? 0))}
          </button>
        </div>
      )}

      {/* DataTable footer */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between mt-3 px-1 gap-2">
        <p className="text-xs sm:text-sm text-muted-foreground">
          {t("trades.showing", { from: (page - 1) * pageSize + 1, to: Math.min(page * pageSize, totalCount), total: totalCount })}
        </p>
        <div className="flex items-center gap-2 sm:gap-4 flex-wrap">
          <div className="flex items-center gap-2">
            <span className="hidden sm:inline text-xs sm:text-sm text-muted-foreground whitespace-nowrap">{t("trades.rowsPerPage")}</span>
            <Select
              value={String(pageSize)}
              onValueChange={(v) => { setPageSize(Number(v ?? "15")); setPage(1); }}
            >
              <SelectTrigger className="h-8 w-[70px]">
                <SelectValue>{() => String(pageSize)}</SelectValue>
              </SelectTrigger>
              <SelectContent>
                {PAGE_SIZES.map((s) => (
                  <SelectItem key={s} value={String(s)} label={String(s)}>{s}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <span className="text-xs sm:text-sm text-muted-foreground whitespace-nowrap">
            {t("trades.pageOf", { page: String(page), pages: String(totalPages) })}
          </span>
          <div className="flex items-center gap-1">
            <Button variant="outline" size="icon" className="hidden sm:inline-flex h-8 w-8" onClick={() => setPage(1)} disabled={page === 1}>
              <ChevronsLeft size={14} />
            </Button>
            <Button variant="outline" size="icon" className="h-8 w-8" onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page === 1}>
              <ChevronLeft size={14} />
            </Button>
            <Button variant="outline" size="icon" className="h-8 w-8" onClick={() => setPage((p) => Math.min(totalPages, p + 1))} disabled={page === totalPages}>
              <ChevronRight size={14} />
            </Button>
            <Button variant="outline" size="icon" className="hidden sm:inline-flex h-8 w-8" onClick={() => setPage(totalPages)} disabled={page === totalPages}>
              <ChevronsRight size={14} />
            </Button>
          </div>
        </div>
      </div>

      <ExportModal
        accountId={accountFilters.size > 0 ? [...accountFilters].join(",") : undefined}
        symbol={symbolFilterStr}
        showCancelled={showCancelled}
        open={showExport}
        onOpenChange={setShowExport}
      />

      <ImportModal
        accounts={accounts}
        open={showImport}
        onOpenChange={(v) => { setShowImport(v); if (!v) { setImportForAccountId(undefined); setPendingImportFile(null); setPendingImportCurrency(undefined); } }}
        onDone={load}
        initialAccountId={importForAccountId}
        initialFile={pendingImportFile}
        initialCurrency={pendingImportCurrency}
      />

      {showModal && (
        <TradeModal
          key={editTrade?.id ?? "new"}
          trade={editTrade}
          accounts={accounts}
          onClose={() => setShowModal(false)}
          onSaved={load}
        />
      )}
    </div>
  );
}

// Wrap in Suspense — useSearchParams() forces this for static generation
// (Next.js 15+: prerender bails without a boundary).
export default function TradesPage() {
  return (
    <Suspense fallback={null}>
      <TradesPageContent />
    </Suspense>
  );
}
