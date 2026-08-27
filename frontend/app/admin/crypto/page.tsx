"use client";
import { useState } from "react";
import { useAdminPendingCrypto, useAdminConfirmCrypto, useAdminRejectCrypto } from "@/lib/queries";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Check, X, ExternalLink } from "lucide-react";

export default function AdminCryptoPage() {
  const { data: payments = [], isLoading } = useAdminPendingCrypto();
  const confirm = useAdminConfirmCrypto();
  const reject = useAdminRejectCrypto();
  const [rejectingId, setRejectingId] = useState<number | null>(null);
  const [rejectNote, setRejectNote] = useState("");

  return (
    <div className="p-3 sm:p-6 max-w-4xl mx-auto space-y-4 sm:space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Crypto Payments</h1>
        <p className="text-sm text-muted-foreground mt-1">Pending USDT payments awaiting verification</p>
      </div>

      {isLoading ? (
        <p className="text-muted-foreground">Loading...</p>
      ) : payments.length === 0 ? (
        <Card>
          <CardContent className="p-8 text-center text-muted-foreground">
            No pending payments
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-3">
          {payments.map((p) => (
            <Card key={p.id}>
              <CardContent className="p-4 space-y-3">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="font-medium truncate" title={`@${p.username} (${p.email})`}>@{p.username} <span className="text-muted-foreground font-normal">({p.email})</span></p>
                    <p className="text-xs text-muted-foreground mt-1">
                      {new Date(p.created_at).toLocaleString()}
                    </p>
                  </div>
                  <a
                    href={`https://tronscan.org/#/transaction/${p.tx_hash}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-xs text-blue-400 hover:underline flex items-center gap-1 shrink-0"
                  >
                    TRONSCAN <ExternalLink size={12} />
                  </a>
                </div>

                {/* Requested plan — verify the on-chain amount on TRONSCAN matches this
                    before confirming (a user could request 12mo but only send 1mo's worth). */}
                <div className="rounded-lg border border-violet-500/30 bg-violet-500/5 px-3 py-2">
                  <p className="text-[11px] uppercase tracking-wide text-muted-foreground">Requested — verify amount on-chain</p>
                  <p className="font-semibold mt-0.5">
                    {p.plan.toUpperCase()} &middot; {p.duration_label || `${p.plan_duration_days} days`} &middot;{" "}
                    <span className="text-violet-400">{p.amount} {p.currency}</span>
                    <span className="text-muted-foreground font-normal"> ({p.network})</span>
                  </p>
                </div>

                <div className="bg-muted/50 rounded-lg px-3 py-2">
                  <p className="text-xs text-muted-foreground mb-0.5">TX Hash</p>
                  <p className="text-xs font-mono break-all">{p.tx_hash}</p>
                </div>

                {rejectingId === p.id ? (
                  <div className="flex gap-2 flex-wrap">
                    <input
                      value={rejectNote}
                      onChange={(e) => setRejectNote(e.target.value)}
                      placeholder="Rejection reason (optional)"
                      className="flex-1 px-3 py-1.5 rounded-lg border border-border bg-background text-sm"
                    />
                    <Button
                      size="sm"
                      variant="outline"
                      className="border-red-500/30 text-red-400"
                      onClick={() => { reject.mutate({ paymentId: p.id, note: rejectNote }); setRejectingId(null); setRejectNote(""); }}
                      disabled={reject.isPending}
                    >
                      Reject
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => setRejectingId(null)}>Cancel</Button>
                  </div>
                ) : (
                  <div className="flex gap-2">
                    <Button
                      size="sm"
                      onClick={() => confirm.mutate(p.id)}
                      disabled={confirm.isPending}
                      className="gap-1.5"
                    >
                      <Check size={14} /> Confirm & Activate
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      className="border-red-500/30 text-red-400 gap-1.5"
                      onClick={() => setRejectingId(p.id)}
                    >
                      <X size={14} /> Reject
                    </Button>
                  </div>
                )}
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
