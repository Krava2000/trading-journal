"use client";

import { useState, useMemo } from "react";
import { useT } from "@/lib/useT";
import BlogCard from "@/components/BlogCard";
import { CATEGORY_COLORS } from "@/components/BlogCard";

const PAGE_SIZE = 12;

interface Post {
  slug: string;
  title: string;
  description: string;
  category: string;
  readingTime: number;
}

export default function BlogIndexClient({ posts }: { posts: Post[] }) {
  const t = useT();
  const [shown, setShown] = useState(PAGE_SIZE);
  const [selectedCategories, setSelectedCategories] = useState<Set<string>>(new Set());

  const categories = useMemo(() => {
    const cats = new Set<string>();
    posts.forEach((p) => cats.add(p.category));
    return [...cats];
  }, [posts]);

  const toggleCategory = (cat: string) => {
    setSelectedCategories((prev) => {
      const next = new Set(prev);
      if (next.has(cat)) next.delete(cat);
      else next.add(cat);
      return next;
    });
    setShown(PAGE_SIZE);
  };

  const filtered = selectedCategories.size === 0
    ? posts
    : posts.filter((p) => selectedCategories.has(p.category));

  const visible = filtered.slice(0, shown);
  const hasMore = shown < filtered.length;

  return (
    <section className="py-16 px-6">
      <div className="max-w-4xl mx-auto">
        <div className="mb-8">
          <h1 className="text-3xl md:text-4xl font-bold mb-2">{t("blog.title")}</h1>
          <p className="text-gray-400">{t("blog.subtitle")}</p>
        </div>

        {/* Category filters */}
        <div className="flex flex-wrap gap-2 mb-8">
          {categories.map((cat) => {
            const active = selectedCategories.has(cat);
            const colorClass = CATEGORY_COLORS[cat] ?? "bg-white/5 text-gray-400 border-white/10";
            return (
              <button
                key={cat}
                onClick={() => toggleCategory(cat)}
                className={`text-xs font-medium px-3 py-1.5 rounded-full border transition-all ${
                  active
                    ? colorClass
                    : "bg-transparent text-gray-500 border-white/10 hover:border-white/20"
                }`}
              >
                {cat}
              </button>
            );
          })}
          {selectedCategories.size > 0 && (
            <button
              onClick={() => { setSelectedCategories(new Set()); setShown(PAGE_SIZE); }}
              className="text-xs text-gray-500 hover:text-gray-300 px-2 py-1.5 transition-colors"
            >
              {t("blog.clearFilter")}
            </button>
          )}
        </div>

        {visible.length === 0 ? (
          <p className="text-gray-500 text-center py-20">{t("blog.noPosts")}</p>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {visible.map((post) => (
              <BlogCard key={post.slug} {...post} />
            ))}
          </div>
        )}

        {hasMore && (
          <div className="text-center mt-8">
            <button
              onClick={() => setShown((s) => s + PAGE_SIZE)}
              className="px-6 py-2.5 border border-white/10 hover:border-white/20 rounded-xl text-sm text-gray-300 transition-colors"
            >
              {t("blog.showMore")}
            </button>
          </div>
        )}
      </div>
    </section>
  );
}
