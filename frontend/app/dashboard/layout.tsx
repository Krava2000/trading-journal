"use client";
import { useEffect } from "react";
import { useRouter, usePathname } from "next/navigation";
import Link from "next/link";
import { useAuthStore } from "@/store/auth";
import { useRealtimeSync } from "@/hooks/useRealtimeSync";
import { useThemeStore } from "@/store/theme";
import { LayoutDashboard, TrendingUp, Wallet, LogOut, BarChart2, CalendarDays, Layers, MonitorCheck, BookOpen, ShieldCheck, Target, Calculator, Sun, Moon } from "lucide-react";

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
    // Sync theme class on mount (in case SSR didn't apply it)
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
    <div className="flex h-screen overflow-hidden">
      {/* Sidebar — fixed height, nav scrolls independently */}
      <aside className="w-56 flex-shrink-0 bg-gray-900 border-r border-gray-800 flex flex-col h-screen">
        <div className="p-5 border-b border-gray-800">
          <h1 className="font-bold text-lg text-white">Trading Journal</h1>
          {user && <p className="text-xs text-gray-500 mt-1">@{user.username}</p>}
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
                    ? "bg-blue-600 text-white"
                    : "text-gray-400 hover:bg-gray-800 hover:text-white"
                }`}
              >
                <Icon size={16} />
                {label}
              </Link>
            );
          })}
        </nav>

        <div className="p-3 border-t border-gray-800 space-y-1">
          <button
            onClick={toggleTheme}
            className="flex items-center gap-3 px-3 py-2 rounded-lg text-sm text-gray-400 hover:bg-gray-800 hover:text-white w-full transition-colors"
          >
            {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
            {theme === "dark" ? "Светлая тема" : "Тёмная тема"}
          </button>
          <button
            onClick={logout}
            className="flex items-center gap-3 px-3 py-2 rounded-lg text-sm text-gray-400 hover:bg-gray-800 hover:text-white w-full transition-colors"
          >
            <LogOut size={16} />
            Выйти
          </button>
        </div>
      </aside>

      {/* Main content — scrolls independently */}
      <main className="flex-1 overflow-auto">
        {children}
      </main>
    </div>
  );
}
