"use client";
import { useState, useMemo } from "react";
import { format } from "date-fns";
import { fmtTradeTime } from "@/lib/tradeTime";
import { fmtPrice, fmtQty } from "@/lib/utils";
import { Search, XCircle } from "lucide-react";
import { useTrades, useAccounts } from "@/lib/queries";
import { Input } from "@/components/ui/input";
import { AccountMultiSelect } from "@/components/AccountMultiSelect";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import { useT } from "@/lib/useT";

export default function CancelledPage() {
  const t = useT();
  const buyLabel = t("trades.buy"), sellLabel = t("trades.sell");
  const [search, setSearch] = useState("");
  const [accountFilters, setAccountFilters] = useState<Set<string>>(new Set());

  const { data } = useTrades({
    accountId: accountFilters.size > 0 ? [...accountFilters].join(",") : undefined,
    symbol: search || undefined,
    pageSize: 500,
    status: "cancelled",
  });
  const trades = data?.items ?? [];
  const { data: accounts = [] } = useAccounts();

  const sorted = useMemo(
    () => [...trades].sort((a, b) => new Date(b.open_time).getTime() - new Date(a.open_time).getTime()),
    [trades]
  );

  return (
    <div className="p-3 sm:p-6">
      <div className="flex items-center justify-between mb-5">
        <div>
          <h2 className="text-xl font-bold">{t("cancelled.title")}</h2>
          <p className="text-sm text-muted-foreground">{trades.length} {t("cancelled.ordersCount")}</p>
        </div>
      </div>

      {/* Filters */}
      <div className="flex flex-col sm:flex-row gap-3 mb-4">
        <div className="relative flex-1 max-w-xs">
          <Search size={14} className="absolute left-3 top-2.5 text-muted-foreground" />
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={t("cancelled.search")}
            className="pl-8"
          />
        </div>
        <AccountMultiSelect
          accounts={accounts}
          selected={accountFilters}
          onChange={setAccountFilters}
          className="w-full sm:w-[220px]"
        />
      </div>

      {/* Table */}
      <div className="rounded-xl border bg-card overflow-hidden">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{t("cancelled.symbol")}</TableHead>
              <TableHead>{t("cancelled.direction")}</TableHead>
              <TableHead>{t("cancelled.orderType")}</TableHead>
              <TableHead className="text-right">{t("cancelled.price")}</TableHead>
              <TableHead className="text-right">{t("cancelled.lots")}</TableHead>
              <TableHead className="text-right">{t("cancelled.sl")}</TableHead>
              <TableHead className="text-right">{t("cancelled.tp")}</TableHead>
              <TableHead>{t("cancelled.placedAt")}</TableHead>
              <TableHead>{t("cancelled.notes")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {sorted.length === 0 ? (
              <TableRow>
                <TableCell colSpan={9} className="text-center py-16 text-muted-foreground">
                  <div className="flex flex-col items-center gap-2">
                    <XCircle size={32} className="text-muted-foreground/40" />
                    <p>{t("cancelled.noOrders")}</p>
                    <p className="text-xs text-muted-foreground/60">
                      {t("cancelled.noOrdersHint")}
                    </p>
                  </div>
                </TableCell>
              </TableRow>
            ) : (
              sorted.map((t) => (
                <TableRow key={t.id}>
                  <TableCell className="font-medium">{t.symbol}</TableCell>
                  <TableCell>
                    <Badge variant={t.direction === "buy" ? "default" : "destructive"} className="text-xs">
                      {t.direction === "buy" ? buyLabel : sellLabel}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-muted-foreground text-xs">
                    {t.setup || "\u2014"}
                  </TableCell>
                  <TableCell className="text-right">{fmtPrice(t.entry_price)}</TableCell>
                  <TableCell className="text-right">{fmtQty(t.lots)}</TableCell>
                  <TableCell className="text-right text-muted-foreground text-xs">
                    {fmtPrice(t.stop_loss)}
                  </TableCell>
                  <TableCell className="text-right text-muted-foreground text-xs">
                    {fmtPrice(t.take_profit)}
                  </TableCell>
                  <TableCell className="text-muted-foreground text-xs">
                    {fmtTradeTime(t, "dd.MM.yy HH:mm")}
                  </TableCell>
                  <TableCell className="text-muted-foreground text-xs max-w-[200px] truncate">
                    {t.notes || "\u2014"}
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}
