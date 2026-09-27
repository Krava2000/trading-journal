import { NextRequest, NextResponse } from "next/server";
import { inlineScriptsForCsp } from "@/lib/inline-scripts";

// ── Auth gate ────────────────────────────────────────────────────────────────
// Server-redirect logged-out visitors out of the app shell (/dashboard, /admin).
// Two audiences, two destinations:
//   1. SEO — the two SHELL ROOTS (/dashboard, /admin — exactly the URLs Yandex
//      indexed with the landing page's inherited meta) 301 to "/": the permanent
//      signal that consolidates onto the landing page and drops the stale
//      entries. The dashboard/admin layouts also export robots:{index:false} as
//      the belt-and-suspenders behind this gate.
//   2. UX — deeper paths (/dashboard/support from ticket emails, bookmarks…)
//      302 to /login?next=<path>. The auth cookie lives 60 min, so a returning
//      user is almost always cookieless — a bounce to the marketing page would
//      strand them and drop the deep link; login/page.tsx honours ?next= after
//      sign-in. /login is robots-noindex, so crawlers drop these URLs too.
// "Logged in" == the request carries the httpOnly `access_token` cookie
// (lockstep with backend/auth.py COOKIE_NAME). This is an optimistic presence
// check only — the backend still validates the token on every API call (a
// present-but-invalid cookie renders the shell, then lib/api.ts 401s to
// /login). The proxy is NOT the authz boundary.
const AUTH_COOKIE = "access_token";
const PROTECTED_PREFIXES = ["/dashboard", "/admin"];

// Каноничный origin для прод-редиректов, как в robots.ts / sitemap.ts /
// app/layout.tsx. Строить Location из request.url в production нельзя: это
// тот Host, который nginx передал standalone-серверу Next, и без
// `proxy_set_header Host $host` в конфиге получился бы редирект на
// http://127.0.0.1:3000/. (Относительный Location Next-middleware не
// принимает — адаптер валидирует его через new URL() и кидает Invalid URL.)
const CANONICAL_ORIGIN = "https://dnevnik.trade";

// ── Реферальная программа ────────────────────────────────────────────────────
// При заходе на любой URL с ?ref=CODE сохраняем код в cookie на 30 дней. Cookie
// читается в /auth/register на бэке (или клиентом) и привязывает
// зарегистрированного юзера к партнёру.
const REFERRAL_COOKIE = "ref_code";
const REFERRAL_TTL_SECONDS = 60 * 60 * 24 * 30; // 30 дней

// ── Content-Security-Policy ──────────────────────────────────────────────────
// Two policies:
//   * STRICT for the app shell (/dashboard, /admin): Next's own inline scripts
//     get a per-request nonce (those layouts are force-dynamic so the nonce
//     reaches them), our few static inline snippets are allowed by SHA-256 hash
//     (lib/inline-scripts.ts), everything else must come from 'self' or an
//     allow-listed analytics host. No 'unsafe-inline' — an injected <script>
//     (e.g. through user HTML rendered in a mentor's browser) does not run.
//   * RELAXED for the public pages (landing, blog, auth pages): they are
//     prerendered at build time, so no nonce exists and Next's hydration
//     scripts need 'unsafe-inline'. They render no user-authored content.
// Both share the non-script directives (no framing, no plugins, no foreign
// form targets, connections only to our API + analytics).
const IS_DEV = process.env.NODE_ENV !== "production";
const GA_ID = process.env.NEXT_PUBLIC_GA_ID;
const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api";

// Yandex.Metrika counter hosts — the "general list of addresses" in Metrika's CSP
// guide. tag.js sends hits to, opens Webvisor's session-replay socket on
// (wss://<host>/solid.ws) and frames match.html from mcOptions.local_host, which
// Yandex sets per visitor and may be any regional domain (default mc.yandex.com).
const METRIKA_HOSTS = [
  "mc.yandex.ru", "mc.yandex.az", "mc.yandex.by", "mc.yandex.co.il", "mc.yandex.com",
  "mc.yandex.com.am", "mc.yandex.com.ge", "mc.yandex.com.tr", "mc.yandex.ee", "mc.yandex.fr",
  "mc.yandex.kg", "mc.yandex.kz", "mc.yandex.lt", "mc.yandex.lv", "mc.yandex.md",
  "mc.yandex.tj", "mc.yandex.tm", "mc.yandex.uz", "mc.webvisor.com", "mc.webvisor.org",
];

const ANALYTICS_SCRIPT_HOSTS = [
  "https://mc.yandex.ru", "https://mc.yandex.com", "https://mc.webvisor.org", "https://mc.webvisor.com", "https://yastatic.net",
  ...(GA_ID ? ["https://www.googletagmanager.com"] : []),
];
const ANALYTICS_CONNECT_HOSTS = [
  // An https:// source never matches wss://, so each counter host is listed for both.
  ...METRIKA_HOSTS.flatMap((h) => [`https://${h}`, `wss://${h}`]),
  ...(GA_ID ? ["https://www.google-analytics.com", "https://*.google-analytics.com", "https://*.analytics.google.com", "https://www.googletagmanager.com"] : []),
];
// Third-party embeds: Yandex.Metrika's cross-domain frame (match.html on the counter
// host), FinancialJuice headlines widget.
const FRAME_HOSTS = [...METRIKA_HOSTS.map((h) => `https://${h}`), "https://feed.financialjuice.com"];

function apiOrigins(): string[] {
  try {
    const u = new URL(API_URL);
    const http = u.origin;
    const ws = http.replace(/^http/, "ws");
    return http === "null" ? [] : [http, ws];
  } catch {
    return [];
  }
}

function sha256Base64(text: string): Promise<string> {
  return crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)).then((buf) => {
    let bin = "";
    for (const b of new Uint8Array(buf)) bin += String.fromCharCode(b);
    return `'sha256-${btoa(bin)}'`;
  });
}

let inlineHashesPromise: Promise<string[]> | null = null;
function inlineHashes(): Promise<string[]> {
  if (!inlineHashesPromise) {
    inlineHashesPromise = Promise.all(inlineScriptsForCsp(GA_ID).map(sha256Base64));
  }
  return inlineHashesPromise;
}

function makeNonce(): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin);
}

function buildCsp(scriptSrc: string[]): string {
  const api = apiOrigins();
  const directives = [
    "default-src 'self'",
    `script-src ${scriptSrc.join(" ")}`,
    // Tailwind ships static CSS, but React inline `style={}` attributes and
    // next/font's @font-face block are inline styles — those need 'unsafe-inline'
    // (style attributes cannot be nonced).
    "style-src 'self' 'unsafe-inline'",
    // Uploads come from the API origin (explicitly listed: in dev it is plain
    // http://localhost:8000, which `https:` would not cover), journal entries
    // may embed external images, analytics use tracking pixels, html-to-image
    // renders data:/blob: URIs.
    `img-src 'self' data: blob: https: ${api.filter((o) => o.startsWith("http")).join(" ")}`.trimEnd(),
    "font-src 'self' data:",
    `connect-src 'self' ${[...api, ...ANALYTICS_CONNECT_HOSTS].join(" ")}`,
    `frame-src ${FRAME_HOSTS.join(" ")}`,
    "worker-src 'self' blob:",
    "media-src 'self' blob:",
    "manifest-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ];
  return directives.join("; ");
}

async function cspFor(strict: boolean): Promise<{ header: string; nonce: string | null }> {
  if (strict) {
    const nonce = makeNonce();
    const hashes = await inlineHashes();
    const scriptSrc = ["'self'", `'nonce-${nonce}'`, ...hashes, ...ANALYTICS_SCRIPT_HOSTS, ...(IS_DEV ? ["'unsafe-eval'"] : [])];
    return { header: buildCsp(scriptSrc), nonce };
  }
  const scriptSrc = ["'self'", "'unsafe-inline'", ...ANALYTICS_SCRIPT_HOSTS, ...(IS_DEV ? ["'unsafe-eval'"] : [])];
  return { header: buildCsp(scriptSrc), nonce: null };
}

function bounceTo(request: NextRequest, path: string, status: 301 | 302): NextResponse {
  const base =
    process.env.NODE_ENV === "production" ? CANONICAL_ORIGIN : request.url;
  const response = NextResponse.redirect(new URL(path, base), status);
  // Ответ на этом URL зависит от cookie — ни браузер, ни промежуточный кэш не
  // должны запомнить bounce и отдать его залогиненному юзеру. Критично для
  // 301: без запрета он кэшируется агрессивно и навсегда.
  response.headers.set("Cache-Control", "no-store");
  return response;
}

export async function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;

  const isProtected = PROTECTED_PREFIXES.some(
    (p) => pathname === p || pathname.startsWith(p + "/"),
  );
  const hasSession = Boolean(request.cookies.get(AUTH_COOKIE)?.value);

  let response: NextResponse;
  if (isProtected && !hasSession) {
    // Голый корень (и его trailing-slash вариант) — то, что попало в индекс.
    const isShellRoot = PROTECTED_PREFIXES.some(
      (p) => pathname === p || pathname === p + "/",
    );
    response = isShellRoot
      ? bounceTo(request, "/", 301)
      : bounceTo(
          request,
          `/login?next=${encodeURIComponent(pathname + request.nextUrl.search)}`,
          302,
        );
  } else {
    const { header, nonce } = await cspFor(isProtected);
    if (nonce) {
      // Next.js reads the nonce from the CSP *request* header and stamps it on
      // the framework/hydration <script> tags it emits for this render.
      const requestHeaders = new Headers(request.headers);
      requestHeaders.set("Content-Security-Policy", header);
      requestHeaders.set("x-nonce", nonce);
      response = NextResponse.next({ request: { headers: requestHeaders } });
    } else {
      response = NextResponse.next();
    }
    response.headers.set("Content-Security-Policy", header);
  }

  // Referral capture — set on whichever response we return (redirect OR next),
  // so a ?ref= link is never dropped.
  const ref = request.nextUrl.searchParams.get("ref");
  if (ref && /^[A-Za-z0-9_-]{4,16}$/.test(ref)) {
    response.cookies.set({
      name: REFERRAL_COOKIE,
      value: ref,
      maxAge: REFERRAL_TTL_SECONDS,
      path: "/",
      sameSite: "lax",
      // не httpOnly — фронт-форма register тоже хочет показать "приглашён от @user"
    });
  }

  return response;
}

export const config = {
  matcher: [
    // Широкий паттерн: реферальная cookie должна работать на всех страницах.
    // Не трогаем API-маршруты, статику и Next.js служебные пути.
    "/((?!api|_next/static|_next/image|favicon.ico|.*\\..*).*)",
    // Явные паттерны для auth-gate: широкий паттерн исключает пути с точкой
    // (`.*\..*`), а /admin/users/[id] — живой роут, т.е. /admin/users/1.2 без
    // этих строк обошёл бы гейт и отдал индексируемый 200-шелл.
    "/dashboard/:path*",
    "/admin/:path*",
  ],
};
