import { getAllPosts } from "@/lib/blog";

// Generates /llms.txt — a clean, machine-readable map of the site for AI
// assistants (ChatGPT, Claude, Perplexity, etc.). Mirrors sitemap.ts: the blog
// list is pulled from the same source (content/blog/*.mdx), so new articles
// appear here automatically on the next build — no manual editing.
// Spec: https://llmstxt.org
export const dynamic = "force-static";

const BASE = "https://dnevnik.trade";

const HEADER = `# DnevnikTrade

> DnevnikTrade is a web-based trading journal and analytics platform for traders. It auto-syncs trades from MetaTrader 5, cTrader, Binance and Bybit (plus CSV/XLSX import), then turns them into professional analytics, an emotion-aware diary, a rules and confluences system, a position and risk calculator, goal tracking, a historical backtest with chart replay, and AI-powered trade analysis and mentoring.

Key details:

- Languages: Russian and English (full bilingual interface).
- Broker sync: MetaTrader 5, cTrader, Binance, Bybit; CSV/XLSX import with automatic column detection.
- Core features: trading journal with mood/emotion tracking, setup (confluence) tagging, rules checklist, position and risk calculator, screenshot uploads, multi-currency support, calendar and goals.
- Pro features: AI trade analysis, AI diary analysis, AI mentor; analytics by emotion / rules / session; historical backtest with chart replay; mentor (read-only shared) access.
- Pricing: Free (1 account, up to 10,000 trades, basic analytics). Pro — $15/month, $79/6 months or $129/year (unlimited accounts and trades, full analytics, AI features, backtest, mentoring). The annual plan also accepts USDT (TRC-20).

## Main

- [DnevnikTrade — Home](${BASE}/): Product overview, features, pricing and FAQ for the trading journal.
- [Demo account](${BASE}/demo): Read-only demo preloaded with sample trades to explore the platform.
- [Register](${BASE}/register): Create a free account.
`;

const OPTIONAL = `## Optional

- [Blog index](${BASE}/blog): All trading, journaling and analytics articles with category filtering.
- [Privacy Policy](${BASE}/privacy): Privacy and data protection information.
- [Terms of Service](${BASE}/terms): Terms of service and user agreement.
`;

export function GET() {
  const blogLines = getAllPosts()
    .map((p) => `- [${p.title}](${BASE}/blog/${p.slug}): ${p.description}`)
    .join("\n");

  const body = `${HEADER}\n## Blog\n\n${blogLines}\n\n${OPTIONAL}`;

  return new Response(body, {
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "Cache-Control": "public, max-age=3600, s-maxage=86400",
    },
  });
}
