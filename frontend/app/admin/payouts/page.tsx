"use client";

import { useState } from "react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAdminPayouts, useUpdateAdminPayout } from "@/lib/queries";
import { format } from "date-fns";
import type { AdminPartnerPayout, PayoutStatus } from "@/lib/types";
import { useT } from "@/lib/useT";

export default function AdminPayoutsPage() {
  const t = useT();
  const [tab, setTab] = useState<PayoutStatus | "" | "all">("pending");
  const filterStatus = tab === "all" ? "" : tab;
  const { data: payouts = [] } = useAdminPayouts(filterStatus as PayoutStatus | "");

  const [target, setTarget] = useState<AdminPartnerPayout | null>(null);
  const [mode, setMode] = useState<"paid" | "rejected" | null>(null);
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const update = useUpdateAdminPayout();

  function openAction(p: AdminPartnerPayout, m: "paid" | "rejected") {
    setTarget(p);
    setMode(m);
    setNote("");
    setError(null);
  }

  async function submit() {
    if (!target || !mode) return;
    try {
      await update.mutateAsync({ payoutId: target.id, status: mode, admin_note: note || undefined });
      setTarget(null);
      setMode(null);
    } catch (e: unknown) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      setError(detail || t("admin.payouts.failed"));
    }
  }

  return (
    <div className="p-3 sm:p-6 space-y-4 max-w-5xl">
      <h1 className="text-2xl font-bold">{t("admin.payouts.title")}</h1>
      <Tabs value={tab} onValueChange={(v) => v && setTab(v as PayoutStatus | "all")}>
        <TabsList>
          <TabsTrigger value="pending">{t("admin.payouts.pendingTab")}</TabsTrigger>
          <TabsTrigger value="paid">{t("admin.payouts.paidTab")}</TabsTrigger>
          <TabsTrigger value="rejected">{t("admin.payouts.rejectedTab")}</TabsTrigger>
          <TabsTrigger value="all">{t("admin.payouts.allTab")}</TabsTrigger>
        </TabsList>
      </Tabs>

      <Card>
        <CardContent className="p-0">
          {payouts.length > 0 ? (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{t("admin.payouts.requested")}</TableHead>
                    <TableHead>{t("admin.payouts.partner")}</TableHead>
                    <TableHead className="text-right">{t("admin.payouts.amount")}</TableHead>
                    <TableHead>{t("admin.payouts.method")}</TableHead>
                    <TableHead>{t("admin.payouts.details")}</TableHead>
                    <TableHead>{t("admin.payouts.status")}</TableHead>
                    <TableHead className="text-right">{t("admin.payouts.actions")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {payouts.map((p) => (
                    <TableRow key={p.id}>
                      <TableCell className="text-sm">{format(new Date(p.requested_at), "dd.MM.yy HH:mm")}</TableCell>
                      <TableCell>
                        <div className="font-medium">{p.partner_username}</div>
                        <div className="text-xs text-muted-foreground">{p.partner_email}</div>
                      </TableCell>
                      <TableCell className="text-right font-medium">${p.amount.toFixed(2)}</TableCell>
                      <TableCell className="text-xs">{p.method.replace("_", " ").toUpperCase()}</TableCell>
                      <TableCell className="text-xs font-mono max-w-[260px] truncate" title={p.payout_details}>
                        {p.payout_details}
                      </TableCell>
                      <TableCell>
                        <StatusBadge status={p.status} t={t} />
                      </TableCell>
                      <TableCell className="text-right">
                        {p.status === "pending" ? (
                          <div className="flex gap-1 justify-end">
                            <Button size="sm" onClick={() => openAction(p, "paid")}>{t("admin.payouts.markPaid")}</Button>
                            <Button size="sm" variant="outline" onClick={() => openAction(p, "rejected")}>{t("admin.payouts.reject")}</Button>
                          </div>
                        ) : (
                          <span className="text-xs text-muted-foreground">{p.admin_note ?? "—"}</span>
                        )}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          ) : (
            <div className="p-8 text-center text-sm text-muted-foreground">{t("admin.payouts.empty")}</div>
          )}
        </CardContent>
      </Card>

      <Dialog open={!!target} onOpenChange={(v) => { if (!v) { setTarget(null); setMode(null); } }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              {mode === "paid" ? t("admin.payouts.titlePaid") : t("admin.payouts.titleRejected")}
            </DialogTitle>
          </DialogHeader>
          {target && (
            <div className="space-y-3 text-sm">
              <p>
                <span className="text-muted-foreground">{t("admin.payouts.partnerLabel")}</span>{" "}
                <strong>{target.partner_username}</strong> ({target.partner_email})
              </p>
              <p>
                <span className="text-muted-foreground">{t("admin.payouts.amountLabel")}</span>{" "}
                <strong>${target.amount.toFixed(2)}</strong> · {target.method}
              </p>
              <p className="font-mono text-xs break-all bg-muted/50 p-2 rounded">
                {target.payout_details}
              </p>
              {mode === "paid" && (
                <p className="text-xs text-amber-600 dark:text-amber-400">
                  {t("admin.payouts.confirmPaidNote")}
                </p>
              )}
              <div className="space-y-1.5">
                <Label htmlFor="admin-note">{t("admin.payouts.note")}</Label>
                <Input
                  id="admin-note"
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  placeholder={t("admin.payouts.notePlaceholder")}
                />
              </div>
              {error && <p className="text-sm text-destructive">{error}</p>}
            </div>
          )}
          <DialogFooter>
            <Button variant="outline" onClick={() => { setTarget(null); setMode(null); }}>{t("admin.payouts.cancel")}</Button>
            <Button
              onClick={submit}
              disabled={update.isPending}
              variant={mode === "rejected" ? "destructive" : "default"}
            >
              {mode === "paid" ? t("admin.payouts.confirmPayment") : t("admin.payouts.reject")}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function StatusBadge({ status, t }: { status: string; t: (key: string) => string }) {
  if (status === "paid") return <Badge>{t("admin.payouts.statusBadgePaid")}</Badge>;
  if (status === "rejected") return <Badge variant="destructive">{t("admin.payouts.statusBadgeRejected")}</Badge>;
  return <Badge variant="secondary">{t("admin.payouts.statusBadgePending")}</Badge>;
}
