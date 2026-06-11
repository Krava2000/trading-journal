import type { MetadataRoute } from "next";
import { getAllPosts } from "@/lib/blog";

export default function sitemap(): MetadataRoute.Sitemap {
  const base = "https://dnevnik.trade";

  // Auth/legal pages (login, register, privacy, terms) are intentionally
  // excluded — they shouldn't be indexed by Google. Each of those pages also
  // sets `robots: { index: false }` in its metadata as a belt-and-suspenders.
  const staticPages: MetadataRoute.Sitemap = [
    { url: base, lastModified: new Date(), changeFrequency: "weekly", priority: 1 },
    { url: `${base}/blog`, lastModified: new Date(), changeFrequency: "weekly", priority: 0.9 },
  ];

  const blogPosts: MetadataRoute.Sitemap = getAllPosts().map((post) => {
    // Real content date from frontmatter; falls back to build time only for
    // posts that somehow lack one.
    const lastDate = post.updated ?? post.date;
    return {
      url: `${base}/blog/${post.slug}`,
      lastModified: lastDate ? new Date(`${lastDate}T00:00:00Z`) : new Date(),
      changeFrequency: "monthly" as const,
      priority: 0.7,
    };
  });

  return [...staticPages, ...blogPosts];
}
