"use client";
import { useSyncExternalStore } from "react";
import { useThemeStore } from "@/store/theme";
import { useT } from "@/lib/useT";

// SSR-safe "is hydrated" flag without a setState-in-effect: returns false on the
// server and the first client render, true thereafter.
const emptySubscribe = () => () => {};
const useMounted = () => useSyncExternalStore(emptySubscribe, () => true, () => false);

// FinancialJuice's official, free, embeddable Headlines widget. Their widgets.js
// loader ultimately just injects this iframe, so we render it directly (no script
// loader needed) — cleaner in React and theme-switching is a URL-param swap.
// Embedding their official widget is their sanctioned distribution channel; we do
// NOT copy/redistribute their content (their ToS forbids that). The free feed is
// delayed, which is fine for an at-a-glance market-news block under the calendar.
const FJ_HEADLINES = "https://feed.financialjuice.com/widgets/headlines.aspx";
const HEIGHT = 500;

export default function CalendarHeadlines() {
  const t = useT();
  const theme = useThemeStore((s) => s.theme);

  // Render the iframe only after mount: the src is theme-dependent and the theme
  // store rehydrates from localStorage on the client, so an SSR'd iframe would
  // risk a hydration mismatch. This also lazy-defers the third-party frame so it
  // never blocks the calendar's first paint.
  const mounted = useMounted();

  const dark = theme === "dark";
  const params = new URLSearchParams({
    wtype: "NEWS",
    mode: dark ? "Dark" : "Light",
    width: "100%",
    height: `${HEIGHT}px`,
    backC: dark ? "0a0a0f" : "ffffff",
    fontC: dark ? "b2b5be" : "334155",
    affurl: "",
  });
  const src = `${FJ_HEADLINES}?${params.toString()}`;

  return (
    <section className="rounded-xl border bg-card overflow-hidden">
      <div className="flex items-center justify-between border-b px-4 py-3">
        <h2 className="text-lg font-semibold">{t("econ.headlines.title")}</h2>
        <a
          href="https://www.financialjuice.com"
          target="_blank"
          rel="noopener noreferrer"
          className="text-xs text-muted-foreground transition-colors hover:text-foreground"
        >
          {t("econ.headlines.via")}
        </a>
      </div>
      {mounted ? (
        <iframe
          // Re-mount (reload) when the theme flips so the widget repaints in the matching mode.
          key={theme}
          src={src}
          title={t("econ.headlines.title")}
          loading="lazy"
          scrolling="no"
          className="block w-full border-0"
          style={{ height: HEIGHT }}
        />
      ) : (
        <div style={{ height: HEIGHT }} className="animate-pulse bg-muted/20" />
      )}
    </section>
  );
}
