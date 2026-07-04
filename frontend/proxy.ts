import { NextRequest, NextResponse } from "next/server";

// ── Auth gate ────────────────────────────────────────────────────────────────
// Server-redirect logged-out visitors out of the app shell (/dashboard, /admin)
// to the landing page "/". Fixes two problems:
//   1. SEO: /dashboard and /admin are "use client" layouts, so they return 200
//      and inherit the root marketing <title>/<description>. Yandex/Google were
//      indexing the app shell under /dashboard with the landing page's copy. A
//      307 to "/" lets crawlers consolidate onto the real landing page and drop
//      the stale entry.
//   2. UX: a logged-out searcher clicking that result landed on a context-free
//      auth form instead of the landing page.
// "Logged in" == the request carries the httpOnly `access_token` cookie. This is
// an optimistic presence check only — the backend still validates the token on
// every API call (an expired cookie renders the shell, then lib/api.ts 401s to
// /login, exactly as before). The proxy is NOT the authz boundary.
const AUTH_COOKIE = "access_token";
const PROTECTED_PREFIXES = ["/dashboard", "/admin"];

// ── Реферальная программа ────────────────────────────────────────────────────
// При заходе на любой URL с ?ref=CODE сохраняем код в cookie на 30 дней. Cookie
// читается в /auth/register на бэке (или клиентом) и привязывает
// зарегистрированного юзера к партнёру.
const REFERRAL_COOKIE = "ref_code";
const REFERRAL_TTL_SECONDS = 60 * 60 * 24 * 30; // 30 дней

export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;

  const isProtected = PROTECTED_PREFIXES.some(
    (p) => pathname === p || pathname.startsWith(p + "/"),
  );
  const hasSession = Boolean(request.cookies.get(AUTH_COOKIE)?.value);

  // Bounce logged-out visitors to the landing page with a 301 (permanent). The
  // goal is to DE-INDEX the stale /dashboard + /admin entries Yandex/Google
  // picked up: 301 is the strong "moved to /" signal that consolidates ranking
  // onto the landing page, whereas a temporary 302/307 leaves the source URL
  // indexed for months. This is safe even though /dashboard serves the real app
  // to authenticated users: a logged-in browser carries the access_token
  // cookie, hits the hasSession branch, and gets 200 — it NEVER sees this
  // redirect. The only audience is cookieless clients (crawlers + logged-out
  // humans), for whom /dashboard genuinely always goes to /. The one 301 hazard
  // — a logged-out human whose browser hard-caches the bounce and then can't
  // reach /dashboard after logging in — is killed by the Cache-Control:
  // no-store below. (Once Search Console + Yandex Webmaster confirm the URLs are
  // excluded, /dashboard + /admin can be re-added to robots.ts disallow.)
  const response =
    isProtected && !hasSession
      ? NextResponse.redirect(new URL("/", request.url), 301)
      : NextResponse.next();
  if (isProtected && !hasSession) {
    // Never let a browser cache this bounce — stops a logged-out visitor's 301
    // from sticking and locking them out of /dashboard after they log in.
    response.headers.set("Cache-Control", "no-store");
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
  // Matcher остаётся ШИРОКИМ, чтобы реферальная cookie работала на всех
  // страницах; auth-gate сужается внутри функции через PROTECTED_PREFIXES.
  // Не трогаем API-маршруты, статику и Next.js служебные пути.
  matcher: ["/((?!api|_next/static|_next/image|favicon.ico|.*\\..*).*)"],
};
