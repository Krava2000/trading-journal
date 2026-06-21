import React from "react";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import type { Trade } from "@/lib/types";

jest.mock("html-to-image", () => ({
  toPng: jest.fn().mockResolvedValue("data:image/png;base64,AAAA"),
  toBlob: jest.fn().mockResolvedValue(new Blob(["x"], { type: "image/png" })),
}));
jest.mock("@/lib/useT", () => ({
  useT: () => {
    const { translations } = jest.requireActual<typeof import("@/lib/i18n")>("@/lib/i18n");
    return (k: string) => translations.ru[k] ?? k;
  },
}));
jest.mock("@/store/lang", () => ({ useLangStore: (sel: (s: { lang: string }) => unknown) => sel({ lang: "ru" }) }));
jest.mock("@/lib/useCurrency", () => ({
  useCurrency: () => ({
    format: (v: number) => `${v >= 0 ? "+" : "-"}$${Math.abs(v).toFixed(2)}`,
    symbol: "$", convert: (v: number) => v, formatNoSign: () => "", currency: "USD", rates: {},
  }),
}));

import ShareCardModal from "@/components/ShareCardModal";
import { toPng } from "html-to-image";

const trade: Trade = {
  id: 1, account_id: 1, account_timezone: "UTC", symbol: "XAUUSD",
  direction: "buy", status: "closed", entry_price: 1985.2, exit_price: 2001.3,
  stop_loss: 1979.0, take_profit: null, lots: 0.5, currency: "USD",
  profit_loss: 312.4, profit_loss_pips: null, commission: 0, swap: 0,
  net_pnl: 312.4, mfe: null, open_time: "2026-06-19T14:31:00Z",
  close_time: "2026-06-19T14:36:00Z", notes: null, setup: null, emotion: null,
  mt5_ticket: null, created_at: "", session: null, is_missed: false,
  missed_distance: null, missed_entry_zone: null, missed_outcome: null,
  tags: [], confluences: [], images: [],
};

beforeEach(() => window.localStorage.clear());

describe("ShareCardModal", () => {
  it("renders preview with symbol and dollar result", () => {
    render(<ShareCardModal trade={trade} open onClose={jest.fn()} />);
    expect(screen.getByText("XAUUSD")).toBeInTheDocument();
    expect(screen.getByText("+$312.40")).toBeInTheDocument();
    expect(screen.getByText("Вход")).toBeInTheDocument();
    expect(screen.queryByText("Вход *")).not.toBeInTheDocument();
  });

  it("gear opens the settings popover; toggling amount off hides the $", () => {
    render(<ShareCardModal trade={trade} open onClose={jest.fn()} />);
    fireEvent.click(screen.getByText("Настроить"));
    const amountRow = screen.getByText("Сумма ($)").closest("label") as HTMLElement;
    fireEvent.click(amountRow);
    expect(screen.queryByText("+$312.40")).not.toBeInTheDocument();
    expect(screen.getByText("+2.6R")).toBeInTheDocument();
  });

  it("download calls toPng", async () => {
    render(<ShareCardModal trade={trade} open onClose={jest.fn()} />);
    fireEvent.click(screen.getByText("Скачать PNG"));
    await waitFor(() => expect(toPng).toHaveBeenCalled());
  });
});
