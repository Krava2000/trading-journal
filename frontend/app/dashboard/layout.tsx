import type { Metadata } from "next";
import DashboardLayoutClient from "./LayoutClient";

// Тонкая серверная обёртка: сам шелл — целиком клиентский (LayoutClient.tsx),
// а metadata может экспортировать только серверный layout. noindex — страховка
// за auth-gate из proxy.ts: robots.txt на время де-индексации /dashboard не
// блокирует, и любой промах гейта иначе снова отдал бы краулеру 200 c
// унаследованной маркетинговой метой лендинга (исходный баг). Заодно вкладка
// залогиненного юзера получает нормальный title вместо маркетингового.
// Rendered per request (not prerendered) so the per-request CSP nonce minted in
// proxy.ts reaches Next's own inline scripts. The shell is client-side anyway;
// there is nothing to cache and no SEO here.
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Дневник — DnevnikTrade",
  robots: { index: false, follow: false },
};

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  return <DashboardLayoutClient>{children}</DashboardLayoutClient>;
}
