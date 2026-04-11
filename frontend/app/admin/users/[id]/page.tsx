"use client";
import { use, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { ArrowLeft, Trash2, Shield, ShieldOff, CheckCircle, XCircle } from "lucide-react";
import { format } from "date-fns";

export default function AdminUserDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();
  const qc = useQueryClient();
  const [loading, setLoading] = useState("");
  const confirm = useConfirm();

  const { data: user, isLoading } = useQuery({
    queryKey: ["admin", "user", id],
    queryFn: () => api.get(`/admin/users/${id}`).then((r) => r.data),
  });

  async function changePlan(plan: string) {
    setLoading("plan");
    try {
      await api.patch(`/admin/subscriptions/${id}`, { plan });
      qc.invalidateQueries({ queryKey: ["admin", "user", id] });
      qc.invalidateQueries({ queryKey: ["admin", "users"] });
      qc.invalidateQueries({ queryKey: ["admin", "stats"] });
    } finally {
      setLoading("");
    }
  }

  async function action(act: string) {
    setLoading(act);
    try {
      if (act === "delete") {
        const ok = await confirm({ description: "Delete this user and all their data?", variant: "destructive" });
        if (!ok) { setLoading(""); return; }
        await api.delete(`/admin/users/${id}`);
        qc.invalidateQueries({ queryKey: ["admin"] });
        router.push("/admin/users");
        return;
      }
      const updates: Record<string, boolean> = {};
      if (act === "verify") updates.is_verified = true;
      if (act === "unverify") updates.is_verified = false;
      if (act === "makeAdmin") updates.is_admin = true;
      if (act === "removeAdmin") updates.is_admin = false;
      if (act === "activate") updates.is_active = true;
      if (act === "deactivate") updates.is_active = false;
      await api.patch(`/admin/users/${id}`, updates);
      qc.invalidateQueries({ queryKey: ["admin", "user", id] });
      qc.invalidateQueries({ queryKey: ["admin", "users"] });
    } finally {
      setLoading("");
    }
  }

  if (isLoading) return <div className="p-6 text-muted-foreground">Loading...</div>;
  if (!user) return <div className="p-6 text-muted-foreground">User not found</div>;

  return (
    <div className="p-3 sm:p-6 space-y-4 sm:space-y-6 max-w-3xl">
      <Button variant="ghost" size="sm" onClick={() => router.push("/admin/users")} className="gap-2">
        <ArrowLeft size={14} /> Back to Users
      </Button>
      <div>
        <h2 className="text-xl font-bold">{user.username}</h2>
        <p className="text-sm text-muted-foreground">{user.email}</p>
      </div>
      <div className="flex gap-3 flex-wrap">
        {user.is_verified
          ? <Badge className="bg-green-900/50 text-green-400 border-transparent">Verified</Badge>
          : <Badge variant="outline">Not verified</Badge>}
        {user.is_admin && <Badge className="bg-red-900/50 text-red-400 border-transparent">Admin</Badge>}
        {!user.is_active && <Badge variant="destructive">Deactivated</Badge>}
      </div>
      <Card>
        <CardContent className="p-5 space-y-3">
          <div className="grid grid-cols-2 gap-4 text-sm">
            <div><span className="text-muted-foreground">User ID:</span> <span className="font-medium">{user.id}</span></div>
            <div><span className="text-muted-foreground">Registered:</span> <span className="font-medium">{format(new Date(user.created_at), "dd.MM.yyyy HH:mm")}</span></div>
            <div><span className="text-muted-foreground">Accounts:</span> <span className="font-medium">{user.account_count}</span></div>
            <div><span className="text-muted-foreground">Total Trades:</span> <span className="font-medium">{user.trade_count}</span></div>
          </div>
        </CardContent>
      </Card>
      {user.accounts?.length > 0 && (
        <Card>
          <CardContent className="p-5">
            <p className="text-sm font-semibold text-muted-foreground mb-3">Accounts</p>
            <div className="space-y-2">
              {user.accounts.map((acc: { id: number; name: string; account_type: string; initial_balance: number; current_balance: number | null; trade_count: number }) => (
                <div key={acc.id} className="flex items-center justify-between text-sm py-2 border-b border-border/50 last:border-0">
                  <div>
                    <span className="font-medium">{acc.name}</span>
                    <Badge variant="outline" className="ml-2 text-xs">{acc.account_type}</Badge>
                  </div>
                  <div className="text-right text-muted-foreground">
                    ${(acc.current_balance ?? acc.initial_balance).toLocaleString()} · {acc.trade_count} trades
                  </div>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}
      <Card>
        <CardContent className="p-5">
          <p className="text-sm font-semibold text-muted-foreground mb-3">Actions</p>
          <div className="flex gap-2 flex-wrap">
            {!user.is_verified ? (
              <Button variant="outline" size="sm" onClick={() => action("verify")} disabled={!!loading}>
                <CheckCircle size={14} className="mr-1.5" /> Verify
              </Button>
            ) : (
              <Button variant="outline" size="sm" onClick={() => action("unverify")} disabled={!!loading}>
                <XCircle size={14} className="mr-1.5" /> Unverify
              </Button>
            )}
            {!user.is_admin ? (
              <Button variant="outline" size="sm" onClick={() => action("makeAdmin")} disabled={!!loading}>
                <Shield size={14} className="mr-1.5" /> Make Admin
              </Button>
            ) : (
              <Button variant="outline" size="sm" onClick={() => action("removeAdmin")} disabled={!!loading}>
                <ShieldOff size={14} className="mr-1.5" /> Remove Admin
              </Button>
            )}
            <Button variant="destructive" size="sm" onClick={() => action("delete")} disabled={!!loading}>
              <Trash2 size={14} className="mr-1.5" /> Delete User
            </Button>
          </div>
        </CardContent>
      </Card>
      {/* Subscription */}
      <Card>
        <CardContent className="p-5">
          <p className="text-sm font-semibold text-muted-foreground mb-3">Subscription</p>
          <div className="flex items-center gap-4">
            <span className="text-sm text-muted-foreground">Current plan:</span>
            <span className={`font-bold ${["pro", "gold", "max"].includes(user.subscription?.plan || "") ? "text-violet-400" : ""}`}>
              {["gold", "max"].includes(user.subscription?.plan || "") ? "PRO" : (user.subscription?.plan || "free").toUpperCase()}
            </span>
          </div>
          <div className="flex gap-2 mt-3">
            {["free", "pro"].map((p) => {
              const currentPlan = user.subscription?.plan || "free";
              const isCurrent = p === currentPlan || (p === "pro" && ["gold", "max"].includes(currentPlan));
              return (
              <Button
                key={p}
                variant={isCurrent ? "default" : "outline"}
                size="sm"
                onClick={() => changePlan(p)}
                disabled={!!loading || isCurrent}
                className={p === "pro" ? "border-violet-500/50" : ""}
              >
                {p.toUpperCase()}
              </Button>
              );
            })}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
