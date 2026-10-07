import React from "react";
import { render, screen, fireEvent, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import TradeModal from "@/components/TradeModal";
import { Account, Confluence, Trade } from "@/lib/types";

// Mock useT to return Russian translations
jest.mock("@/lib/useT", () => ({
  useT: () => {
    const { translations } = jest.requireActual<typeof import("@/lib/i18n")>("@/lib/i18n");
    return (key: string, params?: Record<string, string>) => {
      let val = translations.ru[key] || key;
      if (params) Object.entries(params).forEach(([k, v]) => { val = val.replace(`{${k}}`, v); });
      return val;
    };
  },
}));

jest.mock("@/lib/api", () => ({
  __esModule: true,
  default: {
    get: jest.fn().mockResolvedValue({ data: {} }),
    post: jest.fn().mockResolvedValue({ data: {} }),
    patch: jest.fn().mockResolvedValue({ data: {} }),
    put: jest.fn().mockResolvedValue({ data: {} }),
    delete: jest.fn().mockResolvedValue({ data: {} }),
  },
}));

// Return `data: undefined` (not a fresh []) for the per-trade check hooks so
// their refs stay stable across renders — a new [] each call invalidates the
// useMemo/useEffect chain in TradeModal and triggers an infinite render loop.
jest.mock("@/lib/queries", () => ({
  useConfluences: () => ({ data: [
    { id: 1, name: "Fibo 61.8", description: null, color: "#F59E0B", created_at: "",
      check_items: [{ id: 11, name: "Retest of 61.8", order_index: 0 }, { id: 12, name: "Volume above average", order_index: 1 }] },
    { id: 2, name: "Key Level", description: null, color: "#3B82F6", created_at: "",
      check_items: [{ id: 21, name: "Clean break", order_index: 0 }] },
  ] }),
  useMySubscription: () => ({ data: { plan: "pro", status: "active" } }),
  useRules: () => ({ data: undefined }),
  useRuleChecks: () => ({ data: undefined }),
  useSetupChecks: () => ({ data: undefined }),
  useCustomEmotions: () => ({ data: undefined }),
  useCreateEmotion: () => ({ mutateAsync: jest.fn() }),
  useDeleteEmotion: () => ({ mutateAsync: jest.fn() }),
}));

jest.mock("@/lib/simulator", () => ({ useReplayResolve: () => ({ data: undefined }) }));
jest.mock("@/components/ReplayModal", () => ({ __esModule: true, default: () => null }));
jest.mock("@/components/ShareCardModal", () => ({ __esModule: true, default: () => null }));

const mockAccounts: Account[] = [{
  id: 1, name: "Test Account", broker: null, account_type: "real",
  currency: "USD", initial_balance: 10000, current_balance: null,
  is_active: true, prop_firm: null, max_drawdown: null, profit_target: null,
  timezone: "UTC", created_at: "2026-01-01T00:00:00Z",
} as Account];

const editTrade: Trade = {
  id: 1, account_id: 1, account_timezone: "UTC", symbol: "EURUSD",
  direction: "buy", status: "closed", entry_price: 1.1, exit_price: 1.15,
  stop_loss: null, take_profit: null, lots: 0.1, currency: "USD",
  profit_loss: 50, profit_loss_pips: null, commission: 0, swap: 0, net_pnl: 50,
  mfe: null, open_time: "2026-01-01T10:00:00Z", close_time: "2026-01-01T12:00:00Z",
  notes: null, setup: null, emotion: null, mt5_ticket: null, created_at: "2026-01-01T00:00:00Z",
  session: null, is_missed: false, missed_distance: null, missed_entry_zone: null,
  missed_outcome: null, tags: [], confluences: [], images: [],
};

function Wrapper({ children }: { children: React.ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

describe("TradeModal", () => {
  it("renders 'Новая сделка' title for new trade", () => {
    render(
      <Wrapper>
        <TradeModal trade={null} accounts={mockAccounts} onClose={jest.fn()} onSaved={jest.fn()} />
      </Wrapper>
    );
    expect(screen.getByText("Новая сделка")).toBeInTheDocument();
  });

  it("renders 'Редактировать сделку' for existing trade", () => {
    render(
      <Wrapper>
        <TradeModal trade={editTrade} accounts={mockAccounts} onClose={jest.fn()} onSaved={jest.fn()} />
      </Wrapper>
    );
    expect(screen.getByText("Редактировать сделку")).toBeInTheDocument();
    expect(screen.getByDisplayValue("EURUSD")).toBeInTheDocument();
  });

  it("shows available confluences in dropdown", () => {
    render(
      <Wrapper>
        <TradeModal trade={null} accounts={mockAccounts} onClose={jest.fn()} onSaved={jest.fn()} />
      </Wrapper>
    );
    fireEvent.click(screen.getByText("Выберите сетапы..."));
    expect(screen.getByText("Fibo 61.8")).toBeInTheDocument();
    expect(screen.getByText("Key Level")).toBeInTheDocument();
  });

  it("shows one setup-checklist column per selected setup", () => {
    const setups = [
      { id: 1, name: "Fibo 61.8", description: null, color: "#F59E0B", created_at: "", check_items: [] },
      { id: 2, name: "Key Level", description: null, color: "#3B82F6", created_at: "", check_items: [] },
    ] as Confluence[];
    render(
      <Wrapper>
        <TradeModal trade={{ ...editTrade, confluences: setups }} accounts={mockAccounts} onClose={jest.fn()} onSaved={jest.fn()} />
      </Wrapper>
    );
    const fibo = screen.getByRole("group", { name: "Fibo 61.8" });
    const level = screen.getByRole("group", { name: "Key Level" });
    expect(within(fibo).getAllByRole("button").map((b) => b.textContent))
      .toEqual(["Retest of 61.8", "Volume above average"]);
    expect(within(level).getAllByRole("button").map((b) => b.textContent)).toEqual(["Clean break"]);
  });

  it("calls onClose when cancel clicked", () => {
    const onClose = jest.fn();
    render(
      <Wrapper>
        <TradeModal trade={null} accounts={mockAccounts} onClose={onClose} onSaved={jest.fn()} />
      </Wrapper>
    );
    fireEvent.click(screen.getByText("Отмена"));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
