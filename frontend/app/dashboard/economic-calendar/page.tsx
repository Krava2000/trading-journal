"use client";
import { useMemo } from "react";
import EconomicCalendar from "@/components/EconomicCalendar";
import CalendarHeadlines from "@/components/CalendarHeadlines";
import { economicCalendarWindow } from "@/lib/economicCalendar";
import { useAccounts } from "@/lib/queries";
import { useT } from "@/lib/useT";

export default function DashboardEconomicCalendarPage() {
  const t = useT();
  const { data: accounts = [] } = useAccounts();
  const { from, to, weekStartStr } = useMemo(() => economicCalendarWindow(new Date()), []);

  // Default to the first account's timezone; fall back to the browser zone.
  const defaultTz = useMemo(() => {
    const acctTz = accounts.find((a) => a.timezone)?.timezone;
    return acctTz || Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  }, [accounts]);

  return (
    <div className="p-3 sm:p-5 space-y-6">
      <div>
        <h1 className="text-2xl font-bold">{t("econ.title")}</h1>
        <p className="text-muted-foreground mt-1">{t("econ.subtitle")}</p>
      </div>
      <EconomicCalendar defaultTz={defaultTz} initialFrom={from} initialTo={to} weekStartStr={weekStartStr} />
      <CalendarHeadlines />
    </div>
  );
}
