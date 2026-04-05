"use client";
import { useState } from "react";
import Link from "next/link";
import { useAdminUsers } from "@/lib/queries";
import { useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Search, ChevronLeft, ChevronRight, Check } from "lucide-react";
import { format } from "date-fns";

const PLAN_STYLES: Record<string, string> = {
  free: "bg-muted text-muted-foreground",
  gold: "bg-yellow-900/50 text-yellow-400",
  max: "bg-violet-900/50 text-violet-400",
};

function PlanCell({ userId, plan }: { userId: number; plan: string }) {
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const qc = useQueryClient();

  async function changePlan(newPlan: string) {
    setLoading(true);
    try {
      await api.patch(`/admin/subscriptions/${userId}`, { plan: newPlan });
      qc.invalidateQueries({ queryKey: ["admin", "users"] });
      qc.invalidateQueries({ queryKey: ["admin", "stats"] });
    } finally {
      setLoading(false);
      setOpen(false);
    }
  }

  return (
    <td className="p-3 text-center">
      <div className="relative inline-block">
        <button onClick={() => setOpen(!open)} disabled={loading}>
          <Badge className={`border-transparent text-xs cursor-pointer hover:opacity-80 ${PLAN_STYLES[plan] || PLAN_STYLES.free}`}>
            {plan.toUpperCase()}
          </Badge>
        </button>
        {open && (
          <div className="absolute top-full left-1/2 -translate-x-1/2 mt-1 z-50 rounded-lg border border-border bg-popover shadow-xl p-1 w-28">
            {["free", "gold", "max"].map((p) => (
              <button
                key={p}
                onClick={() => changePlan(p)}
                className={`flex items-center justify-between w-full px-2 py-1.5 rounded-md text-xs transition-colors ${plan === p ? "bg-accent font-semibold" : "hover:bg-accent"}`}
              >
                <span className={p === "gold" ? "text-yellow-400" : p === "max" ? "text-violet-400" : ""}>{p.toUpperCase()}</span>
                {plan === p && <Check size={12} />}
              </button>
            ))}
          </div>
        )}
      </div>
    </td>
  );
}

function DateCell({ userId, value, field }: { userId: number; value: string | null; field: "current_period_end" }) {
  const [editing, setEditing] = useState(false);
  const [dateValue, setDateValue] = useState(value ? value.split("T")[0] : "");
  const [loading, setLoading] = useState(false);
  const qc = useQueryClient();

  async function save() {
    setLoading(true);
    try {
      await api.patch(`/admin/subscriptions/${userId}`, {
        [field]: dateValue ? `${dateValue}T23:59:59` : null,
      });
      qc.invalidateQueries({ queryKey: ["admin", "users"] });
    } finally {
      setLoading(false);
      setEditing(false);
    }
  }

  if (editing) {
    return (
      <td className="p-3 text-center">
        <span className="flex items-center justify-center gap-1">
          <input type="date" value={dateValue} onChange={(e) => setDateValue(e.target.value)}
            className="bg-transparent border border-border rounded px-1 py-0.5 text-xs w-32" />
          <button onClick={save} disabled={loading} className="text-green-400 hover:text-green-300"><Check size={12} /></button>
        </span>
      </td>
    );
  }

  return (
    <td className="p-3 text-center">
      <button onClick={() => setEditing(true)} className="text-xs text-muted-foreground hover:text-foreground transition-colors">
        {value ? format(new Date(value), "dd.MM.yyyy") : "—"}
      </button>
    </td>
  );
}

function ManualCell({ userId, value }: { userId: number; value: boolean }) {
  const [loading, setLoading] = useState(false);
  const qc = useQueryClient();

  async function toggle() {
    setLoading(true);
    try {
      await api.patch(`/admin/subscriptions/${userId}`, { manual_override: !value });
      qc.invalidateQueries({ queryKey: ["admin", "users"] });
    } finally {
      setLoading(false);
    }
  }

  return (
    <td className="p-3 text-center">
      <button onClick={toggle} disabled={loading} className="text-xs" title="Skip Stripe sync">
        {value ? <Check size={14} className="text-green-400 mx-auto" /> : <span className="text-muted-foreground">—</span>}
      </button>
    </td>
  );
}

export default function AdminUsersPage() {
  const [search, setSearch] = useState("");
  const [searchInput, setSearchInput] = useState("");
  const [page, setPage] = useState(1);
  const { data, isLoading } = useAdminUsers(page, search);

  function handleSearch(e: React.FormEvent) {
    e.preventDefault();
    setSearch(searchInput);
    setPage(1);
  }

  return (
    <div className="p-6 space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-bold">Users</h2>
          <p className="text-sm text-muted-foreground">{data?.total ?? 0} total</p>
        </div>
        <form onSubmit={handleSearch} className="flex gap-2">
          <Input value={searchInput} onChange={(e) => setSearchInput(e.target.value)}
            placeholder="Search by username or email..." className="w-64" />
          <Button type="submit" variant="outline" size="sm"><Search size={14} /></Button>
        </form>
      </div>
      <Card>
        <CardContent className="p-0">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-muted-foreground text-xs">
                <th className="text-left p-3">Username</th>
                <th className="text-left p-3">Email</th>
                <th className="text-center p-3">Verified</th>
                <th className="text-center p-3">Admin</th>
                <th className="text-center p-3">Plan</th>
                <th className="text-center p-3">Plan Start</th>
                <th className="text-center p-3">Plan End</th>
                <th className="text-center p-3">Manual</th>
                <th className="text-right p-3">Accounts</th>
                <th className="text-right p-3">Trades</th>
                <th className="text-left p-3">Registered</th>
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                <tr><td colSpan={11} className="text-center p-8 text-muted-foreground">Loading...</td></tr>
              ) : data?.items.length === 0 ? (
                <tr><td colSpan={11} className="text-center p-8 text-muted-foreground">No users found</td></tr>
              ) : data?.items.map((u) => (
                <tr key={u.id} className="border-b border-border/50 hover:bg-muted/50 transition-colors">
                  <td className="p-3">
                    <Link href={`/admin/users/${u.id}`} className="font-medium hover:text-primary">{u.username}</Link>
                  </td>
                  <td className="p-3 text-muted-foreground">{u.email}</td>
                  <td className="p-3 text-center">
                    {u.is_verified ? <Badge className="bg-green-900/50 text-green-400 border-transparent">Yes</Badge> : <Badge variant="outline">No</Badge>}
                  </td>
                  <td className="p-3 text-center">
                    {u.is_admin ? <Badge className="bg-red-900/50 text-red-400 border-transparent">Admin</Badge> : <span className="text-muted-foreground">—</span>}
                  </td>
                  <PlanCell userId={u.id} plan={u.plan || "free"} />
                  <td className="p-3 text-center text-xs text-muted-foreground">
                    {u.plan_start ? format(new Date(u.plan_start), "dd.MM.yyyy") : "—"}
                  </td>
                  <DateCell userId={u.id} value={u.plan_end} field="current_period_end" />
                  <ManualCell userId={u.id} value={u.manual_override} />
                  <td className="p-3 text-right">{u.account_count}</td>
                  <td className="p-3 text-right">{u.trade_count}</td>
                  <td className="p-3 text-muted-foreground text-xs">{format(new Date(u.created_at), "dd.MM.yyyy")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>
      {data && data.pages > 1 && (
        <div className="flex items-center justify-center gap-2">
          <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}><ChevronLeft size={14} /></Button>
          <span className="text-sm text-muted-foreground">Page {page} of {data.pages}</span>
          <Button variant="outline" size="sm" disabled={page >= data.pages} onClick={() => setPage(page + 1)}><ChevronRight size={14} /></Button>
        </div>
      )}
    </div>
  );
}
