"use client";
import { Fragment, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  CopierComponentDetail, CopierLivePending, CopierLivePosition, CopierStatusData,
} from "@/lib/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { PENDING_TYPE, POSITION_TYPE, extractErrorDetail, fmtNum } from "./shared";
import {
  OrderActionBody, PendingLevels, buildClose, buildPendingEdit, buildPositionEdit, fmtLots,
  isStopLimit, runOrderAction,
} from "./orderActions";

type Component = CopierStatusData["components"][number];

/** The one inline editor open in a panel; values are raw input strings.
 *  `orig` = the live levels when it opened — only fields that differ from
 *  them are sent, so a newer master value in an untouched field survives. */
type Editor =
  | { kind: "sltp"; ticket: number; sl: string; tp: string; orig: { sl: number; tp: number } }
  | { kind: "close"; ticket: number; volume: string }
  | { kind: "pending"; ticket: number; price: string; sl: string; tp: string; stoplimit: string;
      orig: PendingLevels };

/** 0 = "none" in MT5 → empty input. */
const lvl = (v: number | null | undefined) => (v ? String(v) : "");

function NumField({ label, value, onChange }: {
  label: string; value: string; onChange: (v: string) => void;
}) {
  return (
    <label className="flex items-center gap-1">
      <span className="text-muted-foreground">{label}</span>
      <Input type="number" step="any" inputMode="decimal" className="h-7 w-28 text-xs"
             value={value} onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}

/** Live holdings of one node, straight from its heartbeat detail, with manual
 *  order actions on non-root nodes — executed by the node's own daemon
 *  process. null positions = terminal unreadable (NOT flat) — say so instead
 *  of "no positions". */
export function PositionsPanel({ comp, nodeId, nodeName, isRoot, childCount }: {
  comp: Component | undefined; nodeId: number; nodeName: string;
  isRoot: boolean; childCount: number;
}) {
  const qc = useQueryClient();
  const [editor, setEditor] = useState<Editor | null>(null);
  const [busyTicket, setBusyTicket] = useState<number | null>(null);
  const [outcome, setOutcome] = useState<{ ticket: number; ok: boolean; text: string } | null>(null);

  if (!comp) {
    return <p className="text-xs text-muted-foreground border rounded-lg p-3">
      No heartbeat from this node&apos;s process yet — daemon not running?
    </p>;
  }
  const d = comp.detail as CopierComponentDetail | null;
  const positions = d?.positions;
  const pendings = d?.pendings;
  const canAct = !isRoot && !comp.stale;
  const busy = busyTicket !== null;
  const cascadeNote = childCount > 0
    ? `Its ${childCount} sub-account(s) follow this change while the copier is armed and they are enabled.`
    : null;

  const send = async (ticket: number, body: OrderActionBody | string, confirmText?: string) => {
    if (typeof body === "string") { setOutcome({ ticket, ok: false, text: body }); return; }
    if (confirmText && !confirm(cascadeNote ? `${confirmText}\n\n${cascadeNote}` : confirmText)) return;
    setBusyTicket(ticket);
    setOutcome(null);
    try {
      const r = await runOrderAction(nodeId, body);
      setOutcome({ ticket, ...r });
      if (r.ok) setEditor(null);
    } catch (e) {
      setOutcome({ ticket, ok: false, text: extractErrorDetail(e) });
    } finally {
      setBusyTicket(null);
      qc.invalidateQueries({ queryKey: ["copier"] });
    }
  };

  const open = (e: Editor) => { setOutcome(null); setEditor(e); };

  const closePosition = (p: CopierLivePosition, volume: string) => {
    const c = buildClose(p.ticket, p.volume, volume);
    if (typeof c === "string") return send(p.ticket, c);
    const lots = c.partial ? `${fmtLots(c.lots)} of ${fmtLots(p.volume)}` : fmtLots(p.volume);
    const note = c.partial ? "\nThe partial volume is rounded down to the symbol's lot step." : "";
    return send(p.ticket, c.body,
      `Close ${lots} lots ${p.symbol} ${POSITION_TYPE[p.type] ?? p.type} #${p.ticket} on "${nodeName}" at market?${note}`);
  };

  const deletePending = (o: CopierLivePending) =>
    send(o.ticket, { action: "pending_delete", ticket: o.ticket },
      `Delete ${PENDING_TYPE[o.type] ?? o.type} ${o.symbol} ${fmtLots(o.volume)} lots @ ${fmtNum(o.price, 5)} #${o.ticket} on "${nodeName}"?`);

  const actionsCell = (ticket: number, buttons: ReactNode) => (
    <td className="text-right whitespace-nowrap space-x-1 pl-2">
      {busyTicket === ticket ? <span className="text-muted-foreground">sending…</span> : buttons}
    </td>
  );

  return (
    <div className="border rounded-lg p-3 space-y-2 text-xs">
      {comp.stale && (
        <p className="text-amber-600 dark:text-amber-400">
          Daemon down — data as of {new Date(comp.last_beat).toLocaleString()}
          {!isRoot && " · order actions unavailable"}
        </p>
      )}
      {isRoot && (
        <p className="text-muted-foreground">
          Master account — view only. Change its orders in your own terminal; the copier propagates them.
        </p>
      )}
      {!isRoot && cascadeNote && <p className="text-muted-foreground">{cascadeNote}</p>}
      {outcome && (
        <p className={outcome.ok ? "text-green-600 dark:text-green-400" : "text-destructive"}>
          #{outcome.ticket}: {outcome.text}
        </p>
      )}
      {positions == null ? (
        <p className="text-muted-foreground">Terminal not readable (disconnected or wrong login) — positions unknown.</p>
      ) : positions.length === 0 ? (
        <p className="text-muted-foreground">No open positions.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="text-left text-muted-foreground">
              <tr><th className="py-1">Ticket</th><th>Symbol</th><th>Dir</th><th>Lots</th>
                  <th>Open</th><th>Now</th><th>SL</th><th>TP</th><th className="text-right">P/L</th>
                  {!isRoot && <th />}</tr>
            </thead>
            <tbody>
              {positions.map((p) => (
                <Fragment key={p.ticket}>
                  <tr className="border-t">
                    <td className="py-1">{p.ticket}</td>
                    <td className="font-medium">{p.symbol}</td>
                    <td className={p.type === 0 ? "text-green-500" : "text-red-500"}>
                      {POSITION_TYPE[p.type] ?? p.type}
                    </td>
                    <td>{fmtLots(p.volume)}</td>
                    <td>{fmtNum(p.price_open, 5)}</td>
                    <td>{fmtNum(p.price_current, 5)}</td>
                    <td>{p.sl ? fmtNum(p.sl, 5) : "—"}</td>
                    <td>{p.tp ? fmtNum(p.tp, 5) : "—"}</td>
                    <td className={`text-right ${(p.profit ?? 0) < 0 ? "text-red-500" : "text-green-500"}`}>
                      {fmtNum(p.profit, 2)}
                    </td>
                    {!isRoot && actionsCell(p.ticket, <>
                      <Button size="xs" variant="outline" disabled={!canAct || busy}
                              onClick={() => open({ kind: "sltp", ticket: p.ticket, sl: lvl(p.sl), tp: lvl(p.tp),
                                                    orig: { sl: p.sl, tp: p.tp } })}>
                        SL/TP
                      </Button>
                      <Button size="xs" variant="outline" disabled={!canAct || busy}
                              onClick={() => open({ kind: "close", ticket: p.ticket, volume: String(p.volume) })}>
                        Close
                      </Button>
                    </>)}
                  </tr>
                  {editor?.ticket === p.ticket && editor.kind === "sltp" && (
                    <tr><td colSpan={10} className="pb-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <NumField label="SL" value={editor.sl} onChange={(v) => setEditor({ ...editor, sl: v })} />
                        <NumField label="TP" value={editor.tp} onChange={(v) => setEditor({ ...editor, tp: v })} />
                        <Button size="xs" disabled={!canAct || busy}
                                onClick={() => send(p.ticket, buildPositionEdit(p.ticket, editor, editor.orig))}>
                          Save
                        </Button>
                        <Button size="xs" variant="outline" disabled={busy} onClick={() => setEditor(null)}>Cancel</Button>
                        <span className="text-muted-foreground">empty = none</span>
                      </div>
                    </td></tr>
                  )}
                  {editor?.ticket === p.ticket && editor.kind === "close" && (
                    <tr><td colSpan={10} className="pb-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <NumField label="Lots" value={editor.volume} onChange={(v) => setEditor({ ...editor, volume: v })} />
                        <Button size="xs" variant="destructive" disabled={!canAct || busy}
                                onClick={() => closePosition(p, editor.volume)}>Close at market</Button>
                        <Button size="xs" variant="outline" disabled={busy} onClick={() => setEditor(null)}>Cancel</Button>
                        <span className="text-muted-foreground">less than {fmtLots(p.volume)} = partial close</span>
                      </div>
                    </td></tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {pendings != null && pendings.length > 0 && (
        <>
          <p className="font-medium">Pending orders ({pendings.length})</p>
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="text-left text-muted-foreground">
                <tr><th className="py-1">Ticket</th><th>Symbol</th><th>Type</th><th>Lots</th>
                    <th>Price</th><th>SL</th><th>TP</th>{!isRoot && <th />}</tr>
              </thead>
              <tbody>
                {pendings.map((o) => (
                  <Fragment key={o.ticket}>
                    <tr className="border-t">
                      <td className="py-1">{o.ticket}</td>
                      <td className="font-medium">{o.symbol}</td>
                      <td>{PENDING_TYPE[o.type] ?? o.type}</td>
                      <td>{fmtLots(o.volume)}</td>
                      <td>
                        {isStopLimit(o.type) && o.stoplimit
                          ? `${fmtNum(o.price, 5)} → ${fmtNum(o.stoplimit, 5)}`
                          : fmtNum(o.price, 5)}
                      </td>
                      <td>{o.sl ? fmtNum(o.sl, 5) : "—"}</td>
                      <td>{o.tp ? fmtNum(o.tp, 5) : "—"}</td>
                      {!isRoot && actionsCell(o.ticket, <>
                        <Button size="xs" variant="outline" disabled={!canAct || busy}
                                onClick={() => open({ kind: "pending", ticket: o.ticket, price: String(o.price),
                                                      sl: lvl(o.sl), tp: lvl(o.tp), stoplimit: lvl(o.stoplimit),
                                                      orig: { price: o.price, sl: o.sl, tp: o.tp,
                                                              stoplimit: o.stoplimit ?? 0 } })}>
                          Edit
                        </Button>
                        <Button size="xs" variant="destructive" disabled={!canAct || busy}
                                onClick={() => deletePending(o)}>
                          Delete
                        </Button>
                      </>)}
                    </tr>
                    {editor?.ticket === o.ticket && editor.kind === "pending" && (
                      <tr><td colSpan={8} className="pb-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <NumField label={isStopLimit(o.type) ? "Stop" : "Price"} value={editor.price}
                                    onChange={(v) => setEditor({ ...editor, price: v })} />
                          {isStopLimit(o.type) && (
                            <NumField label="Limit" value={editor.stoplimit}
                                      onChange={(v) => setEditor({ ...editor, stoplimit: v })} />
                          )}
                          <NumField label="SL" value={editor.sl} onChange={(v) => setEditor({ ...editor, sl: v })} />
                          <NumField label="TP" value={editor.tp} onChange={(v) => setEditor({ ...editor, tp: v })} />
                          <Button size="xs" disabled={!canAct || busy}
                                  onClick={() => send(o.ticket, buildPendingEdit(o.ticket, o.type, editor, editor.orig))}>
                            Save
                          </Button>
                          <Button size="xs" variant="outline" disabled={busy} onClick={() => setEditor(null)}>Cancel</Button>
                          <span className="text-muted-foreground">empty SL/TP = none</span>
                        </div>
                      </td></tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
