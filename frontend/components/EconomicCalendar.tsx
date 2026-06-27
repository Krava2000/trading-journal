"use client";
import { Fragment, useEffect, useMemo, useState } from "react";
import type { EconomicEvent } from "@/lib/types";
import { useEconomicEvents } from "@/lib/queries";
import { compareActual, IMPACT_COLOR } from "@/lib/economicCalendar";
import { lookupExplainer } from "@/lib/economicEventExplainers";
import { useT } from "@/lib/useT";
import { useLangStore } from "@/store/lang";

type Impact = EconomicEvent["impact"];
const ALL_IMPACTS: Impact[] = ["high", "medium", "low", "holiday"];

function fmtTime(iso: string, tz: string): { date: string; time: string } {
  const d = new Date(iso);
  const date = new Intl.DateTimeFormat("en-GB", { timeZone: tz, weekday: "short", day: "2-digit", month: "short" }).format(d);
  const time = new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", hour12: false }).format(d);
  return { date, time };
}

export default function EconomicCalendar({
  defaultTz,
  initialEvents,
  initialFrom,
  initialTo,
}: {
  defaultTz: string;
  initialEvents?: EconomicEvent[];
  initialFrom: string;
  initialTo: string;
}) {
  const t = useT();
  const lang = useLangStore((s) => s.lang);
  const [tz, setTz] = useState(defaultTz);
  // Re-sync to the resolved default tz when it changes (e.g. the dashboard's
  // account timezone arrives after a cold-cache load). On the public page
  // defaultTz is a constant, so this fires once at mount as a no-op.
  useEffect(() => {
    setTz(defaultTz);
  }, [defaultTz]);
  const [impacts, setImpacts] = useState<Set<Impact>>(new Set<Impact>(["high"]));
  const [currency, setCurrency] = useState<string>("");
  const [expanded, setExpanded] = useState<number | null>(null);

  const { data: events = [] } = useEconomicEvents(
    { from: initialFrom, to: initialTo },
    initialEvents,
  );

  const currencies = useMemo(
    () => Array.from(new Set(events.map((e) => e.currency))).sort(),
    [events],
  );

  const filtered = useMemo(
    () => events.filter((e) => impacts.has(e.impact) && (!currency || e.currency === currency)),
    [events, impacts, currency],
  );

  const byDay = useMemo(() => {
    const groups = new Map<string, EconomicEvent[]>();
    for (const e of filtered) {
      const { date } = fmtTime(e.event_time_utc, tz);
      (groups.get(date) ?? groups.set(date, []).get(date)!).push(e);
    }
    return Array.from(groups.entries());
  }, [filtered, tz]);

  function toggleImpact(i: Impact) {
    setImpacts((prev) => {
      const next = new Set(prev);
      if (next.has(i)) next.delete(i);
      else next.add(i);
      return next;
    });
  }

  return (
    <div className="space-y-4">
      {/* Filters */}
      <div className="flex flex-wrap items-center gap-4">
        <div className="flex items-center gap-2">
          <span className="text-sm text-muted-foreground">{t("econ.filter.impact")}:</span>
          {ALL_IMPACTS.map((i) => (
            <button
              key={i}
              onClick={() => toggleImpact(i)}
              className={`rounded px-2 py-1 text-xs font-medium border transition ${impacts.has(i) ? "text-white" : "opacity-50"}`}
              style={{ backgroundColor: impacts.has(i) ? IMPACT_COLOR[i] : "transparent", borderColor: IMPACT_COLOR[i] }}
            >
              {t(`econ.impact.${i}`)}
            </button>
          ))}
        </div>
        <select value={currency} onChange={(e) => setCurrency(e.target.value)} className="rounded border bg-background px-2 py-1 text-sm">
          <option value="">{t("econ.filter.all")}</option>
          {currencies.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        <select value={tz} onChange={(e) => setTz(e.target.value)} className="ml-auto rounded border bg-background px-2 py-1 text-sm">
          {[defaultTz, "UTC", "Europe/Moscow", "Europe/London", "America/New_York"]
            .filter((v, idx, arr) => arr.indexOf(v) === idx)
            .map((z) => <option key={z} value={z}>{z}</option>)}
        </select>
      </div>

      {/* Table */}
      {byDay.length === 0 && <p className="text-sm text-muted-foreground py-8 text-center">{t("econ.empty")}</p>}
      {byDay.map(([day, dayEvents]) => (
        <div key={day} className="rounded-lg border">
          <div className="border-b bg-muted/40 px-4 py-2 text-sm font-semibold">{day}</div>
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-muted-foreground">
                <th className="px-4 py-2">{t("econ.col.event")}</th>
                <th className="px-2 py-2">{t("econ.col.currency")}</th>
                <th className="px-2 py-2">{t("econ.col.time")}</th>
                <th className="px-2 py-2 text-right">{t("econ.col.actual")}</th>
                <th className="px-2 py-2 text-right">{t("econ.col.forecast")}</th>
                <th className="px-2 py-2 text-right">{t("econ.col.previous")}</th>
              </tr>
            </thead>
            <tbody>
              {dayEvents.map((e) => {
                const dir = compareActual(e.actual, e.forecast);
                const ex = lookupExplainer(e.title, lang);
                const open = expanded === e.id;
                return (
                  <Fragment key={e.id}>
                    <tr className="border-t hover:bg-muted/30 cursor-pointer" onClick={() => ex && setExpanded(open ? null : e.id)}>
                      <td className="px-4 py-2">
                        <span className="mr-2 inline-block h-2 w-2 rounded-full align-middle" style={{ backgroundColor: IMPACT_COLOR[e.impact] }} />
                        {e.title}
                      </td>
                      <td className="px-2 py-2">{e.currency}</td>
                      <td className="px-2 py-2 tabular-nums">{fmtTime(e.event_time_utc, tz).time}</td>
                      <td className={`px-2 py-2 text-right tabular-nums ${dir === "up" ? "text-green-500" : dir === "down" ? "text-red-500" : ""}`}>{e.actual ?? "—"}</td>
                      <td className="px-2 py-2 text-right tabular-nums">{e.forecast ?? "—"}</td>
                      <td className="px-2 py-2 text-right tabular-nums">{e.previous ?? "—"}</td>
                    </tr>
                    {open && ex && (
                      <tr className="border-t bg-muted/20">
                        <td colSpan={6} className="px-4 py-3 text-sm space-y-1">
                          <p><span className="font-semibold">{t("econ.explainer.what")}:</span> {ex.what}</p>
                          <p><span className="font-semibold">{t("econ.explainer.why")}:</span> {ex.why}</p>
                          <p><span className="font-semibold">{t("econ.explainer.effect")}:</span> {ex.effect}</p>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      ))}
      <p className="text-xs text-muted-foreground text-right">{t("econ.source")}</p>
    </div>
  );
}
