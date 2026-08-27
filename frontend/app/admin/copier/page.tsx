"use client";
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import {
  COPIER_LOG_PAGE_SIZE, CopierComponentDetail, CopierLivePosition, CopierNode,
  CopierStatusData, CopierSymbolMapRow, CopierTreeNode, useCopierArm, useCopierLog,
  useCopierNodes, useCopierStatus, useCopierSymbolMap, useCopierTree,
  useCreateCopierNode, useDeleteCopierNode, useDeleteCopierSymbolMap,
  useUpdateCopierNode, useUpsertCopierSymbolMap,
} from "@/lib/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";

/** Sentinel for "no parent" in the parent <Select> — base-ui Select values are
 *  plain strings, and an empty string is a bad sentinel (some Select impls
 *  treat "" as "nothing selected"), so use a value no real id can collide with. */
const ROOT = "__root__";

function extractErrorDetail(e: unknown, fallback = "Request failed"): string {
  const ax = e as { response?: { data?: { detail?: unknown } } };
  const detail = ax?.response?.data?.detail;
  return typeof detail === "string" ? detail : fallback;
}

/** Wraps a mutation: inline error, double-submit guard, ["copier"] invalidation. */
function useAction() {
  const qc = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      qc.invalidateQueries({ queryKey: ["copier"] });
    } catch (e) {
      setError(extractErrorDetail(e));
    } finally {
      setBusy(false);
    }
  };
  return { run, error, busy };
}

/** Abort a run() with a message that useAction's catch will surface inline. */
function fail(detail: string): never {
  throw { response: { data: { detail } } };
}

/** POST a daemon command and poll for its result — the daemon picks commands
 *  up from the DB queue every ~3 s; give up after 10 s (daemon not running). */
async function runCopierCommand(cmd: string, args: Record<string, unknown>): Promise<string> {
  const { data: c0 } = await api.post<{ id: number }>("/admin/copier/command", { cmd, args });
  for (let i = 0; i < 10; i++) {
    await new Promise((r) => setTimeout(r, 1000));
    const { data: c } = await api.get<{ status: string; result: unknown }>(
      `/admin/copier/command/${c0.id}`);
    if (c.status === "done" || c.status === "error") {
      return c.result != null ? JSON.stringify(c.result) : c.status;
    }
  }
  return "enqueued — daemon not running?";
}

const POSITION_TYPE: Record<number, string> = { 0: "buy", 1: "sell" };
const PENDING_TYPE: Record<number, string> = {
  2: "buy limit", 3: "sell limit", 4: "buy stop", 5: "sell stop",
  6: "buy stop limit", 7: "sell stop limit",
};

function fmtNum(v: number | null | undefined, digits: number): string {
  return v == null ? "—" : v.toLocaleString(undefined, { maximumFractionDigits: digits });
}

function Field({ label, value, onChange, type = "text" }: {
  label: string; value: string; onChange: (v: string) => void; type?: string;
}) {
  return (
    <div className="space-y-1">
      <Label className="text-xs">{label}</Label>
      <Input type={type} value={value} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}

function StateBadge({ state, stale }: { state: string; stale?: boolean }) {
  // A stale heartbeat means the process is down regardless of its last state —
  // show "down" so a stopped daemon can't keep reading "ok".
  if (stale) return <Badge variant="destructive">down</Badge>;
  const variant = state === "ok" ? "default"
    : state === "stopped" || state === "starting" ? "secondary"
    : "destructive";
  return <Badge variant={variant}>{state}</Badge>;
}

function MarginBadge({ mode }: { mode: string | null }) {
  if (mode === "netting") return <Badge variant="destructive">netting</Badge>;
  return <>{mode ?? "—"}</>;
}

/** Component names are "supervisor" or "node_<id>" — resolve the id to the
 *  node's display name so the heartbeat grid doesn't just show raw ids. */
function componentLabel(component: string, tree: CopierTreeNode[]): string {
  if (component === "supervisor") return "Supervisor";
  const m = component.match(/^node_(\d+)$/);
  if (!m) return component;
  const node = tree.find((n) => n.id === Number(m[1]));
  return node ? `${node.name} (#${node.id})` : component;
}

/** All descendant ids of `id` (used to keep the parent picker from offering a
 *  node's own subtree — the backend also rejects cycles, this is just UX). */
function descendantIds(id: number, nodes: CopierTreeNode[]): Set<number> {
  const out = new Set<number>();
  const stack = [id];
  while (stack.length) {
    const cur = stack.pop()!;
    for (const n of nodes) {
      if (n.parent_id === cur && !out.has(n.id)) {
        out.add(n.id);
        stack.push(n.id);
      }
    }
  }
  return out;
}

/** Create/edit form for one node. `editing` is the full record (from
 *  useCopierNodes — /tree doesn't carry terminal_path/password/etc.) or null
 *  to create a new node under `defaultParentId`. */
function NodeForm({ tree, editing, defaultParentId, onDone }: {
  tree: CopierTreeNode[]; editing: CopierNode | null;
  defaultParentId: number | null; onDone: () => void;
}) {
  const isEdit = editing !== null;
  const { run, error, busy } = useAction();
  const createNode = useCreateCopierNode();
  const updateNode = useUpdateCopierNode();
  const [form, setForm] = useState({
    name: editing?.name ?? "",
    terminal_path: editing?.terminal_path ?? "",
    login: editing ? String(editing.login) : "",
    server: editing?.server ?? "",
    password: "",
    parentId: editing
      ? (editing.parent_id !== null ? String(editing.parent_id) : ROOT)
      : (defaultParentId !== null ? String(defaultParentId) : ROOT),
    risk_pct: editing ? String(editing.risk_pct) : "100",
    deviation_points: editing ? String(editing.deviation_points) : "20",
    auto_close_orphans: editing?.auto_close_orphans ?? false,
  });

  const isRoot = form.parentId === ROOT;
  const roleChanged = isEdit && editing !== null && (editing.parent_id === null) !== isRoot;
  const roleWord = isRoot ? "Investor" : "Trade";
  const passwordLabel = !isEdit
    ? `${roleWord} password`
    : roleChanged
      ? `${roleWord} password (required — role changed)`
      : `${roleWord} password (leave blank to keep)`;
  const excluded = isEdit && editing !== null ? descendantIds(editing.id, tree) : new Set<number>();
  const parentOptions = tree.filter((n) => n.id !== editing?.id && !excluded.has(n.id));

  const save = () =>
    run(async () => {
      if (!form.name.trim()) fail("Name is required");
      if (!form.terminal_path.trim()) fail("Terminal path is required");
      if (!form.login.trim() || Number.isNaN(Number(form.login))) fail("Login must be a number");
      if (!form.server.trim()) fail("Server is required");
      if (!isEdit && !form.password) fail(`${roleWord} password is required`);
      if (isEdit && roleChanged && !form.password) fail("Re-enter the password — root/sub-account role changed");
      const risk = Number(form.risk_pct);
      const dev = Number(form.deviation_points);
      if (!Number.isFinite(risk) || risk < 1) fail("Risk % must be a positive number");
      if (!Number.isFinite(dev) || dev < 0) fail("Deviation points must be zero or positive");
      const parentId = isRoot ? null : Number(form.parentId);
      if (isEdit && editing !== null) {
        await updateNode.mutateAsync({
          id: editing.id,
          data: {
            name: form.name, terminal_path: form.terminal_path,
            login: Number(form.login), server: form.server,
            password: form.password || undefined,
            parent_id: parentId, risk_pct: risk, deviation_points: dev,
            auto_close_orphans: form.auto_close_orphans,
          },
        });
      } else {
        await createNode.mutateAsync({
          name: form.name, terminal_path: form.terminal_path,
          login: Number(form.login), server: form.server,
          password: form.password, parent_id: parentId,
          risk_pct: risk, deviation_points: dev,
          auto_close_orphans: form.auto_close_orphans,
        });
      }
      onDone();
    });

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 border rounded-lg p-4">
      <Field label="Name" value={form.name} onChange={(v) => setForm({ ...form, name: v })} />
      <div className="space-y-1">
        <Label className="text-xs">Parent (empty = root / investor account)</Label>
        <Select
          value={form.parentId}
          items={[{ value: ROOT, label: "— (root) —" }, ...parentOptions.map((n) => ({ value: String(n.id), label: `${n.name} (#${n.id})` }))]}
          onValueChange={(v) => { if (v) setForm({ ...form, parentId: v }); }}
        >
          <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value={ROOT} label="— (root) —">— (root) —</SelectItem>
            {parentOptions.map((n) => (
              <SelectItem key={n.id} value={String(n.id)} label={n.name}>{n.name} (#{n.id})</SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <Field label="Terminal path (terminal64.exe)" value={form.terminal_path}
             onChange={(v) => setForm({ ...form, terminal_path: v })} />
      <Field label="Login" value={form.login} onChange={(v) => setForm({ ...form, login: v })} />
      <Field label="Server" value={form.server} onChange={(v) => setForm({ ...form, server: v })} />
      <Field label={passwordLabel} type="password"
             value={form.password} onChange={(v) => setForm({ ...form, password: v })} />
      <Field label="Risk % of parent (100 = 1:1)" value={form.risk_pct}
             onChange={(v) => setForm({ ...form, risk_pct: v })} />
      <Field label="Max deviation (points)" value={form.deviation_points}
             onChange={(v) => setForm({ ...form, deviation_points: v })} />
      <div className="flex items-center gap-2">
        <Switch checked={form.auto_close_orphans}
                onCheckedChange={(v) => setForm({ ...form, auto_close_orphans: v })} />
        <Label className="text-xs">Auto-close orphans on this node</Label>
      </div>
      {error && <p className="sm:col-span-2 text-sm text-destructive">{error}</p>}
      <div className="sm:col-span-2 flex gap-2">
        <Button size="sm" onClick={save} disabled={busy}>{isEdit ? "Save" : "Add node"}</Button>
        <Button size="sm" variant="outline" onClick={onDone}>Cancel</Button>
      </div>
    </div>
  );
}

/** Live holdings of one node, straight from its heartbeat detail. null
 *  positions = terminal unreadable (NOT flat) — say so instead of "no
 *  positions". */
function PositionsPanel({ comp }: { comp: CopierStatusData["components"][number] | undefined }) {
  if (!comp) {
    return <p className="text-xs text-muted-foreground border rounded-lg p-3">
      No heartbeat from this node&apos;s process yet — daemon not running?
    </p>;
  }
  const d = comp.detail as CopierComponentDetail | null;
  const positions = d?.positions;
  const pendings = d?.pendings;
  return (
    <div className="border rounded-lg p-3 space-y-2 text-xs">
      {comp.stale && (
        <p className="text-amber-600 dark:text-amber-400">
          Daemon down — data as of {new Date(comp.last_beat).toLocaleString()}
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
                  <th>Open</th><th>Now</th><th>SL</th><th>TP</th><th className="text-right">P/L</th></tr>
            </thead>
            <tbody>
              {positions.map((p) => (
                <tr key={p.ticket} className="border-t">
                  <td className="py-1">{p.ticket}</td>
                  <td className="font-medium">{p.symbol}</td>
                  <td className={p.type === 0 ? "text-green-500" : "text-red-500"}>
                    {POSITION_TYPE[p.type] ?? p.type}
                  </td>
                  <td>{fmtNum(p.volume, 2)}</td>
                  <td>{fmtNum(p.price_open, 5)}</td>
                  <td>{fmtNum(p.price_current, 5)}</td>
                  <td>{p.sl ? fmtNum(p.sl, 5) : "—"}</td>
                  <td>{p.tp ? fmtNum(p.tp, 5) : "—"}</td>
                  <td className={`text-right ${(p.profit ?? 0) < 0 ? "text-red-500" : "text-green-500"}`}>
                    {fmtNum(p.profit, 2)}
                  </td>
                </tr>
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
                    <th>Price</th><th>SL</th><th>TP</th></tr>
              </thead>
              <tbody>
                {pendings.map((o) => (
                  <tr key={o.ticket} className="border-t">
                    <td className="py-1">{o.ticket}</td>
                    <td className="font-medium">{o.symbol}</td>
                    <td>{PENDING_TYPE[o.type] ?? o.type}</td>
                    <td>{fmtNum(o.volume, 2)}</td>
                    <td>{fmtNum(o.price, 5)}</td>
                    <td>{o.sl ? fmtNum(o.sl, 5) : "—"}</td>
                    <td>{o.tp ? fmtNum(o.tp, 5) : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}

interface CmdResult { nodeId: number; text: string; }

function NodeRow({
  node, depth, childrenOf, status, busy, ancestorDisabled,
  onToggle, onEdit, onDelete, onAddChild, onTest, onResync, cmdResult,
  posOpen, onTogglePositions,
}: {
  node: CopierTreeNode; depth: number; childrenOf: Map<number, CopierTreeNode[]>;
  status: CopierStatusData | undefined; busy: boolean; ancestorDisabled: boolean;
  onToggle: (node: CopierTreeNode, enabled: boolean) => void;
  onEdit: (id: number) => void;
  onDelete: (node: CopierTreeNode) => void;
  onAddChild: (parentId: number) => void;
  onTest: (id: number) => void;
  onResync: (id: number) => void;
  cmdResult: CmdResult | null;
  posOpen: Set<number>;
  onTogglePositions: (id: number) => void;
}) {
  const kids = childrenOf.get(node.id) ?? [];
  const st = status?.nodes.find((n) => n.id === node.id);
  const comp = status?.components.find((c) => c.component === `node_${node.id}`);
  const posCount = (comp?.detail as CopierComponentDetail | null)?.positions?.length;
  const selfOrAncestorDisabled = ancestorDisabled || !node.enabled;
  const idle = Boolean(status?.armed) && selfOrAncestorDisabled;
  const canDelete = kids.length === 0;

  return (
    <>
      <tr className="border-t align-top">
        <td className="py-2 font-medium">
          <span style={{ marginLeft: depth * 18 }}>
            {depth > 0 ? "└ " : ""}
            <button type="button" className="hover:underline"
                    title="Show live positions on this account"
                    onClick={() => onTogglePositions(node.id)}>{node.name}</button>
          </span>
        </td>
        <td className="break-all">{node.login} @ {node.server}</td>
        <td>{node.risk_pct}%</td>
        <td><MarginBadge mode={node.margin_mode} /></td>
        <td><StateBadge state={comp?.state ?? "—"} stale={comp?.stale} /></td>
        <td>{st?.open_copies ?? 0}</td>
        <td>
          <div className="flex items-center gap-1.5">
            <Switch checked={node.enabled} disabled={busy}
                    onCheckedChange={(v) => onToggle(node, v)} />
            {idle && (
              <Badge variant="outline"
                     className="text-amber-600 dark:text-amber-400 border-amber-500/40"
                     title={!node.enabled
                       ? "Armed globally, but this node is disabled — it will not copy"
                       : "Armed globally, but an ancestor is disabled — it will not copy"}>
                idle
              </Badge>
            )}
          </div>
        </td>
        <td className="space-x-1 text-right whitespace-nowrap">
          <Button size="sm" variant={posOpen.has(node.id) ? "secondary" : "outline"} disabled={busy}
                  onClick={() => onTogglePositions(node.id)}>
            Positions{posCount != null ? ` (${posCount})` : ""}
          </Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => onAddChild(node.id)}>+ Sub</Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => onTest(node.id)}>Test</Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => onResync(node.id)}>Resync</Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => onEdit(node.id)}>Edit</Button>
          <Button size="sm" variant="destructive" disabled={busy || !canDelete}
                  title={canDelete ? undefined : "Reparent or delete child accounts first"}
                  onClick={() => onDelete(node)}>Delete</Button>
        </td>
      </tr>
      {posOpen.has(node.id) && (
        <tr>
          <td colSpan={8} className="pb-2">
            <PositionsPanel comp={comp} />
          </td>
        </tr>
      )}
      {cmdResult?.nodeId === node.id && (
        <tr>
          <td colSpan={8} className="pb-2 text-xs text-muted-foreground break-all">{cmdResult.text}</td>
        </tr>
      )}
      {kids.map((k) => (
        <NodeRow key={k.id} node={k} depth={depth + 1} childrenOf={childrenOf}
                 status={status} busy={busy} ancestorDisabled={selfOrAncestorDisabled}
                 onToggle={onToggle} onEdit={onEdit} onDelete={onDelete} onAddChild={onAddChild}
                 onTest={onTest} onResync={onResync} cmdResult={cmdResult}
                 posOpen={posOpen} onTogglePositions={onTogglePositions} />
      ))}
    </>
  );
}

type FormTarget = { mode: "new"; parentId: number | null } | { mode: "edit"; id: number };

function TreeCard() {
  const { data: tree } = useCopierTree();
  const { data: fullNodes } = useCopierNodes();
  const { data: status } = useCopierStatus();
  const { run, error, busy } = useAction();
  const updateNode = useUpdateCopierNode();
  const deleteNode = useDeleteCopierNode();
  const [formTarget, setFormTarget] = useState<FormTarget | null>(null);
  const [cmdResult, setCmdResult] = useState<CmdResult | null>(null);
  const [posOpen, setPosOpen] = useState<Set<number>>(new Set());

  const togglePositions = (id: number) =>
    setPosOpen((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });

  const nodes = tree ?? [];
  const childrenOf = new Map<number, CopierTreeNode[]>();
  for (const n of nodes) {
    if (n.parent_id === null) continue;
    if (!childrenOf.has(n.parent_id)) childrenOf.set(n.parent_id, []);
    childrenOf.get(n.parent_id)!.push(n);
  }
  const roots = nodes.filter((n) => n.parent_id === null);

  const toggle = (node: CopierTreeNode, enabled: boolean) =>
    run(() => updateNode.mutateAsync({ id: node.id, data: { enabled } }));
  const remove = (node: CopierTreeNode) => {
    if (!confirm(`Delete node "${node.name}"? Open copies stay on the account.`)) return;
    run(() => deleteNode.mutateAsync(node.id));
  };
  const runCommand = (cmd: "test_connection" | "resync_node", nodeId: number) =>
    run(async () => {
      setCmdResult(null);
      setCmdResult({ nodeId, text: await runCopierCommand(cmd, { node_id: nodeId }) });
    });

  const editingId: number | null = formTarget && formTarget.mode === "edit" ? formTarget.id : null;
  const editingFull: CopierNode | null = editingId !== null
    ? (fullNodes ?? []).find((n) => n.id === editingId) ?? null
    : null;
  const showForm = formTarget !== null && (formTarget.mode === "new" || editingFull !== null);
  const formKey = formTarget === null ? ""
    : formTarget.mode === "new" ? `new-${formTarget.parentId ?? "root"}` : `edit-${formTarget.id}`;
  const formDefaultParent = formTarget && formTarget.mode === "new" ? formTarget.parentId : null;
  const formEditing = formTarget && formTarget.mode === "edit" ? editingFull : null;

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle>Copy tree</CardTitle>
        <Button size="sm" onClick={() => setFormTarget({ mode: "new", parentId: null })}>Add node</Button>
      </CardHeader>
      <CardContent className="space-y-3">
        {showForm && (
          <NodeForm key={formKey} tree={nodes} editing={formEditing}
                    defaultParentId={formDefaultParent} onDone={() => setFormTarget(null)} />
        )}
        {error && <p className="text-sm text-destructive">{error}</p>}
        {nodes.length === 0 && !showForm && (
          <p className="text-sm text-muted-foreground">No nodes configured yet.</p>
        )}
        {nodes.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-muted-foreground">
                <tr>
                  <th className="py-2">Name</th><th>Account</th><th>Risk %</th>
                  <th>Mode</th><th>Daemon</th><th>Open copies</th><th>Enabled</th><th></th>
                </tr>
              </thead>
              <tbody>
                {roots.map((r) => (
                  <NodeRow key={r.id} node={r} depth={0} childrenOf={childrenOf}
                           status={status} busy={busy} ancestorDisabled={false}
                           onToggle={toggle}
                           onEdit={(id) => setFormTarget({ mode: "edit", id })}
                           onDelete={remove}
                           onAddChild={(parentId) => setFormTarget({ mode: "new", parentId })}
                           onTest={(id) => runCommand("test_connection", id)}
                           onResync={(id) => runCommand("resync_node", id)}
                           cmdResult={cmdResult}
                           posOpen={posOpen} onTogglePositions={togglePositions} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

/** Inline editor for a map row's entry offset. Commits on Enter/blur; the
 *  key at the call site re-seeds local state once the server confirms. */
function OffsetCell({ row, onSave }: {
  row: CopierSymbolMapRow; onSave: (v: number) => void;
}) {
  const [val, setVal] = useState(String(row.entry_offset ?? 0));
  const commit = () => {
    const n = Number(val);
    if (!Number.isFinite(n)) { setVal(String(row.entry_offset ?? 0)); return; }
    if (n !== row.entry_offset) onSave(n);
  };
  return (
    <input
      type="number" step="0.01" aria-label="entry offset"
      title="Entry offset: buys +X, sells −X (X>0 = fills easier). 0 = off. Master 4010 sell + X 0.2 → child 4009.8."
      className="w-20 border rounded px-1 py-0.5 text-xs bg-transparent"
      value={val}
      onChange={(e) => setVal(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }}
    />
  );
}

function SymbolMapEditor({ tree, rows, unmapped }:
  { tree: CopierTreeNode[]; rows: CopierSymbolMapRow[]; unmapped: string[] }) {
  const children = tree.filter((n) => n.parent_id !== null);   // only non-root nodes map symbols
  const [nodeId, setNodeId] = useState<string>(children[0] ? String(children[0].id) : "");
  const [parentSym, setParentSym] = useState("");
  const [localSym, setLocalSym] = useState("");
  const [normalize, setNormalize] = useState(false);
  const [offset, setOffset] = useState("");
  const upsert = useUpsertCopierSymbolMap();
  const del = useDeleteCopierSymbolMap();
  const nodeName = (id: number) => tree.find((n) => n.id === id)?.name ?? `#${id}`;
  const offsetNum = offset.trim() === "" ? 0 : Number(offset);
  const canAdd = !!nodeId && parentSym.trim().length > 0 && localSym.trim().length > 0
    && Number.isFinite(offsetNum);
  const add = () => {
    if (!canAdd) return;
    upsert.mutate(
      { node_id: Number(nodeId), parent_symbol: parentSym.trim(), local_symbol: localSym.trim(),
        normalize_price: normalize, entry_offset: offsetNum },
      { onSuccess: () => { setParentSym(""); setLocalSym(""); setNormalize(false); setOffset(""); } },
    );
  };
  return (
    <div>
      <p className="font-medium mb-1">Symbol map ({rows.length})</p>
      {rows.map((r) => (
        <p key={r.id} className="text-muted-foreground flex items-center gap-2">
          <span>{nodeName(r.node_id)}: {r.parent_symbol} → {r.local_symbol} ({r.source})</span>
          {/* Row controls freeze while a save is in flight: an OffsetCell
              blur-commit + immediate click on ⇄/× would otherwise fire a
              second whole-row write with the stale cached row (lost update). */}
          <button type="button" aria-label="toggle price normalization"
                  disabled={upsert.isPending || del.isPending}
                  title="Normalize prices: translate pending price / SL / TP into this node's quote basis (for symbols whose brokers quote different levels, e.g. indices). Toggling marks the row manual."
                  className={r.normalize_price ? "text-primary font-medium" : "opacity-40 hover:opacity-100"}
                  onClick={() => upsert.mutate({ node_id: r.node_id, parent_symbol: r.parent_symbol,
                                                 local_symbol: r.local_symbol,
                                                 normalize_price: !r.normalize_price,
                                                 entry_offset: r.entry_offset })}>
            ⇄{r.normalize_price ? " norm" : ""}
          </button>
          <OffsetCell key={`${r.id}:${r.entry_offset}`} row={r}
            onSave={(v) => upsert.mutate({ node_id: r.node_id, parent_symbol: r.parent_symbol,
                                           local_symbol: r.local_symbol,
                                           normalize_price: r.normalize_price,
                                           entry_offset: v })} />
          <button type="button" aria-label="delete mapping"
                  disabled={upsert.isPending || del.isPending}
                  className="text-destructive hover:underline disabled:opacity-40"
                  onClick={() => del.mutate(r.id)}>×</button>
        </p>
      ))}
      {children.length === 0 ? (
        <p className="text-muted-foreground text-xs mt-1">
          Add a non-root node first — a mapping tells one node what its parent&apos;s symbol is called on its own broker.
        </p>
      ) : (
        <div className="mt-2 flex flex-wrap items-end gap-2">
          <div className="space-y-1">
            <Label className="text-xs">Node</Label>
            <Select value={nodeId} items={children.map((n) => ({ value: String(n.id), label: n.name }))}
                    onValueChange={(v) => { if (v) setNodeId(v); }}>
              <SelectTrigger className="w-32"><SelectValue /></SelectTrigger>
              <SelectContent>
                {children.map((n) => (
                  <SelectItem key={n.id} value={String(n.id)} label={n.name}>{n.name}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-1">
            <Label className="text-xs">Master symbol</Label>
            <Input className="w-36" list="copier-unmapped" placeholder="US100.cash"
                   value={parentSym} onChange={(e) => setParentSym(e.target.value)} />
            <datalist id="copier-unmapped">{unmapped.map((s) => <option key={s} value={s} />)}</datalist>
          </div>
          <div className="space-y-1">
            <Label className="text-xs">Symbol on this node</Label>
            <Input className="w-36" placeholder="e.g. NAS100"
                   value={localSym} onChange={(e) => setLocalSym(e.target.value)} />
          </div>
          <div className="space-y-1">
            <Label className="text-xs">Entry offset</Label>
            <Input className="w-24" type="number" step="0.01" placeholder="0.00"
                   title="Buys +X, sells −X (X>0 = fills easier). 0 = off."
                   value={offset} onChange={(e) => setOffset(e.target.value)} />
          </div>
          <label className="flex items-center gap-1 text-xs pb-2 cursor-pointer select-none"
                 title="Translate pending price / SL / TP into this node's quote basis (for indices whose brokers quote different levels)">
            <input type="checkbox" checked={normalize}
                   onChange={(e) => setNormalize(e.target.checked)} />
            normalize price
          </label>
          <Button size="sm" disabled={!canAdd || upsert.isPending} onClick={add}>Add mapping</Button>
        </div>
      )}
      {upsert.isError && <p className="text-destructive text-xs mt-1">Failed to save mapping — check the node, symbol names and entry offset.</p>}
    </div>
  );
}

function ProblemsCard({ tree }: { tree: CopierTreeNode[] }) {
  const { run, error, busy } = useAction();
  const { data: status } = useCopierStatus();
  const { data: symbolMap } = useCopierSymbolMap();
  const [missedResult, setMissedResult] = useState<string | null>(null);
  const nodeName = (id: number) => tree.find((n) => n.id === id)?.name ?? `#${id}`;
  const closeOrphans = (nodeId: number) => {
    if (!confirm("Close ALL orphan positions on this node at market?")) return;
    // Fire-and-forget: the effect shows up in the status/orphans refetch.
    run(() => api.post("/admin/copier/command", { cmd: "close_orphans", args: { node_id: nodeId } }));
  };
  const orphanNodes = [...new Set((status?.orphans ?? []).map((o) => o.node_id))];

  // Missed, grouped per child node; each entry enriched with the live master
  // position (direction / volume / price) from the PARENT's heartbeat.
  const missed = status?.missed ?? [];
  const missedByChild = new Map<number, typeof missed>();
  for (const m of missed) {
    if (!missedByChild.has(m.node_id)) missedByChild.set(m.node_id, []);
    missedByChild.get(m.node_id)!.push(m);
  }
  const parentIdOf = (childId: number) => tree.find((n) => n.id === childId)?.parent_id ?? null;
  const masterPosition = (childId: number, ticket: number): CopierLivePosition | undefined => {
    const pid = parentIdOf(childId);
    if (pid === null) return undefined;
    const comp = status?.components.find((c) => c.component === `node_${pid}`);
    return (comp?.detail as CopierComponentDetail | null)?.positions?.find((p) => p.ticket === ticket);
  };
  const copyMissed = (childId: number, count: number) => {
    const pid = parentIdOf(childId);
    if (pid === null) return;
    if (!confirm(`Copy ${count} missed trade(s) to "${nodeName(childId)}" at market?`)) return;
    run(async () => {
      setMissedResult(null);
      setMissedResult(`${nodeName(childId)}: ${await runCopierCommand(
        "copy_missed", { node_id: pid, child_id: childId })}`);
    });
  };
  return (
    <Card>
      <CardHeader><CardTitle>Mappings & problems</CardTitle></CardHeader>
      <CardContent className="space-y-4 text-sm">
        {error && <p className="text-destructive">{error}</p>}
        <div>
          <p className="font-medium mb-1">Unmapped symbols ({status?.unmapped_symbols.length ?? 0})</p>
          <p className="text-muted-foreground break-words">
            {(status?.unmapped_symbols ?? []).join(", ") || "none — all symbols resolve"}
          </p>
        </div>
        <div>
          <p className="font-medium mb-1">Orphans ({status?.orphans.length ?? 0}) — parent side is gone</p>
          {(status?.orphans ?? []).map((o) => (
            <p key={o.id} className="text-muted-foreground">
              {nodeName(o.node_id)} · {o.symbol} · parent #{o.parent_ticket} → node #{o.node_ticket ?? "—"}
            </p>
          ))}
          {orphanNodes.map((nid) => (
            <Button key={nid} size="sm" variant="destructive" className="mt-2 mr-2"
                    disabled={busy} onClick={() => closeOrphans(nid)}>
              Close orphans on {nodeName(nid)}
            </Button>
          ))}
        </div>
        <div>
          <p className="font-medium mb-1">Missed ({missed.length}) — on master, absent on node</p>
          {missed.length === 0 && (
            <p className="text-muted-foreground">none — every master position has a live copy</p>
          )}
          {[...missedByChild.entries()].map(([childId, rows]) => (
            <div key={childId} className="mb-2">
              {rows.map((m) => {
                const live = masterPosition(childId, m.parent_ticket);
                const dir = live ? (POSITION_TYPE[live.type] ?? String(live.type)) : null;
                const vol = live?.volume ?? m.parent_volume;
                return (
                  <p key={m.id} className="text-muted-foreground">
                    {nodeName(m.node_id)} · {m.symbol}
                    {dir && <span className={live!.type === 0 ? " text-green-500" : " text-red-500"}> {dir}</span>}
                    {vol != null && ` ${fmtNum(vol, 2)} lots`}
                    {live && ` @ ${fmtNum(live.price_open, 5)}`}
                    {" · parent #"}{m.parent_ticket}
                  </p>
                );
              })}
              <Button size="sm" variant="outline" className="mt-1"
                      disabled={busy || !status?.armed}
                      title={status?.armed ? undefined
                        : "Arm the copier first — copying needs the global switch"}
                      onClick={() => copyMissed(childId, rows.length)}>
                Copy {rows.length} missed → {nodeName(childId)}
              </Button>
            </div>
          ))}
          {missedResult && (
            <p className="text-xs text-muted-foreground break-all mt-1">{missedResult}</p>
          )}
        </div>
        <SymbolMapEditor tree={tree} rows={symbolMap ?? []} unmapped={status?.unmapped_symbols ?? []} />
      </CardContent>
    </Card>
  );
}

function LogCard({ tree }: { tree: CopierTreeNode[] }) {
  const [page, setPage] = useState(1);
  const [errorsOnly, setErrorsOnly] = useState(false);
  const [nodeFilter, setNodeFilter] = useState<string>("__all__");
  const nodeId = nodeFilter === "__all__" ? undefined : Number(nodeFilter);
  const { data } = useCopierLog(page, errorsOnly, nodeId);
  const nodeName = (id: number | null) => id === null ? "—" : (tree.find((n) => n.id === id)?.name ?? `#${id}`);
  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between flex-wrap gap-2">
        <CardTitle>Copy log</CardTitle>
        <div className="flex items-center gap-3 text-sm">
          <Select
            value={nodeFilter}
            items={[{ value: "__all__", label: "All nodes" }, ...tree.map((n) => ({ value: String(n.id), label: n.name }))]}
            onValueChange={(v) => { if (v) { setNodeFilter(v); setPage(1); } }}
          >
            <SelectTrigger className="w-40"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="__all__" label="All nodes">All nodes</SelectItem>
              {tree.map((n) => (
                <SelectItem key={n.id} value={String(n.id)} label={n.name}>{n.name}</SelectItem>
              ))}
            </SelectContent>
          </Select>
          <span className="text-muted-foreground">Errors only</span>
          <Switch checked={errorsOnly} onCheckedChange={(v) => { setErrorsOnly(v); setPage(1); }} />
        </div>
      </CardHeader>
      <CardContent>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-muted-foreground">
              <tr><th className="py-2">Time</th><th>Event</th><th>Symbol</th>
                  <th>Parent #</th><th>Node</th><th>Retcode</th><th>Latency</th><th>Error</th></tr>
            </thead>
            <tbody>
              {(data?.items ?? []).map((r) => (
                <tr key={r.id} className={`border-t ${r.error ? "text-red-500" : ""}`}>
                  <td className="py-1 whitespace-nowrap">{new Date(r.created_at).toLocaleString()}</td>
                  <td>{r.event}{r.clamped ? " (clamped)" : ""}</td>
                  <td>{r.symbol ?? "—"}</td>
                  <td>{r.parent_ticket ?? "—"}</td>
                  <td>{nodeName(r.node_id)}</td>
                  <td>{r.retcode ?? "—"}</td>
                  <td>{r.latency_ms != null ? `${r.latency_ms} ms` : "—"}</td>
                  <td className="max-w-[240px] truncate" title={r.error ?? ""}>{r.error ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="flex items-center gap-2 mt-3">
          <Button size="sm" variant="outline" disabled={page <= 1}
                  onClick={() => setPage(page - 1)}>Prev</Button>
          <span className="text-sm text-muted-foreground">
            page {page} · {data?.total ?? 0} rows
          </span>
          <Button size="sm" variant="outline"
                  disabled={(data?.total ?? 0) <= page * COPIER_LOG_PAGE_SIZE}
                  onClick={() => setPage(page + 1)}>Next</Button>
        </div>
      </CardContent>
    </Card>
  );
}

export default function CopierPage() {
  const { data: status } = useCopierStatus();
  const { data: tree } = useCopierTree();
  const arm = useCopierArm();
  const nodes = tree ?? [];

  return (
    <div className="p-4 sm:p-8 space-y-6">
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div className="flex items-center gap-3">
          <h1 className="text-2xl font-bold">Trade Copier</h1>
          {status && (
            !status.armed
              ? <Badge variant="secondary">DISARMED</Badge>
              : status.daemon_alive
                ? <Badge variant="default">ARMED · RUNNING</Badge>
                : <Badge variant="destructive">ARMED · DAEMON DOWN</Badge>
          )}
        </div>
        <div className="flex flex-col items-end gap-1">
          <Button size="lg" variant={status?.armed ? "destructive" : "default"}
                  disabled={arm.isPending || !status}
                  onClick={() => arm.mutate(!status?.armed)}>
            {status?.armed ? "Disarm copier" : "Arm copier"}
          </Button>
          {arm.isError && <p className="text-xs text-destructive">{extractErrorDetail(arm.error)}</p>}
        </div>
      </div>
      <p className="text-xs text-muted-foreground">
        Copying needs BOTH this global switch armed AND each node — and every ancestor above it —
        enabled. Arming globally while a node (or its parent chain) is disabled copies nothing for it.
      </p>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {(status?.components ?? []).map((c) => {
          const d = c.detail as CopierComponentDetail | null;
          return (
            <Card key={c.component}>
              <CardContent className="pt-6">
                <div className="flex items-center justify-between">
                  <p className="font-medium">{componentLabel(c.component, nodes)}</p>
                  <StateBadge state={c.state} stale={c.stale} />
                </div>
                <p className="text-xs text-muted-foreground mt-2">
                  {/* A stale beat can be days old — show the full date so it can't
                      be mistaken for one that stopped earlier today. */}
                  beat: {c.stale
                    ? new Date(c.last_beat).toLocaleString()
                    : new Date(c.last_beat).toLocaleTimeString()}
                  {d?.equity != null && ` · equity ${d.equity}`}
                  {d?.error && ` · ${d.error}`}
                </p>
              </CardContent>
            </Card>
          );
        })}
      </div>
      <TreeCard />
      <ProblemsCard tree={nodes} />
      <LogCard tree={nodes} />
    </div>
  );
}
