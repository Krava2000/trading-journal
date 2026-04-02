"use client";
import { useEffect } from "react";
import { useRouter, usePathname } from "next/navigation";
import Link from "next/link";
import { useAuthStore } from "@/store/auth";
import { useRealtimeSync } from "@/hooks/useRealtimeSync";
import { useThemeStore } from "@/store/theme";
import { LayoutDashboard, TrendingUp, Wallet, LogOut, BarChart2, CalendarDays, Layers, MonitorCheck, BookOpen, ShieldCheck, Target, Calculator, Sun, Moon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { TooltipProvider } from "@/components/ui/tooltip";

const navItems = [
  { href: "/dashboard", label: "Обзор", icon: LayoutDashboard },
  { href: "/dashboard/trades", label: "Сделки", icon: TrendingUp },
  { href: "/dashboard/calendar", label: "Календарь", icon: CalendarDays },
  { href: "/dashboard/analytics", label: "Аналитика", icon: BarChart2 },
  { href: "/dashboard/journal", label: "Дневник", icon: BookOpen },
  { href: "/dashboard/goals", label: "Цели", icon: Target },
  { href: "/dashboard/rules", label: "Правила", icon: ShieldCheck },
  { href: "/dashboard/calculator", label: "Калькулятор", icon: Calculator },
  { href: "/dashboard/accounts", label: "Счета", icon: Wallet },
  { href: "/dashboard/confluences", label: "Конфлюэнсы", icon: Layers },
  { href: "/dashboard/trading", label: "Менеджмент", icon: MonitorCheck },
];

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const { user, fetchMe, logout } = useAuthStore();
  const { theme, toggleTheme } = useThemeStore();
  const router = useRouter();
  const pathname = usePathname();

  useRealtimeSync();

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    document.documentElement.classList.toggle("light", theme === "light");
  }, []);

  useEffect(() => {
    const token = localStorage.getItem("token");
    if (!token) {
      router.push("/login");
      return;
    }
    fetchMe();
  }, []);

  return (
    <TooltipProvider>
      <div className="flex h-screen overflow-hidden">
        {/* Sidebar */}
        <aside className="w-56 flex-shrink-0 bg-sidebar border-r border-sidebar-border flex flex-col h-screen">
          <div className="p-5 border-b border-sidebar-border">
            <h1 className="font-bold text-lg text-sidebar-foreground">Trading Journal</h1>
            {user && <p className="text-xs text-muted-foreground mt-1">@{user.username}</p>}
          </div>

          <nav className="flex-1 overflow-y-auto p-3 space-y-1">
            {navItems.map(({ href, label, icon: Icon }) => {
              const active = pathname === href;
              return (
                <Link
                  key={href}
                  href={href}
                  className={`flex items-center gap-3 px-3 py-2 rounded-lg text-sm transition-colors ${
                    active
                      ? "bg-sidebar-primary text-sidebar-primary-foreground"
                      : "text-sidebar-foreground/60 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
                  }`}
                >
                  <Icon size={16} />
                  {label}
                </Link>
              );
            })}
          </nav>

          <Separator className="bg-sidebar-border" />
          <div className="p-3 space-y-1">
            <Button
              variant="ghost"
              className="w-full justify-start gap-3 text-sidebar-foreground/60 hover:text-sidebar-accent-foreground"
              onClick={toggleTheme}
            >
              {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
              {theme === "dark" ? "Светлая тема" : "Тёмная тема"}
            </Button>
            <Button
              variant="ghost"
              className="w-full justify-start gap-3 text-sidebar-foreground/60 hover:text-sidebar-accent-foreground"
              onClick={logout}
            >
              <LogOut size={16} />
              Выйти
            </Button>
          </div>
        </aside>

        {/* Main content */}
        <main className="flex-1 overflow-auto">
          {children}
        </main>
      </div>
    </TooltipProvider>
  );
}
