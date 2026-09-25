import api from "@/lib/api";
import { fmtNum, pollCopierCommand } from "./shared";

/** Body of POST /admin/copier/nodes/{id}/order-action (CopierOrderActionIn).
 *  Modify bodies carry only the fields the admin changed — the daemon keeps
 *  the live value of anything absent, so a concurrent master change to an
 *  untouched field is never reverted. */
export type OrderActionBody =
  | { action: "pending_modify"; ticket: number; price?: number; sl?: number; tp?: number; stoplimit?: number }
  | { action: "pending_delete"; ticket: number }
  | { action: "position_modify"; ticket: number; sl?: number; tp?: number }
  | { action: "position_close"; ticket: number; volume?: number };

export interface Outcome { ok: boolean; text: string }

/** Live levels of a pending when its editor opened (0 = none). */
export interface PendingLevels { price: number; sl: number; tp: number; stoplimit: number }

/** 1 s polls: the daemon's 15 s trade-command TTL plus margin — a command
 *  still pending after this can never run. */
export const ORDER_POLL_TRIES = 20;

export const NOTHING_CHANGED = "Nothing changed";

export const isStopLimit = (type: number) => type === 6 || type === 7;

/** Lots with every significant decimal — 0.001-lot steps exist (crypto). */
export const fmtLots = (v: number | null | undefined) => fmtNum(v, 8);

/** SL/TP input: "" = none (0); otherwise a finite number ≥ 0, else null. */
export function parseLevel(s: string): number | null {
  const t = s.trim();
  if (t === "") return 0;
  const n = Number(t);
  return Number.isFinite(n) && n >= 0 ? n : null;
}

function parsePositive(s: string): number | null {
  const t = s.trim();
  const n = Number(t);
  return t !== "" && Number.isFinite(n) && n > 0 ? n : null;
}

const LEVEL_ERROR = "SL/TP must be empty or a number ≥ 0";

/** Pending edit form → pending_modify body with the changed fields only, or
 *  an error / NOTHING_CHANGED message. */
export function buildPendingEdit(
  ticket: number, type: number,
  f: { price: string; sl: string; tp: string; stoplimit: string },
  orig: PendingLevels,
): OrderActionBody | string {
  const price = parsePositive(f.price);
  if (price === null) return "Price must be a positive number";
  const sl = parseLevel(f.sl);
  const tp = parseLevel(f.tp);
  if (sl === null || tp === null) return LEVEL_ERROR;
  const changes: { price?: number; sl?: number; tp?: number; stoplimit?: number } = {};
  if (price !== orig.price) changes.price = price;
  if (sl !== orig.sl) changes.sl = sl;
  if (tp !== orig.tp) changes.tp = tp;
  // A stop-limit's limit price. An older daemon never reported it (0): left
  // empty, it simply stays untouched.
  if (isStopLimit(type) && (f.stoplimit.trim() !== "" || orig.stoplimit > 0)) {
    const stoplimit = parsePositive(f.stoplimit);
    if (stoplimit === null) return "Limit price must be a positive number";
    if (stoplimit !== orig.stoplimit) changes.stoplimit = stoplimit;
  }
  if (Object.keys(changes).length === 0) return NOTHING_CHANGED;
  return { action: "pending_modify", ticket, ...changes };
}

/** Position SL/TP form → position_modify body with the changed levels only,
 *  or an error / NOTHING_CHANGED message. */
export function buildPositionEdit(
  ticket: number, f: { sl: string; tp: string }, orig: { sl: number; tp: number },
): OrderActionBody | string {
  const sl = parseLevel(f.sl);
  const tp = parseLevel(f.tp);
  if (sl === null || tp === null) return LEVEL_ERROR;
  const changes: { sl?: number; tp?: number } = {};
  if (sl !== orig.sl) changes.sl = sl;
  if (tp !== orig.tp) changes.tp = tp;
  if (Object.keys(changes).length === 0) return NOTHING_CHANGED;
  return { action: "position_modify", ticket, ...changes };
}

/** Close form → body. Empty or ≥ the live volume = full close (no volume sent). */
export function buildClose(ticket: number, liveVolume: number, volume: string):
    { body: OrderActionBody; partial: boolean; lots: number } | string {
  const full = { body: { action: "position_close" as const, ticket }, partial: false, lots: liveVolume };
  if (volume.trim() === "") return full;
  const v = parsePositive(volume);
  if (v === null) return "Volume must be a positive number";
  if (v >= liveVolume) return full;
  return { body: { action: "position_close", ticket, volume: v }, partial: true, lots: v };
}

/** Daemon verdict (GET /command/{id}) → one line for the panel. */
export function describeOutcome(status: string, result: unknown): Outcome {
  const r = (result ?? {}) as {
    error?: string; retcode?: number; note?: string; closed?: number; remaining?: number;
  };
  if (status === "done") {
    if (r.note) return { ok: true, text: r.note };
    if (r.remaining) {
      return { ok: true, text: `closed ${fmtLots(r.closed)} — ${fmtLots(r.remaining)} lots still open` };
    }
    return { ok: true, text: "done" };
  }
  if (status === "error") {
    return { ok: false, text: `${r.error ?? "failed"}${r.retcode != null ? ` (retcode ${r.retcode})` : ""}` };
  }
  if (status === "running") {
    return { ok: false, text: "Still running on the terminal — check the positions and the copy log." };
  }
  return {
    ok: false,
    text: "Not executed: the account's process did not pick it up within 15 s "
      + "(daemon or terminal down). It expired and will not run.",
  };
}

/** Queue a manual action on the node's own terminal and wait for the verdict.
 *  A failed POST throws (nothing was queued — retrying is safe); once queued,
 *  a failure to READ the verdict must never look like a plain failure, or a
 *  retry could double the action (e.g. a partial close). */
export async function runOrderAction(nodeId: number, body: OrderActionBody): Promise<Outcome> {
  const { data } = await api.post<{ id: number }>(`/admin/copier/nodes/${nodeId}/order-action`, body);
  try {
    const c = await pollCopierCommand(data.id, ORDER_POLL_TRIES);
    return describeOutcome(c.status, c.result);
  } catch {
    return {
      ok: false,
      text: "Queued, but its result could not be read — check the positions and the copy log before retrying.",
    };
  }
}
