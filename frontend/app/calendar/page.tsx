import type { Metadata } from "next";
import Link from "next/link";
import { startOfWeek, endOfWeek, addDays, format } from "date-fns";
import EconomicCalendar from "@/components/EconomicCalendar";
import type { EconomicEvent } from "@/lib/types";

const title = "Экономический календарь — события и новости рынка | DnevnikTrade";
const description = "Экономический календарь: важные макроэкономические события, выход данных по инфляции, ставкам, занятости. Прогноз, факт и предыдущее значение в вашем часовом поясе.";
const url = "https://dnevnik.trade/calendar";

export const metadata: Metadata = {
  title,
  description,
  alternates: { canonical: url },
  openGraph: { title, description, url, type: "website", locale: "ru_RU", siteName: "DnevnikTrade" },
  robots: { index: true, follow: true },
};

// ISR: re-fetch the SSR snapshot every 10 min (daemon polls every 30).
export const revalidate = 600;

function windowRange(): { from: string; to: string; weekStartStr: string } {
  // NOTE: Next server runtime allows Date here (this is not a Workflow script).
  // Window = the current week ± one week (matches the feed's last/this/next
  // week), aligned to Monday so the day-tabs line up.
  const now = new Date();
  const monday = startOfWeek(now, { weekStartsOn: 1 });
  const sunday = endOfWeek(now, { weekStartsOn: 1 });
  const from = addDays(monday, -7).toISOString();
  const to = addDays(sunday, 7).toISOString();
  return { from, to, weekStartStr: format(monday, "yyyy-MM-dd") };
}

async function fetchEvents(from: string, to: string): Promise<EconomicEvent[]> {
  const base = process.env.CALENDAR_API_URL || process.env.NEXT_PUBLIC_API_URL || "";
  try {
    // No impact filter — the client renders the impact checkboxes, so all
    // tiers must be in the payload (default view is High + Medium).
    const res = await fetch(`${base}/economic-calendar/events?from=${from}&to=${to}`, {
      next: { revalidate: 600 },
    });
    if (!res.ok) return [];
    return (await res.json()) as EconomicEvent[];
  } catch {
    return [];
  }
}

export default async function PublicCalendarPage() {
  const { from, to, weekStartStr } = windowRange();
  const events = await fetchEvents(from, to);

  const itemListJsonLd = {
    "@context": "https://schema.org",
    "@type": "ItemList",
    name: "Экономический календарь",
    itemListElement: events.slice(0, 50).map((e, i) => ({
      "@type": "ListItem",
      position: i + 1,
      name: `${e.currency ?? ""} — ${e.title ?? ""}`,
    })),
  };

  return (
    <main className="mx-auto max-w-5xl px-4 py-10">
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(itemListJsonLd) }} />
      <header className="mb-6">
        <h1 className="text-2xl font-bold">Экономический календарь</h1>
        <p className="text-muted-foreground mt-1">Календарь важных макроэкономических событий: публикации по инфляции, ставкам центробанков и занятости. Прогноз, факт и предыдущее значение — в вашем часовом поясе.</p>
      </header>

      <div className="mb-6 rounded-lg border bg-muted/30 p-4 flex flex-wrap items-center justify-between gap-3">
        <span className="text-sm">Веди журнал сделок по этим событиям — бесплатно.</span>
        <Link href="/register" className="rounded bg-primary px-4 py-2 text-sm font-medium text-primary-foreground">
          Открыть бесплатный журнал
        </Link>
      </div>

      <EconomicCalendar defaultTz="Europe/Moscow" initialEvents={events} initialFrom={from} initialTo={to} weekStartStr={weekStartStr} />
    </main>
  );
}
