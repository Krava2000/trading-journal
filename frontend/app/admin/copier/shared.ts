import api from "@/lib/api";

// Helpers shared by the copier page and its Positions panel.

export function extractErrorDetail(e: unknown, fallback = "Request failed"): string {
  const ax = e as { response?: { data?: { detail?: unknown } } };
  const detail = ax?.response?.data?.detail;
  return typeof detail === "string" ? detail : fallback;
}

export const POSITION_TYPE: Record<number, string> = { 0: "buy", 1: "sell" };
export const PENDING_TYPE: Record<number, string> = {
  2: "buy limit", 3: "sell limit", 4: "buy stop", 5: "sell stop",
  6: "buy stop limit", 7: "sell stop limit",
};

export function fmtNum(v: number | null | undefined, digits: number): string {
  return v == null ? "—" : v.toLocaleString(undefined, { maximumFractionDigits: digits });
}

export interface CommandState { status: string; result: unknown }

/** Poll a queued daemon command once a second, up to `tries` times, until it
 *  is done/error. On timeout the last seen state (pending/running) is returned. */
export async function pollCopierCommand(id: number, tries: number): Promise<CommandState> {
  let last: CommandState = { status: "pending", result: null };
  for (let i = 0; i < tries; i++) {
    await new Promise((r) => setTimeout(r, 1000));
    const { data } = await api.get<CommandState>(`/admin/copier/command/${id}`);
    last = data;
    if (data.status === "done" || data.status === "error") return data;
  }
  return last;
}

/** POST a daemon command and poll for its result — the daemon picks commands
 *  up from the DB queue every ~1 s; give up after 10 s (daemon not running). */
export async function runCopierCommand(cmd: string, args: Record<string, unknown>): Promise<string> {
  const { data: c0 } = await api.post<{ id: number }>("/admin/copier/command", { cmd, args });
  const c = await pollCopierCommand(c0.id, 10);
  if (c.status === "done" || c.status === "error") {
    return c.result != null ? JSON.stringify(c.result) : c.status;
  }
  return "enqueued — daemon not running?";
}
