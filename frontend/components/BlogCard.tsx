"use client";

import Link from "next/link";
import { ChevronRight } from "lucide-react";
import { useT } from "@/lib/useT";
import { useLangStore } from "@/store/lang";
import {
  CATEGORY_COLORS,
  DEFAULT_CATEGORY_COLOR,
  CATEGORY_ACCENT,
  DEFAULT_ACCENT,
  sparkHeights,
} from "@/lib/blogTheme";

interface BlogCardProps {
  slug: string;
  title: string;
  description: string;
  category: string;
  readingTime: number;
  date?: string;
  featured?: boolean;
}

/* Generative "cover": a tiny bar chart seeded by the slug, tinted with the
   category accent. Gives every card a unique visual without real images. */
function SparkCover({ slug, accent, className = "" }: { slug: string; accent: string; className?: string }) {
  const bars = sparkHeights(slug, 14);
  return (
    <div
      aria-hidden
      className={`relative overflow-hidden rounded-lg flex items-end gap-1 px-2 ${className}`}
      style={{ background: `linear-gradient(135deg, ${accent}1f, transparent 70%)` }}
    >
      {bars.map((p, i) => (
        <div
          key={i}
          className="flex-1 rounded-t-sm"
          style={{ height: `${p}%`, background: accent, opacity: 0.2 + (i / bars.length) * 0.55 }}
        />
      ))}
    </div>
  );
}

export default function BlogCard({ slug, title, description, category, readingTime, date, featured }: BlogCardProps) {
  const t = useT();
  const { lang } = useLangStore();
  const colorClass = CATEGORY_COLORS[category] ?? DEFAULT_CATEGORY_COLOR;
  const accent = CATEGORY_ACCENT[category] ?? DEFAULT_ACCENT;
  const dateStr = date
    ? new Date(`${date}T00:00:00Z`).toLocaleDateString(lang === "ru" ? "ru-RU" : "en-US", {
        day: "numeric",
        month: "short",
        year: "numeric",
        timeZone: "UTC",
      })
    : null;

  const meta = (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 mb-3">
      <span className={`text-xs font-medium px-2.5 py-0.5 rounded-full border ${colorClass}`}>
        {category}
      </span>
      {dateStr && <span className="text-xs text-gray-500">{dateStr}</span>}
      <span className="text-xs text-gray-500">
        {t("blog.readTime", { min: readingTime })}
      </span>
    </div>
  );

  if (featured) {
    return (
      <Link
        href={`/blog/${slug}`}
        className="group block h-full rounded-2xl border p-6 md:p-8 transition-all duration-300 hover:-translate-y-0.5 bg-white border-gray-200 shadow-sm hover:border-gray-300 hover:shadow-md dark:bg-white/[0.02] dark:border-white/10 dark:hover:border-white/20 dark:shadow-none"
      >
        <div className="grid md:grid-cols-[1.4fr_1fr] gap-6 md:gap-10 items-center">
          <div>
            {meta}
            <h2 className="text-xl md:text-2xl font-bold leading-snug mb-3 text-gray-900 dark:text-white group-hover:text-blue-600 dark:group-hover:text-blue-400 transition-colors">
              {title}
            </h2>
            <p className="text-sm text-gray-600 dark:text-gray-400 leading-relaxed line-clamp-3 mb-4">
              {description}
            </p>
            <span className="inline-flex items-center gap-1 text-sm font-medium text-blue-600 dark:text-blue-400">
              {t("blog.readArticle")}
              <ChevronRight size={15} className="transition-transform group-hover:translate-x-0.5" />
            </span>
          </div>
          <SparkCover slug={slug} accent={accent} className="hidden md:flex h-36" />
        </div>
      </Link>
    );
  }

  return (
    <Link
      href={`/blog/${slug}`}
      className="group flex h-full flex-col rounded-2xl border p-5 transition-all duration-300 hover:-translate-y-0.5 bg-white border-gray-200 shadow-sm hover:border-gray-300 hover:shadow-md dark:bg-white/[0.02] dark:border-white/5 dark:hover:border-white/15 dark:shadow-none"
    >
      <SparkCover slug={slug} accent={accent} className="h-14 mb-4" />
      {meta}
      <h2 className="text-lg font-semibold mb-2 text-gray-900 dark:text-white group-hover:text-blue-600 dark:group-hover:text-blue-400 transition-colors">
        {title}
      </h2>
      <p className="text-sm text-gray-600 dark:text-gray-400 leading-relaxed line-clamp-3">
        {description}
      </p>
    </Link>
  );
}
