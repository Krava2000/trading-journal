import { getAllPosts } from "@/lib/blog";

export const dynamic = "force-static";

function esc(s: string): string {
  // & must be replaced first — later replacements introduce entities
  // containing & that must not be double-escaped.
  return s
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;");
}

export async function GET() {
  const base = "https://dnevnik.trade";
  const posts = getAllPosts();

  const items = posts
    .map((p) => {
      const url = `${base}/blog/${p.slug}`;
      const pubDate = p.date ? new Date(`${p.date}T00:00:00Z`).toUTCString() : undefined;
      return [
        "    <item>",
        `      <title>${esc(p.title)}</title>`,
        `      <link>${url}</link>`,
        `      <guid isPermaLink="true">${url}</guid>`,
        pubDate ? `      <pubDate>${pubDate}</pubDate>` : null,
        `      <category>${esc(p.category)}</category>`,
        `      <description>${esc(p.description)}</description>`,
        "    </item>",
      ]
        .filter(Boolean)
        .join("\n");
    })
    .join("\n");

  const xml = `<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>Блог DnevnikTrade</title>
    <link>${base}/blog</link>
    <atom:link href="${base}/blog/rss.xml" rel="self" type="application/rss+xml"/>
    <description>Практические статьи о ведении торгового дневника, анализе сделок и дисциплине</description>
    <language>ru</language>
${items}
  </channel>
</rss>
`;

  return new Response(xml, {
    headers: { "Content-Type": "application/rss+xml; charset=utf-8" },
  });
}
