"use client";
import { useRef, useState } from "react";
import { ChevronDown, X } from "lucide-react";
import { Input } from "@/components/ui/input";
import { useT } from "@/lib/useT";

// Shared filter state + UI for the three AI tabs (AIAnalysisTab, AIDiaryTab,
// AIMentorTab). Each tab used to maintain its own copy of the same state and
// dropdown markup — ~100 lines of pixel-identical duplication. Now they share
// `useAIFilter()` for state and `<AIFilterPanel />` for the UI.

export interface AIFilter {
  filterMode: "all" | "filtered";
  setFilterMode: (m: "all" | "filtered") => void;
  dateFrom: string;
  setDateFrom: (s: string) => void;
  dateTo: string;
  setDateTo: (s: string) => void;
  selectedSymbols: string[];
  setSelectedSymbols: (s: string[]) => void;
  /** Seeded from the page-level AccountMultiSelect; no in-panel setter. */
  selectedAccountIds: number[];
  /** When true, the AI prompt receives a counterfactual `missed` block (cancelled
   *  limit orders the trader tagged as missed). Orthogonal to filterMode — applies
   *  in both "all" and "filtered" scopes. Default true. */
  includeMissed: boolean;
  setIncludeMissed: (v: boolean) => void;
  /** Returns the API-shape filter params (date_from / date_to / symbol /
   *  account_ids / include_missed). `include_missed` is always sent so the backend
   *  default doesn't drift from UI intent. */
  buildParams: () => { date_from?: string; date_to?: string; symbol?: string; account_ids?: string; include_missed: boolean };
}

/** The account scope is owned by the page-level AccountMultiSelect, not by
 *  the AI panel — we just receive the current selection on every render so
 *  AI generation always reflects what the rest of the page is showing. */
export interface UseAIFilterOpts {
  accountIds?: number[];
}

export function useAIFilter(opts?: UseAIFilterOpts): AIFilter {
  const accountIds = opts?.accountIds ?? [];
  const [filterMode, setFilterMode] = useState<"all" | "filtered">("all");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [selectedSymbols, setSelectedSymbols] = useState<string[]>([]);
  const [includeMissed, setIncludeMissed] = useState<boolean>(true);

  const buildParams = () => {
    const p: { date_from?: string; date_to?: string; symbol?: string; account_ids?: string; include_missed: boolean } = {
      include_missed: includeMissed,
    };
    // Account scope is always honored — it's the page-level view scope, not
    // an AI-panel refinement. Without this, "Все сделки" mode silently falls
    // back to the backend's "all real accounts" default and a user whose
    // global picker has only backtest accounts gets zero trades.
    if (accountIds.length) p.account_ids = accountIds.join(",");
    if (filterMode === "filtered") {
      if (dateFrom) p.date_from = dateFrom;
      if (dateTo) p.date_to = dateTo;
      if (selectedSymbols.length) p.symbol = selectedSymbols.join(",");
    }
    return p;
  };

  return {
    filterMode, setFilterMode,
    dateFrom, setDateFrom,
    dateTo, setDateTo,
    selectedSymbols, setSelectedSymbols,
    selectedAccountIds: accountIds,
    includeMissed, setIncludeMissed,
    buildParams,
  };
}

export function AIFilterPanel({
  filter,
  symbols,
  // Diary AI ignores the missed block (see useGenerateAIDiary). Hiding the
  // checkbox there avoids the UX dishonesty of a toggle that does nothing.
  showIncludeMissed = true,
}: {
  filter: AIFilter;
  symbols: string[];
  showIncludeMissed?: boolean;
}) {
  const t = useT();
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const [search, setSearch] = useState("");
  // Anchor position is measured in the click handler (refs must not be read
  // during render) and kept for the lifetime of the popover.
  const [posStyle, setPosStyle] = useState<React.CSSProperties | null>(null);
  const btnRef = useRef<HTMLDivElement>(null);

  const toggleDropdown = () => {
    if (!dropdownOpen && btnRef.current) {
      const rect = btnRef.current.getBoundingClientRect();
      const spaceBelow = window.innerHeight - rect.bottom - 8;
      const spaceAbove = rect.top - 8;
      const flipUp = spaceBelow < 240 && spaceAbove > spaceBelow;
      const maxH = Math.max(160, Math.min(320, flipUp ? spaceAbove : spaceBelow));
      setPosStyle(
        flipUp
          ? { bottom: window.innerHeight - rect.top + 4, left: rect.left, width: rect.width, maxHeight: maxH }
          : { top: rect.bottom + 4, left: rect.left, width: rect.width, maxHeight: maxH }
      );
    }
    setDropdownOpen((v) => !v);
  };

  const toggleSymbol = (s: string) => {
    filter.setSelectedSymbols(
      filter.selectedSymbols.includes(s)
        ? filter.selectedSymbols.filter((x) => x !== s)
        : [...filter.selectedSymbols, s]
    );
  };

  return (
    <div className="space-y-4">
      <div className="flex gap-4 border-b border-border">
        {([["all", t("analytics.aiAllTrades")], ["filtered", t("analytics.aiFilteredTrades")]] as const).map(([key, label]) => (
          <button
            key={key}
            onClick={() => filter.setFilterMode(key as "all" | "filtered")}
            className={`pb-2 text-sm font-medium transition-colors border-b-2 -mb-px ${filter.filterMode === key ? "border-primary text-foreground" : "border-transparent text-muted-foreground hover:text-foreground"}`}
          >{label}</button>
        ))}
      </div>

      {filter.filterMode === "filtered" && (
        <div className="flex flex-wrap gap-2 items-end">
          <div className="flex-none w-full sm:flex-1 sm:w-auto sm:min-w-[120px]">
            <label className="text-xs text-muted-foreground mb-1 block">{t("analytics.aiDateFrom")}</label>
            <Input type="date" value={filter.dateFrom} onChange={(e) => filter.setDateFrom(e.target.value)} className="text-sm h-9" />
          </div>
          <div className="flex-none w-full sm:flex-1 sm:w-auto sm:min-w-[120px]">
            <label className="text-xs text-muted-foreground mb-1 block">{t("analytics.aiDateTo")}</label>
            <Input type="date" value={filter.dateTo} onChange={(e) => filter.setDateTo(e.target.value)} className="text-sm h-9" />
          </div>
          <div className="flex-none w-full sm:flex-1 sm:w-auto sm:min-w-[140px]" ref={btnRef}>
            <label className="text-xs text-muted-foreground mb-1 block">{t("analytics.aiSymbol")}</label>
            <button
              onClick={toggleDropdown}
              className="w-full h-9 rounded-md border border-input bg-background px-3 text-sm text-left flex items-center justify-between"
            >
              <span className={`truncate ${filter.selectedSymbols.length ? "text-foreground" : "text-muted-foreground"}`}>
                {filter.selectedSymbols.length ? filter.selectedSymbols.join(", ") : t("analytics.aiAllInstruments")}
              </span>
              <ChevronDown size={14} className="text-muted-foreground shrink-0" />
            </button>
            {dropdownOpen && posStyle && (
                <>
                  <div className="fixed inset-0 z-[100]" onClick={() => { setDropdownOpen(false); setSearch(""); }} />
                  <div className="fixed rounded-lg border border-border bg-popover shadow-xl z-[101] flex flex-col" style={posStyle}>
                    <div className="p-1.5 border-b border-border shrink-0">
                      <input
                        autoFocus
                        value={search}
                        onChange={(e) => setSearch(e.target.value)}
                        placeholder="Search..."
                        className="w-full px-2.5 py-1.5 rounded-md bg-muted text-sm outline-none placeholder:text-muted-foreground"
                      />
                    </div>
                    <div className="overflow-y-auto p-1">
                      {symbols.filter((s) => s.toLowerCase().includes(search.toLowerCase())).map((s) => (
                        <button
                          key={s}
                          onClick={() => toggleSymbol(s)}
                          className={`w-full text-left px-3 py-1.5 rounded-md text-sm flex items-center gap-2 transition-colors ${filter.selectedSymbols.includes(s) ? "bg-primary/10 text-primary" : "text-foreground hover:bg-muted"}`}
                        >
                          <span className={`w-3.5 h-3.5 rounded border flex items-center justify-center shrink-0 ${filter.selectedSymbols.includes(s) ? "bg-primary border-primary" : "border-muted-foreground/30"}`}>
                            {filter.selectedSymbols.includes(s) && <X size={10} className="text-primary-foreground" />}
                          </span>
                          {s}
                        </button>
                      ))}
                    </div>
                  </div>
                </>
            )}
          </div>
          {(filter.dateFrom || filter.dateTo || filter.selectedSymbols.length > 0) && (
            <button
              onClick={() => { filter.setDateFrom(""); filter.setDateTo(""); filter.setSelectedSymbols([]); }}
              className="h-9 px-3 text-xs text-muted-foreground hover:text-foreground transition-colors"
            >{t("analytics.aiClearFilter")}</button>
          )}
        </div>
      )}

      {showIncludeMissed && (
        <label className="inline-flex items-center gap-2 text-sm cursor-pointer select-none" title={t("analytics.aiIncludeMissedHint")}>
          <input
            type="checkbox"
            checked={filter.includeMissed}
            onChange={(e) => filter.setIncludeMissed(e.target.checked)}
            className="h-4 w-4 rounded border-input accent-primary"
          />
          <span className="text-foreground">{t("analytics.aiIncludeMissed")}</span>
        </label>
      )}
    </div>
  );
}
