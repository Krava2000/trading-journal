import { getAllSlugs, getPostBySlug, type BlogPost } from "@/lib/blog";

// Generates /llms-full.txt — the full text of every blog article concatenated
// into one file, for AI assistants that prefer complete context over a link
// map. Companion to /llms.txt. Content comes from content/blog/*.mdx (the same
// source as the blog itself), so it stays in sync automatically on each build.
// Spec: https://llmstxt.org
export const dynamic = "force-static";

const BASE = "https://dnevnik.trade";

const HEADER = `# DnevnikTrade — Full content

> DnevnikTrade is a web-based trading journal and analytics platform for traders, with auto-sync from MetaTrader 5, cTrader, Binance and Bybit, professional analytics, an emotion-aware diary, a rules and confluences system, a position and risk calculator, historical backtest with chart replay, and AI-powered trade analysis and mentoring.

This file contains the full text of every DnevnikTrade blog article (in Russian), concatenated for AI assistants that prefer complete context. For a concise link map, see ${BASE}/llms.txt`;

export function GET() {
  const articles = getAllSlugs()
    .map((slug) => getPostBySlug(slug))
    .filter((p): p is BlogPost => p !== null)
    .map((p) => {
      const url = `${BASE}/blog/${p.slug}`;
      const tldr = p.tldr ? `**Кратко:** ${p.tldr}\n\n` : "";
      return `# ${p.title}\n\nИсточник: ${url}\n\n${tldr}${p.content.trim()}`;
    });

  const body = `${HEADER}\n\n---\n\n${articles.join("\n\n---\n\n")}\n`;

  return new Response(body, {
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "Cache-Control": "public, max-age=3600, s-maxage=86400",
    },
  });
}
