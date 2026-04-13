import { getAllPosts } from "@/lib/blog";
import BlogIndexClient from "./BlogIndexClient";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Блог о трейдинге — DnevnikTrade",
  description: "Практические статьи о ведении торгового дневника, анализе сделок и улучшении результатов торговли.",
  keywords: ["блог о трейдинге", "торговый дневник", "журнал сделок", "аналитика трейдинга", "дисциплина в трейдинге"],
  alternates: { canonical: "https://dnevnik.trade/blog" },
  openGraph: {
    title: "Блог о трейдинге — DnevnikTrade",
    description: "Практические статьи о ведении торгового дневника, анализе сделок и улучшении результатов торговли.",
    url: "https://dnevnik.trade/blog",
    locale: "ru_RU",
    type: "website",
    images: ["https://dnevnik.trade/og-default.png"],
  },
  robots: { index: true, follow: true },
};

export default function BlogPage() {
  const posts = getAllPosts();
  return <BlogIndexClient posts={posts} />;
}
