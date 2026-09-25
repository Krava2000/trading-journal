import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

jest.mock("@/lib/api", () => ({ __esModule: true, default: { get: jest.fn(), post: jest.fn() } }));
jest.mock("@/app/admin/copier/orderActions", () => ({
  ...jest.requireActual("@/app/admin/copier/orderActions"),
  runOrderAction: jest.fn(),
}));

import { runOrderAction } from "@/app/admin/copier/orderActions";
import { PositionsPanel } from "@/app/admin/copier/PositionsPanel";

const run = runOrderAction as jest.Mock;

function comp(overrides: Record<string, unknown> = {}) {
  return {
    component: "node_2", state: "ok", last_beat: "2026-09-25T10:00:00Z", stale: false,
    detail: {
      positions: [{ ticket: 700, symbol: "XAUUSD", type: 0, volume: 1, price_open: 2400,
                    price_current: 2405, sl: 2390, tp: 0, profit: 50 }],
      pendings: [{ ticket: 900, symbol: "XAUUSD", type: 6, volume: 0.5, price: 2410,
                   sl: 0, tp: 2450, stoplimit: 2408 }],
    },
    ...overrides,
  };
}

function renderPanel(props: Partial<React.ComponentProps<typeof PositionsPanel>> = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <PositionsPanel comp={comp()} nodeId={2} nodeName="FN-1" isRoot={false} childCount={0}
                      {...props} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  run.mockReset();
  run.mockResolvedValue({ ok: true, text: "done" });
  window.confirm = jest.fn(() => true);
});

it("offers actions on a sub-account and shows a stop-limit's limit price", () => {
  renderPanel();
  for (const name of ["SL/TP", "Close", "Edit", "Delete"]) {
    expect(screen.getByRole("button", { name })).toBeEnabled();
  }
  expect(screen.getByText(/→/)).toBeInTheDocument();
});

it("keeps the master view-only", () => {
  renderPanel({ isRoot: true });
  expect(screen.getByText(/Master account — view only/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Close" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
});

it("disables actions while the daemon is down", () => {
  renderPanel({ comp: comp({ stale: true }) });
  expect(screen.getByText(/order actions unavailable/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Delete" })).toBeDisabled();
});

it("edits a stop-limit pending from prefilled levels", async () => {
  renderPanel();
  fireEvent.click(screen.getByRole("button", { name: "Edit" }));
  expect(screen.getByLabelText("Stop")).toHaveValue(2410);
  expect(screen.getByLabelText("Limit")).toHaveValue(2408);
  expect(screen.getByLabelText("SL")).toHaveValue(null);          // 0 = none -> empty
  fireEvent.change(screen.getByLabelText("Stop"), { target: { value: "2411.5" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await screen.findByText("#900: done");
  // only the changed field: untouched ones keep the live (possibly newer) value
  expect(run).toHaveBeenCalledWith(2, { action: "pending_modify", ticket: 900, price: 2411.5 });
});

it("reports an untouched editor instead of sending it", () => {
  renderPanel();
  fireEvent.click(screen.getByRole("button", { name: "SL/TP" }));
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(screen.getByText("#700: Nothing changed")).toBeInTheDocument();
  expect(run).not.toHaveBeenCalled();
});

it("partially closes after a confirm that mentions the sub-accounts", async () => {
  renderPanel({ childCount: 3 });
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(screen.getByLabelText("Lots")).toHaveValue(1);
  fireEvent.change(screen.getByLabelText("Lots"), { target: { value: "0.257" } });
  fireEvent.click(screen.getByRole("button", { name: "Close at market" }));
  await screen.findByText("#700: done");
  const text = (window.confirm as jest.Mock).mock.calls[0][0] as string;
  // the typed volume, not a 2-decimal rounding of it (0.257 must not read 0.26)
  expect(text).toMatch(/^Close 0[.,]257 of 1 lots XAUUSD buy #700 on "FN-1" at market\?/);
  expect(text).toMatch(/rounded down to the symbol's lot step/);
  expect(text).toMatch(/3 sub-account\(s\) follow this change/);
  expect(run).toHaveBeenCalledWith(2, { action: "position_close", ticket: 700, volume: 0.257 });
});

it("sends nothing when a delete is not confirmed", () => {
  (window.confirm as jest.Mock).mockReturnValue(false);
  renderPanel();
  fireEvent.click(screen.getByRole("button", { name: "Delete" }));
  expect(run).not.toHaveBeenCalled();
});

it("reports a validation error without sending", () => {
  renderPanel();
  fireEvent.click(screen.getByRole("button", { name: "Edit" }));
  fireEvent.change(screen.getByLabelText("Stop"), { target: { value: "" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(screen.getByText("#900: Price must be a positive number")).toBeInTheDocument();
  expect(run).not.toHaveBeenCalled();
});

it("shows the daemon's refusal and keeps the editor open", async () => {
  run.mockResolvedValue({ ok: false, text: "broker refused: Invalid stops (retcode 10016)" });
  renderPanel();
  fireEvent.click(screen.getByRole("button", { name: "SL/TP" }));
  fireEvent.change(screen.getByLabelText("SL"), { target: { value: "2500" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("#700: broker refused: Invalid stops (retcode 10016)"))
    .toBeInTheDocument();
  expect(screen.getByLabelText("SL")).toBeInTheDocument();
  expect(run).toHaveBeenCalledWith(2, { action: "position_modify", ticket: 700, sl: 2500 });
});
