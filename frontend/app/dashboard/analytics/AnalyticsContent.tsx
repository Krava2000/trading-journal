"use client";
import { useState, useMemo, useCallback, useRef, useEffect } from "react";
import { useTrades, useAccounts, useAnalytics, useSymbols, useAIAnalysis, useGenerateAIAnalysis, useAIDiary, useGenerateAIDiary, useAIMentorHistory, useAIMentorRemaining, useAskMentor, useDeleteMentorMessage, useMySubscription, useRules, useAllRuleChecks, useConfluences } from "@/lib/queries";
import { useMentorStore } from "@/store/mentor";
import { Trade, Confluence, Account, ConfluenceStatItem, Rule } from "@/lib/types";
import {
  LineChart, Line, AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
  BarChart, Bar, Cell, RadarChart, Radar, PolarGrid, PolarAngleAxis, ComposedChart,
  ScatterChart, Scatter,
} from "recharts";
import { format } from "date-fns";
import { X, GripVertical, RotateCcw, ChevronUp, ChevronDown, ChevronRight, Sparkles, BookOpen, MessageCircle, Send } from "lucide-react";
import TradeModal from "@/components/TradeModal";
import { useQueryClient } from "@tanstack/react-query";
import { useT } from "@/lib/useT";
import { useCurrency } from "@/lib/useCurrency";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { DatePicker } from "@/components/ui/date-picker";

import { useLangStore } from "@/store/lang";
import { useAuthStore } from "@/store/auth";

type Tab = "overview" | "confluences" | "streaks" | "time" | "discipline" | "combo" | "ai-diary" | "ai" | "ai-mentor";
type SortDir = "asc" | "desc";

function computeStats(trades: Trade[]) {
  const pnlTrades = trades.filter((t) => t.profit_loss != null);
  const wins = pnlTrades.filter((t) => t.profit_loss! > 0);
  const losses = pnlTrades.filter((t) => t.profit_loss! < 0);
  const totalPnl = pnlTrades.reduce((s, t) => s + t.profit_loss!, 0);
  const grossProfit = wins.reduce((s, t) => s + t.profit_loss!, 0);
  const grossLoss = Math.abs(losses.reduce((s, t) => s + t.profit_loss!, 0));
  const winRate = pnlTrades.length > 0 ? (wins.length / pnlTrades.length) * 100 : 0;
  const profitFactor = grossLoss > 0 ? grossProfit / grossLoss : grossProfit > 0 ? Infinity : 0;
  const avgPnl = pnlTrades.length > 0 ? totalPnl / pnlTrades.length : 0;
  return { count: pnlTrades.length, wins: wins.length, losses: losses.length, winRate, totalPnl, avgPnl, profitFactor };
}

function rMultiple(t: Trade): number | null {
  if (!t.stop_loss || !t.exit_price) return null;
  const risk = Math.abs(t.entry_price - t.stop_loss);
  if (risk === 0) return null;
  const reward = t.direction === "buy"
    ? t.exit_price - t.entry_price
    : t.entry_price - t.exit_price;
  return reward / risk;
}

// fmt moved inside component to use useCurrency
const pct = (n: number) => `${n.toFixed(1)}%`;
const winColor = (wr: number) => (wr >= 60 ? "text-green-400" : wr >= 45 ? "text-yellow-400" : "text-red-400");
const winBg = (wr: number) => (wr >= 60 ? "#22c55e" : wr >= 45 ? "#f59e0b" : "#ef4444");


type DragProps = {
  draggable?: boolean;
  onDragStart?: (e: React.DragEvent) => void;
  onDragEnter?: (e: React.DragEvent) => void;
  onDragOver?: (e: React.DragEvent) => void;
  onDragEnd?: (e: React.DragEvent) => void;
};

function ResizableChart({
  id,
  defaultHeight = 220,
  title,
  subtitle,
  children,
  dragProps,
}: {
  id: string;
  defaultHeight?: number;
  title: string;
  subtitle?: string;
  children: (h: number) => React.ReactNode;
  dragProps?: DragProps;
}) {
  const t = useT();
  const storageKey = `chart-size-${id}`;
  const [height, setHeight] = useState(() => {
    if (typeof window === "undefined") return defaultHeight;
    try { const s = JSON.parse(localStorage.getItem(storageKey) || "{}"); return s.h ?? defaultHeight; } catch { return defaultHeight; }
  });
  const [width, setWidth] = useState<number | string>(() => {
    if (typeof window === "undefined") return "100%";
    try { const s = JSON.parse(localStorage.getItem(storageKey) || "{}"); return s.w ?? "100%"; } catch { return "100%"; }
  });
  const containerRef = useRef<HTMLDivElement>(null);
  const resizing = useRef(false);
  const startX = useRef(0);
  const startY = useRef(0);
  const startW = useRef(0);
  const startH = useRef(0);

  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (!resizing.current) return;
      const newW = Math.max(200, startW.current + (e.clientX - startX.current));
      const newH = Math.max(80, startH.current + (e.clientY - startY.current));
      setWidth(newW);
      setHeight(newH);
    };
    const onUp = () => {
      if (resizing.current) {
        resizing.current = false;
        // persist on mouse up
        const el = containerRef.current;
        const w = el?.offsetWidth ?? "100%";
        setHeight((h: number) => { localStorage.setItem(storageKey, JSON.stringify({ w, h })); return h; });
      }
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => { window.removeEventListener("mousemove", onMove); window.removeEventListener("mouseup", onUp); };
  }, [storageKey]);

  const handleReset = (e: React.MouseEvent) => {
    e.stopPropagation();
    setHeight(defaultHeight);
    setWidth("100%");
    localStorage.removeItem(storageKey);
  };

  return (
    <Card
      ref={containerRef}
      className="relative select-none p-5 pb-3"
      style={{ width, maxWidth: "100%", boxSizing: "border-box" }}
      {...dragProps}
      onDragStart={(e) => {
        if (resizing.current) { e.preventDefault(); return; }
        dragProps?.onDragStart?.(e);
      }}
    >
      {/* Header with drag handle + title + reset */}
      <div className="flex items-center justify-between mb-1">
        <div className="flex items-center gap-2">
          {dragProps && (
            <span className="cursor-grab active:cursor-grabbing text-muted-foreground hover:text-foreground transition-colors" title={t("calendar.dragToReorder")}>
              <GripVertical size={14} />
            </span>
          )}
          <h3 className="font-semibold">{title}</h3>
        </div>
        <Button
          variant="ghost"
          size="icon-xs"
          onClick={handleReset}
          title="Reset size"
        >
          <RotateCcw size={12} />
        </Button>
      </div>
      {subtitle && <p className="text-xs text-muted-foreground mb-3">{subtitle}</p>}
      {!subtitle && <div className="mb-3" />}
      {children(height)}
      {/* Corner resize handle */}
      <div
        onMouseDown={(e) => {
          const currentW = containerRef.current?.offsetWidth ?? 600;
          resizing.current = true;
          startX.current = e.clientX;
          startY.current = e.clientY;
          startW.current = currentW;
          startH.current = height;
          setWidth(currentW);
          e.preventDefault();
        }}
        className="absolute bottom-0 right-0 w-6 h-6 cursor-se-resize flex items-end justify-end p-1 group"
        title={t("calendar.dragToResize")}
      >
        <svg width="10" height="10" viewBox="0 0 10 10" className="text-muted-foreground group-hover:text-blue-400 transition-colors" fill="currentColor">
          <path d="M0 10L10 0V10H0Z" />
        </svg>
      </div>
    </Card>
  );
}

/* ── Trades List Modal (reusable) ──────────────────────────────────────────── */
type ITSortKey = "open_time" | "profit_loss" | "lots" | "entry_price" | "exit_price";

function TradesListModal({
  title,
  baseTrades,
  accounts,
  onClose,
  onEditTrade,
}: {
  title: string;
  baseTrades: Trade[];
  accounts: Account[];
  onClose: () => void;
  onEditTrade: (t: Trade) => void;
}) {
  const t = useT();
  const { format: fmtCurrency } = useCurrency();
  const fmt = (n: number) => fmtCurrency(n);
  const buyLabel = t("trades.buy"), sellLabel = t("trades.sell");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [hideCancelled, setHideCancelled] = useState(true);
  const [sortKey, setSortKey] = useState<ITSortKey>("open_time");
  const [sortDir, setSortDir] = useState<SortDir>("desc");

  const filtered = useMemo(() => {
    let list = baseTrades;
    if (hideCancelled) {
      list = list.filter((t) => t.status !== "cancelled");
    }
    if (dateFrom) {
      const from = new Date(dateFrom).getTime();
      list = list.filter((t) => new Date(t.open_time).getTime() >= from);
    }
    if (dateTo) {
      const to = new Date(dateTo + "T23:59:59").getTime();
      list = list.filter((t) => new Date(t.open_time).getTime() <= to);
    }
    return list;
  }, [baseTrades, dateFrom, dateTo, hideCancelled]);

  const sorted = useMemo(() => {
    return [...filtered].sort((a, b) => {
      let av: number, bv: number;
      if (sortKey === "open_time") {
        av = new Date(a.open_time).getTime();
        bv = new Date(b.open_time).getTime();
      } else {
        av = (a[sortKey] as number) ?? 0;
        bv = (b[sortKey] as number) ?? 0;
      }
      return sortDir === "desc" ? bv - av : av - bv;
    });
  }, [filtered, sortKey, sortDir]);

  const stats = useMemo(() => computeStats(filtered), [filtered]);

  function handleSort(col: ITSortKey) {
    if (sortKey === col) setSortDir((d) => (d === "desc" ? "asc" : "desc"));
    else { setSortKey(col); setSortDir("desc"); }
  }

  const SortIcon = ({ col }: { col: ITSortKey }) => {
    if (sortKey !== col) return <ChevronDown className="w-3 h-3 text-muted-foreground inline ml-0.5" />;
    return sortDir === "desc"
      ? <ChevronDown className="w-3 h-3 text-blue-400 inline ml-0.5" />
      : <ChevronUp className="w-3 h-3 text-blue-400 inline ml-0.5" />;
  };

  const accountMap = useMemo(() => {
    const m: Record<number, string> = {};
    accounts.forEach((a) => (m[a.id] = a.name));
    return m;
  }, [accounts]);

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent
        className="w-[95vw] max-w-[95vw] sm:max-w-4xl max-h-[85vh] flex flex-col p-0"
        showCloseButton={false}
      >
        {/* Header */}
        <DialogHeader className="px-5 py-3 border-b border-border">
          <div className="flex items-center justify-between">
            <div>
              <DialogTitle className="text-lg font-bold">{title}</DialogTitle>
              <p className="text-xs text-muted-foreground">
                {stats.count} {t("overview.totalTrades").toLowerCase()} · {t("overview.winRate")} {stats.winRate.toFixed(1)}% ·{" "}
                <span className={stats.totalPnl >= 0 ? "text-green-400" : "text-red-400"}>
                  {fmt(stats.totalPnl)}
                </span>
              </p>
            </div>
            <Button variant="ghost" size="icon-sm" onClick={onClose}>
              <X className="w-5 h-5" />
            </Button>
          </div>
        </DialogHeader>

        {/* Filters */}
        <div className="flex items-center gap-3 px-5 py-2 border-b border-border text-sm">
          <span className="text-muted-foreground">{t("analytics.dateLabel")}</span>
          <DatePicker value={dateFrom} onChange={setDateFrom} placeholder={t("trades.from")} className="w-36" />
          <span className="text-muted-foreground">—</span>
          <DatePicker value={dateTo} onChange={setDateTo} placeholder={t("trades.to")} className="w-36" />
          {(dateFrom || dateTo) && (
            <Button variant="ghost" size="xs" onClick={() => { setDateFrom(""); setDateTo(""); }}>
              {t("common.reset")}
            </Button>
          )}
          <label className="flex items-center gap-1.5 ml-auto cursor-pointer select-none">
            <input type="checkbox" checked={hideCancelled} onChange={(e) => setHideCancelled(e.target.checked)} className="accent-primary" />
            <span className="text-xs text-muted-foreground">{t("analytics.hideCancelled")}</span>
          </label>
        </div>

        {/* Table */}
        <div className="overflow-y-auto flex-1 px-2">
          <Table>
            <TableHeader className="sticky top-0 bg-popover z-10">
              <TableRow>
                <TableHead className="text-left">{t("analytics.accountCol")}</TableHead>
                <TableHead className="text-left">{t("analytics.dirCol")}</TableHead>
                <TableHead className="text-right cursor-pointer select-none" onClick={() => handleSort("entry_price")}>
                  {t("trades.entry")}<SortIcon col="entry_price" />
                </TableHead>
                <TableHead className="text-right cursor-pointer select-none" onClick={() => handleSort("exit_price")}>
                  {t("trades.exit")}<SortIcon col="exit_price" />
                </TableHead>
                <TableHead className="text-right cursor-pointer select-none" onClick={() => handleSort("lots")}>
                  {t("trades.lots")}<SortIcon col="lots" />
                </TableHead>
                <TableHead className="text-right cursor-pointer select-none" onClick={() => handleSort("profit_loss")}>
                  {t("trades.pnl")}<SortIcon col="profit_loss" />
                </TableHead>
                <TableHead className="text-left cursor-pointer select-none" onClick={() => handleSort("open_time")}>
                  {t("trades.date")}<SortIcon col="open_time" />
                </TableHead>
                <TableHead className="text-center">R</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {sorted.map((t) => {
                const r = rMultiple(t);
                return (
                  <TableRow
                    key={t.id}
                    onClick={() => onEditTrade(t)}
                    className="cursor-pointer"
                  >
                    <TableCell className="text-muted-foreground">{accountMap[t.account_id] ?? "—"}</TableCell>
                    <TableCell>
                      <Badge variant="outline" className={
                        t.direction === "buy" ? "bg-green-900/40 text-green-400 border-green-700/50" : "bg-red-900/40 text-red-400 border-red-700/50"
                      }>
                        {t.direction === "buy" ? buyLabel : sellLabel}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-right font-mono text-xs">{t.entry_price}</TableCell>
                    <TableCell className="text-right font-mono text-xs">{t.exit_price ?? "—"}</TableCell>
                    <TableCell className="text-right">{t.lots}</TableCell>
                    <TableCell className={`text-right font-medium ${
                      t.profit_loss == null ? "text-muted-foreground" : t.profit_loss >= 0 ? "text-green-400" : "text-red-400"
                    }`}>
                      {t.profit_loss != null ? fmt(t.profit_loss) : "—"}
                    </TableCell>
                    <TableCell className="text-muted-foreground text-xs">
                      {format(new Date(t.open_time), "dd.MM.yy HH:mm")}
                    </TableCell>
                    <TableCell className="text-center text-xs">
                      {r != null ? (
                        <span className={r >= 0 ? "text-green-400" : "text-red-400"}>
                          {r >= 0 ? "+" : ""}{r.toFixed(2)}R
                        </span>
                      ) : "—"}
                    </TableCell>
                  </TableRow>
                );
              })}
              {sorted.length === 0 && (
                <TableRow><TableCell colSpan={8} className="text-center py-8 text-muted-foreground">{t("common.noData")}</TableCell></TableRow>
              )}
            </TableBody>
          </Table>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/* ── Generic inline trade list (used in day card and confluence combo) ────── */
function InlineTradesList({
  accountId,
  symbol,
  filterFn,
  accounts,
  onEditTrade,
  showStats = true,
}: {
  accountId?: string;
  symbol?: string;
  filterFn: (t: Trade) => boolean;
  accounts: Account[];
  onEditTrade: (t: Trade) => void;
  showStats?: boolean;
}) {
  const t = useT();
  const { format: fmtCurrency, formatNoSign: fmtAbs } = useCurrency();
  const buyLabel = t("trades.buy"), sellLabel = t("trades.sell");
  const { data } = useTrades(accountId, symbol, 1, 5000, "open_time", "desc", "closed", false);
  const trades = useMemo(() => {
    const items = data?.items ?? [];
    return items.filter(filterFn);
  }, [data, filterFn]);

  const stats = useMemo(() => {
    const pnlTrades = trades.filter((t) => t.profit_loss != null);
    const wins = pnlTrades.filter((t) => t.profit_loss! > 0);
    const totalPnl = pnlTrades.reduce((s, t) => s + t.profit_loss!, 0);
    return { count: trades.length, winRate: pnlTrades.length ? Math.round(wins.length / pnlTrades.length * 100) : 0, totalPnl };
  }, [trades]);

  const accountMap = useMemo(() => {
    const m: Record<number, string> = {};
    accounts.forEach((a) => { m[a.id] = a.name; });
    return m;
  }, [accounts]);

  if (!data) return <p className="text-sm text-muted-foreground py-2">{t("common.loading")}</p>;
  if (trades.length === 0) return <p className="text-sm text-muted-foreground py-2">{t("common.noData")}</p>;

  return (
    <div className="space-y-3">
      {showStats && (
        <p className="text-xs text-muted-foreground">
          {stats.count} {t("overview.totalTrades").toLowerCase()} · {t("overview.winRate")} {stats.winRate}% ·{" "}
          <span className={stats.totalPnl >= 0 ? "text-green-400" : "text-red-400"}>
            {fmtCurrency(stats.totalPnl)}
          </span>
        </p>
      )}
      <div className="max-h-64 overflow-y-auto rounded-lg border border-border">
        <Table>
          <TableHeader className="sticky top-0 bg-card z-10">
            <TableRow>
              <TableHead className="text-xs">{t("analytics.accountShort")}</TableHead>
              <TableHead className="text-xs">{t("analytics.dirCol")}</TableHead>
              <TableHead className="text-xs">{t("analytics.symbolCol")}</TableHead>
              <TableHead className="text-xs text-right">{t("trades.pnl")}</TableHead>
              <TableHead className="text-xs">{t("analytics.dateCol")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {trades.map((t) => (
              <TableRow key={t.id} className="cursor-pointer hover:bg-muted/30" onClick={() => onEditTrade(t)}>
                <TableCell className="text-xs text-muted-foreground">{accountMap[t.account_id] ?? t.account_id}</TableCell>
                <TableCell>
                  <Badge className={t.direction === "buy" ? "bg-green-900/60 text-green-300 border-transparent text-xs" : "bg-red-900/60 text-red-300 border-transparent text-xs"}>
                    {t.direction === "buy" ? buyLabel : sellLabel}
                  </Badge>
                </TableCell>
                <TableCell className="text-xs font-medium">{t.symbol}</TableCell>
                <TableCell className={`text-xs text-right font-medium ${t.profit_loss == null ? "text-muted-foreground" : t.profit_loss >= 0 ? "text-green-400" : "text-red-400"}`}>
                  {t.profit_loss != null ? fmtAbs(t.profit_loss, t.currency) : "—"}
                </TableCell>
                <TableCell className="text-xs text-muted-foreground">
                  {format(new Date(t.open_time), "dd.MM.yy HH:mm")}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}

/* ── Lazy Trades Modal (fetches trades on demand) ─────────────────────────── */
function LazyTradesModal({
  title,
  accountId,
  symbol,
  filterFn,
  accounts,
  onClose,
  onEditTrade,
}: {
  title: string;
  accountId?: string;
  symbol?: string;
  filterFn?: (t: Trade) => boolean;
  accounts: Account[];
  onClose: () => void;
  onEditTrade: (t: Trade) => void;
}) {
  const { data } = useTrades(accountId, symbol, 1, 5000, "open_time", "desc", undefined, true);
  const trades = useMemo(() => {
    const items = data?.items ?? [];
    return filterFn ? items.filter(filterFn) : items;
  }, [data, filterFn]);

  return (
    <TradesListModal
      title={title}
      baseTrades={trades}
      accounts={accounts}
      onClose={onClose}
      onEditTrade={onEditTrade}
    />
  );
}

/* ── Symbol multi-select dropdown ─────────────────────────────────────────── */
function SymbolMultiSelect({
  allSymbols,
  selected,
  onChange,
}: {
  allSymbols: string[];
  selected: Set<string>;
  onChange: (s: Set<string>) => void;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    function handler(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  function toggle(sym: string) {
    const next = new Set(selected);
    if (next.has(sym)) next.delete(sym); else next.add(sym);
    onChange(next);
  }

  const label = selected.size === 0
    ? t("analytics.allInstruments")
    : selected.size <= 2
      ? [...selected].join(", ")
      : `${selected.size} ${t("analytics.instruments")}`;

  return (
    <div className="relative" ref={ref}>
      <Button
        variant="outline"
        size="sm"
        onClick={() => setOpen((v) => !v)}
        className="w-[170px] justify-between text-xs font-normal"
      >
        <span className="truncate">{label}</span>
        <ChevronDown className="w-3 h-3 ml-1 shrink-0" />
      </Button>
      {open && (
        <div className="absolute top-full mt-1 right-0 z-50 w-52 max-h-64 overflow-y-auto rounded-lg border border-border bg-popover shadow-xl p-1">
          {allSymbols.length === 0 && (
            <p className="text-xs text-muted-foreground px-2 py-1">{t("common.noData")}</p>
          )}
          {allSymbols.map((sym) => (
            <label
              key={sym}
              className="flex items-center gap-2 px-2 py-1.5 rounded-md text-sm hover:bg-accent cursor-pointer transition-colors"
            >
              <input
                type="checkbox"
                checked={selected.has(sym)}
                onChange={() => toggle(sym)}
                className="accent-primary"
              />
              {sym}
            </label>
          ))}
        </div>
      )}
    </div>
  );
}

/* ── Duration Performance Scatter ────────────────────────────────────────── */
function DurationPerfChart({ accountId, symbol }: { accountId?: string; symbol?: string }) {
  const { symbol: currSym, convert } = useCurrency();
  const t = useT();
  const { data: analytics } = useAnalytics(accountId, symbol);

  const durationPerf = useMemo(
    () => (analytics?.duration_perf ?? []).map((p: { duration: number; pnl: number; win: boolean }) => ({
      duration: p.duration,
      pnl: convert(p.pnl),
      win: p.win,
    })),
    [analytics?.duration_perf, convert],
  );

  const durationTicks = useMemo(() => {
    if (durationPerf.length === 0) return [];
    const max = Math.max(...durationPerf.map((d: { duration: number }) => d.duration));
    if (max <= 60) return [1, 15, 30, 45, 60];
    if (max <= 480) return [1, 60, 120, 240, 480];
    if (max <= 1440) return [1, 60, 240, 720, 1440];
    return [1, 60, 1440, 1440 * 3, 1440 * 7];
  }, [durationPerf]);

  function formatDuration(mins: number) {
    if (mins < 60) return `${mins}m`;
    if (mins < 1440) return `${Math.floor(mins / 60)}h${mins % 60 > 0 ? `${mins % 60}m` : ""}`;
    return `${Math.floor(mins / 1440)}d${Math.floor((mins % 1440) / 60) > 0 ? `${Math.floor((mins % 1440) / 60)}h` : ""}`;
  }

  const tt = {
    contentStyle: { background: "#111827", border: "1px solid #374151", borderRadius: 8, fontSize: 11, color: "#e5e7eb" },
    itemStyle: { color: "#e5e7eb" },
    labelStyle: { color: "#9ca3af" },
  };

  if (durationPerf.length === 0) return null;

  return (
    <div>
      <h3 className="font-semibold mb-1">{t("analytics.tradeDuration")}</h3>
      <p className="text-xs text-muted-foreground mb-4">{t("analytics.tradeDurationHint")}</p>
      <ResponsiveContainer width="100%" height={300}>
        <ScatterChart>
          <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
          <XAxis dataKey="duration" type="number" tick={{ fontSize: 9, fill: "#6b7280" }}
            tickLine={false} tickFormatter={formatDuration} ticks={durationTicks} scale="log" domain={["auto", "auto"]} />
          <YAxis dataKey="pnl" tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} axisLine={false}
            tickFormatter={(v) => `${currSym}${v}`} />
          <Tooltip {...tt} formatter={(v: unknown, name: unknown) =>
            String(name) === "duration" ? [formatDuration(Number(v)), "Duration"] : [`${currSym}${Number(v).toFixed(2)}`, "P&L"]} />
          <Scatter data={durationPerf.filter((d: { win: boolean }) => d.win)} fill="#22c55e" opacity={0.7} r={3} />
          <Scatter data={durationPerf.filter((d: { win: boolean }) => !d.win)} fill="#ef4444" opacity={0.7} r={3} />
        </ScatterChart>
      </ResponsiveContainer>
    </div>
  );
}

/* ── P&L Heatmap (day x hour) ────────────────────────────────────────────── */
function PnlHeatmap({ accountId, symbol }: { accountId?: string; symbol?: string }) {
  const { symbol: currSym, convert } = useCurrency();
  const t = useT();
  // Server emits pre-aggregated (day, hour, pnl, count) cells.
  const { data: analytics } = useAnalytics(accountId, symbol);

  const dayNames = t("calendar.weekdaysSun").split(",");
  const dayOrder = [1, 2, 3, 4, 5, 6, 0]; // Mon->Sun
  const orderedDayNames = dayOrder.map((i) => dayNames[i]);

  const grid = useMemo(() => {
    const cells: Record<string, { pnl: number; count: number }> = {};
    for (let d = 0; d < 7; d++) {
      for (let h = 0; h < 24; h++) {
        cells[`${d}-${h}`] = { pnl: 0, count: 0 };
      }
    }
    (analytics?.pnl_heatmap ?? []).forEach((c) => {
      cells[`${c.day}-${c.hour}`] = { pnl: c.pnl, count: c.count };
    });
    return cells;
  }, [analytics?.pnl_heatmap]);

  const maxAbs = useMemo(
    () => Math.max(1, ...Object.values(grid).map((c) => Math.abs(c.pnl))),
    [grid],
  );

  function cellColor(pnl: number): string {
    if (pnl === 0) return "transparent";
    const intensity = Math.min(1, Math.abs(pnl) / maxAbs);
    return pnl > 0
      ? `rgba(34, 197, 94, ${(0.15 + intensity * 0.7).toFixed(2)})`
      : `rgba(239, 68, 68, ${(0.15 + intensity * 0.7).toFixed(2)})`;
  }

  return (
    <Card className="p-5">
      <h3 className="font-semibold mb-1">{t("analytics.heatmap")}</h3>
      <p className="text-xs text-muted-foreground mb-4">{t("analytics.heatmapHint")}</p>
      <div className="overflow-x-auto">
        <div
          className="grid"
          style={{ gridTemplateColumns: "60px repeat(24, 1fr)", gap: 2 }}
        >
          {/* Hour headers */}
          <div />
          {Array.from({ length: 24 }, (_, h) => (
            <div key={h} className="text-[10px] text-muted-foreground text-center">
              {h}
            </div>
          ))}
          {/* Day rows */}
          {dayOrder.map((dayIdx, rowIdx) => {
            const nodes: React.ReactNode[] = [
              <div key={`label-${dayIdx}`} className="text-xs text-muted-foreground flex items-center">
                {orderedDayNames[rowIdx]}
              </div>,
            ];
            for (let h = 0; h < 24; h++) {
              const cell = grid[`${dayIdx}-${h}`];
              nodes.push(
                <div
                  key={`${dayIdx}-${h}`}
                  className="aspect-square rounded-sm flex items-center justify-center text-[9px] font-medium cursor-default"
                  style={{ background: cellColor(cell.pnl), minHeight: 24 }}
                  title={`${orderedDayNames[rowIdx]} ${h}:00 — ${currSym}${convert(cell.pnl).toFixed(0)} (${cell.count} trades)`}
                >
                  {cell.count > 0 ? cell.count : ""}
                </div>,
              );
            }
            return nodes;
          })}
        </div>
      </div>
    </Card>
  );
}

import PlanGate from "@/components/PlanGate";

/* ── Combo Analysis Tab ──────────────────────────────────────────────────── */
function comboApplyFilter(
  trades: Trade[],
  setups: Set<number>,
  emotion: string,
  session: string,
  rules: { ruleId: number; followed: boolean }[],
  ruleCheckMap: Record<number, Record<number, boolean>>,
  skip?: "setups" | "emotion" | "session" | "rules",
) {
  return trades.filter((tr) => {
    if (skip !== "setups" && setups.size > 0) {
      if (![...setups].every((id) => tr.confluences.some((c) => c.id === id))) return false;
    }
    if (skip !== "emotion" && emotion && tr.emotion !== emotion) return false;
    if (skip !== "session" && session && tr.session !== session) return false;
    if (skip !== "rules" && rules.length > 0) {
      const checks = ruleCheckMap[tr.id];
      if (!checks) return false;
      for (const cr of rules) {
        if (checks[cr.ruleId] === undefined) return false;
        if (checks[cr.ruleId] !== cr.followed) return false;
      }
    }
    return true;
  });
}

function ComboTab({
  accountId,
  symbolFilterStr,
  accounts,
  userConfluences,
  userRules,
  ruleCheckMap,
  onEditTrade,
}: {
  accountId?: string;
  symbolFilterStr?: string;
  accounts: Account[];
  userConfluences: Confluence[];
  userRules: Rule[];
  ruleCheckMap: Record<number, Record<number, boolean>>;
  onEditTrade: (t: Trade) => void;
}) {
  const t = useT();
  const { format: fmtCurrency, formatNoSign: fmtAbs } = useCurrency();
  const buyLabel = t("trades.buy"), sellLabel = t("trades.sell");
  const [comboSetups, setComboSetups] = useState<Set<number>>(new Set());
  const [comboEmotion, setComboEmotion] = useState("");
  const [comboRules, setComboRules] = useState<{ ruleId: number; followed: boolean }[]>([]);
  const [comboSession, setComboSession] = useState("");
  const [setupsOpen, setSetupsOpen] = useState(false);
  const setupsRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!setupsOpen) return;
    function handler(e: MouseEvent) {
      if (setupsRef.current && !setupsRef.current.contains(e.target as Node)) setSetupsOpen(false);
    }
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [setupsOpen]);

  // Load all closed trades
  const { data } = useTrades(accountId, symbolFilterStr, 1, 5000, "open_time", "desc", "closed", false);
  const allTrades = useMemo(() => data?.items ?? [], [data]);

  const emotionLabels: Record<string, string> = {
    confident: t("analytics.emo.confident"), calm: t("analytics.emo.calm"), focused: t("analytics.emo.focused"),
    patient: t("analytics.emo.patient"), impatient: t("analytics.emo.impatient"), frustrated: t("analytics.emo.frustrated"),
    anxious: t("analytics.emo.anxious"), angry: t("analytics.emo.angry"), greedy: t("analytics.emo.greedy"),
  };
  const sessionLabels: Record<string, string> = {
    night: t("analytics.session.night"), morning: t("analytics.session.morning"),
    day: t("analytics.session.day"), evening: t("analytics.session.evening"),
  };

  const hasFilters = comboSetups.size > 0 || comboEmotion !== "" || comboRules.length > 0 || comboSession !== "";

  // Fully filtered trades (all filters applied)
  const filteredTrades = useMemo(
    () => comboApplyFilter(allTrades, comboSetups, comboEmotion, comboSession, comboRules, ruleCheckMap),
    [allTrades, comboSetups, comboEmotion, comboSession, comboRules, ruleCheckMap]
  );

  // Dynamic options: for each filter, apply all OTHER filters, then count available values
  const setupOptions = useMemo(() => {
    const pool = comboApplyFilter(allTrades, comboSetups, comboEmotion, comboSession, comboRules, ruleCheckMap, "setups");
    const counts: Record<number, number> = {};
    pool.forEach((tr) => tr.confluences.forEach((c) => { counts[c.id] = (counts[c.id] ?? 0) + 1; }));
    return counts;
  }, [allTrades, comboSetups, comboEmotion, comboSession, comboRules, ruleCheckMap]);

  const emotionOptions = useMemo(() => {
    const pool = comboApplyFilter(allTrades, comboSetups, comboEmotion, comboSession, comboRules, ruleCheckMap, "emotion");
    const counts: Record<string, number> = {};
    pool.forEach((tr) => { if (tr.emotion) counts[tr.emotion] = (counts[tr.emotion] ?? 0) + 1; });
    return counts;
  }, [allTrades, comboSetups, comboEmotion, comboSession, comboRules, ruleCheckMap]);

  const ruleOptions = useMemo(() => {
    const pool = comboApplyFilter(allTrades, comboSetups, comboEmotion, comboSession, comboRules, ruleCheckMap, "rules");
    const counts: Record<number, { followed: number; broken: number }> = {};
    pool.forEach((tr) => {
      const checks = ruleCheckMap[tr.id];
      if (!checks) return;
      for (const [rid, followed] of Object.entries(checks)) {
        const id = parseInt(rid);
        if (!counts[id]) counts[id] = { followed: 0, broken: 0 };
        if (followed) counts[id].followed++; else counts[id].broken++;
      }
    });
    return counts;
  }, [allTrades, comboSetups, comboEmotion, comboSession, comboRules, ruleCheckMap]);

  const sessionOptions = useMemo(() => {
    const pool = comboApplyFilter(allTrades, comboSetups, comboEmotion, comboSession, comboRules, ruleCheckMap, "session");
    const counts: Record<string, number> = {};
    pool.forEach((tr) => { if (tr.session) counts[tr.session] = (counts[tr.session] ?? 0) + 1; });
    return counts;
  }, [allTrades, comboSetups, comboEmotion, comboSession, comboRules, ruleCheckMap]);

  // Stats for filtered trades
  const stats = useMemo(() => computeStats(filteredTrades), [filteredTrades]);

  const accountMap = useMemo(() => {
    const m: Record<number, string> = {};
    accounts.forEach((a) => { m[a.id] = a.name; });
    return m;
  }, [accounts]);

  function resetAll() {
    setComboSetups(new Set());
    setComboEmotion("");
    setComboRules([]);
    setComboSession("");
  }

  return (
    <div className="space-y-4 pt-4">
      <Card className="p-4 border-blue-500/20 bg-blue-500/5">
        <h3 className="font-semibold mb-1">{t("analytics.comboTitle")}</h3>
        <p className="text-sm text-muted-foreground">{t("analytics.comboHint")}</p>
        <p className="text-sm text-muted-foreground mt-1">{t("analytics.comboHint2")}</p>
      </Card>

      <Card className="p-4 overflow-visible">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {/* Setups multi-select */}
          <div>
            <label className="text-xs font-medium text-muted-foreground mb-1.5 block">{t("analytics.comboSetups")}</label>
            <div className="relative" ref={setupsRef}>
              <button
                type="button"
                onClick={() => setSetupsOpen((v) => !v)}
                className="w-full min-h-[36px] rounded-md border border-input bg-background px-3 py-1.5 text-sm flex flex-wrap gap-1 cursor-pointer text-left"
              >
                {comboSetups.size === 0 ? (
                  <span className="text-muted-foreground">{t("analytics.comboSelectSetups")}</span>
                ) : (
                  [...comboSetups].map((id) => {
                    const c = userConfluences.find((cc) => cc.id === id);
                    return c ? (
                      <span key={id} className="inline-flex items-center gap-1 bg-muted rounded px-1.5 py-0.5 text-xs">
                        <span className="w-2 h-2 rounded-full" style={{ background: c.color }} />
                        {c.name}
                        <span
                          role="button"
                          onClick={(e) => { e.stopPropagation(); setComboSetups((p) => { const n = new Set(p); n.delete(id); return n; }); }}
                          className="text-muted-foreground hover:text-foreground ml-0.5"
                        >×</span>
                      </span>
                    ) : null;
                  })
                )}
              </button>
              {setupsOpen && (
                <div className="absolute z-50 mt-1 w-full bg-popover border border-border rounded-lg shadow-xl max-h-48 overflow-y-auto p-1">
                  {userConfluences.map((c) => {
                    const cnt = setupOptions[c.id] ?? 0;
                    return (
                      <label key={c.id} className={`flex items-center gap-2 px-2 py-1.5 rounded-md cursor-pointer text-sm transition-colors ${cnt > 0 || comboSetups.has(c.id) ? "hover:bg-accent" : "opacity-40"}`}>
                        <input type="checkbox" checked={comboSetups.has(c.id)} onChange={() => setComboSetups((p) => { const n = new Set(p); if (n.has(c.id)) n.delete(c.id); else n.add(c.id); return n; })} className="accent-primary" />
                        <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: c.color }} />
                        <span className="flex-1">{c.name}</span>
                        <span className="text-xs text-muted-foreground">{cnt}</span>
                      </label>
                    );
                  })}
                </div>
              )}
            </div>
          </div>

          {/* Emotion select */}
          <div>
            <label className="text-xs font-medium text-muted-foreground mb-1.5 block">{t("analytics.comboEmotion")}</label>
            <Select value={comboEmotion || null} onValueChange={(v) => setComboEmotion(v === "__all__" ? "" : v ?? "")}>
              <SelectTrigger className="w-full">
                <SelectValue placeholder={t("analytics.comboSelectEmotion")}>{(value: string) => emotionLabels[value] || value}</SelectValue>
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="__all__" label={t("analytics.comboSelectEmotion")}>{t("analytics.comboSelectEmotion")}</SelectItem>
                {Object.entries(emotionOptions).map(([emo, cnt]) => (
                  <SelectItem key={emo} value={emo}>
                    <span className="flex items-center justify-between w-full gap-2">
                      <span>{emotionLabels[emo] || emo}</span>
                      <span className="text-xs text-muted-foreground">{cnt}</span>
                    </span>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          {/* Rule select + followed/broken */}
          <div>
            <label className="text-xs font-medium text-muted-foreground mb-1.5 flex items-center gap-1">
                {t("analytics.comboRules")}
                <span className="relative group cursor-help">
                  <span className="text-muted-foreground/40 text-[10px] border border-muted-foreground/30 rounded-full w-3.5 h-3.5 inline-flex items-center justify-center">?</span>
                  <span className="absolute bottom-full left-1/2 -translate-x-1/2 mb-1 hidden group-hover:block w-48 text-[11px] text-popover-foreground bg-popover border border-border rounded-md px-2 py-1.5 shadow-lg z-50 font-normal">{t("analytics.comboRulesHint")}</span>
                </span>
              </label>
            <div className="space-y-1.5">
              {comboRules.map((cr, idx) => {
                const rule = userRules.find((r) => r.id === cr.ruleId);
                const rc = ruleOptions[cr.ruleId];
                return (
                  <div key={cr.ruleId} className="flex items-center gap-1.5 bg-muted rounded px-2 py-1 text-xs">
                    <span className="w-2 h-2 rounded-full shrink-0" style={{ background: rule?.color ?? "#888" }} />
                    <span className="truncate flex-1">{rule?.name ?? cr.ruleId}</span>
                    <button
                      onClick={() => setComboRules((p) => p.map((r, i) => i === idx ? { ...r, followed: !r.followed } : r))}
                      className={`px-1.5 py-0.5 rounded text-[10px] font-medium ${cr.followed ? "bg-green-900/60 text-green-300" : "bg-red-900/60 text-red-300"}`}
                    >
                      {cr.followed ? t("analytics.comboFollowed") : t("analytics.comboBroken")}
                      {rc && <span className="ml-1 opacity-70">({cr.followed ? rc.followed : rc.broken})</span>}
                    </button>
                    <button onClick={() => setComboRules((p) => p.filter((_, i) => i !== idx))} className="text-muted-foreground hover:text-foreground">×</button>
                  </div>
                );
              })}
              {userRules.filter((r) => !comboRules.some((cr) => cr.ruleId === r.id)).length > 0 && (
                <Select value={null} onValueChange={(v) => { if (v) setComboRules((p) => [...p, { ruleId: parseInt(v), followed: true }]); }}>
                  <SelectTrigger className="w-full h-8 text-xs">
                    <SelectValue placeholder={t("analytics.comboSelectRule")} />
                  </SelectTrigger>
                  <SelectContent>
                    {userRules.filter((r) => !comboRules.some((cr) => cr.ruleId === r.id)).map((r) => {
                      const rc = ruleOptions[r.id];
                      const total = rc ? rc.followed + rc.broken : 0;
                      return (
                        <SelectItem key={r.id} value={String(r.id)} disabled={total === 0}>
                          <span className="flex items-center gap-2 w-full">
                            <span className="w-2 h-2 rounded-full shrink-0" style={{ background: r.color }} />
                            <span className="flex-1">{r.name}</span>
                            <span className="text-xs text-muted-foreground">{total}</span>
                          </span>
                        </SelectItem>
                      );
                    })}
                  </SelectContent>
                </Select>
              )}
            </div>
          </div>

          {/* Session select */}
          <div>
            <label className="text-xs font-medium text-muted-foreground mb-1.5 block">{t("analytics.comboSession")}</label>
            <Select value={comboSession || null} onValueChange={(v) => setComboSession(v === "__all__" ? "" : v ?? "")}>
              <SelectTrigger className="w-full">
                <SelectValue placeholder={t("analytics.comboSelectSession")}>{(value: string) => sessionLabels[value] || value}</SelectValue>
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="__all__" label={t("analytics.comboSelectSession")}>{t("analytics.comboSelectSession")}</SelectItem>
                {(["night", "morning", "day", "evening"] as const).map((s) => {
                  const cnt = sessionOptions[s] ?? 0;
                  return (
                    <SelectItem key={s} value={s} disabled={cnt === 0}>
                      <span className="flex items-center justify-between w-full gap-2">
                        <span>{sessionLabels[s]}</span>
                        <span className="text-xs text-muted-foreground">{cnt}</span>
                      </span>
                    </SelectItem>
                  );
                })}
              </SelectContent>
            </Select>
          </div>
        </div>

        {hasFilters && (
          <div className="flex justify-end mt-3">
            <Button variant="outline" size="xs" onClick={resetAll}>
              {t("analytics.comboReset")}
            </Button>
          </div>
        )}
      </Card>

      {!hasFilters ? (
        <p className="text-sm text-muted-foreground text-center py-8">{t("analytics.comboNoFilters")}</p>
      ) : filteredTrades.length === 0 ? (
        <p className="text-sm text-muted-foreground text-center py-8">{t("analytics.comboNoResults")}</p>
      ) : (
        <Card className="p-5 space-y-3">
          <p className="text-xs text-muted-foreground">
            {stats.count} {t("overview.totalTrades").toLowerCase()} · {t("overview.winRate")} {stats.winRate.toFixed(0)}% ·{" "}
            <span className={stats.totalPnl >= 0 ? "text-green-400" : "text-red-400"}>
              {fmtCurrency(stats.totalPnl)}
            </span>
          </p>
          <div className="max-h-64 overflow-y-auto rounded-lg border border-border">
            <Table>
              <TableHeader className="sticky top-0 bg-card z-10">
                <TableRow>
                  <TableHead className="text-xs">{t("analytics.accountShort")}</TableHead>
                  <TableHead className="text-xs">{t("analytics.dirCol")}</TableHead>
                  <TableHead className="text-xs">{t("analytics.symbolCol")}</TableHead>
                  <TableHead className="text-xs text-right">{t("trades.pnl")}</TableHead>
                  <TableHead className="text-xs">{t("analytics.dateCol")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {filteredTrades.map((tr) => (
                  <TableRow key={tr.id} className="cursor-pointer hover:bg-muted/30" onClick={() => onEditTrade(tr)}>
                    <TableCell className="text-xs text-muted-foreground">{accountMap[tr.account_id] ?? tr.account_id}</TableCell>
                    <TableCell>
                      <Badge className={tr.direction === "buy" ? "bg-green-900/60 text-green-300 border-transparent text-xs" : "bg-red-900/60 text-red-300 border-transparent text-xs"}>
                        {tr.direction === "buy" ? buyLabel : sellLabel}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-xs font-medium">{tr.symbol}</TableCell>
                    <TableCell className={`text-xs text-right font-medium ${tr.profit_loss == null ? "text-muted-foreground" : tr.profit_loss >= 0 ? "text-green-400" : "text-red-400"}`}>
                      {tr.profit_loss != null ? fmtAbs(tr.profit_loss, tr.currency) : "—"}
                    </TableCell>
                    <TableCell className="text-xs text-muted-foreground">
                      {format(new Date(tr.open_time), "dd.MM.yy HH:mm")}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </Card>
      )}
    </div>
  );
}

function AnalyticsPageContent() {
  const t = useT();
  const isMentorView = !!useMentorStore((s) => s.viewingStudentId);
  const { symbol: currSym, format: fmtCurrency, convert } = useCurrency();
  const fmt = (n: number) => fmtCurrency(n);
  const [tab, setTab] = useState<Tab>("overview");
  const [accountId, setAccountId] = useState("");
  const [symbolFilter, setSymbolFilter] = useState<Set<string>>(new Set());

  const [sortCol, setSortCol] = useState("winRate");
  const [sortDir, setSortDir] = useState<SortDir>("desc");
  const [selectedDayIdx, setSelectedDayIdx] = useState<number | null>(null);
  const [expandedGrade, setExpandedGrade] = useState<string | null>(null);
  const [editTrade, setEditTrade] = useState<Trade | null>(null);
  const [showTradeModal, setShowTradeModal] = useState(false);
  const [instrumentSymbol, setInstrumentSymbol] = useState<string | null>(null);
  const [selectedHour, setSelectedHour] = useState<number | null>(null);
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const qc = useQueryClient();

  const { data: accounts = [] } = useAccounts();
  const symbolFilterStr = symbolFilter.size > 0 ? [...symbolFilter].join(",") : undefined;
  const { data: analyticsAll } = useAnalytics(accountId || undefined);
  const { data: analytics } = useAnalytics(accountId || undefined, symbolFilterStr, fromDate || undefined, toDate || undefined);

  // All symbols for the filter dropdown
  const { data: symbolsData } = useSymbols();
  const allSymbols = symbolsData ?? [];

  // Combo tab data
  const { data: userRules = [] } = useRules();
  const { data: userConfluences = [] } = useConfluences();
  const { data: allRuleChecks = [] } = useAllRuleChecks();
  const ruleCheckMap = useMemo(() => {
    const m: Record<number, Record<number, boolean>> = {};
    allRuleChecks.forEach((rc) => {
      if (!m[rc.trade_id]) m[rc.trade_id] = {};
      m[rc.trade_id][rc.rule_id] = rc.followed;
    });
    return m;
  }, [allRuleChecks]);

  // Derived from analytics (server-computed)
  const a = analytics;
  const equityCurve = a?.equity_curve ?? [];
  const bySymbol = a?.by_symbol ?? [];
  const streakData = a?.streaks ?? null;
  const timeStats = a?.time_stats ?? { by_hour: [], by_day: [] };
  const byHour = useMemo(() => timeStats.by_hour.map((h) => ({ ...h, winRate: h.win_rate })), [timeStats]);
  const dayNames = t("calendar.weekdaysSun").split(",");
  const byDay = useMemo(() => {
    const mapped = timeStats.by_day.map((d) => ({ ...d, day: dayNames[d.day_idx] ?? d.day, winRate: d.win_rate, dayIdx: d.day_idx }));
    // Sort Mon(1)→Sun(0): remap 0(Sun)→7 so it sorts last
    return mapped.sort((a, b) => (a.dayIdx || 7) - (b.dayIdx || 7));
  }, [timeStats, dayNames]);


  const dayFilterFn = useCallback(
    (t: Trade) => new Date(t.open_time).getDay() === selectedDayIdx,
    [selectedDayIdx]
  );
  const longShortStats = a?.long_short ?? { long_win_rate: null, short_win_rate: null, long_pnl: null, short_pnl: null };
  const cancelStats = a?.cancel_stats ?? { cancel_pct: null, avg_daily_cancel_pct: null };

  // Confluence stats from backend
  const confStatsRaw = a?.confluence_stats ?? [];
  const sortedConfStats = useMemo(() => {
    return [...confStatsRaw].sort((aa, bb) => {
      const av = (aa as unknown as Record<string, number>)[sortCol] ?? 0;
      const bv = (bb as unknown as Record<string, number>)[sortCol] ?? 0;
      return sortDir === "desc" ? bv - av : av - bv;
    });
  }, [confStatsRaw, sortCol, sortDir]);

  // ── Helpers ────────────────────────────────────────────────────────────────
  function handleSortClick(col: string) {
    if (sortCol === col) setSortDir((d) => (d === "desc" ? "asc" : "desc"));
    else { setSortCol(col); setSortDir("desc"); }
  }

  return (
    <>
    <div className="p-3 sm:p-6 space-y-4 sm:space-y-6 overflow-x-auto">
      {/* Header */}
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div>
          <h2 className="text-lg sm:text-xl font-bold">{t("analytics.title")}</h2>
          <p className="text-xs sm:text-sm text-muted-foreground">{t("analytics.subtitle")}</p>
        </div>
        <Select value={accountId || null} onValueChange={(v) => setAccountId(v === "all" ? "" : v ?? "")}>
          <SelectTrigger className="w-[140px] sm:w-[180px]">
            <SelectValue placeholder={t("analytics.allAccounts")}>{(value: string) => { const a = accounts.find(x => String(x.id) === value); return a ? a.name : t("analytics.allAccounts"); }}</SelectValue>
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all" label={t("analytics.allAccounts")}>{t("analytics.allAccounts")}</SelectItem>
            {accounts.map((acc) => <SelectItem key={acc.id} value={String(acc.id)}>{acc.name}</SelectItem>)}
          </SelectContent>
        </Select>
      </div>

      {/* Tabs */}
      <Tabs value={tab} onValueChange={(v) => setTab(v as Tab)}>
        <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
          <div className="w-full sm:w-auto overflow-x-auto" style={{ scrollbarWidth: "none" }}>
          <TabsList variant="line">
            <TabsTrigger value="overview">{t("analytics.overview")}</TabsTrigger>
            <TabsTrigger value="confluences">{t("analytics.confluences")}</TabsTrigger>
            <TabsTrigger value="discipline">{t("analytics.discipline")}</TabsTrigger>
            <TabsTrigger value="combo">{t("analytics.combo")}</TabsTrigger>
            {!isMentorView && <TabsTrigger value="ai" className="gap-1.5"><Sparkles size={14} />{t("analytics.ai")}</TabsTrigger>}
            {!isMentorView && <TabsTrigger value="ai-diary" className="gap-1.5"><BookOpen size={14} />{t("analytics.aiDiary")}</TabsTrigger>}
            {!isMentorView && <TabsTrigger value="ai-mentor" className="gap-1.5"><MessageCircle size={14} />{t("analytics.aiMentor")}</TabsTrigger>}
          </TabsList>
          </div>
          <div className="flex items-center gap-2">
            <SymbolMultiSelect
              allSymbols={allSymbols}
              selected={symbolFilter}
              onChange={setSymbolFilter}
            />
            <DatePicker value={fromDate} onChange={setFromDate} placeholder={t("trades.from")} className="w-[130px]" />
            <span className="text-muted-foreground">—</span>
            <DatePicker value={toDate} onChange={setToDate} placeholder={t("trades.to")} className="w-[130px]" />
            {(fromDate || toDate || symbolFilter.size > 0) && (
              <Button variant="ghost" size="sm" onClick={() => { setFromDate(""); setToDate(""); setSymbolFilter(new Set()); }}>
                <X size={14} />
              </Button>
            )}
          </div>
        </div>

        {/* ── OVERVIEW ─────────────────────────────────────────────────────────── */}
        <TabsContent value="overview">
          <div className="space-y-6 pt-4">
            <div className="grid grid-cols-3 xl:grid-cols-6 gap-3">
              {[
                { label: t("overview.totalTrades"), value: a?.total_trades ?? "—" },
                { label: t("overview.winRate"), value: a ? `${a.win_rate}%` : "—" },
                { label: t("analytics.profitFactor"), value: a?.profit_factor ?? "—" },
                { label: t("overview.totalPnl"), value: a ? `${currSym}${convert(a.total_profit_loss).toFixed(2)}` : "—" },
                { label: t("analytics.avgRR"), value: a?.avg_rr ? `${a.avg_rr}:1` : "—" },
                { label: t("analytics.avgWin"), value: a ? `${currSym}${convert(a.avg_profit).toFixed(2)}` : "—" },
              ].map(({ label, value }) => (
                <Card key={label} className="text-center py-3">
                  <CardContent className="p-0">
                    <p className="text-xs text-muted-foreground mb-1">{label}</p>
                    <p className="text-lg font-bold">{String(value)}</p>
                  </CardContent>
                </Card>
              ))}
            </div>

            <div className="grid grid-cols-3 xl:grid-cols-6 gap-3">
              <Card className="text-center py-3">
                <CardContent className="p-0">
                  <p className="text-xs text-muted-foreground mb-1">{t("analytics.winRateLong")}</p>
                  <p className="text-lg font-bold text-green-400">{longShortStats.long_win_rate != null ? `${longShortStats.long_win_rate}%` : "—"}</p>
                </CardContent>
              </Card>
              <Card className="text-center py-3">
                <CardContent className="p-0">
                  <p className="text-xs text-muted-foreground mb-1">{t("analytics.winRateShort")}</p>
                  <p className="text-lg font-bold text-red-400">{longShortStats.short_win_rate != null ? `${longShortStats.short_win_rate}%` : "—"}</p>
                </CardContent>
              </Card>
              <Card className="text-center py-3">
                <CardContent className="p-0">
                  <p className="text-xs text-muted-foreground mb-1">{t("analytics.pnlLong")}</p>
                  <p className={`text-lg font-bold ${longShortStats.long_pnl == null ? "" : longShortStats.long_pnl >= 0 ? "text-green-400" : "text-red-400"}`}>
                    {longShortStats.long_pnl != null ? fmt(longShortStats.long_pnl) : "—"}
                  </p>
                </CardContent>
              </Card>
              <Card className="text-center py-3">
                <CardContent className="p-0">
                  <p className="text-xs text-muted-foreground mb-1">{t("analytics.pnlShort")}</p>
                  <p className={`text-lg font-bold ${longShortStats.short_pnl == null ? "" : longShortStats.short_pnl >= 0 ? "text-green-400" : "text-red-400"}`}>
                    {longShortStats.short_pnl != null ? fmt(longShortStats.short_pnl) : "—"}
                  </p>
                </CardContent>
              </Card>
              <Card className="text-center py-3">
                <CardContent className="p-0">
                  <p className="text-xs text-muted-foreground mb-1">{t("analytics.cancelPct")}</p>
                  <p className="text-lg font-bold text-orange-400">{cancelStats.cancel_pct != null ? `${cancelStats.cancel_pct}%` : "—"}</p>
                </CardContent>
              </Card>
              <Card className="text-center py-3">
                <CardContent className="p-0">
                  <p className="text-xs text-muted-foreground mb-1">{t("analytics.avgDailyCancel")}</p>
                  <p className="text-lg font-bold text-orange-400">{cancelStats.avg_daily_cancel_pct != null ? `${cancelStats.avg_daily_cancel_pct}%` : "—"}</p>
                </CardContent>
              </Card>
            </div>

            {(bySymbol.length > 0 || byHour.length > 0) && (
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                {bySymbol.length > 0 && (
                  <ResizableChart id="symbol" title={t("analytics.pnlByInstrument")} defaultHeight={220}>
                    {(h) => (
                      <ResponsiveContainer width="100%" height={h}>
                        <BarChart data={bySymbol} onClick={(state) => { if (state?.activeLabel) setInstrumentSymbol(String(state.activeLabel)); }} style={{ cursor: "pointer", outline: "none" }}>
                          <CartesianGrid strokeDasharray="3 3" stroke="#374151" horizontal={true} vertical={false} />
                          <XAxis dataKey="symbol" tick={{ fontSize: 11, fill: "#9ca3af" }} axisLine={false} tickLine={false} />
                          <YAxis tick={{ fontSize: 11, fill: "#9ca3af" }} axisLine={false} tickLine={false} />
                          <Tooltip cursor={{ fill: "rgba(255,255,255,0.05)" }} contentStyle={{ background: "#1f2937", border: "1px solid #374151", borderRadius: 8, color: "#e5e7eb" }} content={({ active, payload, label }) => {
                            if (!active || !payload?.length) return null;
                            const val = payload[0].value as number;
                            return (
                              <div style={{ background: "#1f2937", border: "1px solid #374151", borderRadius: 8, padding: "6px 10px", fontSize: 13 }}>
                                <p style={{ color: "#9ca3af", marginBottom: 2 }}>{label}</p>
                                <p style={{ color: val >= 0 ? "#22c55e" : "#ef4444", margin: 0 }}>{t("trades.pnl")} : {currSym}{convert(val).toFixed(2)}</p>
                              </div>
                            );
                          }} />
                          <Bar dataKey="pl" radius={[4, 4, 0, 0]} maxBarSize={80} activeBar={false}>
                            {bySymbol.map((entry, i) => <Cell key={i} fill={entry.pl >= 0 ? "#22c55e" : "#ef4444"} />)}
                          </Bar>
                        </BarChart>
                      </ResponsiveContainer>
                    )}
                  </ResizableChart>
                )}
                {byHour.length > 0 && (
                  <Card className="p-5">
                    <h3 className="font-semibold mb-1">{t("analytics.wrByDay")}</h3>
                    <p className="text-xs text-muted-foreground mb-4">{t("analytics.wrByDayHint")}</p>
                    <div className="grid gap-2" style={{ gridTemplateColumns: `repeat(${byDay.length || 5}, minmax(0, 1fr))` }}>
                      {byDay.map(({ day, dayIdx, winRate, trades: cnt, pnl }) => {
                        const isSelected = selectedDayIdx === dayIdx;
                        return (
                          <div
                            key={day}
                            className={`text-center rounded-xl p-1 transition-colors ${cnt > 0 ? "cursor-pointer hover:bg-muted" : ""} ${isSelected ? "ring-2 ring-blue-500 bg-muted" : ""}`}
                            onClick={() => cnt > 0 && setSelectedDayIdx(isSelected ? null : dayIdx)}
                          >
                            <div className="text-xs text-muted-foreground mb-2">{day}</div>
                            <div className="relative h-24 bg-muted rounded-lg overflow-hidden flex items-end justify-center">
                              <div
                                className="w-full rounded-t-lg transition-opacity"
                                style={{
                                  height: `${Math.max(winRate, 5)}%`,
                                  background: winBg(winRate),
                                  opacity: cnt > 0 ? 1 : 0.2,
                                }}
                              />
                            </div>
                            <div className={`text-xs font-bold mt-1 ${cnt > 0 ? winColor(winRate) : "text-muted-foreground/60"}`}>
                              {cnt > 0 ? `${winRate}%` : "—"}
                            </div>
                            <div className="text-xs text-muted-foreground/60">{cnt > 0 ? `${cnt} ${t("analytics.tradesShort")}` : ""}</div>
                            <div className={`text-xs ${pnl >= 0 ? "text-green-500" : "text-red-500"}`}>
                              {cnt > 0 ? (pnl >= 0 ? `+${currSym}${convert(pnl).toFixed(0)}` : `-${currSym}${Math.abs(convert(pnl)).toFixed(0)}`) : ""}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </Card>
                )}
              </div>
            )}

            {/* ── Time analytics (rest) ─────────────────────────────────────── */}
            {byHour.length > 0 && (
              <>

                {selectedDayIdx !== null && (() => {
                  const dayStat = byDay.find((d) => d.dayIdx === selectedDayIdx);
                  if (!dayStat) return null;
                  return (
                    <Card className="border-blue-800/50 p-5 space-y-4">
                      <div className="flex items-center justify-between">
                        <div>
                          <h3 className="font-semibold">{dayStat.day}</h3>
                          <p className="text-xs text-muted-foreground mt-0.5">
                            {dayStat.trades} {t("overview.totalTrades").toLowerCase()} · {t("overview.winRate")} {dayStat.winRate}% ·{" "}
                            <span className={dayStat.pnl >= 0 ? "text-green-400" : "text-red-400"}>
                              {fmt(dayStat.pnl)}
                            </span>
                          </p>
                        </div>
                        <Button variant="ghost" size="icon-sm" onClick={() => setSelectedDayIdx(null)}>
                          <X size={18} />
                        </Button>
                      </div>
                      <InlineTradesList
                        accountId={accountId || undefined}
                        symbol={symbolFilterStr}
                        filterFn={dayFilterFn}
                        accounts={accounts}
                        showStats={false}
                        onEditTrade={(t) => { setEditTrade(t); setShowTradeModal(true); }}
                      />
                    </Card>
                  );
                })()}

                <ResizableChart id="hourly-wr" title={t("analytics.perfByHour")} subtitle={t("analytics.perfByHourHint")} defaultHeight={220}>
                  {(h) => (
                    <ResponsiveContainer width="100%" height={h}>
                      <ComposedChart data={byHour} onClick={(state) => { if (state?.activeLabel) setSelectedHour(parseInt(String(state.activeLabel))); }} style={{ cursor: "pointer", outline: "none" }}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#374151" />
                        <XAxis dataKey="hour" tick={{ fontSize: 9, fill: "#9ca3af" }} interval="preserveStartEnd" tickLine={false} />
                        <YAxis yAxisId="wr" domain={[0, 100]} tick={{ fontSize: 9, fill: "#9ca3af" }} width={35} tickLine={false} axisLine={false} tickFormatter={(v) => `${v}%`} />
                        <YAxis yAxisId="pnl" orientation="right" tick={{ fontSize: 9, fill: "#9ca3af" }} width={50} tickLine={false} axisLine={false} tickFormatter={(v: number) => `${currSym}${convert(v).toFixed(0)}`} />
                        <Tooltip
                          cursor={{ fill: "rgba(255,255,255,0.05)" }}
                          content={({ active, payload, label }) => {
                            if (!active || !payload?.length) return null;
                            const wr = payload.find((p) => p.dataKey === "winRate")?.value as number | undefined;
                            const pnl = payload.find((p) => p.dataKey === "pnl")?.value as number | undefined;
                            return (
                              <div style={{ background: "#1f2937", border: "1px solid #374151", borderRadius: 8, padding: "6px 10px", fontSize: 13 }}>
                                <p style={{ color: "#9ca3af", marginBottom: 2 }}>{label}</p>
                                {wr != null && <p style={{ color: winBg(wr), margin: 0 }}>{t("analytics.wrTooltipLabel")}: {wr}%</p>}
                                {pnl != null && <p style={{ color: pnl >= 0 ? "#22c55e" : "#ef4444", margin: 0 }}>P&L: {currSym}{convert(pnl).toFixed(2)}</p>}
                              </div>
                            );
                          }}
                        />
                        <Bar yAxisId="wr" dataKey="winRate" barSize={16} radius={[3, 3, 0, 0]} activeBar={false}>
                          {byHour.map((entry, i) => (
                            <Cell key={i} fill={winBg(entry.winRate)} />
                          ))}
                        </Bar>
                        <Line yAxisId="pnl" type="monotone" dataKey="pnl" stroke="#3b82f6" strokeWidth={2} dot={{ r: 3, fill: "#3b82f6" }} activeDot={{ r: 5 }} />
                      </ComposedChart>
                    </ResponsiveContainer>
                  )}
                </ResizableChart>

                {byHour.length > 0 && (() => {
                  const sorted = [...byHour].filter((h) => h.trades >= 2).sort((a, b) => b.winRate - a.winRate);
                  if (sorted.length === 0) return null;
                  const best = sorted[0];
                  const worst = sorted[sorted.length - 1];
                  const bestDay = [...byDay].filter((d) => d.trades >= 2).sort((a, b) => b.winRate - a.winRate)[0];
                  const worstDay = [...byDay].filter((d) => d.trades >= 2).sort((a, b) => a.winRate - b.winRate)[0];
                  return (
                    <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
                      {[
                        { label: t("analytics.bestHour"), value: best.hour, sub: `${best.winRate}% ${t("analytics.winRateShort2")}`, cls: "text-green-400" },
                        { label: t("analytics.worstHour"), value: worst.hour, sub: `${worst.winRate}% ${t("analytics.winRateShort2")}`, cls: "text-red-400" },
                        bestDay && { label: t("analytics.bestDay"), value: bestDay.day, sub: `${bestDay.winRate}% ${t("analytics.winRateShort2")}`, cls: "text-green-400" },
                        worstDay && { label: t("analytics.worstDay"), value: worstDay.day, sub: `${worstDay.winRate}% ${t("analytics.winRateShort2")}`, cls: "text-red-400" },
                      ].filter(Boolean).map((item) => {
                        const { label, value, sub, cls } = item as { label: string; value: string; sub: string; cls: string };
                        return (
                          <Card key={label} className="text-center py-3">
                            <CardContent className="p-0">
                              <p className="text-xs text-muted-foreground mb-1">{label}</p>
                              <p className={`text-xl font-bold ${cls}`}>{value}</p>
                              <p className="text-xs text-muted-foreground/60 mt-1">{sub}</p>
                            </CardContent>
                          </Card>
                        );
                      })}
                    </div>
                  );
                })()}

                <DurationPerfChart accountId={accountId || undefined} symbol={symbolFilterStr} />
                <PnlHeatmap accountId={accountId || undefined} symbol={symbolFilterStr} />
              </>
            )}
          </div>
        </TabsContent>

        {/* ── CONFLUENCES ──────────────────────────────────────────────────────── */}
        <TabsContent value="confluences">
          <div className="space-y-6 pt-4">
            <div className="flex items-center gap-3">
              <span className="text-xs text-muted-foreground ml-auto">{a?.total_trades ?? 0} {t("overview.totalTrades").toLowerCase()}</span>
            </div>

            {analytics && (
              <div className="space-y-3">
                <div>
                  <h3 className="text-sm font-semibold">{t("analytics.tradeGrades")}</h3>
                  <p className="text-xs text-muted-foreground">{t("analytics.tradeGradesDesc")}</p>
                </div>
                {!analytics.trade_grades || analytics.trade_grades.length === 0 ? (
                  <p className="text-xs text-muted-foreground/60 italic py-2">{t("analytics.gradeNoData")}</p>
                ) : (() => {
                  const grades = analytics.trade_grades;
                  const aPlusItems = grades.filter((g) => g.grade === "A+");
                  const aItems = grades.filter((g) => g.grade === "A");
                  const bItems = grades.filter((g) => g.grade === "B");
                  const cItems = grades.filter((g) => g.grade === "C");
                  return (
                    <div className="space-y-2">
                      {/* A+ hero(s) or empty message */}
                      {aPlusItems.length > 0 ? aPlusItems.map((best) => (
                        <div key={best.combo} className="flex items-center gap-4 rounded-lg border border-green-500/30 bg-green-500/5 px-4 py-3">
                          <span className="px-2 py-0.5 rounded bg-green-600 text-white text-xs font-bold shrink-0">A+</span>
                          <span className="text-sm font-semibold">{best.combo}</span>
                          <div className="flex items-center gap-3 ml-auto text-xs text-muted-foreground">
                            <span>{best.count} {t("analytics.tradesShort")}</span>
                            <span className="text-foreground font-medium">WR {best.win_rate}%</span>
                            <span className={`font-medium ${best.total_pnl >= 0 ? "text-green-400" : "text-red-400"}`}>{fmtCurrency(best.total_pnl)}</span>
                          </div>
                        </div>
                      )) : (
                        <div className="rounded-lg border border-border bg-card px-4 py-3">
                          <div className="flex items-center gap-3">
                            <span className="px-2 py-0.5 rounded bg-muted text-muted-foreground text-xs font-bold shrink-0">A+</span>
                            <span className="text-xs text-muted-foreground/60 italic">{t("analytics.gradeNoAPlus")}</span>
                          </div>
                        </div>
                      )}
                      {/* A tier — collapsed, clickable */}
                      {aItems.length > 0 && (() => {
                        const isOpen = expandedGrade === "A";
                        return (
                          <div className="rounded-lg border border-blue-500/20 bg-card overflow-hidden">
                            <button onClick={() => setExpandedGrade(isOpen ? null : "A")} className="w-full flex items-center gap-3 px-4 py-2.5 text-left hover:bg-blue-500/5 transition-colors cursor-pointer">
                              <span className="px-2 py-0.5 rounded bg-blue-600 text-white text-xs font-bold shrink-0">A</span>
                              <span className="text-xs text-muted-foreground">{t("analytics.gradeCount", { count: String(aItems.length) })}</span>
                              <ChevronRight size={14} className={`text-muted-foreground/40 shrink-0 ml-auto transition-transform ${isOpen ? "rotate-90" : ""}`} />
                            </button>
                            {isOpen && (
                              <div className="border-t border-border px-4 py-2 space-y-1.5">
                                {aItems.map((tg) => (
                                  <div key={tg.combo} className="flex items-center justify-between text-xs py-1">
                                    <span className="font-medium">{tg.combo}</span>
                                    <div className="flex items-center gap-4 text-muted-foreground">
                                      <span>{tg.count} {t("analytics.tradesShort")}</span>
                                      <span className="text-foreground w-16 text-right">WR {tg.win_rate}%</span>
                                      <span className={`w-20 text-right font-medium ${tg.total_pnl >= 0 ? "text-green-400" : "text-red-400"}`}>{fmtCurrency(tg.total_pnl)}</span>
                                    </div>
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        );
                      })()}
                      {/* B tier — collapsed, clickable */}
                      {bItems.length > 0 && (() => {
                        const isOpen = expandedGrade === "B";
                        return (
                          <div className="rounded-lg border border-yellow-500/20 bg-card overflow-hidden">
                            <button onClick={() => setExpandedGrade(isOpen ? null : "B")} className="w-full flex items-center gap-3 px-4 py-2.5 text-left hover:bg-yellow-500/5 transition-colors cursor-pointer">
                              <span className="text-xs font-bold text-yellow-400 shrink-0 w-4">B</span>
                              <span className="text-xs text-muted-foreground">{t("analytics.gradeCount", { count: String(bItems.length) })}</span>
                              <ChevronRight size={14} className={`text-muted-foreground/40 shrink-0 ml-auto transition-transform ${isOpen ? "rotate-90" : ""}`} />
                            </button>
                            {isOpen && (
                              <div className="border-t border-border px-4 py-2 space-y-1.5">
                                {bItems.map((tg) => (
                                  <div key={tg.combo} className="flex items-center justify-between text-xs py-1">
                                    <span className="font-medium">{tg.combo}</span>
                                    <div className="flex items-center gap-4 text-muted-foreground">
                                      <span>{tg.count} {t("analytics.tradesShort")}</span>
                                      <span className="text-foreground w-16 text-right">WR {tg.win_rate}%</span>
                                      <span className={`w-20 text-right font-medium ${tg.total_pnl >= 0 ? "text-green-400" : "text-red-400"}`}>{fmtCurrency(tg.total_pnl)}</span>
                                    </div>
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        );
                      })()}
                      {/* C tier — collapsed or "good job" message */}
                      {cItems.length > 0 ? (() => {
                        const isOpen = expandedGrade === "C";
                        return (
                          <div className="rounded-lg border border-red-500/20 bg-card overflow-hidden">
                            <button onClick={() => setExpandedGrade(isOpen ? null : "C")} className="w-full flex items-center gap-3 px-4 py-2.5 text-left hover:bg-red-500/5 transition-colors cursor-pointer">
                              <span className="text-xs font-bold text-red-400 shrink-0 w-4">C</span>
                              <span className="text-xs text-muted-foreground">{t("analytics.gradeCount", { count: String(cItems.length) })}</span>
                              <ChevronRight size={14} className={`text-muted-foreground/40 shrink-0 ml-auto transition-transform ${isOpen ? "rotate-90" : ""}`} />
                            </button>
                            {isOpen && (
                              <div className="border-t border-border px-4 py-2 space-y-1.5">
                                {cItems.map((tg) => (
                                  <div key={tg.combo} className="flex items-center justify-between text-xs py-1">
                                    <span className="font-medium">{tg.combo}</span>
                                    <div className="flex items-center gap-4 text-muted-foreground">
                                      <span>{tg.count} {t("analytics.tradesShort")}</span>
                                      <span className="text-foreground w-16 text-right">WR {tg.win_rate}%</span>
                                      <span className={`w-20 text-right font-medium ${tg.total_pnl >= 0 ? "text-green-400" : "text-red-400"}`}>{fmtCurrency(tg.total_pnl)}</span>
                                    </div>
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        );
                      })() : (
                        <div className="rounded-lg border border-border bg-card px-4 py-2.5">
                          <div className="flex items-center gap-3">
                            <span className="text-xs font-bold text-muted-foreground shrink-0 w-4">C</span>
                            <span className="text-xs text-green-400/80 italic">{t("analytics.gradeNoC")}</span>
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })()}
              </div>
            )}

            <Card className="p-0 overflow-hidden">
              <CardHeader className="border-b border-border flex-row items-center justify-between px-5 py-4">
                <div>
                  <CardTitle>{t("analytics.confStats")}</CardTitle>
                  <p className="text-xs text-muted-foreground mt-0.5">{t("analytics.confStatsHint")}</p>
                </div>
              </CardHeader>

              {confStatsRaw.length === 0 ? (
                <div className="p-10 text-center text-muted-foreground text-sm"><p>{t("common.noData")}</p><p className="text-xs mt-2">{t("analytics.noDataConfluences")}</p></div>
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      {[
                        { key: "name", label: t("analytics.confHeader") },
                        { key: "count", label: t("analytics.tradesCount") },
                        { key: "win_rate", label: t("overview.winRate") },
                        { key: "wins", label: t("analytics.winsCol") },
                        { key: "losses", label: t("analytics.lossesCol") },
                        { key: "avg_pnl", label: t("analytics.avgPnl") },
                        { key: "total_pnl", label: t("analytics.totalPnl") },
                      ].map(({ key, label }) => (
                        <TableHead key={key} onClick={() => key !== "name" && handleSortClick(key)}
                          className={`text-xs uppercase tracking-wide ${key !== "name" ? "cursor-pointer hover:text-foreground" : ""} ${sortCol === key ? "text-foreground" : "text-muted-foreground"}`}
                        >
                          {label}{sortCol === key && <span className="ml-1 text-blue-400">{sortDir === "desc" ? "↓" : "↑"}</span>}
                        </TableHead>
                      ))}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {sortedConfStats.map((cs) => (
                      <TableRow key={cs.confluence_id}>
                        <TableCell>
                          <div className="flex items-center gap-2">
                            <div className="w-2.5 h-2.5 rounded-full flex-shrink-0" style={{ background: cs.confluence_color }} />
                            <span className="font-medium">{cs.confluence_name}</span>
                          </div>
                        </TableCell>
                        <TableCell className="text-muted-foreground">{cs.count}</TableCell>
                        <TableCell>
                          <div className="flex items-center gap-2">
                            <div className="h-1.5 w-14 bg-muted rounded-full overflow-hidden flex-shrink-0">
                              <div className="h-full rounded-full" style={{ width: `${Math.min(cs.win_rate, 100)}%`, background: winBg(cs.win_rate) }} />
                            </div>
                            <span className={`font-medium ${winColor(cs.win_rate)}`}>{pct(cs.win_rate)}</span>
                          </div>
                        </TableCell>
                        <TableCell className="text-green-400">{cs.wins}</TableCell>
                        <TableCell className="text-red-400">{cs.losses}</TableCell>
                        <TableCell className={`font-medium ${cs.avg_pnl >= 0 ? "text-green-400" : "text-red-400"}`}>{fmt(cs.avg_pnl)}</TableCell>
                        <TableCell className={`font-medium ${cs.total_pnl >= 0 ? "text-green-400" : "text-red-400"}`}>{fmt(cs.total_pnl)}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
            </Card>
          </div>
        </TabsContent>

        {/* ── DISCIPLINE ────────────────────────────────────────────────────── */}
        <TabsContent value="discipline">
          {(() => {
            const d = analytics?.discipline;
            if (!d) return <div className="text-center text-muted-foreground py-16"><p>{t("analytics.noData")}</p><p className="text-xs mt-2">{t("analytics.noDataOverview")}</p></div>;

            const fmtPnl = (v: number) => <span className={v >= 0 ? "text-green-500" : "text-red-500"}>{v >= 0 ? "+" : "-"}{currSym}{Math.abs(convert(v)).toFixed(0)}</span>;
            const fmtWr = (v: number) => <span className={v >= 60 ? "text-green-500" : v >= 45 ? "text-yellow-500" : "text-red-500"}>{v}%</span>;

            const qualityLabels: Record<string, string> = { exact: t("analytics.exact"), ok: t("analytics.ok"), early: t("analytics.early"), late: t("analytics.late") };
            const emotionLabels: Record<string, string> = {
              confident: t("analytics.emo.confident"), calm: t("analytics.emo.calm"), focused: t("analytics.emo.focused"),
              patient: t("analytics.emo.patient"), impatient: t("analytics.emo.impatient"), frustrated: t("analytics.emo.frustrated"),
              anxious: t("analytics.emo.anxious"), angry: t("analytics.emo.angry"), greedy: t("analytics.emo.greedy"),
            };
            const sessionLabels: Record<string, string> = {
              night: t("analytics.session.night"), morning: t("analytics.session.morning"),
              day: t("analytics.session.day"), evening: t("analytics.session.evening"),
            };

            return (
              <div className="space-y-6 pt-4">
                {/* By Rules */}
                {d.by_rule.length > 0 ? (
                  <Card className="p-5">
                    <h3 className="font-semibold mb-1">{t("analytics.byRules")}</h3>
                    <Table>
                      <TableHeader>
                        <TableRow>
                          <TableHead>{t("analytics.rule")}</TableHead>
                          <TableHead className="text-center text-green-500" colSpan={3}>{t("analytics.followed")}</TableHead>
                          <TableHead className="text-center text-red-500" colSpan={3}>{t("analytics.broken")}</TableHead>
                        </TableRow>
                        <TableRow>
                          <TableHead />
                          <TableHead className="text-right text-xs">{t("analytics.trades")}</TableHead>
                          <TableHead className="text-right text-xs">{t("analytics.winRate")}</TableHead>
                          <TableHead className="text-right text-xs">{t("analytics.avgPnl")}</TableHead>
                          <TableHead className="text-right text-xs">{t("analytics.trades")}</TableHead>
                          <TableHead className="text-right text-xs">{t("analytics.winRate")}</TableHead>
                          <TableHead className="text-right text-xs">{t("analytics.avgPnl")}</TableHead>
                        </TableRow>
                      </TableHeader>
                      <TableBody>
                        {d.by_rule.map((r) => (
                          <TableRow key={r.rule_id}>
                            <TableCell>
                              <div className="flex items-center gap-2">
                                <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: r.rule_color }} />
                                <span className="text-sm">{r.rule_name}</span>
                              </div>
                            </TableCell>
                            <TableCell className="text-right">{r.followed.count || "—"}</TableCell>
                            <TableCell className="text-right">{r.followed.count ? fmtWr(r.followed.win_rate) : "—"}</TableCell>
                            <TableCell className="text-right">{r.followed.count ? fmtPnl(r.followed.avg_pnl) : "—"}</TableCell>
                            <TableCell className="text-right">{r.broken.count || "—"}</TableCell>
                            <TableCell className="text-right">{r.broken.count ? fmtWr(r.broken.win_rate) : "—"}</TableCell>
                            <TableCell className="text-right">{r.broken.count ? fmtPnl(r.broken.avg_pnl) : "—"}</TableCell>
                          </TableRow>
                        ))}
                      </TableBody>
                    </Table>
                  </Card>
                ) : (
                  <Card className="p-5 text-center text-muted-foreground">
                    <h3 className="font-semibold mb-1 text-foreground">{t("analytics.byRules")}</h3>
                    <p className="text-sm">{t("analytics.noData")}</p>
                    <p className="text-xs mt-1">{t("analytics.noDataRules")}</p>
                  </Card>
                )}

                {/* By Emotion */}
                {d.by_emotion.length > 0 ? (
                  <Card className="p-5">
                    <h3 className="font-semibold mb-1">{t("analytics.byEmotion")}</h3>
                    <Table>
                      <TableHeader>
                        <TableRow>
                          <TableHead>{t("analytics.emotion")}</TableHead>
                          <TableHead className="text-right">{t("analytics.trades")}</TableHead>
                          <TableHead className="text-right">{t("analytics.winRate")}</TableHead>
                          <TableHead className="text-right">{t("analytics.avgPnl")}</TableHead>
                          <TableHead className="text-right">{t("analytics.totalPnl")}</TableHead>
                        </TableRow>
                      </TableHeader>
                      <TableBody>
                        {d.by_emotion.map((r) => (
                          <TableRow key={r.emotion}>
                            <TableCell>{emotionLabels[r.emotion] || r.emotion}</TableCell>
                            <TableCell className="text-right">{r.count}</TableCell>
                            <TableCell className="text-right">{fmtWr(r.win_rate)}</TableCell>
                            <TableCell className="text-right">{fmtPnl(r.avg_pnl)}</TableCell>
                            <TableCell className="text-right font-medium">{fmtPnl(r.total_pnl)}</TableCell>
                          </TableRow>
                        ))}
                      </TableBody>
                    </Table>
                  </Card>
                ) : (
                  <Card className="p-5 text-center text-muted-foreground">
                    <h3 className="font-semibold mb-1 text-foreground">{t("analytics.byEmotion")}</h3>
                    <p className="text-sm">{t("analytics.noData")}</p>
                    <p className="text-xs mt-1">{t("analytics.noDataEmotion")}</p>
                  </Card>
                )}

                {/* By Session */}
                {d.by_session.length > 0 ? (
                  <Card className="p-5">
                    <h3 className="font-semibold mb-1">{t("analytics.bySession")}</h3>
                    <Table>
                      <TableHeader>
                        <TableRow>
                          <TableHead>{t("analytics.session")}</TableHead>
                          <TableHead className="text-right">{t("analytics.trades")}</TableHead>
                          <TableHead className="text-right">{t("analytics.winRate")}</TableHead>
                          <TableHead className="text-right">{t("analytics.avgPnl")}</TableHead>
                          <TableHead className="text-right">{t("analytics.totalPnl")}</TableHead>
                        </TableRow>
                      </TableHeader>
                      <TableBody>
                        {d.by_session.map((r) => (
                          <TableRow key={r.session}>
                            <TableCell>{sessionLabels[r.session] || r.session}</TableCell>
                            <TableCell className="text-right">{r.count}</TableCell>
                            <TableCell className="text-right">{fmtWr(r.win_rate)}</TableCell>
                            <TableCell className="text-right">{fmtPnl(r.avg_pnl)}</TableCell>
                            <TableCell className="text-right font-medium">{fmtPnl(r.total_pnl)}</TableCell>
                          </TableRow>
                        ))}
                      </TableBody>
                    </Table>
                  </Card>
                ) : (
                  <Card className="p-5 text-center text-muted-foreground">
                    <h3 className="font-semibold mb-1 text-foreground">{t("analytics.bySession")}</h3>
                    <p className="text-sm">{t("analytics.noData")}</p>
                    <p className="text-xs mt-1">{t("analytics.noDataSession")}</p>
                  </Card>
                )}
              </div>
            );
          })()}
        </TabsContent>

        {/* ── COMBO ANALYSIS ───────────────────────────────────────────────── */}
        <TabsContent value="combo">
          <ComboTab
            accountId={accountId || undefined}
            symbolFilterStr={symbolFilterStr}
            accounts={accounts}
            userConfluences={userConfluences}
            userRules={userRules}
            ruleCheckMap={ruleCheckMap}
            onEditTrade={(trd) => { setEditTrade(trd); setShowTradeModal(true); }}
          />
        </TabsContent>

        {/* ── AI ANALYSIS ──────────────────────────────────────────────────── */}
        <TabsContent value="ai">
          <AIAnalysisTab accountId={accountId} />
        </TabsContent>

        {/* ── AI DIARY ──────────────────────────────────────────────────────── */}
        <TabsContent value="ai-diary">
          <AIDiaryTab accountId={accountId} />
        </TabsContent>

        {/* ── AI MENTOR ─────────────────────────────────────────────────────── */}
        <TabsContent value="ai-mentor">
          <AIMentorTab accountId={accountId} />
        </TabsContent>
      </Tabs>
    </div>

    {instrumentSymbol && !showTradeModal && (
      <LazyTradesModal
        title={instrumentSymbol}
        accountId={accountId || undefined}
        symbol={instrumentSymbol}
        accounts={accounts}
        onClose={() => setInstrumentSymbol(null)}
        onEditTrade={(t) => { setEditTrade(t); setShowTradeModal(true); }}
      />
    )}

    {selectedHour !== null && !showTradeModal && (
      <LazyTradesModal
        title={t("analytics.tradesInHour").replace("{hour}", String(selectedHour))}
        accountId={accountId || undefined}
        filterFn={(t) => new Date(t.open_time).getHours() === selectedHour}
        accounts={accounts}
        onClose={() => setSelectedHour(null)}
        onEditTrade={(t) => { setEditTrade(t); setShowTradeModal(true); }}
      />
    )}



    {showTradeModal && (
      <TradeModal
        key={editTrade?.id ?? "new"}
        trade={editTrade}
        accounts={accounts}
        onClose={() => { setShowTradeModal(false); setEditTrade(null); }}
        onSaved={() => { qc.invalidateQueries({ queryKey: ["trades"] }); qc.invalidateQueries({ queryKey: ["analytics"] }); }}
      />
    )}
    </>
  );
}


function AIDiaryTab({ accountId }: { accountId?: string }) {
  const t = useT();
  const lang = useLangStore((s) => s.lang);
  const { data: diary, isLoading } = useAIDiary();
  const generate = useGenerateAIDiary();
  const { user } = useAuthStore();
  const isDemo = user?.username?.startsWith("demo") ?? false;
  const { data: symbols = [] } = useSymbols();

  const [filterMode, setFilterMode] = useState<"all" | "filtered">("all");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [selectedSymbols, setSelectedSymbols] = useState<string[]>([]);
  const [symbolDropdownOpen, setSymbolDropdownOpen] = useState(false);
  const [symbolSearch, setSymbolSearch] = useState("");
  const symbolBtnRef = useRef<HTMLDivElement>(null);

  const used = diary?.used_this_week ?? 0;
  const max = diary?.max_per_week ?? 3;
  const remaining = max - used;
  const limitReached = remaining <= 0;

  const toggleSymbol = (s: string) => {
    setSelectedSymbols((prev) => prev.includes(s) ? prev.filter((x) => x !== s) : [...prev, s]);
  };

  const handleGenerate = () => {
    const params: { lang: string; account_id?: string; date_from?: string; date_to?: string; symbol?: string } = { lang };
    if (accountId) params.account_id = accountId;
    if (filterMode === "filtered") {
      if (dateFrom) params.date_from = dateFrom;
      if (dateTo) params.date_to = dateTo;
      if (selectedSymbols.length) params.symbol = selectedSymbols.join(",");
    }
    generate.mutate(params);
  };

  return (
    <div className="space-y-6 pt-4">
      <Card className="p-6">
        <div className="flex items-start mb-4">
          <div>
            <h3 className="text-lg font-semibold flex items-center gap-2">
              <BookOpen size={20} className="text-blue-400" />
              {t("analytics.aiDiaryTitle")}
            </h3>
            <p className="text-sm text-muted-foreground mt-1">{t("analytics.aiDiarySub")}</p>
            <div className="text-xs text-muted-foreground/70 mt-2 space-y-0.5">
              <p className="font-medium text-muted-foreground/90">{t("analytics.aiDiaryStepIntro")}</p>
              <p>{t("analytics.aiDiaryStep1")}</p>
              <p>{t("analytics.aiDiaryStep2")}</p>
              <p>{t("analytics.aiDiaryStep3")}</p>
              <p className="mt-1 italic">{t("analytics.aiDiaryTip")}</p>
            </div>
          </div>
        </div>

        {isLoading ? (
          <div className="text-center py-8 text-muted-foreground animate-pulse">Loading...</div>
        ) : (
          <>
            {diary?.insights && diary.insights.length > 0 && (() => {
              // Group lines: section headers, then point title + body pairs
              const lines = diary.insights.map((l) => l.replace(/\*\*/g, ""));
              const elements: React.ReactNode[] = [];
              let i = 0;
              while (i < lines.length) {
                const line = lines[i];
                const isSectionHeader = /^#{1,3}\s/.test(line) || /^(ПАТТЕРНЫ|СИЛЬНЫЕ|ПЛАН|BEHAVIORAL|STRENGTHS|ACTION)/i.test(line);
                if (isSectionHeader) {
                  const clean = line.replace(/^#{1,3}\s*/, "");
                  elements.push(<h4 key={i} className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mt-4 first:mt-0">{clean}</h4>);
                  i++;
                  continue;
                }
                // Check if this is a numbered point title (e.g. "1. Something")
                const isPointTitle = /^\d+\.\s/.test(line);
                if (isPointTitle && i + 1 < lines.length && !/^\d+\.\s/.test(lines[i + 1]) && !/^#{1,3}\s/.test(lines[i + 1]) && !/^(ПАТТЕРНЫ|СИЛЬНЫЕ|ПЛАН|BEHAVIORAL|STRENGTHS|ACTION)/i.test(lines[i + 1])) {
                  // Merge title + body
                  elements.push(
                    <div key={i} className="rounded-lg bg-blue-500/5 border border-blue-500/10 px-3 py-2.5">
                      <p className="text-sm font-medium mb-1">{line}</p>
                      <p className="text-sm text-muted-foreground leading-relaxed">{lines[i + 1]}</p>
                    </div>
                  );
                  i += 2;
                } else {
                  elements.push(
                    <div key={i} className="rounded-lg bg-blue-500/5 border border-blue-500/10 px-3 py-2.5">
                      <p className="text-sm leading-relaxed">{line}</p>
                    </div>
                  );
                  i++;
                }
              }
              return (
                <div className="space-y-2 mb-6">
                  {elements}
                  {diary.generated_at && (
                    <p className="text-xs text-muted-foreground text-right">
                      {t("analytics.aiGeneratedAt")}: {new Date(diary.generated_at).toLocaleString()}
                    </p>
                  )}
                </div>
              );
            })()}
            {diary?.insights && diary.insights.length > 0 && (
              <p className="text-[11px] text-muted-foreground/50 mt-2">{t("analytics.aiDisclaimer")}</p>
            )}

            {isDemo ? null : limitReached ? (
              <p className="text-sm text-muted-foreground text-center py-2">{t("analytics.aiLimitReached")}</p>
            ) : (
              <div className="space-y-4">
                <div className="flex gap-4 border-b border-border">
                  {([["all", t("analytics.aiAllTrades")], ["filtered", t("analytics.aiFilteredTrades")]] as const).map(([key, label]) => (
                    <button
                      key={key}
                      onClick={() => setFilterMode(key as "all" | "filtered")}
                      className={`pb-2 text-sm font-medium transition-colors border-b-2 -mb-px ${filterMode === key ? "border-primary text-foreground" : "border-transparent text-muted-foreground hover:text-foreground"}`}
                    >{label}</button>
                  ))}
                </div>

                {filterMode === "filtered" && (
                  <div className="flex flex-wrap gap-2 items-end">
                    <div className="flex-1 min-w-[120px]">
                      <label className="text-xs text-muted-foreground mb-1 block">{t("analytics.aiDateFrom")}</label>
                      <Input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="text-sm h-9" />
                    </div>
                    <div className="flex-1 min-w-[120px]">
                      <label className="text-xs text-muted-foreground mb-1 block">{t("analytics.aiDateTo")}</label>
                      <Input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="text-sm h-9" />
                    </div>
                    <div className="flex-1 min-w-[140px]" ref={symbolBtnRef}>
                      <label className="text-xs text-muted-foreground mb-1 block">{t("analytics.aiSymbol")}</label>
                      <button
                        onClick={() => setSymbolDropdownOpen((v) => !v)}
                        className="w-full h-9 rounded-md border border-input bg-background px-3 text-sm text-left flex items-center justify-between"
                      >
                        <span className={`truncate ${selectedSymbols.length ? "text-foreground" : "text-muted-foreground"}`}>
                          {selectedSymbols.length ? selectedSymbols.join(", ") : t("analytics.aiAllInstruments")}
                        </span>
                        <ChevronDown size={14} className="text-muted-foreground shrink-0" />
                      </button>
                      {symbolDropdownOpen && symbolBtnRef.current && (() => {
                        const rect = symbolBtnRef.current!.getBoundingClientRect();
                        const spaceBelow = window.innerHeight - rect.bottom - 8;
                        const spaceAbove = rect.top - 8;
                        const flipUp = spaceBelow < 240 && spaceAbove > spaceBelow;
                        const maxH = Math.max(160, Math.min(320, flipUp ? spaceAbove : spaceBelow));
                        const posStyle = flipUp
                          ? { bottom: window.innerHeight - rect.top + 4, left: rect.left, width: rect.width, maxHeight: maxH }
                          : { top: rect.bottom + 4, left: rect.left, width: rect.width, maxHeight: maxH };
                        return (
                          <>
                            <div className="fixed inset-0 z-[100]" onClick={() => { setSymbolDropdownOpen(false); setSymbolSearch(""); }} />
                            <div className="fixed rounded-lg border border-border bg-popover shadow-xl z-[101] flex flex-col" style={posStyle}>
                              <div className="p-1.5 border-b border-border shrink-0">
                                <input
                                  autoFocus
                                  value={symbolSearch}
                                  onChange={(e) => setSymbolSearch(e.target.value)}
                                  placeholder="Search..."
                                  className="w-full px-2.5 py-1.5 rounded-md bg-muted text-sm outline-none placeholder:text-muted-foreground"
                                />
                              </div>
                              <div className="overflow-y-auto p-1">
                                {symbols.filter((s) => s.toLowerCase().includes(symbolSearch.toLowerCase())).map((s) => (
                                  <button
                                    key={s}
                                    onClick={() => toggleSymbol(s)}
                                    className={`w-full text-left px-3 py-1.5 rounded-md text-sm flex items-center gap-2 transition-colors ${selectedSymbols.includes(s) ? "bg-primary/10 text-primary" : "text-foreground hover:bg-muted"}`}
                                  >
                                    <span className={`w-3.5 h-3.5 rounded border flex items-center justify-center shrink-0 ${selectedSymbols.includes(s) ? "bg-primary border-primary" : "border-muted-foreground/30"}`}>
                                      {selectedSymbols.includes(s) && <X size={10} className="text-primary-foreground" />}
                                    </span>
                                    {s}
                                  </button>
                                ))}
                              </div>
                            </div>
                          </>
                        );
                      })()}
                    </div>
                    {(dateFrom || dateTo || selectedSymbols.length > 0) && (
                      <button
                        onClick={() => { setDateFrom(""); setDateTo(""); setSelectedSymbols([]); }}
                        className="h-9 px-3 text-xs text-muted-foreground hover:text-foreground transition-colors"
                      >{t("analytics.aiClearFilter")}</button>
                    )}
                  </div>
                )}

                <Button
                  onClick={handleGenerate}
                  disabled={generate.isPending}
                  className="w-full gap-2"
                >
                  <BookOpen size={16} />
                  {generate.isPending ? t("analytics.aiDiaryGenerating") : t("analytics.aiDiaryGenerate")}
                </Button>
                {used > 0 && remaining > 0 && (
                  <p className="text-xs text-muted-foreground text-center">
                    {remaining === 1 ? t("analytics.aiRemaining1") : t("analytics.aiRemaining2")}
                  </p>
                )}
              </div>
            )}

            {generate.isError && (
              <p className="text-sm text-red-400 text-center mt-2">
                {(generate.error as any)?.response?.data?.detail || "Error"}
              </p>
            )}
          </>
        )}
      </Card>
    </div>
  );
}

function AIAnalysisTab({ accountId }: { accountId?: string }) {
  const t = useT();
  const lang = useLangStore((s) => s.lang);
  const { data: ai, isLoading } = useAIAnalysis();
  const generate = useGenerateAIAnalysis();
  const { user } = useAuthStore();
  const isDemo = user?.username?.startsWith("demo") ?? false;
  const { data: symbols = [] } = useSymbols();

  const [filterMode, setFilterMode] = useState<"all" | "filtered">("all");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [selectedSymbols, setSelectedSymbols] = useState<string[]>([]);
  const [symbolDropdownOpen, setSymbolDropdownOpen] = useState(false);
  const [symbolSearch, setSymbolSearch] = useState("");
  const symbolBtnRef = useRef<HTMLDivElement>(null);

  const used = ai?.used_this_week ?? 0;
  const max = ai?.max_per_week ?? 3;
  const remaining = max - used;
  const limitReached = remaining <= 0;

  const toggleSymbol = (s: string) => {
    setSelectedSymbols((prev) => prev.includes(s) ? prev.filter((x) => x !== s) : [...prev, s]);
  };

  const handleGenerate = () => {
    const params: { lang: string; account_id?: string; date_from?: string; date_to?: string; symbol?: string } = { lang };
    if (accountId) params.account_id = accountId;
    if (filterMode === "filtered") {
      if (dateFrom) params.date_from = dateFrom;
      if (dateTo) params.date_to = dateTo;
      if (selectedSymbols.length) params.symbol = selectedSymbols.join(",");
    }
    generate.mutate(params);
  };

  return (
    <div className="space-y-6 pt-4">
      <Card className="p-6">
        <div className="flex items-start mb-4">
          <div>
            <h3 className="text-lg font-semibold flex items-center gap-2">
              <Sparkles size={20} className="text-violet-400" />
              {t("analytics.aiTitle")}
            </h3>
            <p className="text-sm text-muted-foreground mt-1">{t("analytics.aiSub")}</p>
          </div>
        </div>

        {isLoading ? (
          <div className="text-center py-8 text-muted-foreground animate-pulse">Loading...</div>
        ) : (
          <>
            {ai?.insights && ai.insights.length > 0 && (
              <div className="space-y-3 mb-6">
                {ai.insights.map((insight, i) => (
                  <div key={i} className="flex gap-3 p-4 rounded-xl bg-violet-500/5 border border-violet-500/10">
                    <Sparkles size={16} className="text-violet-400 shrink-0 mt-0.5" />
                    <p className="text-sm leading-relaxed">{insight}</p>
                  </div>
                ))}
                {ai.generated_at && (
                  <p className="text-xs text-muted-foreground text-right">
                    {t("analytics.aiGeneratedAt")}: {new Date(ai.generated_at).toLocaleString()}
                  </p>
                )}
                <p className="text-[11px] text-muted-foreground/50 mt-2">{t("analytics.aiDisclaimer")}</p>
              </div>
            )}

            {isDemo ? null : limitReached ? (
              <p className="text-sm text-muted-foreground text-center py-2">{t("analytics.aiLimitReached")}</p>
            ) : (
              <div className="space-y-4">
                {/* Filter toggle */}
                <div className="flex gap-4 border-b border-border">
                  {([["all", t("analytics.aiAllTrades")], ["filtered", t("analytics.aiFilteredTrades")]] as const).map(([key, label]) => (
                    <button
                      key={key}
                      onClick={() => setFilterMode(key as "all" | "filtered")}
                      className={`pb-2 text-sm font-medium transition-colors border-b-2 -mb-px ${filterMode === key ? "border-primary text-foreground" : "border-transparent text-muted-foreground hover:text-foreground"}`}
                    >{label}</button>
                  ))}
                </div>

                {/* Filter controls */}
                {filterMode === "filtered" && (
                  <div className="flex flex-wrap gap-2 items-end">
                    <div className="flex-1 min-w-[120px]">
                      <label className="text-xs text-muted-foreground mb-1 block">{t("analytics.aiDateFrom")}</label>
                      <Input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="text-sm h-9" />
                    </div>
                    <div className="flex-1 min-w-[120px]">
                      <label className="text-xs text-muted-foreground mb-1 block">{t("analytics.aiDateTo")}</label>
                      <Input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="text-sm h-9" />
                    </div>
                    <div className="flex-1 min-w-[140px]" ref={symbolBtnRef}>
                      <label className="text-xs text-muted-foreground mb-1 block">{t("analytics.aiSymbol")}</label>
                      <button
                        onClick={() => setSymbolDropdownOpen((v) => !v)}
                        className="w-full h-9 rounded-md border border-input bg-background px-3 text-sm text-left flex items-center justify-between"
                      >
                        <span className={`truncate ${selectedSymbols.length ? "text-foreground" : "text-muted-foreground"}`}>
                          {selectedSymbols.length ? selectedSymbols.join(", ") : t("analytics.aiAllInstruments")}
                        </span>
                        <ChevronDown size={14} className="text-muted-foreground shrink-0" />
                      </button>
                      {symbolDropdownOpen && symbolBtnRef.current && (() => {
                        const rect = symbolBtnRef.current!.getBoundingClientRect();
                        const spaceBelow = window.innerHeight - rect.bottom - 8;
                        const spaceAbove = rect.top - 8;
                        const flipUp = spaceBelow < 240 && spaceAbove > spaceBelow;
                        const maxH = Math.max(160, Math.min(320, flipUp ? spaceAbove : spaceBelow));
                        const posStyle = flipUp
                          ? { bottom: window.innerHeight - rect.top + 4, left: rect.left, width: rect.width, maxHeight: maxH }
                          : { top: rect.bottom + 4, left: rect.left, width: rect.width, maxHeight: maxH };
                        return (
                          <>
                            <div className="fixed inset-0 z-[100]" onClick={() => { setSymbolDropdownOpen(false); setSymbolSearch(""); }} />
                            <div className="fixed rounded-lg border border-border bg-popover shadow-xl z-[101] flex flex-col" style={posStyle}>
                              <div className="p-1.5 border-b border-border shrink-0">
                                <input
                                  autoFocus
                                  value={symbolSearch}
                                  onChange={(e) => setSymbolSearch(e.target.value)}
                                  placeholder="Search..."
                                  className="w-full px-2.5 py-1.5 rounded-md bg-muted text-sm outline-none placeholder:text-muted-foreground"
                                />
                              </div>
                              <div className="overflow-y-auto p-1">
                                {symbols.filter((s) => s.toLowerCase().includes(symbolSearch.toLowerCase())).map((s) => (
                                  <button
                                    key={s}
                                    onClick={() => toggleSymbol(s)}
                                    className={`w-full text-left px-3 py-1.5 rounded-md text-sm flex items-center gap-2 transition-colors ${selectedSymbols.includes(s) ? "bg-primary/10 text-primary" : "text-foreground hover:bg-muted"}`}
                                  >
                                    <span className={`w-3.5 h-3.5 rounded border flex items-center justify-center shrink-0 ${selectedSymbols.includes(s) ? "bg-primary border-primary" : "border-muted-foreground/30"}`}>
                                      {selectedSymbols.includes(s) && <X size={10} className="text-primary-foreground" />}
                                    </span>
                                    {s}
                                  </button>
                                ))}
                              </div>
                            </div>
                          </>
                        );
                      })()}
                    </div>
                    {(dateFrom || dateTo || selectedSymbols.length > 0) && (
                      <button
                        onClick={() => { setDateFrom(""); setDateTo(""); setSelectedSymbols([]); }}
                        className="h-9 px-3 text-xs text-muted-foreground hover:text-foreground transition-colors"
                      >{t("analytics.aiClearFilter")}</button>
                    )}
                  </div>
                )}

                <Button
                  onClick={handleGenerate}
                  disabled={generate.isPending}
                  className="w-full gap-2"
                >
                  <Sparkles size={16} />
                  {generate.isPending ? t("analytics.aiGenerating") : t("analytics.aiGenerate")}
                </Button>
                {used > 0 && remaining > 0 && (
                  <p className="text-xs text-muted-foreground text-center">
                    {remaining === 1 ? t("analytics.aiRemaining1") : t("analytics.aiRemaining2")}
                  </p>
                )}
              </div>
            )}

            {generate.isError && (
              <p className="text-sm text-red-400 text-center mt-2">
                {(generate.error as any)?.response?.data?.detail || "Error"}
              </p>
            )}
          </>
        )}
      </Card>
    </div>
  );
}

// ── AI MENTOR TAB ─────────────────────────────────────────────────────────────
function AIMentorTab({ accountId }: { accountId?: string }) {
  const t = useT();
  const isDemo = useAuthStore((s) => s.user?.username === "demo" || s.user?.username === "demo_en");
  const { data: history = [] } = useAIMentorHistory();
  const { data: remaining } = useAIMentorRemaining();
  const { data: symbols = [] } = useSymbols();
  const askMutation = useAskMentor();
  const deleteMutation = useDeleteMentorMessage();
  const [question, setQuestion] = useState("");
  const [error, setError] = useState("");

  const [filterMode, setFilterMode] = useState<"all" | "filtered">("all");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [selectedSymbols, setSelectedSymbols] = useState<string[]>([]);
  const [symbolDropdownOpen, setSymbolDropdownOpen] = useState(false);
  const [symbolSearch, setSymbolSearch] = useState("");
  const symbolBtnRef = useRef<HTMLDivElement>(null);

  const toggleSymbol = (s: string) => {
    setSelectedSymbols((prev) => prev.includes(s) ? prev.filter((x) => x !== s) : [...prev, s]);
  };

  const wordCount = question.trim().split(/\s+/).filter(Boolean).length;
  const limitReached = (remaining?.remaining ?? 0) <= 0;

  function handleAsk() {
    if (!question.trim() || wordCount > 200 || limitReached) return;
    setError("");
    const params: { question: string; account_id?: string; date_from?: string; date_to?: string; symbol?: string } = {
      question: question.trim(),
    };
    if (accountId) params.account_id = accountId;
    if (filterMode === "filtered") {
      if (dateFrom) params.date_from = dateFrom;
      if (dateTo) params.date_to = dateTo;
      if (selectedSymbols.length) params.symbol = selectedSymbols.join(",");
    }
    askMutation.mutate(params, {
      onSuccess: () => setQuestion(""),
      onError: (err: unknown) => {
        const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
        setError(typeof msg === "string" ? msg : "Error");
      },
    });
  }

  return (
    <div className="space-y-6 max-w-3xl">
      {/* Header */}
      <div className="flex items-start gap-3">
        <div className="p-2 rounded-xl bg-emerald-500/10">
          <MessageCircle size={20} className="text-emerald-400" />
        </div>
        <div>
          <h3 className="font-semibold text-lg">{t("analytics.aiMentorTitle")}</h3>
          <p className="text-sm text-muted-foreground">{t("analytics.aiMentorSub")}</p>
        </div>
      </div>

      {/* Input */}
      {!isDemo && (
        <Card>
          <CardContent className="space-y-3">
            <textarea
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder={t("analytics.aiMentorPlaceholder")}
              rows={3}
              className="w-full bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-ring resize-none"
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); handleAsk(); } }}
            />

            {/* Filter toggle */}
            <div className="flex gap-4 border-b border-border">
              {([["all", t("analytics.aiAllTrades")], ["filtered", t("analytics.aiFilteredTrades")]] as const).map(([key, label]) => (
                <button
                  key={key}
                  onClick={() => setFilterMode(key as "all" | "filtered")}
                  className={`pb-2 text-sm font-medium transition-colors border-b-2 -mb-px ${filterMode === key ? "border-primary text-foreground" : "border-transparent text-muted-foreground hover:text-foreground"}`}
                >{label}</button>
              ))}
            </div>

            {/* Filter controls */}
            {filterMode === "filtered" && (
              <div className="flex flex-wrap gap-2 items-end">
                <div className="flex-1 min-w-[120px]">
                  <label className="text-xs text-muted-foreground mb-1 block">{t("analytics.aiDateFrom")}</label>
                  <Input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="text-sm h-9" />
                </div>
                <div className="flex-1 min-w-[120px]">
                  <label className="text-xs text-muted-foreground mb-1 block">{t("analytics.aiDateTo")}</label>
                  <Input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="text-sm h-9" />
                </div>
                <div className="flex-1 min-w-[140px]" ref={symbolBtnRef}>
                  <label className="text-xs text-muted-foreground mb-1 block">{t("analytics.aiSymbol")}</label>
                  <button
                    onClick={() => setSymbolDropdownOpen((v) => !v)}
                    className="w-full h-9 rounded-md border border-input bg-background px-3 text-sm text-left flex items-center justify-between"
                  >
                    <span className={`truncate ${selectedSymbols.length ? "text-foreground" : "text-muted-foreground"}`}>
                      {selectedSymbols.length ? selectedSymbols.join(", ") : t("analytics.aiAllInstruments")}
                    </span>
                    <ChevronDown size={14} className="text-muted-foreground shrink-0" />
                  </button>
                  {symbolDropdownOpen && symbolBtnRef.current && (() => {
                    const rect = symbolBtnRef.current!.getBoundingClientRect();
                    return (
                      <>
                        <div className="fixed inset-0 z-[100]" onClick={() => { setSymbolDropdownOpen(false); setSymbolSearch(""); }} />
                        <div className="fixed rounded-lg border border-border bg-popover shadow-xl z-[101] flex flex-col" style={{ top: rect.bottom + 4, left: rect.left, width: rect.width, maxHeight: "min(320px, 50vh)" }}>
                          <div className="p-1.5 border-b border-border shrink-0">
                            <input
                              autoFocus
                              value={symbolSearch}
                              onChange={(e) => setSymbolSearch(e.target.value)}
                              placeholder="Search..."
                              className="w-full px-2.5 py-1.5 rounded-md bg-muted text-sm outline-none placeholder:text-muted-foreground"
                            />
                          </div>
                          <div className="overflow-y-auto p-1">
                            {symbols.filter((s) => s.toLowerCase().includes(symbolSearch.toLowerCase())).map((s) => (
                              <button
                                key={s}
                                onClick={() => toggleSymbol(s)}
                                className={`w-full text-left px-3 py-1.5 rounded-md text-sm flex items-center gap-2 transition-colors ${selectedSymbols.includes(s) ? "bg-primary/10 text-primary" : "text-foreground hover:bg-muted"}`}
                              >
                                <span className={`w-3.5 h-3.5 rounded border flex items-center justify-center shrink-0 ${selectedSymbols.includes(s) ? "bg-primary border-primary" : "border-muted-foreground/30"}`}>
                                  {selectedSymbols.includes(s) && <X size={10} className="text-primary-foreground" />}
                                </span>
                                {s}
                              </button>
                            ))}
                          </div>
                        </div>
                      </>
                    );
                  })()}
                </div>
                {(dateFrom || dateTo || selectedSymbols.length > 0) && (
                  <button
                    onClick={() => { setDateFrom(""); setDateTo(""); setSelectedSymbols([]); }}
                    className="h-9 px-3 text-xs text-muted-foreground hover:text-foreground transition-colors"
                  >{t("analytics.aiClearFilter")}</button>
                )}
              </div>
            )}

            <div className="flex items-center justify-between">
              <div className="flex items-center gap-3">
                <Button
                  onClick={handleAsk}
                  disabled={!question.trim() || wordCount > 200 || limitReached || askMutation.isPending}
                  className="gap-1.5"
                >
                  <Send size={14} />
                  {askMutation.isPending ? t("analytics.aiMentorAsking") : t("analytics.aiMentorAsk")}
                </Button>
                {wordCount > 150 && (
                  <span className={`text-xs ${wordCount > 200 ? "text-destructive" : "text-muted-foreground"}`}>
                    {wordCount}/200
                  </span>
                )}
              </div>
              {remaining && (
                <span className="text-xs text-muted-foreground">
                  {t("analytics.aiMentorLimit").replace("{used}", String(remaining.used)).replace("{limit}", String(remaining.limit))}
                </span>
              )}
            </div>
            {error && <p className="text-sm text-destructive">{error}</p>}
          </CardContent>
        </Card>
      )}

      {/* History */}
      {history.length > 0 && (
        <div className="space-y-3">
          <h4 className="text-sm font-medium text-muted-foreground">{t("analytics.aiMentorHistory")}</h4>
          {history.map((msg) => (
            <Card key={msg.id}>
              <CardContent className="space-y-3">
                <div className="flex items-start gap-2">
                  <div className="w-5 h-5 rounded-full bg-primary/20 flex items-center justify-center flex-shrink-0 mt-0.5">
                    <span className="text-[10px] font-bold text-primary">?</span>
                  </div>
                  <p className="text-sm">{msg.question}</p>
                </div>
                <div className="flex items-start gap-2">
                  <div className="w-5 h-5 rounded-full bg-emerald-500/20 flex items-center justify-center flex-shrink-0 mt-0.5">
                    <MessageCircle size={10} className="text-emerald-400" />
                  </div>
                  <p className="text-sm text-muted-foreground whitespace-pre-line">{msg.answer}</p>
                </div>
                <div className="flex items-center justify-between">
                  <p className="text-[10px] text-muted-foreground/50">
                    {new Date(msg.created_at).toLocaleDateString()}
                  </p>
                  <button
                    type="button"
                    onClick={() => deleteMutation.mutate(msg.id)}
                    className="text-muted-foreground/30 hover:text-destructive transition-colors"
                  >
                    <X size={12} />
                  </button>
                </div>
              </CardContent>
            </Card>
          ))}
          <p className="text-[11px] text-muted-foreground/50 mt-2">{t("analytics.aiDisclaimer")}</p>
        </div>
      )}

      {history.length === 0 && !isDemo && (
        <p className="text-sm text-muted-foreground text-center py-8">{t("analytics.aiMentorEmpty")}</p>
      )}
    </div>
  );
}

export default function AnalyticsPage() {
  return (
    <PlanGate requiredPlan="pro">
      <AnalyticsPageContent />
    </PlanGate>
  );
}
