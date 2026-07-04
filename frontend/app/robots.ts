import type { MetadataRoute } from "next";

export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      {
        userAgent: "*",
        allow: "/",
        // Private app areas + technical/utility pages. The token pages
        // (verify-email, reset-password, mentor/connect) arrive only via
        // emailed links and carry sensitive tokens — keep crawlers out
        // entirely so they never spend crawl budget on them or index a
        // tokenised URL. /demo is a POST-and-redirect bootstrap page.
        // Each of these pages also sets `robots: { index: false }` in a
        // layout as a belt-and-suspenders (see the *_layout.tsx files).
        //
        // NOTE: /dashboard and /admin are intentionally NOT disallowed here.
        // For logged-out visitors proxy.ts 301-redirects the two shell roots
        // to "/" (the de-index signal) and 302-redirects deeper paths to
        // /login, which is robots-noindex. A URL blocked by robots.txt is
        // never fetched, so a crawler would never SEE those redirects — and
        // the stale /dashboard entry (indexed with the landing page's meta)
        // would linger. Leaving them crawlable lets Yandex/Google consume the
        // redirects and drop the entries; the dashboard/admin layouts also
        // export robots:{index:false} as the belt-and-suspenders. Once Search
        // Console + Yandex Webmaster confirm both are excluded, they MAY be
        // re-added below in bare form ("/dashboard", "/admin" — no trailing
        // slash, so the prefix also covers subpaths) purely to save crawl
        // budget. That re-add has no correctness impact.
        disallow: [
          "/api/",
          "/verify-email",
          "/reset-password",
          "/forgot-password",
          "/mentor/connect/",
          "/demo",
        ],
      },
    ],
    sitemap: "https://dnevnik.trade/sitemap.xml",
  };
}
