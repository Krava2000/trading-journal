import { getAllPosts } from "@/lib/blog";
import BlogIndexClient from "./BlogIndexClient";
import type { Metadata } from "next";

const title = "Блог о трейдинге — DnevnikTrade";
const description = "Практические статьи о ведении торгового дневника, анализе сделок и улучшении результатов торговли.";
const url = "https://dnevnik.trade/blog";
const ogImage = "https://dnevnik.trade/og-default.png";

export const metadata: Metadata = {
  title,
  description,
  keywords: ["блог о трейдинге", "торговый дневник", "журнал сделок", "аналитика трейдинга", "дисциплина в трейдинге"],
  alternates: {
    canonical: url,
    types: { "application/rss+xml": `${url}/rss.xml` },
  },
  openGraph: {
    title,
    description,
    url,
    locale: "ru_RU",
    type: "website",
    siteName: "DnevnikTrade",
    images: [ogImage],
  },
  twitter: {
    card: "summary_large_image",
    title,
    description,
    images: [ogImage],
  },
  robots: { index: true, follow: true },
};

const breadcrumbJsonLd = {
  "@context": "https://schema.org",
  "@type": "BreadcrumbList",
  itemListElement: [
    { "@type": "ListItem", position: 1, name: "Главная", item: "https://dnevnik.trade" },
    { "@type": "ListItem", position: 2, name: "Блог", item: url },
  ],
};

export default function BlogPage() {
  const posts = getAllPosts();
  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(breadcrumbJsonLd) }}
      />
      <BlogIndexClient posts={posts} />
    </>
  );
}
