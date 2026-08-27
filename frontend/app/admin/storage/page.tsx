"use client";
import { useAdminStorage } from "@/lib/queries";
import { Card, CardContent } from "@/components/ui/card";
import { HardDrive, Image, BookOpen, FileText } from "lucide-react";

interface StorageUser {
  user_id: number;
  username: string;
  email: string;
  trade_images_bytes: number;
  trade_images_mb: number;
  trade_images_count: number;
  journal_images_bytes: number;
  journal_images_mb: number;
  journal_images_count: number;
  text_bytes: number;
  text_mb: number;
  total_bytes: number;
  total_mb: number;
}

interface StorageData {
  users: StorageUser[];
  journal_total_bytes: number;
  journal_total_mb: number;
  journal_count: number;
  journal_untracked_bytes: number;
  journal_untracked_count: number;
  text_total_bytes: number;
  text_total_mb: number;
  text_budget_mb: number;
}

function formatSize(mb: number) {
  if (mb >= 1024) return `${(mb / 1024).toFixed(2)} GB`;
  if (mb >= 1) return `${mb.toFixed(2)} MB`;
  return `${(mb * 1024).toFixed(0)} KB`;
}

export default function StoragePage() {
  const { data, isLoading } = useAdminStorage() as { data: StorageData | undefined; isLoading: boolean };

  if (isLoading) return <div className="p-8 text-muted-foreground">Loading...</div>;
  if (!data) return <div className="p-8 text-muted-foreground">No data</div>;

  const totalTradeBytes = data.users.reduce((s, u) => s + u.trade_images_bytes, 0);
  const totalTradeMb = totalTradeBytes / (1024 * 1024);
  const totalTradeCount = data.users.reduce((s, u) => s + u.trade_images_count, 0);
  const grandTotalMb = totalTradeMb + data.journal_total_mb + data.text_total_mb;

  const usersWithData = data.users.filter(u => u.total_bytes > 0);

  return (
    <div className="p-4 sm:p-8 space-y-6">
      <h1 className="text-2xl font-bold">Storage</h1>

      {/* Summary cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-lg bg-blue-500/10 flex items-center justify-center">
                <HardDrive className="w-5 h-5 text-blue-500" />
              </div>
              <div>
                <p className="text-sm text-muted-foreground">Total</p>
                <p className="text-2xl font-bold">{formatSize(grandTotalMb)}</p>
              </div>
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-lg bg-violet-500/10 flex items-center justify-center">
                <Image className="w-5 h-5 text-violet-500" />
              </div>
              <div>
                <p className="text-sm text-muted-foreground">Trade Images</p>
                <p className="text-2xl font-bold">{formatSize(totalTradeMb)}</p>
                <p className="text-xs text-muted-foreground">{totalTradeCount} files</p>
              </div>
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-lg bg-amber-500/10 flex items-center justify-center">
                <BookOpen className="w-5 h-5 text-amber-500" />
              </div>
              <div>
                <p className="text-sm text-muted-foreground">Journal Images</p>
                <p className="text-2xl font-bold">{formatSize(data.journal_total_mb)}</p>
                <p className="text-xs text-muted-foreground">
                  {data.journal_count} files
                  {data.journal_untracked_count > 0 && ` (${data.journal_untracked_count} untracked)`}
                </p>
              </div>
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-lg bg-emerald-500/10 flex items-center justify-center">
                <FileText className="w-5 h-5 text-emerald-500" />
              </div>
              <div>
                <p className="text-sm text-muted-foreground">Text</p>
                <p className="text-2xl font-bold">{formatSize(data.text_total_mb)}</p>
                <p className="text-xs text-muted-foreground">budget {data.text_budget_mb} MB/user</p>
              </div>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Per-user table */}
      <Card>
        <CardContent className="pt-6">
          <h2 className="text-lg font-semibold mb-4">Storage by User</h2>
          {usersWithData.length === 0 ? (
            <p className="text-sm text-muted-foreground">No files uploaded yet.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm min-w-[640px]">
                <thead>
                  <tr className="border-b border-border text-left text-muted-foreground">
                    <th className="p-3">User</th>
                    <th className="p-3">Email</th>
                    <th className="p-3 text-right">Trade Img</th>
                    <th className="p-3 text-right">Journal Img</th>
                    <th className="p-3 text-right">Text</th>
                    <th className="p-3 text-right">Total</th>
                  </tr>
                </thead>
                <tbody>
                  {usersWithData.map((u) => (
                    <tr key={u.user_id} className="border-b border-border/50 hover:bg-muted/30">
                      <td className="p-3 font-medium">{u.username}</td>
                      <td className="p-3 text-muted-foreground max-w-[180px] truncate" title={u.email}>{u.email}</td>
                      <td className="p-3 text-right">
                        {u.trade_images_count > 0
                          ? <span>{formatSize(u.trade_images_mb)} <span className="text-muted-foreground">({u.trade_images_count})</span></span>
                          : <span className="text-muted-foreground">—</span>}
                      </td>
                      <td className="p-3 text-right">
                        {u.journal_images_count > 0
                          ? <span>{formatSize(u.journal_images_mb)} <span className="text-muted-foreground">({u.journal_images_count})</span></span>
                          : <span className="text-muted-foreground">—</span>}
                      </td>
                      <td className="p-3 text-right">
                        {(() => {
                          const ratio = data.text_budget_mb ? u.text_mb / data.text_budget_mb : 0;
                          const cls = ratio >= 1 ? "text-red-500 font-semibold" : ratio >= 0.8 ? "text-amber-500" : "";
                          return u.text_bytes > 0
                            ? <span className={cls}>{formatSize(u.text_mb)}</span>
                            : <span className="text-muted-foreground">—</span>;
                        })()}
                      </td>
                      <td className="p-3 text-right font-semibold">{formatSize(u.total_mb)}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr className="border-t border-border font-semibold">
                    <td className="p-3" colSpan={2}>Total</td>
                    <td className="p-3 text-right">{formatSize(totalTradeMb)}</td>
                    <td className="p-3 text-right">{formatSize(data.journal_total_mb)}</td>
                    <td className="p-3 text-right">{formatSize(data.text_total_mb)}</td>
                    <td className="p-3 text-right">{formatSize(grandTotalMb)}</td>
                  </tr>
                </tfoot>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
