jest.mock("@/lib/api", () => ({ __esModule: true, default: { get: jest.fn(), post: jest.fn() } }));

import api from "@/lib/api";
import {
  NOTHING_CHANGED, buildClose, buildPendingEdit, buildPositionEdit, describeOutcome, parseLevel,
  runOrderAction,
} from "@/app/admin/copier/orderActions";

const PEND = { price: 2390, sl: 0, tp: 2420, stoplimit: 0 };

describe("parseLevel", () => {
  it("treats empty as none and rejects garbage and negatives", () => {
    expect(parseLevel("")).toBe(0);
    expect(parseLevel(" 2390.5 ")).toBe(2390.5);
    expect(parseLevel("-1")).toBeNull();
    expect(parseLevel("abc")).toBeNull();
  });
});

describe("buildPendingEdit", () => {
  it("sends only the fields the admin changed", () => {
    expect(buildPendingEdit(9, 2, { price: "2391", sl: "", tp: "2420", stoplimit: "" }, PEND))
      .toEqual({ action: "pending_modify", ticket: 9, price: 2391 });
    expect(buildPendingEdit(9, 2, { price: "2390", sl: "2380", tp: "", stoplimit: "" }, PEND))
      .toEqual({ action: "pending_modify", ticket: 9, sl: 2380, tp: 0 });   // tp cleared = remove
  });
  it("reports an untouched form instead of sending it", () => {
    expect(buildPendingEdit(9, 2, { price: "2390", sl: "", tp: "2420", stoplimit: "" }, PEND))
      .toBe(NOTHING_CHANGED);
  });
  it("requires a positive price", () => {
    expect(buildPendingEdit(9, 2, { price: "", sl: "", tp: "", stoplimit: "" }, PEND)).toMatch(/Price/);
    expect(buildPendingEdit(9, 2, { price: "0", sl: "", tp: "", stoplimit: "" }, PEND)).toMatch(/Price/);
  });
  it("handles a stop-limit's limit price", () => {
    const orig = { price: 2400, sl: 0, tp: 0, stoplimit: 2398 };
    expect(buildPendingEdit(9, 6, { price: "2400", sl: "", tp: "", stoplimit: "2399" }, orig))
      .toEqual({ action: "pending_modify", ticket: 9, stoplimit: 2399 });
    expect(buildPendingEdit(9, 6, { price: "2400", sl: "", tp: "", stoplimit: "" }, orig)).toMatch(/Limit/);
    // an older daemon never reported the limit: left empty it stays untouched
    expect(buildPendingEdit(9, 6, { price: "2401", sl: "", tp: "", stoplimit: "" },
                            { ...orig, stoplimit: 0 }))
      .toEqual({ action: "pending_modify", ticket: 9, price: 2401 });
  });
});

describe("buildPositionEdit", () => {
  it("sends only changed levels and rejects negatives", () => {
    expect(buildPositionEdit(7, { sl: "2395", tp: "" }, { sl: 2390, tp: 0 }))
      .toEqual({ action: "position_modify", ticket: 7, sl: 2395 });
    expect(buildPositionEdit(7, { sl: "2390", tp: "" }, { sl: 2390, tp: 0 })).toBe(NOTHING_CHANGED);
    expect(buildPositionEdit(7, { sl: "-3", tp: "" }, { sl: 2390, tp: 0 })).toMatch(/SL\/TP/);
  });
});

describe("buildClose", () => {
  it("empty or >= live volume is a full close without a volume", () => {
    expect(buildClose(7, 1, "")).toEqual({ body: { action: "position_close", ticket: 7 }, partial: false, lots: 1 });
    expect(buildClose(7, 1, "1.5")).toEqual({ body: { action: "position_close", ticket: 7 }, partial: false, lots: 1 });
  });
  it("a smaller volume is a partial close", () => {
    expect(buildClose(7, 1, "0.25")).toEqual({
      body: { action: "position_close", ticket: 7, volume: 0.25 }, partial: true, lots: 0.25 });
  });
  it("rejects zero and garbage", () => {
    expect(buildClose(7, 1, "0")).toMatch(/Volume/);
    expect(buildClose(7, 1, "x")).toMatch(/Volume/);
  });
});

describe("describeOutcome", () => {
  it("maps daemon verdicts to one panel line", () => {
    expect(describeOutcome("done", { ok: true, retcode: 10009 })).toEqual({ ok: true, text: "done" });
    expect(describeOutcome("done", { ok: true, note: "no changes" })).toEqual({ ok: true, text: "no changes" });
    // toLocaleString follows the OS locale (0,75 on a ru-RU box)
    expect(describeOutcome("done", { ok: true, closed: 0.25, remaining: 0.75 }).text)
      .toMatch(/^closed 0[.,]25 — 0[.,]75 lots still open$/);
    expect(describeOutcome("error", { error: "broker refused: Invalid stops", retcode: 10016 }))
      .toEqual({ ok: false, text: "broker refused: Invalid stops (retcode 10016)" });
    expect(describeOutcome("running", null).text).toMatch(/Still running/);
    expect(describeOutcome("pending", null).text).toMatch(/expired and will not run/);
  });
});

describe("runOrderAction", () => {
  afterEach(() => jest.useRealTimers());
  beforeEach(() => jest.resetAllMocks());

  it("posts to the node endpoint and polls the command verdict", async () => {
    jest.useFakeTimers();
    (api.post as jest.Mock).mockResolvedValue({ data: { id: 5 } });
    (api.get as jest.Mock).mockResolvedValue({ data: { status: "done", result: { ok: true } } });
    const p = runOrderAction(3, { action: "pending_delete", ticket: 9 });
    await jest.advanceTimersByTimeAsync(1000);
    await expect(p).resolves.toEqual({ ok: true, text: "done" });
    expect(api.post).toHaveBeenCalledWith("/admin/copier/nodes/3/order-action",
                                          { action: "pending_delete", ticket: 9 });
    expect(api.get).toHaveBeenCalledWith("/admin/copier/command/5");
  });

  it("never reports a queued action whose verdict could not be read as a plain failure", async () => {
    jest.useFakeTimers();
    (api.post as jest.Mock).mockResolvedValue({ data: { id: 5 } });
    (api.get as jest.Mock).mockRejectedValue(new Error("502"));
    const p = runOrderAction(3, { action: "position_close", ticket: 7, volume: 0.5 });
    await jest.advanceTimersByTimeAsync(1000);
    const r = await p;
    expect(r.ok).toBe(false);
    expect(r.text).toMatch(/Queued, but its result could not be read/);
    expect(r.text).toMatch(/before retrying/);
  });
});
