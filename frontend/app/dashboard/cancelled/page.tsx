"use client";
import { useState, useMemo } from "react";
import { format } from "date-fns";
import { Search, XCircle } from "lucide-react";
import { useTrades, useAccounts } from "@/lib/queries";
import { useDebounce } from "@/lib/useDebounce";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";

export default function CancelledPage() {
  const [search, setSearch] = useState("");
  const [accountFilter, setAccountFilter] = useState("");

  const debouncedSearch = useDebounce(search, 400);
  const { data } = useTrades(
    accountFilter || undefined,
    debouncedSearch || undefined,
    1, 500, "open_time", "desc",
    "cancelled"
  );
  const trades = data?.items ?? [];
  const { data: accounts = [] } = useAccounts();

  const sorted = useMemo(
    () => [...trades].sort((a, b) => new Date(b.open_time).getTime() - new Date(a.open_time).getTime()),
    [trades]
  );

  return (
    <div className="p-6">
      <div className="flex items-center justify-between mb-5">
        <div>
          <h2 className="text-xl font-bold">Отменённые ордера</h2>
          <p className="text-sm text-muted-foreground">{trades.length} ордеров</p>
        </div>
      </div>

      {/* Filters */}
      <div className="flex gap-3 mb-4">
        <div className="relative flex-1 max-w-xs">
          <Search size={14} className="absolute left-3 top-2.5 text-muted-foreground" />
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Поиск по символу..."
            className="pl-8"
          />
        </div>
        <Select value={accountFilter || null} onValueChange={(v) => setAccountFilter(v === "all" ? "" : v ?? "")}>
          <SelectTrigger className="w-[180px]">
            <SelectValue placeholder="Все счета">{(value: string) => { const a = accounts.find(x => String(x.id) === value); return a ? a.name : "Все счета"; }}</SelectValue>
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all" label="Все счета">Все счета</SelectItem>
            {accounts.map((a) => (
              <SelectItem key={a.id} value={String(a.id)} label={a.name}>{a.name}</SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {/* Table */}
      <div className="rounded-xl border bg-card overflow-hidden">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Символ</TableHead>
              <TableHead>Направление</TableHead>
              <TableHead>Тип ордера</TableHead>
              <TableHead className="text-right">Цена</TableHead>
              <TableHead className="text-right">Лоты</TableHead>
              <TableHead className="text-right">Stop Loss</TableHead>
              <TableHead className="text-right">Take Profit</TableHead>
              <TableHead>Поставлен</TableHead>
              <TableHead>Заметки</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {sorted.length === 0 ? (
              <TableRow>
                <TableCell colSpan={9} className="text-center py-16 text-muted-foreground">
                  <div className="flex flex-col items-center gap-2">
                    <XCircle size={32} className="text-muted-foreground/40" />
                    <p>Отменённых ордеров нет.</p>
                    <p className="text-xs text-muted-foreground/60">
                      Они появятся здесь после синхронизации с MT5 или если вручную установить статус &quot;cancelled&quot;.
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
                      {t.direction === "buy" ? "BUY" : "SELL"}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-muted-foreground text-xs">
                    {t.setup || "—"}
                  </TableCell>
                  <TableCell className="text-right">{t.entry_price}</TableCell>
                  <TableCell className="text-right">{t.lots}</TableCell>
                  <TableCell className="text-right text-muted-foreground text-xs">
                    {t.stop_loss ?? "—"}
                  </TableCell>
                  <TableCell className="text-right text-muted-foreground text-xs">
                    {t.take_profit ?? "—"}
                  </TableCell>
                  <TableCell className="text-muted-foreground text-xs">
                    {format(new Date(t.open_time), "dd.MM.yy HH:mm")}
                  </TableCell>
                  <TableCell className="text-muted-foreground text-xs max-w-[200px] truncate">
                    {t.notes || "—"}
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
