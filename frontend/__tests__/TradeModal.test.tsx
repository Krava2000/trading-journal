import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import TradeModal from "@/components/TradeModal";
import { Account } from "@/lib/types";

// Mock useT to return Russian translations
jest.mock("@/lib/useT", () => ({
  useT: () => {
    const { translations } = require("@/lib/i18n");
    return (key: string, params?: Record<string, string>) => {
      let val = translations.ru[key] || key;
      if (params) Object.entries(params).forEach(([k, v]) => { val = val.replace(`{${k}}`, v); });
      return val;
    };
  },
}));

// Mock api
jest.mock("@/lib/api", () => ({
  __esModule: true,
  default: {
    post: jest.fn().mockResolvedValue({ data: {} }),
    patch: jest.fn().mockResolvedValue({ data: {} }),
  },
}));

// Mock queries
jest.mock("@/lib/queries", () => ({
  useConfluences: () => ({ data: [
    { id: 1, name: "Fibo 61.8", description: null, color: "#F59E0B", created_at: "" },
    { id: 2, name: "Key Level", description: null, color: "#3B82F6", created_at: "" },
  ] }),
  useMySubscription: () => ({ data: { plan: "pro", status: "active" } }),
  useRules: () => ({ data: [] }),
  useRuleChecks: () => ({ data: [] }),
  useSaveRuleChecks: () => ({ mutateAsync: jest.fn() }),
  useCustomEmotions: () => ({ data: [] }),
  useCreateEmotion: () => ({ mutateAsync: jest.fn() }),
  useDeleteEmotion: () => ({ mutateAsync: jest.fn() }),
}));

const mockAccounts: Account[] = [
  {
    id: 1, name: "Test Account", broker: null, account_type: "real",
    currency: "USD", initial_balance: 10000, current_balance: null,
    is_active: true, prop_firm: null, max_drawdown: null, profit_target: null,
    created_at: "2026-01-01T00:00:00Z",
  },
];

function wrapper({ children }: { children: React.ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

describe("TradeModal", () => {
  it("renders 'Новая сделка' title for new trade", () => {
    render(
      <wrapper>
        <TradeModal trade={null} accounts={mockAccounts} onClose={jest.fn()} onSaved={jest.fn()} />
      </wrapper>
    );
    expect(screen.getByText("Новая сделка")).toBeInTheDocument();
  });

  it("renders 'Редактировать сделку' for existing trade", () => {
    const trade = {
      id: 1, account_id: 1, symbol: "EURUSD", direction: "buy" as const,
      status: "closed" as const, entry_price: 1.1, exit_price: 1.15,
      stop_loss: null, take_profit: null, lots: 0.1,
      profit_loss: 50, profit_loss_pips: null, commission: 0, swap: 0,
      open_time: "2026-01-01T10:00:00Z", close_time: "2026-01-01T12:00:00Z",
      notes: null, setup: null, emotion: null, mt5_ticket: null,
      session: null, created_at: "2026-01-01T00:00:00Z", tags: [], confluences: [],
    };
    render(
      <wrapper>
        <TradeModal trade={trade} accounts={mockAccounts} onClose={jest.fn()} onSaved={jest.fn()} />
      </wrapper>
    );
    expect(screen.getByText("Редактировать сделку")).toBeInTheDocument();
    expect(screen.getByText(/EURUSD/)).toBeInTheDocument();
  });

  it("shows available confluences in dropdown", () => {
    render(
      <wrapper>
        <TradeModal trade={null} accounts={mockAccounts} onClose={jest.fn()} onSaved={jest.fn()} />
      </wrapper>
    );
    fireEvent.click(screen.getByText("Выберите сетапы..."));
    expect(screen.getByText("Fibo 61.8")).toBeInTheDocument();
    expect(screen.getByText("Key Level")).toBeInTheDocument();
  });

  it("calls onClose when cancel clicked", () => {
    const onClose = jest.fn();
    render(
      <wrapper>
        <TradeModal trade={null} accounts={mockAccounts} onClose={onClose} onSaved={jest.fn()} />
      </wrapper>
    );
    fireEvent.click(screen.getByText("Отмена"));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
