// Google Analytics 4 measurement id. Unset in dev → <Analytics> renders nothing.
export const GA_ID = process.env.NEXT_PUBLIC_GA_ID;

declare global {
  interface Window {
    gtag?: (...args: unknown[]) => void;
    dataLayer?: unknown[];
  }
}

// Manual SPA page_view. App Router client navigations don't reload the page, so
// without this GA only ever sees the first url of a visit. Gated on window.gtag
// (not GA_ID) so it stays unit-testable; <Analytics> decides whether to mount.
export function pageview(url: string) {
  if (typeof window === "undefined" || !window.gtag) return;
  window.gtag("event", "page_view", {
    page_path: url,
    page_location: window.location.href,
    page_title: document.title,
  });
}
