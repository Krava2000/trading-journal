"use client";
import { useEffect, useState } from "react";
import { useRouter, usePathname } from "next/navigation";
import Link from "next/link";
import { useAuthStore } from "@/store/auth";
import { useThemeStore } from "@/store/theme";
import { useMentorStore } from "@/store/mentor";
import { useRealtimeSync } from "@/hooks/useRealtimeSync";
import { useAdminUnreadTicketCount } from "@/lib/queries";
import { LayoutDashboard, Users, Lightbulb, ArrowLeft, MessageCircle, Wallet, HardDrive, Menu, X, Handshake, Copy } from "lucide-react";
import { Button } from "@/components/ui/button";

// Nav item → which unread-ticket counter it shows.
const UNREAD_KEY: Record<string, "support" | "feature"> = {
  "/admin/tickets": "support",
  "/admin/feature-requests": "feature",
};

const NAV = [
  { href: "/admin", label: "Dashboard", icon: LayoutDashboard },
  { href: "/admin/users", label: "Users", icon: Users },
  { href: "/admin/tickets", label: "Tickets", icon: MessageCircle },
  { href: "/admin/crypto", label: "Crypto Payments", icon: Wallet },
  { href: "/admin/payouts", label: "Partner Payouts", icon: Handshake },
  { href: "/admin/feature-requests", label: "Feature Requests", icon: Lightbulb },
  { href: "/admin/storage", label: "Storage", icon: HardDrive },
  { href: "/admin/copier", label: "Trade Copier", icon: Copy },
];

export default function AdminLayoutClient({ children }: { children: React.ReactNode }) {
  const { user, fetchMe } = useAuthStore();
  const { theme } = useThemeStore();
  const router = useRouter();
  const pathname = usePathname();
  const clearViewing = useMentorStore((s) => s.clearViewing);
  const [mobileOpen, setMobileOpen] = useState(false);
  const { data: unread } = useAdminUnreadTicketCount(!!user?.is_admin);

  // Live "tickets" pushes keep the unread counters current while here.
  useRealtimeSync();

  // An admin landing in the admin section always ends any "View data" session,
  // so admin pages never run with a lingering student_id if the admin navigated
  // here (URL / Back to Dashboard) instead of using the banner's exit button.
  // Gated on is_admin so a non-admin who transiently hits /admin (and is bounced
  // to /dashboard below) keeps their own mentor viewing session intact.
  useEffect(() => { if (user?.is_admin) clearViewing(); }, [clearViewing, user?.is_admin]);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    document.documentElement.classList.toggle("light", theme === "light");
  }, [theme]);

  useEffect(() => { fetchMe(); }, []);

  useEffect(() => {
    if (user && !user.is_admin) router.push("/dashboard");
  }, [user, router]);

  // Close the mobile drawer on navigation ("adjust state during render" —
  // avoids the extra effect-driven render pass).
  const [prevPathname, setPrevPathname] = useState(pathname);
  if (prevPathname !== pathname) {
    setPrevPathname(pathname);
    setMobileOpen(false);
  }

  // Drawer a11y: lock body scroll while open, close on Escape.
  useEffect(() => {
    if (!mobileOpen) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setMobileOpen(false); };
    window.addEventListener("keydown", onKey);
    const mql = window.matchMedia("(min-width: 768px)");
    const onMd = (e: MediaQueryListEvent) => { if (e.matches) setMobileOpen(false); };
    mql.addEventListener("change", onMd);
    return () => {
      document.body.style.overflow = prev;
      window.removeEventListener("keydown", onKey);
      mql.removeEventListener("change", onMd);
    };
  }, [mobileOpen]);

  if (!user || !user.is_admin) return null;

  return (
    <div className="flex h-dvh overflow-hidden">
      {/* Mobile overlay */}
      {mobileOpen && (
        <div className="fixed inset-0 z-[60] bg-black/50 md:hidden" onClick={() => setMobileOpen(false)} />
      )}
      <aside
        role={mobileOpen ? "dialog" : undefined}
        aria-modal={mobileOpen || undefined}
        className={`w-56 flex-shrink-0 bg-sidebar border-r border-sidebar-border flex flex-col h-[100dvh] md:h-screen
        fixed md:static inset-y-0 left-0 z-[70] transition-transform duration-200
        ${mobileOpen ? "translate-x-0" : "-translate-x-full"} md:translate-x-0
      `}>
        <div className="p-5 border-b border-sidebar-border flex items-center justify-between">
          <div>
            <h1 className="font-bold text-lg text-sidebar-foreground flex items-center gap-2">
              <div className="w-7 h-7 rounded-lg bg-gradient-to-br from-red-500 to-orange-600 flex items-center justify-center text-white text-xs font-bold shrink-0">A</div>
              Admin Panel
            </h1>
            <p className="text-xs text-muted-foreground mt-1">@{user.username}</p>
          </div>
          <button className="md:hidden text-sidebar-foreground/60 p-2 -m-1" onClick={() => setMobileOpen(false)}>
            <X size={20} />
          </button>
        </div>
        <nav className="flex-1 overflow-y-auto p-3 space-y-1">
          {NAV.map(({ href, label, icon: Icon }) => {
            const active = pathname === href;
            const count = UNREAD_KEY[href] ? unread?.[UNREAD_KEY[href]] ?? 0 : 0;
            return (
              <Link key={href} href={href}
                className={`flex items-center gap-3 px-3 py-2 rounded-lg text-sm transition-colors ${
                  active ? "bg-sidebar-primary text-sidebar-primary-foreground"
                    : "text-sidebar-foreground/60 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
                }`}>
                <Icon size={16} /> <span className="flex-1">{label}</span>
                {count > 0 && (
                  <span className="min-w-[18px] h-[18px] flex items-center justify-center rounded-full bg-red-500 text-white text-[10px] font-bold px-1 shrink-0" aria-label={`${count} unread`}>
                    {count}
                  </span>
                )}
              </Link>
            );
          })}
        </nav>
        <div className="p-3">
          <Link href="/dashboard">
            <Button variant="ghost" className="w-full justify-start gap-3 text-sidebar-foreground/60">
              <ArrowLeft size={16} /> Back to Dashboard
            </Button>
          </Link>
        </div>
      </aside>
      <main className="flex-1 overflow-auto">
        {/* Mobile top bar */}
        <div className="sticky top-0 z-50 flex md:hidden items-center gap-3 px-4 py-3 bg-sidebar border-b border-sidebar-border">
          <button onClick={() => setMobileOpen(true)} aria-label="Open menu" aria-expanded={mobileOpen} className="relative p-2 text-sidebar-foreground/60">
            <Menu size={20} />
            {(unread?.total ?? 0) > 0 && (
              <span className="absolute top-1.5 right-1.5 w-2 h-2 rounded-full bg-red-500" aria-hidden />
            )}
          </button>
          <span className="font-semibold text-sm">Admin Panel</span>
        </div>
        {children}
      </main>
    </div>
  );
}
