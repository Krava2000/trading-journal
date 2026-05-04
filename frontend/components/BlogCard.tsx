"use client";

import Link from "next/link";
import { useT } from "@/lib/useT";

interface BlogCardProps {
  slug: string;
  title: string;
  description: string;
  category: string;
  readingTime: number;
}

export const CATEGORY_COLORS: Record<string, string> = {
  "Обучение": "bg-blue-500/10 text-blue-400 border-blue-500/20",
  "Руководство": "bg-blue-500/10 text-blue-400 border-blue-500/20",
  "Аналитика": "bg-violet-500/10 text-violet-400 border-violet-500/20",
  "Психология": "bg-amber-500/10 text-amber-400 border-amber-500/20",
  "Сравнение": "bg-emerald-500/10 text-emerald-400 border-emerald-500/20",
  "Импорт": "bg-cyan-500/10 text-cyan-400 border-cyan-500/20",
  "Проп-фирмы": "bg-rose-500/15 text-rose-300 border-rose-500/30",
  "Guide": "bg-blue-500/10 text-blue-400 border-blue-500/20",
  "Analytics": "bg-violet-500/10 text-violet-400 border-violet-500/20",
  "Psychology": "bg-amber-500/10 text-amber-400 border-amber-500/20",
  "Comparison": "bg-emerald-500/10 text-emerald-400 border-emerald-500/20",
  "Import": "bg-cyan-500/10 text-cyan-400 border-cyan-500/20",
  "Prop firms": "bg-rose-500/15 text-rose-300 border-rose-500/30",
};

const DEFAULT_COLOR = "bg-white/5 text-gray-400 border-white/10";

export default function BlogCard({ slug, title, description, category, readingTime }: BlogCardProps) {
  const t = useT();
  const colorClass = CATEGORY_COLORS[category] ?? DEFAULT_COLOR;

  return (
    <Link
      href={`/blog/${slug}`}
      className="block rounded-2xl border border-white/5 hover:border-white/10 bg-white/[0.02] p-6 transition-colors group"
    >
      <div className="flex items-center gap-3 mb-3">
        <span className={`text-xs font-medium px-2.5 py-0.5 rounded-full border ${colorClass}`}>
          {category}
        </span>
        <span className="text-xs text-gray-500">
          {t("blog.readTime", { min: readingTime })}
        </span>
      </div>
      <h2 className="text-lg font-semibold text-white mb-2 group-hover:text-blue-400 transition-colors">
        {title}
      </h2>
      <p className="text-sm text-gray-400 leading-relaxed line-clamp-3">
        {description}
      </p>
    </Link>
  );
}
