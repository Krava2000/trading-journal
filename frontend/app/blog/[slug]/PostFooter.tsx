"use client";

import Link from "next/link";
import { ChevronRight } from "lucide-react";
import { useT } from "@/lib/useT";
import BlogCard from "@/components/BlogCard";

interface RelatedPost {
  slug: string;
  title: string;
  description: string;
  category: string;
  readingTime: number;
  date?: string;
}

export default function PostFooter({ relatedPosts }: { relatedPosts: RelatedPost[] }) {
  const t = useT();

  return (
    <>
      {/* CTA */}
      <div className="mt-16 rounded-2xl border p-8 text-center border-gray-200 bg-white shadow-sm dark:border-white/10 dark:bg-white/[0.02] dark:shadow-none">
        <h3 className="text-xl font-bold mb-3">{t("blog.ctaTitle")}</h3>
        <p className="text-sm text-gray-600 dark:text-gray-400 max-w-md mx-auto">{t("blog.ctaText1")}</p>
        <p className="text-sm text-gray-600 dark:text-gray-400 mb-6 max-w-md mx-auto">{t("blog.ctaText2")}</p>
        <Link
          href="/register"
          className="inline-flex items-center gap-2 px-6 py-3 bg-blue-600 hover:bg-blue-700 rounded-xl text-sm font-semibold text-white transition-colors"
        >
          {t("blog.ctaButton")} <ChevronRight size={16} />
        </Link>
      </div>

      {/* Related posts */}
      {relatedPosts.length > 0 && (
        <div className="mt-16">
          <h3 className="text-lg font-semibold mb-4">{t("blog.readAlso")}</h3>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            {relatedPosts.slice(0, 3).map((rp) => (
              <BlogCard key={rp.slug} {...rp} />
            ))}
          </div>
        </div>
      )}
    </>
  );
}
