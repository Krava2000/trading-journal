"use client";
import { useState } from "react";
import Link from "next/link";
import { useAdminUsers, useDemoLoginsToday, type AdminUsersSort, type SortDir } from "@/lib/queries";
import { useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Search, ChevronLeft, ChevronRight, Check, Handshake, ArrowUp, ArrowDown, ChevronsUpDown } from "lucide-react";
import { format } from "date-fns";

const PLAN_STYLES: Record<string, string> = {
  free: "bg-muted text-muted-foreground",
  pro: "bg-violet-900/50 text-violet-400",
};

function timeAgo(iso: string | null): string {
  if (!iso) return "—";
  const diff = (Date.now() - new Date(iso).getTime()) / 1000;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  if (diff < 30 * 86400) return `${Math.floor(diff / 86400)}d ago`;
  return format(new Date(iso), "dd.MM.yyyy");
}

function PlanCell({ userId, plan }: { userId: number; plan: string }) {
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
    }
  }

  return (
    <td className="p-3 text-center">
      <div className="flex items-center justify-center gap-1">
        {["free", "pro"].map((p) => (
          <button
            key={p}
            onClick={() => changePlan(p)}
            disabled={loading}
            className={`px-2 py-0.5 rounded text-[10px] font-bold transition-colors ${
              plan === p
                ? PLAN_STYLES[p] || PLAN_STYLES.free
                : "bg-muted/30 text-muted-foreground hover:bg-muted"
            }`}
          >
            {p.toUpperCase()}
          </button>
        ))}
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
        [field]: dateValue ? `${dateValue}T23:59:59Z` : null,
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
        {value ? value.slice(0, 10).split("-").reverse().join(".") : "—"}
      </button>
    </td>
  );
}

function SortIcon({ col, sort, sortDir }: { col: AdminUsersSort; sort: AdminUsersSort; sortDir: SortDir }) {
  if (sort !== col) {
    // Faded double-arrow tells users the column is sortable before they hover —
    // without this, "Registered" looks like plain text whenever another column
    // is the active sort.
    return <ChevronsUpDown size={11} className="inline ml-1 opacity-40" />;
  }
  return sortDir === "desc" ? <ArrowDown size={11} className="inline ml-1" /> : <ArrowUp size={11} className="inline ml-1" />;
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
  const [sort, setSort] = useState<AdminUsersSort>("created_at");
  const [sortDir, setSortDir] = useState<SortDir>("desc");
  const { data, isLoading } = useAdminUsers(page, search, 20, sort, sortDir);
  const { data: demoCount } = useDemoLoginsToday();

  function handleSearch(e: React.FormEvent) {
    e.preventDefault();
    setSearch(searchInput);
    setPage(1);
  }

  function toggleSort(col: AdminUsersSort) {
    if (sort === col) {
      setSortDir((d) => (d === "desc" ? "asc" : "desc"));
    } else {
      setSort(col);
      setSortDir("desc");
    }
    setPage(1);
  }

  return (
    <div className="p-3 sm:p-6 space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div className="flex flex-wrap items-end gap-x-4 gap-y-2">
          <div>
            <h2 className="text-xl font-bold">Users</h2>
            <p className="text-sm text-muted-foreground">{data?.total ?? 0} total</p>
          </div>
          <Badge variant="outline" className="mb-0.5 font-normal whitespace-nowrap">
            Demo logins today: <span className="font-semibold ml-1">{demoCount?.count ?? 0}</span>
          </Badge>
        </div>
        <form onSubmit={handleSearch} className="flex gap-2 w-full sm:w-auto">
          <Input value={searchInput} onChange={(e) => setSearchInput(e.target.value)}
            placeholder="Search by username or email..." className="flex-1 sm:w-64" />
          <Button type="submit" variant="outline" size="sm" className="shrink-0"><Search size={14} /></Button>
        </form>
      </div>
      <Card>
        <CardContent className="p-0 overflow-x-auto">
          <table className="w-full text-sm min-w-[1100px]">
            <thead>
              <tr className="border-b border-border text-muted-foreground text-xs">
                <th className="text-left p-3">Username</th>
                <th className="text-left p-3">Email</th>
                <th className="text-center p-3">Verified</th>
                <th className="text-center p-3">Admin</th>
                <th className="text-center p-3">Plan</th>
                <th className="text-center p-3">Plan Start</th>
                <th className="text-center p-3">Plan End</th>
                <th className="text-center p-3" title="Sort: paying users (Stripe / crypto) first, then admin-granted, then free">
                  <button onClick={() => toggleSort("source")} className="hover:text-foreground transition-colors">
                    Source<SortIcon col="source" sort={sort} sortDir={sortDir} />
                  </button>
                </th>
                <th className="text-right p-3">Accounts</th>
                <th className="text-right p-3">Trades</th>
                <th className="text-right p-3" title="Distinct UTC days the user opened the app since the feature rolled out">
                  <button onClick={() => toggleSort("active_days")} className="hover:text-foreground transition-colors">
                    Active days<SortIcon col="active_days" sort={sort} sortDir={sortDir} />
                  </button>
                </th>
                <th className="text-left p-3">
                  <button onClick={() => toggleSort("created_at")} className="hover:text-foreground transition-colors">
                    Registered<SortIcon col="created_at" sort={sort} sortDir={sortDir} />
                  </button>
                </th>
                <th className="text-left p-3">
                  <button onClick={() => toggleSort("last_activity_at")} className="hover:text-foreground transition-colors">
                    Last activity<SortIcon col="last_activity_at" sort={sort} sortDir={sortDir} />
                  </button>
                </th>
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                <tr><td colSpan={13} className="text-center p-8 text-muted-foreground">Loading...</td></tr>
              ) : data?.items.length === 0 ? (
                <tr><td colSpan={13} className="text-center p-8 text-muted-foreground">No users found</td></tr>
              ) : data?.items.map((u) => (
                <tr key={u.id} className="border-b border-border/50 hover:bg-muted/50 transition-colors">
                  <td className="p-3">
                    <Link href={`/admin/users/${u.id}`} className="font-medium hover:text-primary">{u.username}</Link>
                  </td>
                  <td className="p-3 text-muted-foreground max-w-[180px] truncate" title={u.email}>{u.email}</td>
                  <td className="p-3 text-center">
                    {u.is_verified ? <Badge className="bg-green-900/50 text-green-400 border-transparent">Yes</Badge> : <Badge variant="outline">No</Badge>}
                  </td>
                  <td className="p-3 text-center">
                    <div className="inline-flex items-center justify-center gap-1.5">
                      {u.is_admin && <Badge className="bg-red-900/50 text-red-400 border-transparent">Admin</Badge>}
                      {u.is_partner && (
                        <span title="Partner" className="inline-flex items-center justify-center w-5 h-5 rounded-md bg-violet-900/50 text-violet-400">
                          <Handshake size={12} />
                        </span>
                      )}
                      {!u.is_admin && !u.is_partner && <span className="text-muted-foreground">—</span>}
                    </div>
                  </td>
                  <PlanCell userId={u.id} plan={u.plan || "free"} />
                  <td className="p-3 text-center text-xs text-muted-foreground">
                    {u.plan_start ? format(new Date(u.plan_start), "dd.MM.yyyy") : "—"}
                  </td>
                  <DateCell userId={u.id} value={u.plan_end} field="current_period_end" />
                  <td className="p-3 text-center">
                    {u.payment_source ? (
                      <Badge className={
                        u.payment_source === "stripe" ? "bg-purple-900/50 text-purple-400 border-transparent" :
                        u.payment_source === "crypto" ? "bg-yellow-900/50 text-yellow-400 border-transparent" :
                        u.payment_source === "admin" ? "bg-blue-900/50 text-blue-400 border-transparent" :
                        "bg-muted text-muted-foreground border-transparent"
                      }>{u.payment_source}</Badge>
                    ) : <span className="text-muted-foreground">—</span>}
                  </td>
                  <td className="p-3">
                    <div className="flex items-center justify-end gap-1 flex-wrap">
                      {(u.account_platforms ?? []).length === 0 ? (
                        <span className="text-muted-foreground">0</span>
                      ) : (
                        <>
                          <span className="text-xs text-muted-foreground mr-1">{u.account_count}</span>
                          {(() => {
                            // Collapse duplicates and count per platform so the
                            // admin sees "MT5×2 Binance" instead of three badges
                            // when a user has two MT5 accounts plus a Binance.
                            const counts = (u.account_platforms ?? []).reduce<Record<string, number>>((acc, p) => {
                              acc[p] = (acc[p] ?? 0) + 1;
                              return acc;
                            }, {});
                            const STYLE: Record<string, string> = {
                              mt5: "bg-blue-900/50 text-blue-300 border-transparent",
                              binance: "bg-yellow-900/50 text-yellow-300 border-transparent",
                              bybit: "bg-orange-900/50 text-orange-300 border-transparent",
                              ctrader: "bg-sky-900/50 text-sky-300 border-transparent",
                              manual: "bg-muted text-muted-foreground border-transparent",
                              backtest: "bg-purple-900/50 text-purple-300 border-transparent",
                            };
                            const LABEL: Record<string, string> = {
                              mt5: "MT5", binance: "Binance", bybit: "Bybit",
                              ctrader: "cTrader", manual: "Manual",
                              backtest: "Backtest",
                            };
                            return Object.entries(counts).map(([p, n]) => (
                              <Badge key={p} className={`${STYLE[p] ?? STYLE.manual} text-[10px] px-1.5`}>
                                {LABEL[p] ?? p}{n > 1 ? `×${n}` : ""}
                              </Badge>
                            ));
                          })()}
                        </>
                      )}
                    </div>
                  </td>
                  <td className="p-3 text-right">{u.trade_count}</td>
                  <td className="p-3 text-right">{u.active_days ?? 0}</td>
                  <td className="p-3 text-muted-foreground text-xs">{format(new Date(u.created_at), "dd.MM.yyyy")}</td>
                  <td
                    className="p-3 text-muted-foreground text-xs"
                    title={u.last_activity_at ? format(new Date(u.last_activity_at), "dd.MM.yyyy HH:mm") : ""}
                  >
                    {timeAgo(u.last_activity_at)}
                  </td>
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
