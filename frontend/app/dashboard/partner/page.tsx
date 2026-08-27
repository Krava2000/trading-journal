"use client";

import { useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter,
} from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Copy, Check, Handshake, ArrowDownToLine } from "lucide-react";
import { useT } from "@/lib/useT";
import { getErrorMessage } from "@/lib/errors";
import {
  usePartnerStats, usePartnerReferrals, usePartnerCommissions, usePartnerPayouts,
  useRequestPayout,
} from "@/lib/queries";
import type { PayoutMethod } from "@/lib/types";

function formatUsd(n: number): string {
  return `$${n.toFixed(2)}`;
}

function formatDate(s: string | null): string {
  if (!s) return "—";
  try {
    return new Date(s).toLocaleDateString();
  } catch {
    return s.slice(0, 10);
  }
}

/** Кол-во полных суток между сейчас и датой; 0 если дата уже прошла. */
function daysUntil(s: string | null): number | null {
  if (!s) return null;
  const ms = new Date(s).getTime() - Date.now();
  if (Number.isNaN(ms)) return null;
  return Math.max(0, Math.ceil(ms / (1000 * 60 * 60 * 24)));
}

export default function PartnerDashboard() {
  const t = useT();
  const { data: stats, isLoading } = usePartnerStats();
  const { data: referrals } = usePartnerReferrals(0, 100);
  const { data: commissions } = usePartnerCommissions(undefined, 0, 100);
  const { data: payouts } = usePartnerPayouts();

  const [copied, setCopied] = useState(false);
  const [payoutOpen, setPayoutOpen] = useState(false);

  function copyLink() {
    if (!stats?.referral_link) return;
    navigator.clipboard.writeText(stats.referral_link);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  if (isLoading || !stats) {
    return <div className="p-6 text-muted-foreground">…</div>;
  }

  return (
    <div className="container mx-auto p-4 md:p-6 space-y-6 max-w-6xl">
      <div className="flex items-center gap-3">
        <Handshake className="h-7 w-7 text-primary" />
        <div>
          <h1 className="text-2xl font-bold">{t("partner.title")}</h1>
          <p className="text-sm text-muted-foreground">{t("partner.subtitle")}</p>
        </div>
      </div>

      {/* Stats cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <StatCard title={t("partner.totalEarned")} value={formatUsd(stats.total_earned)} accent="text-foreground" />
        <StatCard title={t("partner.available")} value={formatUsd(stats.available)} accent="text-green-600 dark:text-green-400" />
        <StatCard
          title={t("partner.pending")}
          value={formatUsd(stats.pending_amount)}
          accent="text-amber-600 dark:text-amber-400"
          hint={pendingHint(stats.next_approve_at, stats.pending_amount, t)}
        />
        <StatCard title={t("partner.paidOut")} value={formatUsd(stats.paid_out)} accent="text-muted-foreground" />
      </div>

      {/* Referral link card */}
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-base font-semibold">{t("partner.referralLink")}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex gap-2">
            <Input readOnly value={stats.referral_link ?? ""} className="font-mono text-sm" />
            <Button onClick={copyLink} variant="outline" className="gap-2 shrink-0">
              {copied ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
              {copied ? t("partner.copied") : t("partner.copy")}
            </Button>
          </div>
          <div className="flex items-start justify-between gap-3 text-sm">
            <span className="text-muted-foreground">
              {t("partner.commissionRate")}: <strong className="text-foreground">{stats.commission_percent}%</strong>
            </span>
            <div className="flex flex-col items-end gap-1">
              <Button onClick={() => setPayoutOpen(true)} disabled={stats.available <= 0} className="gap-2">
                <ArrowDownToLine className="h-4 w-4" />
                {t("partner.payouts.request")}
              </Button>
              {stats.available <= 0 && stats.pending_amount > 0 && (
                <span className="text-xs text-muted-foreground">
                  {pendingHint(stats.next_approve_at, stats.pending_amount, t)}
                </span>
              )}
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Tabs */}
      <Tabs defaultValue="referrals">
        <TabsList>
          <TabsTrigger value="referrals">
            {t("partner.referralsTab")} ({stats.referrals_count})
          </TabsTrigger>
          <TabsTrigger value="commissions">{t("partner.commissionsTab")}</TabsTrigger>
          <TabsTrigger value="payouts">{t("partner.payoutsTab")}</TabsTrigger>
        </TabsList>

        <TabsContent value="referrals" className="mt-4">
          <Card>
            <CardContent className="p-0">
              {referrals && referrals.items.length > 0 ? (
                <>
                <div className="overflow-x-auto hidden md:block"><Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>{t("partner.referrals.username")}</TableHead>
                      <TableHead>{t("partner.referrals.email")}</TableHead>
                      <TableHead>{t("partner.referrals.registered")}</TableHead>
                      <TableHead className="text-right">{t("partner.tableStatus")}</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {referrals.items.map((r) => (
                      <TableRow key={r.id}>
                        <TableCell className="font-medium">{r.username}</TableCell>
                        <TableCell className="text-muted-foreground font-mono text-xs">{r.masked_email}</TableCell>
                        <TableCell className="text-muted-foreground">{formatDate(r.registered_at)}</TableCell>
                        <TableCell className="text-right">
                          {r.has_active_subscription ? (
                            <Badge>{t("partner.referrals.statusActive")}</Badge>
                          ) : (
                            <Badge variant="secondary">{t("partner.referrals.statusFree")}</Badge>
                          )}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table></div>
                <div className="md:hidden divide-y divide-border">
                  {referrals.items.map((r) => (
                    <div key={r.id} className="p-3">
                      <div className="flex justify-between">
                        <span className="font-medium text-sm">{r.username}</span>
                        {r.has_active_subscription ? (
                          <Badge>{t("partner.referrals.statusActive")}</Badge>
                        ) : (
                          <Badge variant="secondary">{t("partner.referrals.statusFree")}</Badge>
                        )}
                      </div>
                      <div className="text-xs text-muted-foreground mt-0.5"><span className="font-mono">{r.masked_email}</span> · {formatDate(r.registered_at)}</div>
                    </div>
                  ))}
                </div>
                </>
              ) : (
                <div className="p-8 text-center text-sm text-muted-foreground">{t("partner.referrals.empty")}</div>
              )}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="commissions" className="mt-4">
          <Card>
            <CardContent className="p-0">
              {commissions && commissions.items.length > 0 ? (
                <>
                <div className="overflow-x-auto hidden md:block"><Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>{t("partner.referrals.registered")}</TableHead>
                      <TableHead>{t("partner.commissions.referral")}</TableHead>
                      <TableHead className="text-right">{t("partner.commissions.amountPaid")}</TableHead>
                      <TableHead className="text-right">{t("partner.commissions.yours")}</TableHead>
                      <TableHead className="text-right">{t("partner.tableStatus")}</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {commissions.items.map((c) => (
                      <TableRow key={c.id}>
                        <TableCell>{formatDate(c.created_at)}</TableCell>
                        <TableCell>{c.referral_username}</TableCell>
                        <TableCell className="text-right">{formatUsd(c.amount_paid)}</TableCell>
                        <TableCell className="text-right font-medium">{formatUsd(c.commission_amount)}</TableCell>
                        <TableCell className="text-right">
                          <CommissionStatusBadge status={c.status} approveAt={c.approve_at} />
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table></div>
                <div className="md:hidden divide-y divide-border">
                  {commissions.items.map((c) => (
                    <div key={c.id} className="p-3">
                      <div className="flex justify-between">
                        <span className="font-medium text-sm">{c.referral_username}</span>
                        <span className="font-medium text-sm">{formatUsd(c.commission_amount)}</span>
                      </div>
                      <div className="flex items-center justify-between gap-2 mt-0.5">
                        <span className="text-xs text-muted-foreground">{formatDate(c.created_at)} · {t("partner.commissions.amountPaid")}: {formatUsd(c.amount_paid)}</span>
                        <CommissionStatusBadge status={c.status} approveAt={c.approve_at} />
                      </div>
                    </div>
                  ))}
                </div>
                </>
              ) : (
                <div className="p-8 text-center text-sm text-muted-foreground">{t("partner.commissions.empty")}</div>
              )}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="payouts" className="mt-4">
          <Card>
            <CardContent className="p-0">
              {payouts && payouts.length > 0 ? (
                <>
                <div className="overflow-x-auto hidden md:block"><Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>{t("partner.payouts.dateColumn")}</TableHead>
                      <TableHead className="text-right">{t("partner.payouts.amountColumn")}</TableHead>
                      <TableHead>{t("partner.payouts.methodColumn")}</TableHead>
                      <TableHead className="text-right">{t("partner.tableStatus")}</TableHead>
                      <TableHead>{t("partner.payouts.noteColumn")}</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {payouts.map((p) => (
                      <TableRow key={p.id}>
                        <TableCell>{formatDate(p.requested_at)}</TableCell>
                        <TableCell className="text-right font-medium">{formatUsd(p.amount)}</TableCell>
                        <TableCell>{p.method.replace("_", " ").toUpperCase()}</TableCell>
                        <TableCell className="text-right">
                          <PayoutStatusBadge status={p.status} />
                        </TableCell>
                        <TableCell className="text-muted-foreground text-xs max-w-[240px] truncate">
                          {p.admin_note ?? "—"}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table></div>
                <div className="md:hidden divide-y divide-border">
                  {payouts.map((p) => (
                    <div key={p.id} className="p-3">
                      <div className="flex justify-between">
                        <span className="font-medium text-sm">{formatUsd(p.amount)}</span>
                        <PayoutStatusBadge status={p.status} />
                      </div>
                      <div className="text-xs text-muted-foreground mt-0.5">{formatDate(p.requested_at)} · {p.method.replace("_", " ").toUpperCase()}</div>
                      {p.admin_note && (
                        <div className="text-xs text-muted-foreground mt-0.5">{p.admin_note}</div>
                      )}
                    </div>
                  ))}
                </div>
                </>
              ) : (
                <div className="p-8 text-center text-sm text-muted-foreground">{t("partner.payouts.empty")}</div>
              )}
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>

      <RequestPayoutDialog
        open={payoutOpen}
        onClose={() => setPayoutOpen(false)}
        available={stats.available}
      />
    </div>
  );
}

function StatCard({ title, value, accent, hint }: { title: string; value: string; accent: string; hint?: string | null }) {
  return (
    <Card>
      <CardContent className="p-4 space-y-1">
        <p className="text-xs text-muted-foreground">{title}</p>
        <p className={`text-2xl font-bold ${accent}`}>{value}</p>
        {hint && <p className="text-[11px] text-muted-foreground/80 leading-tight pt-0.5">{hint}</p>}
      </CardContent>
    </Card>
  );
}

function pendingHint(
  nextApproveAt: string | null,
  pendingAmount: number,
  t: (key: string) => string,
): string | null {
  if (pendingAmount <= 0 || !nextApproveAt) return null;
  const days = daysUntil(nextApproveAt);
  const dateStr = formatDate(nextApproveAt);
  if (days === null) return null;
  if (days === 0) return t("partner.pendingToday");
  return t("partner.pendingDays")
    .replace("{days}", String(days))
    .replace("{date}", dateStr);
}

function CommissionStatusBadge({ status, approveAt }: { status: string; approveAt: string | null }) {
  const t = useT();
  if (status === "pending") {
    const hint = approveAt ? t("partner.pendingHint").replace("{date}", formatDate(approveAt)) : "";
    return (
      <Badge variant="secondary" title={hint}>
        {t("partner.commissions.statusPending")}
      </Badge>
    );
  }
  if (status === "approved") {
    return <Badge>{t("partner.commissions.statusApproved")}</Badge>;
  }
  if (status === "paid") {
    return <Badge variant="outline">{t("partner.commissions.statusPaid")}</Badge>;
  }
  return <Badge variant="destructive">{t("partner.commissions.statusCancelled")}</Badge>;
}

function PayoutStatusBadge({ status }: { status: string }) {
  const t = useT();
  if (status === "paid") return <Badge>{t("partner.payouts.statusPaid")}</Badge>;
  if (status === "rejected") return <Badge variant="destructive">{t("partner.payouts.statusRejected")}</Badge>;
  return <Badge variant="secondary">{t("partner.payouts.statusPending")}</Badge>;
}

function RequestPayoutDialog({
  open,
  onClose,
  available,
}: {
  open: boolean;
  onClose: () => void;
  available: number;
}) {
  const t = useT();
  const requestPayout = useRequestPayout();
  const [amount, setAmount] = useState("");
  const [method, setMethod] = useState<PayoutMethod>("usdt_trc20");
  const [details, setDetails] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  function reset() {
    setAmount("");
    setMethod("usdt_trc20");
    setDetails("");
    setError(null);
    setDone(false);
  }

  function handleClose() {
    reset();
    onClose();
  }

  async function handleSubmit() {
    setError(null);
    const value = Number(amount);
    if (!Number.isFinite(value) || value <= 0) {
      setError(t("partner.errors.insufficientBalance"));
      return;
    }
    if (value > available + 0.01) {
      setError(t("partner.errors.insufficientBalance"));
      return;
    }
    if (details.trim().length < 4) {
      setError(t("partner.payouts.detailsHint"));
      return;
    }
    try {
      await requestPayout.mutateAsync({ amount: value, method, payout_details: details.trim() });
      setDone(true);
    } catch (e: unknown) {
      setError(getErrorMessage(e, "partner.errors.insufficientBalance"));
    }
  }

  return (
    <Dialog open={open} onOpenChange={(v) => { if (!v) handleClose(); }}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("partner.payouts.requestTitle")}</DialogTitle>
        </DialogHeader>

        {done ? (
          <div className="p-4 text-center text-sm text-muted-foreground">
            {t("partner.payouts.success")}
          </div>
        ) : (
          <div className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="payout-amount">{t("partner.payouts.amount")}</Label>
              <div className="relative">
                <Input
                  id="payout-amount"
                  type="number"
                  inputMode="decimal"
                  step="0.01"
                  min="0"
                  max={available}
                  value={amount}
                  onChange={(e) => setAmount(e.target.value)}
                  className="pr-16"
                />
                <button
                  type="button"
                  onClick={() => setAmount(available.toFixed(2))}
                  disabled={available <= 0}
                  className="absolute right-1.5 top-1/2 -translate-y-1/2 px-2 py-1 text-xs font-medium rounded-md text-primary hover:bg-primary/10 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                  {t("partner.payouts.max")}
                </button>
              </div>
              <p className="text-xs text-muted-foreground">
                {t("partner.payouts.amountHint").replace("{amount}", formatUsd(available))}
              </p>
            </div>

            <div className="space-y-2">
              <Label>{t("partner.payouts.method")}</Label>
              <Select value={method} onValueChange={(v) => v && setMethod(v as PayoutMethod)}>
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="usdt_trc20" label="USDT TRC20">{t("partner.payouts.methodUsdtTrc")}</SelectItem>
                  <SelectItem value="usdt_erc20" label="USDT ERC20">{t("partner.payouts.methodUsdtErc")}</SelectItem>
                  <SelectItem value="other" label="Other">{t("partner.payouts.methodOther")}</SelectItem>
                </SelectContent>
              </Select>
            </div>

            <div className="space-y-2">
              <Label htmlFor="payout-details">{t("partner.payouts.details")}</Label>
              <Input
                id="payout-details"
                value={details}
                onChange={(e) => setDetails(e.target.value)}
                placeholder="TXXXXXX… / 1234 5678 9012 3456"
              />
              <p className="text-xs text-muted-foreground">{t("partner.payouts.detailsHint")}</p>
            </div>

            {error && <p className="text-sm text-destructive">{error}</p>}
          </div>
        )}

        <DialogFooter>
          {done ? (
            <Button onClick={handleClose}>OK</Button>
          ) : (
            <>
              <Button variant="outline" onClick={handleClose}>{t("admin.payouts.cancel")}</Button>
              <Button onClick={handleSubmit} disabled={requestPayout.isPending}>
                {t("partner.payouts.submit")}
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
