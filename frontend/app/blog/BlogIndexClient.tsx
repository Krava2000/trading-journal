"use client";

import { useState } from "react";
import { useT } from "@/lib/useT";
import BlogCard from "@/components/BlogCard";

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

  const visible = posts.slice(0, shown);
  const hasMore = shown < posts.length;

  return (
    <section className="py-16 px-6">
      <div className="max-w-4xl mx-auto">
        <div className="mb-12">
          <h1 className="text-3xl md:text-4xl font-bold mb-2">{t("blog.title")}</h1>
          <p className="text-gray-400">{t("blog.subtitle")}</p>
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
