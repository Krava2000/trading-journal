"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Menu } from "lucide-react";
import { NavOverview, NavJournal, NavTrades, NavAnalytics, type NavIconProps } from "@/components/navIcons";
import { useT } from "@/lib/useT";

type Item = { href: string; labelKey: string; icon: React.ComponentType<NavIconProps> };

const ITEMS: Item[] = [
  { href: "/dashboard", labelKey: "nav.overview", icon: NavOverview },
  { href: "/dashboard/journal", labelKey: "nav.journal", icon: NavJournal },
  { href: "/dashboard/trades", labelKey: "nav.trades", icon: NavTrades },
  { href: "/dashboard/analytics", labelKey: "nav.analytics", icon: NavAnalytics },
];

/** Fixed bottom tab bar, phones only (hidden md+). "More" opens the drawer —
 *  nav-item logic (locks, badges) stays single-sourced in LayoutClient. */
export default function BottomNav({ onMore, moreBadge }: { onMore: () => void; moreBadge: boolean }) {
  const pathname = usePathname();
  const t = useT();
  return (
    <nav
      aria-label={t("nav.bottomNav")}
      className="md:hidden fixed bottom-0 inset-x-0 z-[55] flex items-stretch border-t border-sidebar-border bg-sidebar pb-[env(safe-area-inset-bottom)]"
    >
      {ITEMS.map(({ href, labelKey, icon: Icon }) => {
        const active = pathname === href;
        return (
          <Link
            key={href}
            href={href}
            aria-current={active ? "page" : undefined}
            className={`flex-1 flex flex-col items-center justify-center gap-1 h-14 text-[10px] font-medium transition-colors ${
              active ? "text-primary" : "text-sidebar-foreground/60"
            }`}
          >
            <Icon size={20} />
            <span className="truncate max-w-full px-1">{t(labelKey)}</span>
          </Link>
        );
      })}
      <button
        type="button"
        onClick={onMore}
        className="relative flex-1 flex flex-col items-center justify-center gap-1 h-14 text-[10px] font-medium text-sidebar-foreground/60"
      >
        <Menu size={20} />
        <span>{t("nav.more")}</span>
        {moreBadge && (
          <span className="absolute top-2 right-[calc(50%_-_16px)] w-2 h-2 rounded-full bg-red-500" aria-hidden />
        )}
      </button>
    </nav>
  );
}
