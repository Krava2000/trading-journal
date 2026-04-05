"use client";
import { useState } from "react";
import Link from "next/link";
import { useAdminUsers } from "@/lib/queries";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Search, ChevronLeft, ChevronRight } from "lucide-react";
import { format } from "date-fns";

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
                <th className="text-right p-3">Accounts</th>
                <th className="text-right p-3">Trades</th>
                <th className="text-left p-3">Registered</th>
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                <tr><td colSpan={8} className="text-center p-8 text-muted-foreground">Loading...</td></tr>
              ) : data?.items.length === 0 ? (
                <tr><td colSpan={8} className="text-center p-8 text-muted-foreground">No users found</td></tr>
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
                  <td className="p-3 text-center">
                    <Badge className={`border-transparent text-xs ${(u as any).plan === "max" ? "bg-violet-900/50 text-violet-400" : (u as any).plan === "gold" ? "bg-yellow-900/50 text-yellow-400" : "bg-muted text-muted-foreground"}`}>
                      {((u as any).plan || "free").toUpperCase()}
                    </Badge>
                  </td>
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
