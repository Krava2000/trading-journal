import { NextRequest, NextResponse } from "next/server";

// Реферальная программа: при заходе на любой URL с ?ref=CODE сохраняем код
// в cookie на 30 дней. Cookie читается в /auth/register на бэке (или
// клиентом) и привязывает зарегистрированного юзера к партнёру.
const REFERRAL_COOKIE = "ref_code";
const REFERRAL_TTL_SECONDS = 60 * 60 * 24 * 30; // 30 дней

export function proxy(request: NextRequest) {
  const ref = request.nextUrl.searchParams.get("ref");
  const response = NextResponse.next();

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
  // Не трогаем API-маршруты, статику и Next.js служебные пути
  matcher: ["/((?!api|_next/static|_next/image|favicon.ico|.*\\..*).*)"],
};
