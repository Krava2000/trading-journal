import { NextRequest, NextResponse } from "next/server";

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

export function proxy(request: NextRequest) {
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
    response = NextResponse.next();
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
