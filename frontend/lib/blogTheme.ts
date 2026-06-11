// Category styling shared by client components (BlogCard, BlogIndexClient)
// and server components (blog/[slug]/page.tsx) — keep this file free of
// "use client" so both sides can import it.

export const CATEGORY_COLORS: Record<string, string> = {
  "Обучение": "bg-blue-500/10 text-blue-600 border-blue-500/25 dark:text-blue-400 dark:border-blue-500/20",
  "Руководство": "bg-blue-500/10 text-blue-600 border-blue-500/25 dark:text-blue-400 dark:border-blue-500/20",
  "Аналитика": "bg-violet-500/10 text-violet-600 border-violet-500/25 dark:text-violet-400 dark:border-violet-500/20",
  "Психология": "bg-amber-500/10 text-amber-600 border-amber-500/25 dark:text-amber-400 dark:border-amber-500/20",
  "Сравнение": "bg-emerald-500/10 text-emerald-600 border-emerald-500/25 dark:text-emerald-400 dark:border-emerald-500/20",
  "Импорт": "bg-cyan-500/10 text-cyan-600 border-cyan-500/25 dark:text-cyan-400 dark:border-cyan-500/20",
  "Проп-фирмы": "bg-rose-500/15 text-rose-600 border-rose-500/30 dark:text-rose-300 dark:border-rose-500/30",
  Guide: "bg-blue-500/10 text-blue-600 border-blue-500/25 dark:text-blue-400 dark:border-blue-500/20",
  Analytics: "bg-violet-500/10 text-violet-600 border-violet-500/25 dark:text-violet-400 dark:border-violet-500/20",
  Psychology: "bg-amber-500/10 text-amber-600 border-amber-500/25 dark:text-amber-400 dark:border-amber-500/20",
  Comparison: "bg-emerald-500/10 text-emerald-600 border-emerald-500/25 dark:text-emerald-400 dark:border-emerald-500/20",
  Import: "bg-cyan-500/10 text-cyan-600 border-cyan-500/25 dark:text-cyan-400 dark:border-cyan-500/20",
  "Prop firms": "bg-rose-500/15 text-rose-600 border-rose-500/30 dark:text-rose-300 dark:border-rose-500/30",
};

export const DEFAULT_CATEGORY_COLOR =
  "bg-gray-500/10 text-gray-600 border-gray-400/30 dark:bg-white/5 dark:text-gray-400 dark:border-white/10";

/** Accent hex per category — drives the generative sparkline covers. */
export const CATEGORY_ACCENT: Record<string, string> = {
  "Обучение": "#3b82f6",
  "Руководство": "#3b82f6",
  "Аналитика": "#8b5cf6",
  "Психология": "#f59e0b",
  "Сравнение": "#10b981",
  "Импорт": "#06b6d4",
  "Проп-фирмы": "#f43f5e",
  Guide: "#3b82f6",
  Analytics: "#8b5cf6",
  Psychology: "#f59e0b",
  Comparison: "#10b981",
  Import: "#06b6d4",
  "Prop firms": "#f43f5e",
};

export const DEFAULT_ACCENT = "#3b82f6";

/** Deterministic pseudo-random bar heights from the slug (SSR-safe — no
 * Math.random, so server and client render identical covers). The constants
 * are the classic glibc LCG parameters; any fixed LCG works, do not "fix". */
export function sparkHeights(slug: string, n: number): number[] {
  let h = 0;
  for (let i = 0; i < slug.length; i++) h = (h * 31 + slug.charCodeAt(i)) >>> 0;
  return Array.from({ length: n }, () => {
    h = (h * 1103515245 + 12345) >>> 0;
    return 25 + (h % 70);
  });
}
