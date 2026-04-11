"use client";
import { useEffect } from "react";
import { useRouter, usePathname } from "next/navigation";
import Link from "next/link";
import { useAuthStore } from "@/store/auth";
import { useThemeStore } from "@/store/theme";
import { LayoutDashboard, Users, Lightbulb, ArrowLeft, MessageCircle, Wallet, HardDrive } from "lucide-react";
import { Button } from "@/components/ui/button";

const NAV = [
  { href: "/admin", label: "Dashboard", icon: LayoutDashboard },
  { href: "/admin/users", label: "Users", icon: Users },
  { href: "/admin/tickets", label: "Tickets", icon: MessageCircle },
  { href: "/admin/crypto", label: "Crypto Payments", icon: Wallet },
  { href: "/admin/feature-requests", label: "Feature Requests", icon: Lightbulb },
  { href: "/admin/storage", label: "Storage", icon: HardDrive },
];

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  const { user, fetchMe } = useAuthStore();
  const { theme } = useThemeStore();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    document.documentElement.classList.toggle("light", theme === "light");
  }, [theme]);

  useEffect(() => { fetchMe(); }, []);

  useEffect(() => {
    if (user && !user.is_admin) router.push("/dashboard");
  }, [user, router]);

  if (!user || !user.is_admin) return null;

  return (
    <div className="flex h-screen overflow-hidden">
      <aside className="w-56 flex-shrink-0 bg-sidebar border-r border-sidebar-border flex flex-col h-screen">
        <div className="p-5 border-b border-sidebar-border">
          <h1 className="font-bold text-lg text-sidebar-foreground flex items-center gap-2">
            <div className="w-7 h-7 rounded-lg bg-gradient-to-br from-red-500 to-orange-600 flex items-center justify-center text-white text-xs font-bold shrink-0">A</div>
            Admin Panel
          </h1>
          <p className="text-xs text-muted-foreground mt-1">@{user.username}</p>
        </div>
        <nav className="flex-1 overflow-y-auto p-3 space-y-1">
          {NAV.map(({ href, label, icon: Icon }) => {
            const active = pathname === href;
            return (
              <Link key={href} href={href}
                className={`flex items-center gap-3 px-3 py-2 rounded-lg text-sm transition-colors ${
                  active ? "bg-sidebar-primary text-sidebar-primary-foreground"
                    : "text-sidebar-foreground/60 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
                }`}>
                <Icon size={16} /> {label}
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
      <main className="flex-1 overflow-auto">{children}</main>
    </div>
  );
}
