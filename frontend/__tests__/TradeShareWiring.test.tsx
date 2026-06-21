import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { Account, Trade } from "@/lib/types";

jest.mock("@/lib/useT", () => ({
  useT: () => {
    const { translations } = jest.requireActual<typeof import("@/lib/i18n")>("@/lib/i18n");
    return (k: string, p?: Record<string, string>) => {
      let v = translations.ru[k] ?? k;
      if (p) Object.entries(p).forEach(([key, val]) => { v = v.replace(`{${key}}`, String(val)); });
      return v;
    };
  },
}));
jest.mock("@/lib/api", () => ({ __esModule: true, default: { post: jest.fn(), patch: jest.fn(), delete: jest.fn(), put: jest.fn() } }));
jest.mock("@/lib/queries", () => ({
  useConfluences: () => ({ data: undefined }),
  useRules: () => ({ data: undefined }),
  // Return undefined (not []) so rawRuleChecks stays stable across renders,
  // preventing the useMemo/useEffect infinite-loop seen with new [] each call.
  useRuleChecks: () => ({ data: undefined }),
  useSetupChecks: () => ({ data: undefined }),
  useMySubscription: () => ({ data: { plan: "pro", status: "active" } }),
  useCustomEmotions: () => ({ data: undefined }),
  useCreateEmotion: () => ({ mutateAsync: jest.fn() }),
  useDeleteEmotion: () => ({ mutateAsync: jest.fn() }),
}));
jest.mock("@/lib/simulator", () => ({ useReplayResolve: () => ({ data: undefined }) }));
jest.mock("@/components/ReplayModal", () => ({ __esModule: true, default: () => null }));
jest.mock("@/components/ShareCardModal", () => ({
  __esModule: true,
  default: ({ open }: { open: boolean }) => (open ? <div data-testid="share-modal-open" /> : null),
}));

import TradeModal from "@/components/TradeModal";

const accounts: Account[] = [{
  id: 1, name: "Test", broker: null, account_type: "real", currency: "USD",
  initial_balance: 10000, current_balance: null, is_active: true,
  prop_firm: null, max_drawdown: null, profit_target: null, timezone: "UTC",
  created_at: "2026-01-01T00:00:00Z",
} as Account];

const closedTrade: Trade = {
  id: 7, account_id: 1, account_timezone: "UTC", symbol: "XAUUSD",
  direction: "buy", status: "closed", entry_price: 1985.2, exit_price: 2001.3,
  stop_loss: 1979, take_profit: null, lots: 0.5, currency: "USD",
  profit_loss: 312.4, profit_loss_pips: null, commission: 0, swap: 0, net_pnl: 312.4,
  mfe: null, open_time: "2026-06-19T14:31:00Z", close_time: "2026-06-19T14:36:00Z",
  notes: null, setup: null, emotion: null, mt5_ticket: null, created_at: "",
  session: null, is_missed: false, missed_distance: null, missed_entry_zone: null,
  missed_outcome: null, tags: [], confluences: [], images: [],
};

function Wrapper({ children }: { children: React.ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

describe("TradeModal share wiring", () => {
  it("shows the Share button for an eligible closed trade and opens the modal", () => {
    render(<Wrapper><TradeModal trade={closedTrade} accounts={accounts} onClose={jest.fn()} onSaved={jest.fn()} /></Wrapper>);
    const btn = screen.getByText("Поделиться");
    expect(btn).toBeInTheDocument();
    fireEvent.click(btn);
    expect(screen.getByTestId("share-modal-open")).toBeInTheDocument();
  });

  it("hides the Share button for a new (null) trade", () => {
    render(<Wrapper><TradeModal trade={null} accounts={accounts} onClose={jest.fn()} onSaved={jest.fn()} /></Wrapper>);
    expect(screen.queryByText("Поделиться")).not.toBeInTheDocument();
  });
});
