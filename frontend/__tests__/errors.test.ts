import { resolveError, getErrorMessage, notifyError, syncErrorsForScope } from "@/lib/errors";
import { useLangStore } from "@/store/lang";

jest.mock("sonner", () => ({
  toast: { error: jest.fn(), success: jest.fn(), message: jest.fn() },
}));
import { toast } from "sonner";

beforeEach(() => {
  useLangStore.setState({ lang: "en" });
  jest.clearAllMocks();
});

describe("resolveError", () => {
  it("localizes a backend {code,message} object", () => {
    const r = resolveError({ code: "binance_invalid_key_ip_perms", message: "raw EN" });
    expect(r.code).toBe("binance_invalid_key_ip_perms");
    expect(r.message).toContain("Binance");
  });

  it("interpolates params from the object", () => {
    const r = resolveError({ code: "binance_api_error", message: "x", params: { code: -1003 } });
    expect(r.message).toContain("-1003");
  });

  it("maps an axios 403 demo response", () => {
    const r = resolveError({ isAxiosError: true, response: { status: 403, data: { detail: "Demo account is read-only" } } });
    expect(r.code).toBe("demo_readonly");
  });

  it("uses a safe backend detail for an axios 400", () => {
    const r = resolveError({ isAxiosError: true, response: { status: 400, data: { detail: "No Binance credentials" } } });
    expect(r.message).toBe("No Binance credentials");
  });

  it("maps a network error (no response)", () => {
    const r = resolveError({ isAxiosError: true, request: {}, response: undefined });
    expect(r.code).toBe("network");
  });

  it("accepts a legacy plain string", () => {
    const r = resolveError("boom");
    expect(r.code).toBe("unknown");
  });

  it("never surfaces an IP from a stray string", () => {
    const r = resolveError("request ip: 45.77.88.42");
    expect(r.message).not.toContain("45.77.88.42");
  });

  it("strips an IP from a backend detail string", () => {
    const r = resolveError({
      isAxiosError: true,
      response: { status: 400, data: { detail: "blocked by 45.77.88.42" } },
    });
    expect(r.message).not.toContain("45.77.88.42");
    expect(r.message).toContain("[redacted]");
  });

  it("routes an axios network error with a string .code to network", () => {
    const r = resolveError({ isAxiosError: true, code: "ERR_NETWORK", request: {}, response: undefined });
    expect(r.code).toBe("network");
  });

  it("joins a Pydantic array detail (422) into a readable message", () => {
    const r = resolveError({
      isAxiosError: true,
      response: { status: 422, data: { detail: [{ loc: ["body", "email"], msg: "value is not a valid email address", type: "value_error" }] } },
    });
    expect(r.code).toBe("validation");
    expect(r.message).toContain("valid email");
  });
});

describe("presenters", () => {
  it("notifyError calls toast.error with the localized message", () => {
    notifyError({ code: "mt5_auth_failed", message: "x" });
    expect(toast.error).toHaveBeenCalledTimes(1);
    expect((toast.error as jest.Mock).mock.calls[0][0]).toContain("MT5");
  });

  it("getErrorMessage returns the localized string", () => {
    expect(getErrorMessage({ code: "bybit_no_permission", message: "x" })).toContain("Bybit");
  });
});

describe("syncErrorsForScope", () => {
  const bybitErr = { code: "bybit_error", message: "bad bybit" };
  const binanceErr = { code: "binance_api_error", message: "bad binance" };

  it("does NOT surface a stale bybit error when syncing mt5 (the cross-broker bug)", () => {
    const data = { account_errors: {}, errors_by_broker: { bybit: bybitErr } };
    expect(syncErrorsForScope(data, "mt5")).toEqual([]);
  });

  it("surfaces mt5 per-account errors when scope includes mt5", () => {
    const mt5Err = { code: "mt5_auth_failed", message: "nope" };
    const data = { account_errors: { "7": mt5Err }, errors_by_broker: {} };
    expect(syncErrorsForScope(data, "mt5")).toEqual([{ key: "mt5:7", error: mt5Err }]);
  });

  it("surfaces the bybit error when syncing bybit", () => {
    const data = { account_errors: {}, errors_by_broker: { bybit: bybitErr } };
    expect(syncErrorsForScope(data, "bybit")).toEqual([{ key: "brk:bybit", error: bybitErr }]);
  });

  it("does NOT surface a stale binance error when syncing bybit (sibling brokers don't leak)", () => {
    const data = { account_errors: {}, errors_by_broker: { binance: binanceErr, bybit: bybitErr } };
    expect(syncErrorsForScope(data, "bybit")).toEqual([{ key: "brk:bybit", error: bybitErr }]);
  });

  it("surfaces everything for scope 'all'", () => {
    const mt5Err = { code: "mt5_error", message: "m" };
    const data = { account_errors: { "3": mt5Err }, errors_by_broker: { bybit: bybitErr, binance: binanceErr } };
    const out = syncErrorsForScope(data, "all");
    expect(out).toContainEqual({ key: "mt5:3", error: mt5Err });
    expect(out).toContainEqual({ key: "brk:bybit", error: bybitErr });
    expect(out).toContainEqual({ key: "brk:binance", error: binanceErr });
    expect(out).toHaveLength(3);
  });

  it("tolerates a missing errors_by_broker field", () => {
    expect(syncErrorsForScope({ account_errors: {} }, "bybit")).toEqual([]);
  });
});
