import { useQuery, useMutation, useQueryClient, keepPreviousData } from "@tanstack/react-query";
import api from "./api";
import { useMentorStore } from "@/store/mentor";
import { useAuthStore } from "@/store/auth";
import { Trade, Account, Analytics, Confluence, CheckItem, DailyNote, Rule, RuleCheck, AdminStats, PaginatedAdminUsers, AdminFeatureRequest, SubscriptionOut, TicketListItem, Ticket, AdminTicketListItem, AdminTicketDetail } from "./types";

export interface PaginatedTrades {
  items: Trade[];
  total: number;
  page: number;
  pages: number;
  pnl_filter_excluded_count: number;
}

/** Prefix all cache keys with student_id so mentor↔own data never mix. */
function _sid(): string { return String(useMentorStore.getState().viewingStudentId ?? "me"); }

/** Sort the tokens of an account-id CSV so callers building the same logical
 *  selection in different orders ("1,2" vs "2,1") share one cache entry. */
function _sortAccountCsv(csv: string | undefined): string | undefined {
  if (!csv || !csv.includes(",")) return csv;
  return csv.split(",").map((s) => s.trim()).filter(Boolean).sort().join(",");
}

/** Display currency money is requested in — the logged-in user's (also while a
 *  mentor views a student). Sent as `currency` and appended LAST to the
 *  analytics/trades keys, so switching it in Settings refetches while
 *  positional key checks (isTradesQueryForAccount) keep working. */
function useDisplayCurrency(): string {
  return useAuthStore((s) => s.user?.base_currency) || "USD";
}

// ── Ключи кеша ────────────────────────────────────────────────────────────────
export const KEYS = {
  trades: (...args: unknown[]) => ["trades", _sid(), ...args],
  analytics: (accountId?: string, symbol?: string, fromDate?: string, toDate?: string, breakevenThreshold?: number, minPnl?: number, maxPnl?: number, currency?: string) => ["analytics", _sid(), accountId, symbol, fromDate, toDate, breakevenThreshold ?? 0, minPnl ?? null, maxPnl ?? null, currency ?? null],
  accounts: () => ["accounts", _sid()],
  confluences: () => ["confluences", _sid()],
  journal: (month?: string) => ["journal", _sid(), month],
  journalTags: () => ["journal-tags", _sid()],
  rules: () => ["rules", _sid()],
  ruleChecks: (tradeId: number) => ["rule-checks", _sid(), tradeId],
  ruleChecksBulk: () => ["rule-checks-bulk", _sid()],
  aiAnalysis: () => ["ai-analysis", _sid()],
  aiAnalysisHistory: (type: "stats" | "diary") => ["ai-analysis-history", _sid(), type],
  aiDiary: () => ["ai-diary", _sid()],
  aiMentor: () => ["ai-mentor", _sid()],
  aiMentorRemaining: () => ["ai-mentor-remaining", _sid()],
  subscription: () => ["subscription", _sid()],
  economicEvents: (p: { from: string; to: string; currencies?: string; impact?: string }) =>
    ["economicEvents", p.from, p.to, p.currencies ?? "", p.impact ?? ""] as const,
};

// ── Accounts ──────────────────────────────────────────────────────────────────
export function useAccounts() {
  return useQuery({
    queryKey: KEYS.accounts(),
    queryFn: () => api.get<Account[]>("/accounts/").then((r) => r.data),
    staleTime: 1000 * 60 * 5, // 5 мин — счета меняются редко
  });
}

// ── Trades ────────────────────────────────────────────────────────────────────
export interface AIAnalysisResult {
  id: number | null;
  insights: string[] | null;
  generated_at: string | null;
  used_this_week: number;
  max_per_week: number;
}

export function useAIAnalysis() {
  return useQuery({
    queryKey: KEYS.aiAnalysis(),
    queryFn: () => api.get<AIAnalysisResult>("/ai-analysis/").then((r) => r.data),
    staleTime: 1000 * 60 * 5,
  });
}

export function useGenerateAIAnalysis() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (params: { lang: string; account_id?: string; account_ids?: string; date_from?: string; date_to?: string; symbol?: string; include_missed?: boolean }) => {
      const p = new URLSearchParams({ lang: params.lang });
      if (params.account_ids) p.set("account_ids", params.account_ids);
      else if (params.account_id) p.set("account_id", params.account_id);
      if (params.date_from) p.set("date_from", params.date_from);
      if (params.date_to) p.set("date_to", params.date_to);
      if (params.symbol) p.set("symbol", params.symbol);
      // Always send the boolean explicitly so behavior doesn't drift if the
      // backend default ever changes. Default mirrors the AIFilter hook.
      p.set("include_missed", String(params.include_missed ?? true));
      return api.post<AIAnalysisResult>(`/ai-analysis/generate?${p}`).then((r) => r.data);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: KEYS.aiAnalysis() });
      qc.invalidateQueries({ queryKey: KEYS.aiAnalysisHistory("stats") });
    },
  });
}

export interface AIAnalysisHistoryEntry {
  id: number;
  generated_at: string;
  insights: string[];
}

export function useAIAnalysisHistory(type: "stats" | "diary") {
  return useQuery({
    queryKey: KEYS.aiAnalysisHistory(type),
    queryFn: () => api.get<AIAnalysisHistoryEntry[]>(`/ai-analysis/history?type=${type}`).then((r) => r.data),
    staleTime: 1000 * 60 * 5,
  });
}

export function useAIDiary() {
  return useQuery({
    queryKey: KEYS.aiDiary(),
    queryFn: () => api.get<AIAnalysisResult>("/ai-analysis/diary").then((r) => r.data),
    staleTime: 1000 * 60 * 5,
  });
}

export function useGenerateAIDiary() {
  const qc = useQueryClient();
  return useMutation({
    // include_missed is accepted but intentionally ignored: the diary endpoint
    // only analyzes free-text notes/journal entries — missed-trade outcomes
    // aren't part of that signal. Accepting the param keeps the call sites
    // uniform with the shared AIFilter buildParams() shape.
    mutationFn: (params: { lang: string; account_id?: string; account_ids?: string; date_from?: string; date_to?: string; symbol?: string; include_missed?: boolean }) => {
      const p = new URLSearchParams({ lang: params.lang });
      if (params.account_ids) p.set("account_ids", params.account_ids);
      else if (params.account_id) p.set("account_id", params.account_id);
      if (params.date_from) p.set("date_from", params.date_from);
      if (params.date_to) p.set("date_to", params.date_to);
      if (params.symbol) p.set("symbol", params.symbol);
      return api.post<AIAnalysisResult>(`/ai-analysis/diary/generate?${p}`).then((r) => r.data);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: KEYS.aiDiary() });
      qc.invalidateQueries({ queryKey: KEYS.aiAnalysisHistory("diary") });
    },
  });
}

// ── AI Mentor ────────────────────────────────────────────────────────────────
export function useAIMentorHistory() {
  return useQuery({
    queryKey: KEYS.aiMentor(),
    queryFn: () => api.get<import("./types").MentorMessage[]>("/ai-mentor/history").then((r) => r.data),
    staleTime: 1000 * 60 * 5,
  });
}

export function useAIMentorRemaining() {
  return useQuery({
    queryKey: KEYS.aiMentorRemaining(),
    queryFn: () => api.get<{ used: number; remaining: number; limit: number }>("/ai-mentor/remaining").then((r) => r.data),
    staleTime: 1000 * 60 * 2,
  });
}

export function useAskMentor() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (params: { question: string; account_id?: string; account_ids?: string; date_from?: string; date_to?: string; symbol?: string; include_missed?: boolean }) =>
      api.post<import("./types").MentorMessage>("/ai-mentor/ask", {
        question: params.question,
        ...(params.account_ids ? { account_ids: params.account_ids } : params.account_id ? { account_id: Number(params.account_id) } : {}),
        ...(params.date_from ? { date_from: params.date_from } : {}),
        ...(params.date_to ? { date_to: params.date_to } : {}),
        ...(params.symbol ? { symbol: params.symbol } : {}),
        // Always send explicitly — see useGenerateAIAnalysis for rationale.
        include_missed: params.include_missed ?? true,
      }).then((r) => r.data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: KEYS.aiMentor() });
      qc.invalidateQueries({ queryKey: KEYS.aiMentorRemaining() });
    },
  });
}

export function useDeleteMentorMessage() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.delete(`/ai-mentor/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEYS.aiMentor() }),
  });
}

export function useSymbols(accountId?: number | string) {
  const norm = typeof accountId === "string" ? _sortAccountCsv(accountId) : accountId;
  return useQuery({
    queryKey: ["symbols", norm ?? "all"],
    queryFn: () => api.get<string[]>(`/trades/symbols${norm ? `?account_id=${norm}` : ""}`).then((r) => r.data),
    staleTime: 1000 * 60 * 2,
  });
}

export type UseTradesOptions = {
  accountId?: string;
  symbol?: string;
  page?: number;
  pageSize?: number;
  sortBy?: string;
  sortDir?: string;
  status?: string;
  includeCancelled?: boolean;
  fromDate?: string;
  toDate?: string;
  breakevenThreshold?: number;
  minPnl?: number;
  maxPnl?: number;
};

export function useTrades({
  accountId,
  symbol,
  page = 1,
  pageSize = 15,
  sortBy = "open_time",
  sortDir = "desc",
  status,
  includeCancelled = false,
  fromDate,
  toDate,
  breakevenThreshold,
  minPnl,
  maxPnl,
}: UseTradesOptions = {}) {
  accountId = _sortAccountCsv(accountId);
  const currency = useDisplayCurrency();
  const params = new URLSearchParams();
  if (accountId) params.set("account_id", accountId);
  if (symbol) params.set("symbol", symbol);
  if (status) params.set("status", status);
  if (includeCancelled) params.set("include_cancelled", "true");
  if (fromDate) params.set("from_date", fromDate);
  if (toDate) params.set("to_date", toDate);
  if (breakevenThreshold && breakevenThreshold > 0) params.set("breakeven_threshold", String(breakevenThreshold));
  if (minPnl !== undefined) params.set("min_pnl", String(minPnl));
  if (maxPnl !== undefined) params.set("max_pnl", String(maxPnl));
  params.set("page", String(page));
  params.set("page_size", String(pageSize));
  params.set("sort_by", sortBy);
  params.set("sort_dir", sortDir);
  params.set("currency", currency);

  return useQuery({
    queryKey: KEYS.trades(accountId, symbol, page, pageSize, sortBy, sortDir, status, includeCancelled, fromDate, toDate, breakevenThreshold ?? 0, minPnl ?? null, maxPnl ?? null, currency),
    queryFn: () => api.get<PaginatedTrades>(`/trades/?${params}`).then((r) => r.data),
    staleTime: 1000 * 60, // 60 сек — синк обновляет через WS инвалидацию
    // Keep the previous page/sort/filter visible while the next loads, instead
    // of flashing an empty table on every pagination/sort/month change.
    placeholderData: keepPreviousData,
  });
}

/** Predicate for `setQueriesData` / `invalidateQueries` matching every cached
 * `useTrades` query for one account. Centralizes the trades query-key shape
 * (`["trades", sid, accountId, ...]` — see `KEYS.trades`) so callers don't
 * hardcode array indices that would silently break if the key is reshaped. */
export function isTradesQueryForAccount(
  queryKey: readonly unknown[],
  accountId: string | number,
): boolean {
  return queryKey[0] === "trades" && queryKey[2] === String(accountId);
}

/** All missed trades for the user (or current account/date filter), in one
 *  shot — used by the combo-analysis section of the analytics Promahi tab,
 *  which filters/breaks-down on the client.
 *  page_size=5000 is intentional: missed trades are a small subset of cancelled
 *  even for active traders. If a user ever crosses that, switch to server-side
 *  filtering instead of bumping the page_size. */
export function useMissedTrades(accountId?: string, fromDate?: string, toDate?: string) {
  const params = new URLSearchParams();
  if (accountId) params.set("account_id", accountId);
  if (fromDate) params.set("from_date", fromDate);
  if (toDate) params.set("to_date", toDate);
  params.set("is_missed", "true");
  params.set("include_cancelled", "true");
  params.set("page", "1");
  params.set("page_size", "5000");
  params.set("sort_by", "open_time");
  params.set("sort_dir", "desc");

  return useQuery({
    queryKey: ["missed-trades", _sid(), accountId, fromDate, toDate],
    queryFn: () => api.get<PaginatedTrades>(`/trades/?${params}`).then((r) => r.data.items),
    staleTime: 1000 * 60,
  });
}

// ── Analytics ─────────────────────────────────────────────────────────────────
export function useAnalytics(accountId?: string, symbol?: string, fromDate?: string, toDate?: string, breakevenThreshold?: number, minPnl?: number, maxPnl?: number) {
  accountId = _sortAccountCsv(accountId);
  const params = new URLSearchParams();
  if (accountId) params.set("account_id", accountId);
  if (symbol) params.set("symbol", symbol);
  if (fromDate) params.set("from_date", fromDate);
  if (toDate) params.set("to_date", toDate);
  if (breakevenThreshold && breakevenThreshold > 0) params.set("breakeven_threshold", String(breakevenThreshold));
  if (minPnl !== undefined) params.set("min_pnl", String(minPnl));
  if (maxPnl !== undefined) params.set("max_pnl", String(maxPnl));
  const currency = useDisplayCurrency();
  params.set("currency", currency);
  const qs = params.toString();
  return useQuery({
    queryKey: KEYS.analytics(accountId, symbol, fromDate, toDate, breakevenThreshold, minPnl, maxPnl, currency),
    queryFn: () => api.get<Analytics>(`/trades/analytics${qs ? `?${qs}` : ""}`).then((r) => r.data),
    staleTime: 1000 * 60 * 5, // аналитика свежа 5 минут
    // Keep prior charts visible while a month/filter change refetches, instead
    // of collapsing every chart to empty for the round-trip.
    placeholderData: keepPreviousData,
  });
}

// ── Confluences ───────────────────────────────────────────────────────────────
export function useConfluences() {
  return useQuery({
    queryKey: KEYS.confluences(),
    queryFn: () => api.get<Confluence[]>("/confluences/").then((r) => r.data),
    staleTime: 1000 * 60 * 10, // 10 мин — конфлюэнсы меняются очень редко
  });
}

export function useCreateConfluence() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: { name: string; description?: string; color: string }) =>
      api.post<Confluence>("/confluences/", data).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEYS.confluences() }),
  });
}

export function useUpdateConfluence() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: number; data: Partial<{ name: string; description: string; color: string }> }) =>
      api.patch<Confluence>(`/confluences/${id}`, data).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEYS.confluences() }),
  });
}

export function useDeleteConfluence() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.delete(`/confluences/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEYS.confluences() }),
  });
}

// ── Confluence check items ───────────────────────────────────────────────────
export function useAddCheckItem() {
  const qc = useQueryClient();
  return useMutation({
    // No order_index: the server appends after the last item.
    mutationFn: ({ confluenceId, name }: { confluenceId: number; name: string }) =>
      api.post<CheckItem>(`/confluences/${confluenceId}/checks`, { name }).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEYS.confluences() }),
  });
}

export function useDeleteCheckItem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (itemId: number) => api.delete(`/confluences/checks/${itemId}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEYS.confluences() }),
  });
}

export function useUpdateCheckItem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ itemId, name }: { itemId: number; name: string }) =>
      api.patch<CheckItem>(`/confluences/checks/${itemId}`, { name }).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEYS.confluences() }),
  });
}

export function useReorderCheckItems() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ confluenceId, itemIds }: { confluenceId: number; itemIds: number[] }) =>
      api.put<CheckItem[]>(`/confluences/${confluenceId}/checks/order`, { item_ids: itemIds }).then((r) => r.data),
    // Optimistic: the arrows move the item at once; rolled back on error.
    onMutate: async ({ confluenceId, itemIds }) => {
      await qc.cancelQueries({ queryKey: KEYS.confluences() });
      const prev = qc.getQueryData<Confluence[]>(KEYS.confluences());
      qc.setQueryData<Confluence[]>(KEYS.confluences(), (old) =>
        old?.map((c) => {
          if (c.id !== confluenceId) return c;
          const byId = new Map(c.check_items.map((i) => [i.id, i]));
          const check_items = itemIds.flatMap((id, idx) => {
            const item = byId.get(id);
            return item ? [{ ...item, order_index: idx }] : [];
          });
          return { ...c, check_items };
        }),
      );
      return { prev };
    },
    onError: (_err, _vars, ctx) => {
      if (ctx?.prev) qc.setQueryData(KEYS.confluences(), ctx.prev);
    },
    onSettled: () => qc.invalidateQueries({ queryKey: KEYS.confluences() }),
  });
}

// ── Trade setup checks ───────────────────────────────────────────────────────
export function useSetupChecks(tradeId: number) {
  return useQuery({
    queryKey: ["setup-checks", _sid(), tradeId],
    queryFn: () => api.get<import("./types").SetupCheckBulk[]>(`/confluences/setup-checks/${tradeId}`).then((r) => r.data),
    enabled: tradeId > 0,
    staleTime: 1000 * 60 * 5,
  });
}

export function useSaveSetupChecks(tradeId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (checks: { check_item_id: number; followed: boolean }[]) =>
      api.put(`/confluences/setup-checks/${tradeId}`, checks).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["setup-checks", _sid(), tradeId] }),
  });
}

// ── Mutations ─────────────────────────────────────────────────────────────────
// ── Journal ───────────────────────────────────────────────────────────────────
export function useJournal(month?: string) {
  const params = month ? `?month=${month}` : "";
  return useQuery({
    queryKey: KEYS.journal(month),
    queryFn: () => api.get<DailyNote[]>(`/journal/${params}`).then((r) => r.data),
    staleTime: 1000 * 60 * 2,
  });
}

export function useLatestJournalDate() {
  return useQuery({
    queryKey: ["journal", "latest-date"],
    queryFn: () => api.get<{ date: string | null }>("/journal/latest-date").then((r) => r.data.date),
    staleTime: 1000 * 60 * 5,
  });
}

export function useJournalTags() {
  return useQuery({
    queryKey: KEYS.journalTags(),
    queryFn: () => api.get<string[]>("/journal/tags").then((r) => r.data),
    staleTime: 1000 * 60 * 2,
  });
}

export function useUpsertNote() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ date, content, mood }: { date: string; content: string; mood?: number }) =>
      api.put<DailyNote>(`/journal/${date}`, { date, content, mood }).then((r) => r.data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["journal"] });
      qc.invalidateQueries({ queryKey: KEYS.journalTags() });
    },
  });
}

export function useSearchJournal(query: string) {
  return useQuery({
    queryKey: ["journal-search", _sid(), query],
    queryFn: () => api.get<import("./types").JournalSearchResult[]>(
      `/journal/search?q=${encodeURIComponent(query)}`
    ).then((r) => r.data),
    enabled: query.length >= 1,
    staleTime: 1000 * 60 * 1,
  });
}

// ── Journal Templates ─────────────────────────────────────────────────────────
type JournalTemplate = { id: number; name: string; content: string };

export function useJournalTemplates() {
  return useQuery({
    queryKey: ["journal-templates"],
    queryFn: () => api.get<JournalTemplate[]>("/journal/templates/list").then((r) => r.data),
    staleTime: 1000 * 60 * 10,
  });
}

export function useCreateTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: { name: string; content: string }) =>
      api.post<JournalTemplate>("/journal/templates", data).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["journal-templates"] }),
  });
}

export function useUpdateTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...data }: { id: number; name: string; content: string }) =>
      api.put<JournalTemplate>(`/journal/templates/${id}`, data).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["journal-templates"] }),
  });
}

export function useDeleteTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.delete(`/journal/templates/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["journal-templates"] }),
  });
}

// ── Custom Emotions ──────────────────────────────────────────────────────────
type CustomEmotion = { id: number; name: string };

export function useCustomEmotions() {
  return useQuery({
    queryKey: ["custom-emotions"],
    queryFn: () => api.get<CustomEmotion[]>("/emotions/").then((r) => r.data),
    staleTime: 1000 * 60 * 10,
  });
}

export function useCreateEmotion() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (name: string) =>
      api.post<CustomEmotion>("/emotions/", { name }).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["custom-emotions"] }),
  });
}

export function useDeleteEmotion() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.delete(`/emotions/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["custom-emotions"] }),
  });
}

// ── Rules ─────────────────────────────────────────────────────────────────────
export function useRules() {
  return useQuery({
    queryKey: KEYS.rules(),
    queryFn: () => api.get<Rule[]>("/rules/").then((r) => r.data),
    staleTime: 1000 * 60 * 10, // 10 мин — правила меняются редко
  });
}

export function useCreateRule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: { name: string; description?: string; color: string; order_index?: number }) =>
      api.post<Rule>("/rules/", data).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEYS.rules() }),
  });
}

export function useUpdateRule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: number; data: Partial<{ name: string; description: string; color: string; order_index: number }> }) =>
      api.patch<Rule>(`/rules/${id}`, data).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEYS.rules() }),
  });
}

export function useDeleteRule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.delete(`/rules/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEYS.rules() }),
  });
}

export function useRuleChecks(tradeId: number) {
  return useQuery({
    queryKey: KEYS.ruleChecks(tradeId),
    queryFn: () => api.get<RuleCheck[]>(`/rules/checks/${tradeId}`).then((r) => r.data),
    enabled: tradeId > 0,
    staleTime: 1000 * 60 * 5,
  });
}

export function useAllRuleChecks() {
  return useQuery({
    queryKey: KEYS.ruleChecksBulk(),
    queryFn: () => api.get<import("./types").RuleCheckBulk[]>("/rules/all-checks").then((r) => r.data),
    staleTime: 1000 * 60 * 5,
  });
}

export function useSaveRuleChecks(tradeId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (checks: { rule_id: number; followed: boolean }[]) =>
      api.put<RuleCheck[]>(`/rules/checks/${tradeId}`, checks).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEYS.ruleChecks(tradeId) }),
  });
}


export function useDeleteTrade() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.delete(`/trades/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["trades"] });
      qc.invalidateQueries({ queryKey: ["analytics"] });
      // Account balance on manual/backtest accounts is derived from the sum
      // of trades' P&L + commission + swap (see _recompute_manual_balance).
      // Invalidating ``accounts`` makes the balance shown in headers/cards
      // reflect the deletion immediately.
      qc.invalidateQueries({ queryKey: ["accounts"] });
    },
  });
}

export function useSaveTrade() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id?: number; data: Record<string, unknown> }) =>
      id ? api.patch(`/trades/${id}`, data) : api.post("/trades/", data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["trades"] });
      qc.invalidateQueries({ queryKey: ["analytics"] });
    },
  });
}

// ── Admin ────────────────────────────────────────────────────────────────────
export function useAdminStats() {
  return useQuery({
    queryKey: ["admin", "stats"],
    queryFn: () => api.get<AdminStats>("/admin/stats").then((r) => r.data),
    staleTime: 1000 * 60,
  });
}

export function useDemoLoginsToday() {
  return useQuery({
    queryKey: ["admin", "demo-logins-today"],
    queryFn: () => api.get<{ count: number }>("/admin/stats/demo-logins-today").then((r) => r.data),
    // Refresh every minute so the admin sees the number grow in near-real-time
    // without thrashing the endpoint.
    refetchInterval: 60 * 1000,
    staleTime: 30 * 1000,
  });
}

export function useAdminStorage() {
  return useQuery({
    queryKey: ["admin", "storage"],
    queryFn: () => api.get("/admin/storage").then((r) => r.data),
    staleTime: 1000 * 60 * 5,
  });
}

// ── Admin: trade copier ──────────────────────────────────────────────────────
/** Full node record — GET/POST/PUT `/admin/copier/nodes` (CopierNodeOut).
 *  Includes connection fields (`terminal_path`, `has_password`, ...) that the
 *  lighter `/tree` endpoint deliberately omits. */
export interface CopierNode {
  id: number; parent_id: number | null; name: string;
  terminal_path: string; login: number; server: string;
  risk_pct: number; deviation_points: number; enabled: boolean;
  auto_close_orphans: boolean; margin_mode: string | null; has_password: boolean;
}
/** Lightweight tree row — GET `/admin/copier/tree` (CopierTreeNodeOut). NOT a
 *  superset of CopierNode: no terminal_path/deviation_points/auto_close_orphans/
 *  has_password. Use `useCopierNodes()` when those are needed (e.g. edit prefill). */
export interface CopierTreeNode {
  id: number; parent_id: number | null; name: string;
  login: number; server: string; enabled: boolean;
  risk_pct: number; margin_mode: string | null;
}
export interface CopierNodeInput {
  name: string; terminal_path: string; login: number; server: string;
  password?: string | null; parent_id?: number | null;
  risk_pct?: number; deviation_points?: number; auto_close_orphans?: boolean;
}
export interface CopierNodeUpdateInput {
  name?: string; terminal_path?: string; login?: number; server?: string;
  password?: string | null; parent_id?: number | null;
  risk_pct?: number; deviation_points?: number; enabled?: boolean;
  auto_close_orphans?: boolean;
}
/** Live position/pending snapshot a node publishes in its heartbeat detail
 *  (admin "Positions" view). `type` is the raw MT5 enum: positions 0 buy /
 *  1 sell; pendings 2..7 (limit/stop/stop-limit). */
export interface CopierLivePosition {
  ticket: number; symbol: string; type: number; volume: number;
  price_open: number; price_current: number | null; sl: number; tp: number;
  profit: number | null;
}
export interface CopierLivePending {
  ticket: number; symbol: string; type: number; volume: number;
  price: number; sl: number; tp: number;
  /** Limit price of a stop-limit (types 6/7), 0 otherwise. Absent from a
   *  daemon older than the manual-orders release. */
  stoplimit?: number;
}
/** Best-effort shape of a heartbeat's `detail` blob. The daemon writes different
 *  keys per component (node vs supervisor) — treat fields as optional/unknown
 *  and read defensively; the canonical type in CopierStatusData is `unknown`.
 *  positions/pendings: null = terminal unreadable right now (NOT flat). */
export interface CopierComponentDetail {
  connected?: boolean; is_root?: boolean; enabled?: boolean; wedged?: boolean;
  equity?: number | null; error?: string; children?: Record<string, boolean>;
  positions?: CopierLivePosition[] | null;
  pendings?: CopierLivePending[] | null;
}
export interface CopierStatusData {
  armed: boolean;
  daemon_alive: boolean;
  components: { component: string; state: string; detail: unknown; last_beat: string; stale: boolean }[];
  nodes: { id: number; name: string; parent_id: number | null; enabled: boolean;
           risk_pct: number; margin_mode: string | null; open_copies: number }[];
  orphans: { id: number; node_id: number; parent_ticket: number; node_ticket: number | null; symbol: string | null }[];
  missed: { id: number; node_id: number; parent_ticket: number; symbol: string | null;
            parent_volume: number | null; created_at: string | null }[];
  unmapped_symbols: string[];
}
export interface CopierLogItem {
  id: number; event: string; parent_ticket: number | null; node_id: number | null;
  symbol: string | null; action: string | null; retcode: number | null;
  error: string | null; latency_ms: number | null; clamped: boolean; created_at: string;
}
export interface CopierSymbolMapRow {
  id: number; node_id: number; parent_symbol: string; local_symbol: string; source: string;
  normalize_price: boolean;
  /** Mirror-semantics entry shift: X>0 = easier fill (buys +X, sells −X). */
  entry_offset: number;
}

/** Tree structure for rendering (id/parent_id/name/login/server/enabled/risk_pct/
 *  margin_mode only — no secrets, no terminal_path). Polled so the tree reflects
 *  daemon-driven state (e.g. margin_mode auto-detected on connect). */
export function useCopierTree() {
  return useQuery({
    queryKey: ["copier", "tree"],
    queryFn: () => api.get<CopierTreeNode[]>("/admin/copier/tree").then((r) => r.data),
    refetchInterval: 5000,
  });
}

/** Full node list, incl. terminal_path/deviation_points/auto_close_orphans/
 *  has_password — used to prefill the edit form (the /tree payload can't). */
export function useCopierNodes() {
  return useQuery({
    queryKey: ["copier", "nodes"],
    queryFn: () => api.get<CopierNode[]>("/admin/copier/nodes").then((r) => r.data),
    refetchInterval: 5000,
  });
}

export function useCopierStatus() {
  return useQuery({
    queryKey: ["copier", "status"],
    queryFn: () => api.get<CopierStatusData>("/admin/copier/status").then((r) => r.data),
    refetchInterval: 3000,
  });
}

/** Just the global arm flag (GET /admin/copier/control) — cheaper than
 *  useCopierStatus() when a caller only needs `armed`. The tree page itself
 *  reads `armed` off useCopierStatus() since it already polls that. */
export function useCopierControl() {
  return useQuery({
    queryKey: ["copier", "control"],
    queryFn: () => api.get<{ armed: boolean }>("/admin/copier/control").then((r) => r.data),
  });
}

export function useCopierArm() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (armed: boolean) => api.post("/admin/copier/arm", { armed }).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["copier"] }),
  });
}

export function useCreateCopierNode() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: CopierNodeInput) =>
      api.post<CopierNode>("/admin/copier/nodes", data).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["copier"] }),
  });
}

export function useUpdateCopierNode() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: number; data: CopierNodeUpdateInput }) =>
      api.put<CopierNode>(`/admin/copier/nodes/${id}`, data).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["copier"] }),
  });
}

export function useDeleteCopierNode() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.delete(`/admin/copier/nodes/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["copier"] }),
  });
}

export function useCopierSymbolMap() {
  return useQuery({
    queryKey: ["copier", "symbol-map"],
    queryFn: () => api.get<CopierSymbolMapRow[]>("/admin/copier/symbol-map").then((r) => r.data),
  });
}

export function useUpsertCopierSymbolMap() {
  const qc = useQueryClient();
  return useMutation({
    // All row fields REQUIRED by design: the upsert endpoint resets omitted
    // fields to schema defaults, so a call site that forgets one silently
    // wipes it — make that a compile error instead.
    mutationFn: (m: { node_id: number; parent_symbol: string; local_symbol: string;
                      normalize_price: boolean; entry_offset: number }) =>
      api.post("/admin/copier/symbol-map", m).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["copier"] }),
  });
}

export function useDeleteCopierSymbolMap() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.delete(`/admin/copier/symbol-map/${id}`).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["copier"] }),
  });
}

/** Page size the log endpoint is queried with; the page's Next-button
 *  condition must use the same constant or pagination drifts. */
export const COPIER_LOG_PAGE_SIZE = 50;

export function useCopierLog(page: number, errorsOnly: boolean, nodeId?: number) {
  return useQuery({
    queryKey: ["copier", "log", page, errorsOnly, nodeId ?? null],
    queryFn: () => api.get<{ total: number; page: number; items: CopierLogItem[] }>(
      `/admin/copier/log?page=${page}&errors_only=${errorsOnly}&page_size=${COPIER_LOG_PAGE_SIZE}`
      + (nodeId != null ? `&node_id=${nodeId}` : "")).then((r) => r.data),
    refetchInterval: 5000,
  });
}

export type AdminUsersSort = "created_at" | "last_activity_at" | "active_days" | "source";
export type SortDir = "asc" | "desc";

export function useAdminUsers(
  page = 1,
  search = "",
  pageSize = 20,
  sort: AdminUsersSort = "created_at",
  sortDir: SortDir = "desc",
) {
  return useQuery({
    queryKey: ["admin", "users", page, search, pageSize, sort, sortDir],
    queryFn: () => {
      const params = new URLSearchParams();
      params.set("page", String(page));
      params.set("page_size", String(pageSize));
      if (search) params.set("search", search);
      params.set("sort", sort);
      params.set("sort_dir", sortDir);
      return api.get<PaginatedAdminUsers>(`/admin/users?${params}`).then((r) => r.data);
    },
    staleTime: 1000 * 30,
  });
}

export function useMySubscription() {
  return useQuery({
    // Namespaced by student_id like every other query — without _sid() a
    // mentor/admin viewing a user would cache the viewed user's plan under the
    // same key as their own, mixing the two. (See _sid note above.)
    queryKey: KEYS.subscription(),
    queryFn: () => api.get<SubscriptionOut>("/subscription/").then((r) => r.data),
    staleTime: 1000 * 60 * 5,
  });
}

export function useAdminFeatureRequests() {
  return useQuery({
    queryKey: ["admin", "feature-requests"],
    queryFn: () => api.get<AdminFeatureRequest[]>("/admin/feature-requests").then((r) => r.data),
    staleTime: 1000 * 60,
  });
}

// ── Billing ──────────────────────────────────────────────────────────────────
export interface Invoice {
  id: string;
  number: string | null;
  status: string;
  amount: number;
  currency: string;
  created: string;
  period_start: string | null;
  period_end: string | null;
  pdf_url: string | null;
  hosted_url: string | null;
}

export function useInvoices() {
  return useQuery({
    queryKey: ["billing", "invoices"],
    queryFn: () => api.get<Invoice[]>("/billing/invoices").then((r) => r.data),
    staleTime: 1000 * 60 * 5,
  });
}

export function useCreateCheckout() {
  return useMutation({
    mutationFn: (plan: string) =>
      api.post<{ url: string }>("/billing/checkout", { plan }).then((r) => r.data),
  });
}

export function useCreatePortal() {
  return useMutation({
    mutationFn: () =>
      api.post<{ url: string }>("/billing/portal").then((r) => r.data),
  });
}

// ── Tickets ──────────────────────────────────────────────────────────────────
export function useMyTickets(category = "") {
  const params = category ? `?category=${category}` : "";
  return useQuery({
    queryKey: ["tickets", category],
    queryFn: () => api.get<TicketListItem[]>(`/tickets/${params}`).then((r) => r.data),
    staleTime: 1000 * 30,
  });
}

export function useUnreadTicketCount(category = "") {
  const params = category ? `?category=${category}` : "";
  return useQuery({
    queryKey: ["tickets", "unread-count", category],
    queryFn: () => api.get<{ count: number }>(`/tickets/unread-count${params}`).then((r) => r.data.count),
    staleTime: 1000 * 60,
  });
}

export function useTicket(id: number) {
  const qc = useQueryClient();
  return useQuery({
    queryKey: ["tickets", id],
    queryFn: () => api.get<Ticket>(`/tickets/${id}`).then((r) => {
      // Opening ticket marks it as read on backend: refresh the lists and the
      // unread count, but NOT this query. Invalidating itself mid-fetch cancels
      // the in-flight request and refetches forever, so a just-sent message
      // never shows up.
      qc.invalidateQueries({ predicate: (q) => q.queryKey[0] === "tickets" && q.queryKey[1] !== id });
      return r.data;
    }),
    enabled: id > 0,
    staleTime: 1000 * 15,
  });
}

export function useCreateTicket() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: { subject: string; message: string; category?: string }) =>
      api.post<Ticket>("/tickets/", data).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["tickets"] }),
  });
}

export function useSendTicketMessage() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ ticketId, body }: { ticketId: number; body: string }) =>
      api.post<Ticket>(`/tickets/${ticketId}/messages`, { body }).then((r) => r.data),
    onSuccess: (_data, vars) => {
      qc.invalidateQueries({ queryKey: ["tickets", vars.ticketId] });
      qc.invalidateQueries({ queryKey: ["tickets"] });
      qc.invalidateQueries({ queryKey: ["tickets", "unread-count"] });
    },
  });
}

export function useDeleteTicketUser() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (ticketId: number) => api.delete(`/tickets/${ticketId}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["tickets"] });
      qc.invalidateQueries({ queryKey: ["tickets", "unread-count"] });
    },
  });
}

// ── Admin Tickets ────────────────────────────────────────────────────────────
export function useAdminTickets(status = "", category = "") {
  const p = new URLSearchParams();
  if (status) p.set("status", status);
  if (category) p.set("category", category);
  const qs = p.toString();
  return useQuery({
    queryKey: ["admin", "tickets", status, category],
    queryFn: () => api.get<AdminTicketListItem[]>(`/admin/tickets${qs ? `?${qs}` : ""}`).then((r) => r.data),
    staleTime: 1000 * 30,
  });
}

export interface AdminUnreadTickets {
  support: number;
  feature: number;
  total: number;
}

// Tickets with a user message no admin has opened yet. Live via the "tickets"
// WebSocket push (useRealtimeSync); the interval covers a dropped socket.
export function useAdminUnreadTicketCount(enabled = true) {
  return useQuery({
    queryKey: ["admin", "tickets", "unread-count"],
    queryFn: () => api.get<AdminUnreadTickets>("/admin/tickets/unread-count").then((r) => r.data),
    enabled,
    staleTime: 1000 * 30,
    refetchInterval: 1000 * 60,
  });
}

export function useAdminTicketDetail(id: number) {
  const qc = useQueryClient();
  return useQuery({
    queryKey: ["admin", "tickets", id],
    queryFn: () => api.get<AdminTicketDetail>(`/admin/tickets/${id}`).then((r) => {
      // Opening marks the ticket read on the backend: refresh the lists and the
      // unread badge, but not this detail query itself (that would refetch forever).
      qc.invalidateQueries({
        predicate: (q) => q.queryKey[0] === "admin" && q.queryKey[1] === "tickets" && q.queryKey[2] !== id,
      });
      return r.data;
    }),
    enabled: id > 0,
    staleTime: 1000 * 15,
  });
}

export function useAdminReplyTicket() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ ticketId, body }: { ticketId: number; body: string }) =>
      api.post(`/admin/tickets/${ticketId}/reply`, { body }).then((r) => r.data),
    onSuccess: (_data, vars) => {
      qc.invalidateQueries({ queryKey: ["admin", "tickets", vars.ticketId] });
      qc.invalidateQueries({ queryKey: ["admin", "tickets"] });
    },
  });
}

export function useAdminUpdateTicketStatus() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ ticketId, status }: { ticketId: number; status: string }) =>
      api.patch(`/admin/tickets/${ticketId}/status`, { status }).then((r) => r.data),
    onSuccess: (_data, vars) => {
      qc.invalidateQueries({ queryKey: ["admin", "tickets", vars.ticketId] });
      qc.invalidateQueries({ queryKey: ["admin", "tickets"] });
    },
  });
}

// ─── Crypto payments ──────────────────────────────────────────────────────

export function useSubmitCryptoPayment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ tx_hash, period }: { tx_hash: string; period: string }) =>
      api.post("/crypto/submit", { tx_hash, period }).then((r) => r.data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["crypto", "my-payments"] }); },
  });
}

export function useAdminPendingCrypto() {
  return useQuery({
    queryKey: ["admin", "crypto", "pending"],
    queryFn: () => api.get("/crypto/admin/pending").then((r) => r.data as { id: number; user_id: number; username: string; email: string; amount: number; currency: string; network: string; tx_hash: string; plan: string; plan_duration_days: number; duration_label: string; created_at: string }[]),
  });
}

export function useAdminConfirmCrypto() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (paymentId: number) => api.post(`/crypto/admin/${paymentId}/confirm`).then((r) => r.data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["admin", "crypto"] }); },
  });
}

export function useAdminRejectCrypto() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ paymentId, note }: { paymentId: number; note: string }) =>
      api.post(`/crypto/admin/${paymentId}/reject`, { note }).then((r) => r.data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["admin", "crypto"] }); },
  });
}

// ── Partner program ─────────────────────────────────────────────────────────
import type {
  PartnerStats, PaginatedReferrals, PaginatedCommissions,
  PartnerPayout, AdminPartnerPayout, PayoutMethod, PayoutStatus,
} from "./types";

export function usePartnerStats() {
  return useQuery({
    queryKey: ["partner", "stats"],
    queryFn: () => api.get<PartnerStats>("/partner/me").then((r) => r.data),
    staleTime: 30_000,
  });
}

export function usePartnerReferrals(offset = 0, limit = 50) {
  return useQuery({
    queryKey: ["partner", "referrals", offset, limit],
    queryFn: () => api.get<PaginatedReferrals>(`/partner/referrals?offset=${offset}&limit=${limit}`).then((r) => r.data),
  });
}

export function usePartnerCommissions(status?: string, offset = 0, limit = 50) {
  return useQuery({
    queryKey: ["partner", "commissions", status ?? "all", offset, limit],
    queryFn: () => {
      const params = new URLSearchParams({ offset: String(offset), limit: String(limit) });
      if (status) params.set("status", status);
      return api.get<PaginatedCommissions>(`/partner/commissions?${params.toString()}`).then((r) => r.data);
    },
  });
}

export function usePartnerPayouts() {
  return useQuery({
    queryKey: ["partner", "payouts"],
    queryFn: () => api.get<PartnerPayout[]>("/partner/payouts").then((r) => r.data),
  });
}

export function useRequestPayout() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { amount: number; method: PayoutMethod; payout_details: string }) =>
      api.post<PartnerPayout>("/partner/payouts", body).then((r) => r.data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["partner"] });
    },
  });
}

// Admin
export function useAdminPayouts(status?: PayoutStatus | "") {
  return useQuery({
    queryKey: ["admin", "payouts", status || "all"],
    queryFn: () => api.get<AdminPartnerPayout[]>(`/admin/payouts${status ? `?status=${status}` : ""}`).then((r) => r.data),
  });
}

export function useUpdateAdminPayout() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ payoutId, status, admin_note }: { payoutId: number; status: "paid" | "rejected"; admin_note?: string }) =>
      api.patch(`/admin/payouts/${payoutId}`, { status, admin_note }).then((r) => r.data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "payouts"] });
    },
  });
}

// ── Economic Calendar ────────────────────────────────────────────────────────
export interface EconomicEventsParams {
  from: string;          // ISO
  to: string;            // ISO
  currencies?: string;   // CSV, e.g. "USD,EUR"
  impact?: string;       // CSV, e.g. "high,medium"
}

export function useEconomicEvents(params: EconomicEventsParams, initialData?: import("./types").EconomicEvent[]) {
  // An EMPTY seed ([]) means the SSR fetch returned nothing or failed — e.g. the
  // public /calendar page's server-side fetch loops back through the CDN to reach
  // the API and that hop can fail on prod. Treat an empty seed as "no seed" so the
  // client still fetches; otherwise `initialData` + `staleTime` would mark the
  // query fresh and the page would stay permanently blank. A non-empty seed is
  // kept (SSR/SEO first paint) and suppresses the immediate client refetch.
  const seed = initialData && initialData.length ? initialData : undefined;
  return useQuery({
    queryKey: KEYS.economicEvents(params),
    queryFn: () => {
      const p = new URLSearchParams({ from: params.from, to: params.to });
      if (params.currencies) p.set("currencies", params.currencies);
      if (params.impact) p.set("impact", params.impact);
      return api.get<import("./types").EconomicEvent[]>(`/economic-calendar/events?${p}`).then((r) => r.data);
    },
    staleTime: 1000 * 60 * 5,
    initialData: seed,
  });
}
