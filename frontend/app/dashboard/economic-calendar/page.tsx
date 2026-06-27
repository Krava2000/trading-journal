"use client";
import { useMemo } from "react";
import { startOfWeek, endOfWeek, addDays, format } from "date-fns";
import EconomicCalendar from "@/components/EconomicCalendar";
import { useAccounts } from "@/lib/queries";
import { useT } from "@/lib/useT";

function windowRange(): { from: string; to: string; weekStartStr: string } {
  // Current week ± one week (matches the feed), Monday-aligned for the day tabs.
  const now = new Date();
  const monday = startOfWeek(now, { weekStartsOn: 1 });
  const sunday = endOfWeek(now, { weekStartsOn: 1 });
  return {
    from: addDays(monday, -7).toISOString(),
    to: addDays(sunday, 7).toISOString(),
    weekStartStr: format(monday, "yyyy-MM-dd"),
  };
}

export default function DashboardEconomicCalendarPage() {
  const t = useT();
  const { data: accounts = [] } = useAccounts();
  const { from, to, weekStartStr } = useMemo(() => windowRange(), []);

  // Default to the first account's timezone; fall back to the browser zone.
  const defaultTz = useMemo(() => {
    const acctTz = accounts.find((a) => a.timezone)?.timezone;
    return acctTz || Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  }, [accounts]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">{t("econ.title")}</h1>
        <p className="text-muted-foreground mt-1">{t("econ.subtitle")}</p>
      </div>
      <EconomicCalendar defaultTz={defaultTz} initialFrom={from} initialTo={to} weekStartStr={weekStartStr} />
    </div>
  );
}
