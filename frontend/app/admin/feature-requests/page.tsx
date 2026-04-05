"use client";
import { useAdminFeatureRequests } from "@/lib/queries";
import { useQueryClient } from "@tanstack/react-query";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Trash2 } from "lucide-react";
import { format } from "date-fns";
import api from "@/lib/api";

const STATUS_COLORS: Record<string, string> = {
  new: "bg-blue-900/50 text-blue-400",
  reviewed: "bg-yellow-900/50 text-yellow-400",
  planned: "bg-violet-900/50 text-violet-400",
  done: "bg-green-900/50 text-green-400",
};

export default function AdminFeatureRequestsPage() {
  const { data: requests, isLoading } = useAdminFeatureRequests();
  const qc = useQueryClient();

  async function updateStatus(id: number, status: string) {
    await api.patch(`/admin/feature-requests/${id}`, { status });
    qc.invalidateQueries({ queryKey: ["admin", "feature-requests"] });
  }

  async function deleteRequest(id: number) {
    if (!confirm("Delete this feature request?")) return;
    await api.delete(`/admin/feature-requests/${id}`);
    qc.invalidateQueries({ queryKey: ["admin", "feature-requests"] });
  }

  return (
    <div className="p-6 space-y-4">
      <div>
        <h2 className="text-xl font-bold">Feature Requests</h2>
        <p className="text-sm text-muted-foreground">{requests?.length ?? 0} total</p>
      </div>
      {isLoading ? (
        <p className="text-muted-foreground">Loading...</p>
      ) : requests?.length === 0 ? (
        <Card><CardContent className="p-8 text-center text-muted-foreground">No feature requests yet</CardContent></Card>
      ) : (
        <div className="space-y-3">
          {requests?.map((fr) => (
            <Card key={fr.id}>
              <CardContent className="p-5">
                <div className="flex items-start justify-between">
                  <div className="flex-1">
                    <div className="flex items-center gap-2 mb-1">
                      <p className="font-semibold">{fr.title}</p>
                      <Badge className={`${STATUS_COLORS[fr.status] ?? "bg-muted"} border-transparent text-xs`}>{fr.status}</Badge>
                    </div>
                    <p className="text-xs text-muted-foreground mb-2">
                      by {fr.username ?? "unknown"} · {fr.created_at ? format(new Date(fr.created_at), "dd.MM.yyyy HH:mm") : "---"}
                    </p>
                    {fr.description && <p className="text-sm text-muted-foreground">{fr.description}</p>}
                  </div>
                  <div className="flex items-center gap-1 ml-4 shrink-0">
                    {["new", "reviewed", "planned", "done"].map((s) => (
                      <Button key={s} variant={fr.status === s ? "default" : "ghost"} size="xs"
                        onClick={() => updateStatus(fr.id, s)} className="text-xs">
                        {s}
                      </Button>
                    ))}
                    <Button variant="ghost" size="xs" onClick={() => deleteRequest(fr.id)} className="text-destructive">
                      <Trash2 size={12} />
                    </Button>
                  </div>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
