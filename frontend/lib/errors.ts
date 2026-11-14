import { toast } from "sonner";
import { useLangStore } from "@/store/lang";
import { translate } from "@/lib/i18n";

type Severity = "error" | "warning" | "info";
type Resolved = { code: string; message: string; severity: Severity };

// Strip an IPv4 from any free string we did not curate, as a frontend safety net.
const IPV4 = /\b\d{1,3}(?:\.\d{1,3}){3}\b/g;

function lang() {
  return useLangStore.getState().lang;
}

function localize(code: string, fallbackMessage: string, params?: Record<string, string | number>): string {
  const key = `errors.${code}`;
  const translated = translate(lang(), key, params);
  // translate() returns the key verbatim when missing — fall back to backend message.
  if (translated !== key) return translated;
  return (fallbackMessage || translate(lang(), "errors.unknown")).replace(IPV4, "[redacted]");
}

function isAxiosLike(e: unknown): e is { isAxiosError?: boolean; response?: { status?: number; data?: { detail?: unknown } }; request?: unknown } {
  return typeof e === "object" && e !== null && ("isAxiosError" in e || "response" in e || "request" in e);
}

export function resolveError(err: unknown, fallbackKey?: string): Resolved {
  // 1. Our structured {code, message, params?}
  if (!isAxiosLike(err) && typeof err === "object" && err !== null && "code" in err && typeof (err as { code: unknown }).code === "string") {
    const o = err as { code: string; message?: string; params?: Record<string, string | number> };
    return { code: o.code, message: localize(o.code, o.message ?? "", o.params), severity: "error" };
  }

  // 2. Axios error
  if (isAxiosLike(err)) {
    const status = err.response?.status;
    const detail = err.response?.data?.detail;
    if (status === 403 && detail === "Demo account is read-only") {
      return { code: "demo_readonly", message: localize("demo_readonly", ""), severity: "warning" };
    }
    if (status === 403 && detail === "purchases_disabled") {
      return { code: "purchases_disabled", message: localize("purchases_disabled", ""), severity: "warning" };
    }
    if (err.response === undefined && err.request) {
      return { code: "network", message: localize("network", ""), severity: "error" };
    }
    if (typeof status === "number" && status >= 500) {
      return { code: "server", message: localize("server", ""), severity: "error" };
    }
    if (status === 429) {
      return { code: "rate_limited", message: localize("rate_limited", ""), severity: "warning" };
    }
    if (Array.isArray(detail)) {
      const msg = detail
        .map((d) => (d && typeof d === "object" && "msg" in d ? String((d as { msg: unknown }).msg) : String(d)))
        .filter(Boolean)
        .join(", ");
      if (msg) return { code: "validation", message: msg.replace(IPV4, "[redacted]"), severity: "error" };
    }
    if (typeof detail === "string" && detail) {
      // Backend details are already sanitized; still run the IP safety net.
      return { code: "server", message: detail.replace(IPV4, "[redacted]"), severity: "error" };
    }
  }

  // 3. Fallback (legacy string or anything else)
  const fb = fallbackKey ?? "errors.unknown";
  return { code: "unknown", message: translate(lang(), fb).replace(IPV4, "[redacted]"), severity: "error" };
}

export function notifyError(err: unknown, fallbackKey?: string): void {
  const { message, severity } = resolveError(err, fallbackKey);
  if (severity === "warning") toast.message(message);
  else toast.error(message);
}

export function notifySuccess(key: string, params?: Record<string, string | number>): void {
  toast.success(translate(lang(), key, params));
}

export function notifyInfo(key: string, params?: Record<string, string | number>): void {
  toast.message(translate(lang(), key, params));
}

export function getErrorMessage(err: unknown, fallbackKey?: string): string {
  return resolveError(err, fallbackKey).message;
}

// Which broker a sync poll was triggered for. "all" = sync-all.
export type SyncScope = "all" | "mt5" | "binance" | "bybit" | "ctrader";

type SyncStatusData = {
  account_errors?: Record<string, unknown>;
  errors_by_broker?: Record<string, unknown>;
};

/**
 * Pick the errors to surface from a /accounts/sync-status payload, scoped to the
 * broker that was actually synced. The endpoint reports every broker's *sticky*
 * last error, so without scoping a stale error from broker Y leaks into a sync of
 * broker X (e.g. syncing MT5 re-shows an old Bybit failure). Each returned item
 * has a stable `key` for once-per-cycle de-duplication by the caller.
 */
export function syncErrorsForScope(
  data: SyncStatusData,
  scope: SyncScope,
): { key: string; error: unknown }[] {
  const out: { key: string; error: unknown }[] = [];
  if ((scope === "all" || scope === "mt5") && data.account_errors) {
    for (const [k, v] of Object.entries(data.account_errors)) {
      if (v) out.push({ key: `mt5:${k}`, error: v });
    }
  }
  const byBroker = data.errors_by_broker ?? {};
  for (const broker of ["bybit", "binance", "ctrader"] as const) {
    if ((scope === "all" || scope === broker) && byBroker[broker]) {
      out.push({ key: `brk:${broker}`, error: byBroker[broker] });
    }
  }
  return out;
}
