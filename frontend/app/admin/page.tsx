"use client";
import { useEffect, useState } from "react";
import { useAdminStats } from "@/lib/queries";
import { Card, CardContent } from "@/components/ui/card";
import { Users, Wallet, TrendingUp, UserPlus, Shield, BarChart3 } from "lucide-react";
import dynamic from "next/dynamic";
import api from "@/lib/api";

// recharts is code-split out of the admin first-load bundle (see _charts.tsx).
const ActiveUsersChart = dynamic(
  () => import("./_charts").then((m) => m.ActiveUsersChart),
  { ssr: false, loading: () => <div className="h-full w-full" /> },
);

type ActivePoint = { date: string; count: number };

export default function AdminDashboard() {
  const { data: stats, isLoading } = useAdminStats();
  const [active, setActive] = useState<ActivePoint[]>([]);

  useEffect(() => {
    // Keep chart independent of the stats cache — small payload, admin-only,
    // no need to share invalidation with the rest of the dashboard.
    api.get<{ series: ActivePoint[] }>("/admin/stats/active-users?days=14")
      .then((r) => setActive(r.data.series ?? []))
      .catch(() => setActive([]));
  }, []);

  if (isLoading) return <div className="p-6 text-muted-foreground">Loading...</div>;

  const cards = [
    { label: "Total Users", value: stats?.total_users ?? 0, icon: Users, color: "text-blue-400" },
    { label: "Verified", value: stats?.verified_users ?? 0, icon: Shield, color: "text-green-400" },
    { label: "New Today", value: stats?.new_users_today ?? 0, icon: UserPlus, color: "text-violet-400" },
    { label: "New This Week", value: stats?.new_users_this_week ?? 0, icon: UserPlus, color: "text-orange-400" },
    { label: "New This Month", value: stats?.new_users_this_month ?? 0, icon: UserPlus, color: "text-cyan-400" },
    { label: "Active (7d)", value: stats?.active_last_7d ?? 0, icon: BarChart3, color: "text-emerald-400" },
    { label: "Total Accounts", value: stats?.total_accounts ?? 0, icon: Wallet, color: "text-yellow-400" },
    { label: "Total Trades", value: stats?.total_trades ?? 0, icon: TrendingUp, color: "text-pink-400" },
  ];

  return (
    <div className="p-3 sm:p-6 space-y-4 sm:space-y-6">
      <div>
        <h2 className="text-xl font-bold">Admin Dashboard</h2>
        <p className="text-sm text-muted-foreground">Platform overview</p>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        {cards.map(({ label, value, icon: Icon, color }) => (
          <Card key={label}>
            <CardContent className="p-5">
              <div className="flex items-center justify-between mb-2">
                <p className="text-sm text-muted-foreground">{label}</p>
                <Icon size={16} className={color} />
              </div>
              <p className="text-2xl font-bold">{value}</p>
            </CardContent>
          </Card>
        ))}
      </div>
      {stats && (
        <Card>
          <CardContent className="p-5">
            <p className="text-sm font-semibold text-muted-foreground mb-3">Users by Plan</p>
            <div className="flex gap-6">
              <div><span className="text-2xl font-bold">{stats.users_by_plan.free}</span> <span className="text-sm text-muted-foreground">Free</span></div>
              <div><span className="text-2xl font-bold text-violet-400">{stats.users_by_plan.pro}</span> <span className="text-sm text-muted-foreground">Pro</span></div>
            </div>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardContent className="p-5">
          <div className="flex items-center justify-between mb-3">
            <p className="text-sm font-semibold text-muted-foreground">Active users — last 14 days</p>
            <BarChart3 size={16} className="text-emerald-400" />
          </div>
          {active.length === 0 ? (
            <p className="text-xs text-muted-foreground">No activity data yet.</p>
          ) : (
            <div className="h-64">
              <ActiveUsersChart data={active} />
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
