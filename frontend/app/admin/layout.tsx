import type { Metadata } from "next";
import AdminLayoutClient from "./LayoutClient";

// Тонкая серверная обёртка: шелл — клиентский (LayoutClient.tsx), metadata
// может экспортировать только серверный layout. noindex — страховка за
// auth-gate из proxy.ts (см. комментарий в app/dashboard/layout.tsx).
export const metadata: Metadata = {
  title: "Admin — DnevnikTrade",
  robots: { index: false, follow: false },
};

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  return <AdminLayoutClient>{children}</AdminLayoutClient>;
}
