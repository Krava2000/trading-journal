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
        disallow: [
          "/dashboard/",
          "/admin/",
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
