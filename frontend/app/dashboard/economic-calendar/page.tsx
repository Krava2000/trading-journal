"use client";
import { useMemo } from "react";
import EconomicCalendar from "@/components/EconomicCalendar";
import { useAccounts } from "@/lib/queries";
import { useT } from "@/lib/useT";

function windowRange(): { from: string; to: string } {
  const now = new Date();
  return {
    from: new Date(now.getTime() - 7 * 864e5).toISOString(),
    to: new Date(now.getTime() + 14 * 864e5).toISOString(),
  };
}

export default function DashboardEconomicCalendarPage() {
  const t = useT();
  const { data: accounts = [] } = useAccounts();
  const { from, to } = useMemo(windowRange, []);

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
      <EconomicCalendar defaultTz={defaultTz} initialFrom={from} initialTo={to} />
    </div>
  );
}
