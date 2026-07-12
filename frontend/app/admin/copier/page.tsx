"use client";
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import {
  COPIER_LOG_PAGE_SIZE, CopierSlave, useCopierLog, useCopierMaster,
  useCopierSlaves, useCopierStatus, useCopierSymbolMap,
} from "@/lib/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";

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
      const ax = e as { response?: { data?: { detail?: unknown } } };
      const detail = ax.response?.data?.detail;
      setError(typeof detail === "string" ? detail : "Request failed");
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

function MasterCard() {
  const { run, error, busy } = useAction();
  const { data: master } = useCopierMaster();
  const { data: status } = useCopierStatus();
  const [form, setForm] = useState({ terminal_path: "", login: "", server: "", investor_password: "" });
  const [editing, setEditing] = useState(false);

  const save = () =>
    run(async () => {
      if (!form.login.trim()) fail("Login is required");
      await api.put("/admin/copier/master", {
        terminal_path: form.terminal_path, login: Number(form.login),
        server: form.server, investor_password: form.investor_password || null,
        auto_close_orphans: master?.auto_close_orphans ?? false,
      });
      setEditing(false);
    });
  const toggle = (enabled: boolean) =>
    run(() => api.post("/admin/copier/toggle", { enabled }));
  const startEdit = () => {
    if (master) setForm({ terminal_path: master.terminal_path, login: String(master.login),
                          server: master.server, investor_password: "" });
    setEditing(true);
  };

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle>Master</CardTitle>
        {master && (
          <div className="flex items-center gap-2">
            <span className="text-sm text-muted-foreground">Copier enabled</span>
            <Switch checked={status?.master?.enabled ?? false}
                    onCheckedChange={toggle} disabled={busy} />
          </div>
        )}
      </CardHeader>
      <CardContent className="space-y-3">
        {!editing && (
          <div className="flex items-center justify-between">
            <p className="text-sm text-muted-foreground">
              {master ? `${master.login} @ ${master.server}` : "Not configured"}
            </p>
            <Button variant="outline" size="sm" onClick={startEdit}>
              {master ? "Edit" : "Configure"}
            </Button>
          </div>
        )}
        {editing && (
          <div className="grid grid-cols-2 gap-3">
            <Field label="Terminal path (terminal64.exe)" value={form.terminal_path}
                   onChange={(v) => setForm({ ...form, terminal_path: v })} />
            <Field label="Login" value={form.login}
                   onChange={(v) => setForm({ ...form, login: v })} />
            <Field label="Server" value={form.server}
                   onChange={(v) => setForm({ ...form, server: v })} />
            <Field label="Investor password (empty = keep)" type="password"
                   value={form.investor_password}
                   onChange={(v) => setForm({ ...form, investor_password: v })} />
            <div className="col-span-2 flex gap-2">
              <Button size="sm" onClick={save} disabled={busy}>Save</Button>
              <Button size="sm" variant="outline" onClick={() => setEditing(false)}>Cancel</Button>
            </div>
          </div>
        )}
        {error && <p className="text-sm text-destructive">{error}</p>}
      </CardContent>
    </Card>
  );
}

function SlaveEditor({ slave, onDone }: { slave: CopierSlave | null; onDone: () => void }) {
  const { run, error, busy } = useAction();
  const [form, setForm] = useState({
    name: slave?.name ?? "", terminal_path: slave?.terminal_path ?? "",
    login: slave ? String(slave.login) : "", server: slave?.server ?? "",
    password: "", risk_pct: slave ? String(slave.risk_pct) : "100",
    deviation_points: slave ? String(slave.deviation_points) : "20",
  });
  const save = () =>
    run(async () => {
      if (!form.login.trim()) fail("Login is required");
      const body = { name: form.name, terminal_path: form.terminal_path,
                     login: Number(form.login), server: form.server,
                     password: form.password || null, risk_pct: Number(form.risk_pct),
                     deviation_points: Number(form.deviation_points) };
      if (slave) await api.put(`/admin/copier/slaves/${slave.id}`, body);
      else await api.post("/admin/copier/slaves", body);
      onDone();
    });
  return (
    <div className="grid grid-cols-2 gap-3 border rounded-lg p-4">
      <Field label="Name" value={form.name} onChange={(v) => setForm({ ...form, name: v })} />
      <Field label="Terminal path" value={form.terminal_path}
             onChange={(v) => setForm({ ...form, terminal_path: v })} />
      <Field label="Login" value={form.login} onChange={(v) => setForm({ ...form, login: v })} />
      <Field label="Server" value={form.server} onChange={(v) => setForm({ ...form, server: v })} />
      <Field label={slave ? "Trade password (empty = keep)" : "Trade password"} type="password"
             value={form.password} onChange={(v) => setForm({ ...form, password: v })} />
      <Field label="Risk % of master (100 = 1:1)" value={form.risk_pct}
             onChange={(v) => setForm({ ...form, risk_pct: v })} />
      <Field label="Max deviation (points)" value={form.deviation_points}
             onChange={(v) => setForm({ ...form, deviation_points: v })} />
      {error && <p className="col-span-2 text-sm text-destructive">{error}</p>}
      <div className="col-span-2 flex gap-2">
        <Button size="sm" onClick={save} disabled={busy}>{slave ? "Save" : "Add slave"}</Button>
        <Button size="sm" variant="outline" onClick={onDone}>Cancel</Button>
      </div>
    </div>
  );
}

function SlavesCard() {
  const { run, error, busy } = useAction();
  const { data: slaves } = useCopierSlaves();
  const { data: status } = useCopierStatus();
  const [editing, setEditing] = useState<CopierSlave | null | "new">(null);
  const [testResult, setTestResult] = useState<{ slaveId: number; text: string } | null>(null);

  const toggleSlave = (s: CopierSlave, enabled: boolean) =>
    run(() => api.put(`/admin/copier/slaves/${s.id}`, { enabled }));
  const remove = (s: CopierSlave) => {
    if (!confirm(`Delete slave "${s.name}"? Open copies stay on the account.`)) return;
    run(() => api.delete(`/admin/copier/slaves/${s.id}`));
  };
  const test = (s: CopierSlave) =>
    run(async () => {
      setTestResult(null);
      const { data: cmd } = await api.post<{ id: number }>("/admin/copier/command", {
        cmd: "test_connection", args: { slave_id: s.id },
      });
      // The daemon picks the command up from the DB queue; poll until it
      // reports, or give up after 10 s (daemon probably not running).
      for (let i = 0; i < 10; i++) {
        await new Promise((r) => setTimeout(r, 1000));
        const { data: c } = await api.get<{ status: string; result: unknown }>(
          `/admin/copier/command/${cmd.id}`);
        if (c.status === "done" || c.status === "error") {
          setTestResult({ slaveId: s.id,
                          text: c.result != null ? JSON.stringify(c.result) : c.status });
          return;
        }
      }
      setTestResult({ slaveId: s.id, text: "test enqueued — daemon not running?" });
    });
  const compBadge = (id: number) => {
    const c = status?.components.find((x) => x.component === `slave_${id}`);
    return <StateBadge state={c?.state ?? "—"} stale={c?.stale} />;
  };

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle>Slaves</CardTitle>
        <Button size="sm" onClick={() => setEditing("new")}>Add slave</Button>
      </CardHeader>
      <CardContent className="space-y-3">
        {editing !== null && (
          <SlaveEditor key={editing === "new" ? "new" : editing.id}
                       slave={editing === "new" ? null : editing}
                       onDone={() => setEditing(null)} />
        )}
        {error && <p className="text-sm text-destructive">{error}</p>}
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-muted-foreground">
              <tr>
                <th className="py-2">Name</th><th>Account</th><th>Risk %</th>
                <th>Mode</th><th>Daemon</th><th>Open copies</th><th>Enabled</th><th></th>
              </tr>
            </thead>
            <tbody>
              {(slaves ?? []).map((s) => {
                const st = status?.slaves.find((x) => x.id === s.id);
                return (
                  <tr key={s.id} className="border-t">
                    <td className="py-2 font-medium">{s.name}</td>
                    <td>{s.login} @ {s.server}</td>
                    <td>{s.risk_pct}%</td>
                    <td>{s.margin_mode === "netting"
                          ? <Badge variant="destructive">netting</Badge>
                          : (s.margin_mode ?? "—")}</td>
                    <td>{compBadge(s.id)}</td>
                    <td>{st?.open_copies ?? 0}</td>
                    <td><Switch checked={s.enabled} disabled={busy}
                                onCheckedChange={(v) => toggleSlave(s, v)} /></td>
                    <td className="space-x-1 text-right whitespace-nowrap">
                      <Button size="sm" variant="outline" disabled={busy}
                              onClick={() => test(s)}>Test</Button>
                      <Button size="sm" variant="outline" onClick={() => setEditing(s)}>Edit</Button>
                      <Button size="sm" variant="destructive" disabled={busy}
                              onClick={() => remove(s)}>Delete</Button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {testResult && (
          <p className="text-sm text-muted-foreground break-all">
            Test slave {testResult.slaveId}: {testResult.text}
          </p>
        )}
      </CardContent>
    </Card>
  );
}

function ProblemsCard() {
  const { run, error, busy } = useAction();
  const { data: status } = useCopierStatus();
  const { data: symbolMap } = useCopierSymbolMap();
  const closeOrphans = (slave_id: number) => {
    if (!confirm("Close ALL orphan positions on this slave at market?")) return;
    // Fire-and-forget: the effect shows up in the status/orphans refetch.
    run(() => api.post("/admin/copier/command", { cmd: "close_orphans", args: { slave_id } }));
  };
  const orphanSlaves = [...new Set((status?.orphans ?? []).map((o) => o.slave_id))];
  return (
    <Card>
      <CardHeader><CardTitle>Mappings & problems</CardTitle></CardHeader>
      <CardContent className="space-y-4 text-sm">
        {error && <p className="text-destructive">{error}</p>}
        <div>
          <p className="font-medium mb-1">Unmapped symbols ({status?.unmapped_symbols.length ?? 0})</p>
          <p className="text-muted-foreground">
            {(status?.unmapped_symbols ?? []).join(", ") || "none — all symbols resolve"}
          </p>
        </div>
        <div>
          <p className="font-medium mb-1">Orphans ({status?.orphans.length ?? 0}) — master side is gone</p>
          {(status?.orphans ?? []).map((o) => (
            <p key={o.id} className="text-muted-foreground">
              slave {o.slave_id} · {o.symbol} · master #{o.master_ticket} → slave #{o.slave_ticket}
            </p>
          ))}
          {orphanSlaves.map((sid) => (
            <Button key={sid} size="sm" variant="destructive" className="mt-2 mr-2"
                    disabled={busy} onClick={() => closeOrphans(sid)}>
              Close orphans on slave {sid}
            </Button>
          ))}
        </div>
        <div>
          <p className="font-medium mb-1">Missed ({status?.missed.length ?? 0}) — opened while copier was down, never copied</p>
          {(status?.missed ?? []).map((m) => (
            <p key={m.id} className="text-muted-foreground">
              slave {m.slave_id} · {m.symbol} · master #{m.master_ticket}
            </p>
          ))}
        </div>
        <div>
          <p className="font-medium mb-1">Symbol map ({(symbolMap ?? []).length})</p>
          {(symbolMap ?? []).map((r: { id: number; slave_id: number; master_symbol: string; slave_symbol: string; source: string }) => (
            <p key={r.id} className="text-muted-foreground">
              slave {r.slave_id}: {r.master_symbol} → {r.slave_symbol} ({r.source})
            </p>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}

function LogCard() {
  const [page, setPage] = useState(1);
  const [errorsOnly, setErrorsOnly] = useState(false);
  const { data } = useCopierLog(page, errorsOnly);
  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle>Copy log</CardTitle>
        <div className="flex items-center gap-2 text-sm">
          <span className="text-muted-foreground">Errors only</span>
          <Switch checked={errorsOnly} onCheckedChange={(v) => { setErrorsOnly(v); setPage(1); }} />
        </div>
      </CardHeader>
      <CardContent>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-muted-foreground">
              <tr><th className="py-2">Time</th><th>Event</th><th>Symbol</th>
                  <th>Master #</th><th>Slave</th><th>Retcode</th><th>Latency</th><th>Error</th></tr>
            </thead>
            <tbody>
              {(data?.items ?? []).map((r) => (
                <tr key={r.id} className={`border-t ${r.error ? "text-red-500" : ""}`}>
                  <td className="py-1 whitespace-nowrap">{new Date(r.created_at).toLocaleString()}</td>
                  <td>{r.event}{r.clamped ? " (clamped)" : ""}</td>
                  <td>{r.symbol ?? "—"}</td>
                  <td>{r.master_ticket ?? "—"}</td>
                  <td>{r.slave_id ?? "master"}</td>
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
  return (
    <div className="p-8 space-y-6">
      <div className="flex items-center gap-3">
        <h1 className="text-2xl font-bold">Trade Copier</h1>
        {status?.master && (
          !status.master.enabled
            ? <Badge variant="secondary">STOPPED</Badge>
            : status.daemon_alive
              ? <Badge variant="default">RUNNING</Badge>
              : <Badge variant="destructive">ENABLED · DAEMON DOWN</Badge>
        )}
      </div>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {(status?.components ?? []).map((c) => (
          <Card key={c.component}>
            <CardContent className="pt-6">
              <div className="flex items-center justify-between">
                <p className="font-medium">{c.component}</p>
                <StateBadge state={c.state} stale={c.stale} />
              </div>
              <p className="text-xs text-muted-foreground mt-2">
                beat: {new Date(c.last_beat).toLocaleTimeString()}
                {c.detail?.equity != null && ` · equity ${c.detail.equity}`}
                {c.detail?.positions != null && ` · pos ${c.detail.positions}`}
              </p>
            </CardContent>
          </Card>
        ))}
      </div>
      <MasterCard />
      <SlavesCard />
      <ProblemsCard />
      <LogCard />
    </div>
  );
}
