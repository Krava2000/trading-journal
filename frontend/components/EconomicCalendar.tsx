"use client";
import { Fragment, useEffect, useMemo, useState } from "react";
import { addDays, addWeeks, format, parseISO } from "date-fns";
import { ChevronLeft, ChevronRight, ChevronDown, Clock } from "lucide-react";
import type { EconomicEvent } from "@/lib/types";
import { useEconomicEvents } from "@/lib/queries";
import { asUtc, IMPACT_COLOR, tzDayKey, tzTime } from "@/lib/economicCalendar";
import { lookupExplainer } from "@/lib/economicEventExplainers";
import { useT } from "@/lib/useT";
import { useLangStore } from "@/store/lang";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

type Impact = EconomicEvent["impact"];

// Order shown in the impact filter (low-impact → high-impact, FTMO order).
const IMPACT_ORDER: Impact[] = ["holiday", "low", "medium", "high"];

// Representative city zones, one per UTC offset, ordered west → east. These are
// REAL IANA zones (not fixed Etc/GMT offsets) so daylight saving is handled —
// "Europe/London" correctly shows BST (UTC+1) in summer. The picker shows each
// zone's CURRENT offset live (see `offsetLabel`), e.g. "UTC+1 · London".
const CITY_ZONES: { tz: string; city: string }[] = [
  { tz: "Pacific/Midway", city: "Midway" },
  { tz: "Pacific/Honolulu", city: "Honolulu" },
  { tz: "America/Anchorage", city: "Anchorage" },
  { tz: "America/Los_Angeles", city: "Los Angeles" },
  { tz: "America/Denver", city: "Denver" },
  { tz: "America/Chicago", city: "Chicago" },
  { tz: "America/New_York", city: "New York" },
  { tz: "America/Santiago", city: "Santiago" },
  { tz: "America/Sao_Paulo", city: "São Paulo" },
  { tz: "Atlantic/Azores", city: "Azores" },
  { tz: "UTC", city: "" },
  { tz: "Europe/London", city: "London" },
  { tz: "Europe/Berlin", city: "Berlin" },
  { tz: "Europe/Athens", city: "Athens" },
  { tz: "Europe/Moscow", city: "Moscow" },
  { tz: "Asia/Dubai", city: "Dubai" },
  { tz: "Asia/Karachi", city: "Karachi" },
  { tz: "Asia/Almaty", city: "Almaty" },
  { tz: "Asia/Bangkok", city: "Bangkok" },
  { tz: "Asia/Singapore", city: "Singapore" },
  { tz: "Asia/Tokyo", city: "Tokyo" },
  { tz: "Australia/Sydney", city: "Sydney" },
  { tz: "Pacific/Noumea", city: "Nouméa" },
  { tz: "Pacific/Auckland", city: "Auckland" },
  { tz: "Pacific/Apia", city: "Apia" },
  { tz: "Pacific/Kiritimati", city: "Kiritimati" },
];

/** A zone's CURRENT UTC offset as a label, DST-aware — "UTC+1", "UTC-5",
 *  "UTC", "UTC+5:30". `ref` is the current time (so DST is applied). */
function offsetLabel(tz: string, ref: Date): string {
  try {
    const name = new Intl.DateTimeFormat("en-US", { timeZone: tz, timeZoneName: "shortOffset" })
      .formatToParts(ref).find((p) => p.type === "timeZoneName")?.value ?? "GMT";
    const utc = name.replace("GMT", "UTC"); // "GMT+1" → "UTC+1", "GMT" → "UTC"
    return utc === "UTC+0" ? "UTC" : utc;   // some runtimes emit "GMT+0" for UTC
  } catch {
    return "UTC";
  }
}

export default function EconomicCalendar({
  defaultTz,
  initialEvents,
  initialFrom,
  initialTo,
  weekStartStr,
}: {
  defaultTz: string;
  initialEvents?: EconomicEvent[];
  initialFrom: string;
  initialTo: string;
  /** "yyyy-MM-dd" of the current week's Monday (server-computed → SSR-safe). */
  weekStartStr: string;
}) {
  const t = useT();
  const lang = useLangStore((s) => s.lang);
  const locale = lang === "ru" ? "ru-RU" : "en-GB";

  const baseMonday = useMemo(() => parseISO(weekStartStr), [weekStartStr]);

  // `tz` is a real IANA zone (DST-aware). It MUST init to a deterministic value
  // for SSR + the first client render — timezone-dependent bucketing (day-tab
  // counts, event times) would otherwise differ between server and client and
  // break hydration. A client effect switches to the real zone after mount.
  const [tz, setTz] = useState("UTC");
  useEffect(() => { setTz(defaultTz); }, [defaultTz]);

  // The feed holds last/this/next week, so navigation is bounded to [-1, +1].
  const [weekOffset, setWeekOffset] = useState(0);
  const weekStart = useMemo(() => addWeeks(baseMonday, weekOffset), [baseMonday, weekOffset]);
  const weekDays = useMemo(() => Array.from({ length: 7 }, (_, i) => addDays(weekStart, i)), [weekStart]);
  const weekEnd = weekDays[6];

  // SSR-safe default selected day = the week's Monday; a client effect jumps to
  // "today" once mounted (and whenever the week changes).
  const [selectedKey, setSelectedKey] = useState(() => format(weekStart, "yyyy-MM-dd"));
  useEffect(() => {
    const todayKey = format(new Date(), "yyyy-MM-dd");
    const inWeek = weekDays.some((d) => format(d, "yyyy-MM-dd") === todayKey);
    setSelectedKey(inWeek ? todayKey : format(weekStart, "yyyy-MM-dd"));
  }, [weekStart]); // eslint-disable-line react-hooks/exhaustive-deps

  const [impacts, setImpacts] = useState<Set<Impact>>(new Set<Impact>(["high", "medium"]));
  const [currency, setCurrency] = useState("");
  const [hidePast, setHidePast] = useState(false);
  const [expanded, setExpanded] = useState<number | null>(null);

  // Live clock for the tz label — client-only to avoid an SSR hydration mismatch.
  const [now, setNow] = useState<Date | null>(null);
  useEffect(() => {
    setNow(new Date());
    const id = setInterval(() => setNow(new Date()), 60_000);
    return () => clearInterval(id);
  }, []);

  const { data: events = [] } = useEconomicEvents({ from: initialFrom, to: initialTo }, initialEvents);

  const currencies = useMemo(
    () => Array.from(new Set(events.map((e) => e.currency))).sort(),
    [events],
  );

  // Timezone menu. Labels show the live (DST-aware) offset once mounted
  // ("UTC+1 · London"); before mount we render city-only so SSR and the first
  // client render agree. The page/account zone is added if it isn't a listed city.
  const tzMenu = useMemo(() => {
    const list = CITY_ZONES.some((z) => z.tz === tz)
      ? CITY_ZONES
      : [{ tz, city: tz.split("/").pop()?.replace(/_/g, " ") ?? tz }, ...CITY_ZONES];
    return list.map((z) => {
      const off = now ? offsetLabel(z.tz, now) : null;
      const label = z.city
        ? (off ? `${off} · ${z.city}` : z.city)
        : (off ?? "UTC");
      return { tz: z.tz, label };
    });
  }, [now, tz]);

  // Per-day event counts for the day-tab badges (respects impact + currency).
  const countsByDay = useMemo(() => {
    const m = new Map<string, number>();
    for (const e of events) {
      if (!impacts.has(e.impact)) continue;
      if (currency && e.currency !== currency) continue;
      const k = tzDayKey(e.event_time_utc, tz);
      m.set(k, (m.get(k) ?? 0) + 1);
    }
    return m;
  }, [events, impacts, currency, tz]);

  const dayEvents = useMemo(() => {
    // `now` is null only pre-mount; `hidePast` can't be toggled on until the
    // user clicks (post-mount), so a null `now` means "show all" here.
    const nowMs = now ? now.getTime() : null;
    return events
      .filter((e) => tzDayKey(e.event_time_utc, tz) === selectedKey)
      .filter((e) => impacts.has(e.impact))
      .filter((e) => !currency || e.currency === currency)
      .filter((e) => !hidePast || nowMs === null || new Date(asUtc(e.event_time_utc)).getTime() >= nowMs)
      .sort((a, b) => a.event_time_utc.localeCompare(b.event_time_utc));
  }, [events, tz, selectedKey, impacts, currency, hidePast, now]);

  function toggleImpact(i: Impact) {
    setImpacts((prev) => {
      const next = new Set(prev);
      if (next.has(i)) next.delete(i);
      else next.add(i);
      return next;
    });
  }

  const todayKey = now ? format(now, "yyyy-MM-dd") : null;
  const weekLabel =
    `${new Intl.DateTimeFormat(locale, { day: "numeric", month: "short" }).format(weekStart)} – ` +
    `${new Intl.DateTimeFormat(locale, { day: "numeric", month: "short", year: "numeric" }).format(weekEnd)}`;
  const clockLabel = now
    ? new Intl.DateTimeFormat(locale, { timeZone: tz, hour: "2-digit", minute: "2-digit", hour12: false }).format(now)
    : "--:--";

  return (
    <div className="space-y-3">
      {/* ── Header: Today · week range · timezone clock · day tabs ── */}
      <div className="rounded-xl border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b p-3">
          <Button variant="outline" size="sm" onClick={() => setWeekOffset(0)}>{t("econ.today")}</Button>
          <div className="order-last w-full justify-center flex items-center gap-2 sm:order-none sm:w-auto sm:justify-start">
          <button
            type="button"
            onClick={() => setWeekOffset((o) => Math.max(-1, o - 1))}
            disabled={weekOffset <= -1}
            aria-label={t("econ.prevWeek")}
            className="rounded-md p-1.5 text-muted-foreground transition hover:bg-muted disabled:opacity-30 disabled:hover:bg-transparent"
          >
            <ChevronLeft className="size-4" />
          </button>
          <span className="min-w-0 sm:min-w-[9.5rem] text-center text-sm font-semibold tabular-nums">{weekLabel}</span>
          <button
            type="button"
            onClick={() => setWeekOffset((o) => Math.min(1, o + 1))}
            disabled={weekOffset >= 1}
            aria-label={t("econ.nextWeek")}
            className="rounded-md p-1.5 text-muted-foreground transition hover:bg-muted disabled:opacity-30 disabled:hover:bg-transparent"
          >
            <ChevronRight className="size-4" />
          </button>
          </div>

          <div className="ml-auto flex items-center gap-2 rounded-lg border bg-background px-2.5 py-1.5">
            <Clock className="size-3.5 text-muted-foreground" />
            <span className="text-xs font-medium tabular-nums">{clockLabel}</span>
            <select
              value={tz}
              onChange={(e) => setTz(e.target.value)}
              aria-label={t("econ.timezone")}
              className="cursor-pointer bg-transparent text-xs text-muted-foreground outline-none"
            >
              {tzMenu.map((z) => <option key={z.tz} value={z.tz}>{z.label}</option>)}
            </select>
          </div>
        </div>

        {/* Day tabs */}
        <div className="grid grid-cols-7 gap-1 p-1.5 sm:gap-1.5 sm:p-2">
          {weekDays.map((d) => {
            const key = format(d, "yyyy-MM-dd");
            const isSel = key === selectedKey;
            const isToday = key === todayKey;
            const isPast = todayKey !== null && key < todayKey;
            const count = countsByDay.get(key) ?? 0;
            const wd = new Intl.DateTimeFormat(locale, { weekday: "short" }).format(d);
            return (
              <button
                key={key}
                type="button"
                onClick={() => setSelectedKey(key)}
                className={cn(
                  "flex min-w-0 flex-col items-start gap-0.5 overflow-hidden rounded-lg border px-1 py-1 text-left transition sm:px-2 sm:py-1.5",
                  isSel ? "border-primary bg-primary/10" : "border-transparent hover:bg-muted/60",
                  isPast && !isSel && "opacity-55",
                )}
              >
                <span className="text-[11px] capitalize text-muted-foreground">{wd}</span>
                <span className="flex w-full min-w-0 items-center justify-between gap-0.5 sm:gap-1">
                  <span className={cn("text-sm font-semibold tabular-nums", isToday && "text-primary")}>{d.getDate()}</span>
                  {count > 0 && (
                    <span className={cn(
                      "rounded-full px-1 sm:px-1.5 text-[9px] sm:text-[10px] font-medium tabular-nums shrink-0",
                      isSel ? "bg-primary/20 text-primary" : "bg-muted text-muted-foreground",
                    )}>{count}</span>
                  )}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* ── Filters ── */}
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 rounded-xl border bg-card px-3 py-2.5 text-sm">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <span className="text-muted-foreground">{t("econ.filter.impact")}</span>
          {IMPACT_ORDER.map((i) => (
            <label key={i} className="flex cursor-pointer select-none items-center gap-1.5">
              <input
                type="checkbox"
                checked={impacts.has(i)}
                onChange={() => toggleImpact(i)}
                className="size-3.5 cursor-pointer rounded"
                style={{ accentColor: IMPACT_COLOR[i] }}
              />
              <span className="inline-block size-2.5 rounded-sm" style={{ backgroundColor: IMPACT_COLOR[i] }} />
              <span>{t(`econ.impact.${i}`)}</span>
            </label>
          ))}
        </div>

        <label className="flex cursor-pointer select-none items-center gap-1.5">
          <input type="checkbox" checked={hidePast} onChange={(e) => setHidePast(e.target.checked)} className="size-3.5 cursor-pointer rounded" />
          <span>{t("econ.hidePast")}</span>
        </label>

        <select
          value={currency}
          onChange={(e) => setCurrency(e.target.value)}
          aria-label={t("econ.filter.currency")}
          className="cursor-pointer rounded-md border bg-background px-2 py-1 text-sm"
        >
          <option value="">{t("econ.filter.currency")}: {t("econ.filter.all")}</option>
          {currencies.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>

        <span className="ml-auto text-xs text-muted-foreground">{t("econ.source")}</span>
      </div>

      {/* ── Selected day ── */}
      <div className="overflow-hidden rounded-xl border bg-card">
        <div className="border-l-2 border-primary bg-muted/40 px-4 py-2.5 text-sm font-semibold capitalize">
          {new Intl.DateTimeFormat(locale, { weekday: "long", day: "numeric", month: "long" }).format(parseISO(selectedKey))}
        </div>

        {dayEvents.length === 0 ? (
          <p className="py-12 text-center text-sm text-muted-foreground">{t("econ.empty")}</p>
        ) : (
          <>
          <div className="md:hidden">
            {dayEvents.map((e) => {
              const ex = lookupExplainer(e.title, lang);
              const open = expanded === e.id;
              const past = now ? new Date(asUtc(e.event_time_utc)).getTime() < now.getTime() : false;
              return (
                <div key={e.id} className={cn("border-b last:border-0", past && "opacity-70")}
                  style={{ boxShadow: `inset 3px 0 0 ${IMPACT_COLOR[e.impact]}` }}>
                  <button type="button" onClick={() => ex && setExpanded(open ? null : e.id)}
                    className="w-full px-3 py-2.5 text-left">
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <span className="flex items-center gap-2">
                        {ex ? <ChevronDown className={cn("size-3.5 shrink-0 text-muted-foreground transition-transform", open ? "rotate-0" : "-rotate-90")} /> : null}
                        <span className="inline-flex rounded-md bg-muted px-1.5 py-0.5 font-semibold tabular-nums">{e.currency}</span>
                        <span className="tabular-nums text-muted-foreground">{tzTime(e.event_time_utc, tz)}</span>
                        {past && <span className="text-[10px] uppercase tracking-wide text-muted-foreground">{t("econ.expired")}</span>}
                      </span>
                      <span className="tabular-nums text-muted-foreground">
                        {e.forecast ?? "—"} / {e.previous ?? "—"}
                      </span>
                    </div>
                    <p className="mt-1 text-sm">{e.title}</p>
                  </button>
                  {open && ex && (
                    <div className="space-y-1 bg-muted/30 px-3 py-2.5 text-sm">
                      <p><span className="font-semibold">{t("econ.explainer.what")}:</span> {ex.what}</p>
                      <p><span className="font-semibold">{t("econ.explainer.why")}:</span> {ex.why}</p>
                      <p><span className="font-semibold">{t("econ.explainer.effect")}:</span> {ex.effect}</p>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
          <table className="w-full text-sm hidden md:table">
            <thead>
              <tr className="border-b text-left text-xs text-muted-foreground">
                <th className="px-4 py-2 font-medium">{t("econ.col.event")}</th>
                <th className="px-2 py-2 font-medium">{t("econ.col.currency")}</th>
                <th className="px-2 py-2 font-medium">{t("econ.col.time")}</th>
                <th className="px-2 py-2 text-right font-medium">{t("econ.col.forecast")}</th>
                <th className="px-3 py-2 text-right font-medium">{t("econ.col.previous")}</th>
              </tr>
            </thead>
            <tbody>
              {dayEvents.map((e) => {
                const ex = lookupExplainer(e.title, lang);
                const open = expanded === e.id;
                const past = now ? new Date(asUtc(e.event_time_utc)).getTime() < now.getTime() : false;
                return (
                  <Fragment key={e.id}>
                    <tr
                      className={cn(
                        "border-b transition last:border-0",
                        ex ? "cursor-pointer hover:bg-muted/40" : "",
                        past && "opacity-70",
                      )}
                      onClick={() => ex && setExpanded(open ? null : e.id)}
                    >
                      <td className="py-2.5 pl-4 pr-2" style={{ boxShadow: `inset 3px 0 0 ${IMPACT_COLOR[e.impact]}` }}>
                        <span className="flex items-center gap-1.5">
                          {ex
                            ? <ChevronDown className={cn("size-3.5 shrink-0 text-muted-foreground transition-transform", open ? "rotate-0" : "-rotate-90")} />
                            : <span className="inline-block size-3.5 shrink-0" />}
                          <span>{e.title}</span>
                        </span>
                      </td>
                      <td className="px-2 py-2.5">
                        <span className="inline-flex rounded-md bg-muted px-1.5 py-0.5 text-xs font-semibold tabular-nums">{e.currency}</span>
                      </td>
                      <td className="px-2 py-2.5 tabular-nums">
                        <span>{tzTime(e.event_time_utc, tz)}</span>
                        {past && <span className="ml-2 text-[10px] uppercase tracking-wide text-muted-foreground">{t("econ.expired")}</span>}
                      </td>
                      <td className="px-2 py-2.5 text-right tabular-nums text-muted-foreground">{e.forecast ?? "—"}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums text-muted-foreground">{e.previous ?? "—"}</td>
                    </tr>
                    {open && ex && (
                      <tr className="border-b bg-muted/30">
                        <td colSpan={5} className="space-y-1 px-4 py-3 text-sm">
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
          </>
        )}
      </div>
    </div>
  );
}
