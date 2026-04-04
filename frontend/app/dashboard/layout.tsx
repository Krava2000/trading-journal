"use client";
import { useEffect, useState, useRef } from "react";
import { useRouter, usePathname } from "next/navigation";
import Link from "next/link";
import { useAuthStore } from "@/store/auth";
import { useRealtimeSync } from "@/hooks/useRealtimeSync";
import { useThemeStore } from "@/store/theme";
import { LayoutDashboard, TrendingUp, Wallet, LogOut, BarChart2, CalendarDays, Layers, MonitorCheck, BookOpen, ShieldCheck, Target, Calculator, Sun, Moon, Palette, Check, Languages } from "lucide-react";
import type { AccentColor } from "@/store/theme";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { TooltipProvider } from "@/components/ui/tooltip";
import { useT } from "@/lib/useT";
import { useLangStore } from "@/store/lang";

const ACCENTS: { value: AccentColor; label: string; swatch: string }[] = [
  { value: "blue", label: "Blue", swatch: "#3b82f6" },
  { value: "green", label: "Green", swatch: "#22c55e" },
  { value: "neutral", label: "Neutral", swatch: "#737373" },
  { value: "orange", label: "Orange", swatch: "#f97316" },
  { value: "red", label: "Red", swatch: "#ef4444" },
  { value: "rose", label: "Rose", swatch: "#f43f5e" },
  { value: "violet", label: "Violet", swatch: "#8b5cf6" },
  { value: "yellow", label: "Yellow", swatch: "#eab308" },
];

function AccentPicker({ current, onSelect, onClose }: { current: AccentColor; onSelect: (a: AccentColor) => void; onClose: () => void }) {
  const t = useT();
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function handler(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    }
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [onClose]);

  return (
    <div ref={ref} className="absolute bottom-full left-0 mb-1 w-44 rounded-xl border border-border bg-popover p-2 shadow-xl z-50">
      <p className="text-xs text-muted-foreground px-2 py-1 font-medium">{t("nav.themeColor")}</p>
      {ACCENTS.map(({ value, label, swatch }) => (
        <button
          key={value}
          onClick={() => onSelect(value)}
          className="flex items-center gap-3 w-full px-2 py-1.5 rounded-lg text-sm hover:bg-accent transition-colors"
        >
          <span className="w-4 h-4 rounded-full shrink-0" style={{ background: swatch }} />
          <span className="flex-1 text-left">{label}</span>
          {current === value && <Check size={14} className="text-primary" />}
        </button>
      ))}
    </div>
  );
}

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const { user, fetchMe, logout } = useAuthStore();
  const { theme, accent, toggleTheme, setAccent } = useThemeStore();
  const [showAccent, setShowAccent] = useState(false);
  const router = useRouter();
  const pathname = usePathname();
  const t = useT();
  const { lang, setLang } = useLangStore();

  const navItems = [
    { href: "/dashboard", label: t("nav.overview"), icon: LayoutDashboard },
    { href: "/dashboard/trades", label: t("nav.trades"), icon: TrendingUp },
    { href: "/dashboard/calendar", label: t("nav.calendar"), icon: CalendarDays },
    { href: "/dashboard/analytics", label: t("nav.analytics"), icon: BarChart2 },
    { href: "/dashboard/journal", label: t("nav.journal"), icon: BookOpen },
    { href: "/dashboard/goals", label: t("nav.goals"), icon: Target },
    { href: "/dashboard/rules", label: t("nav.rules"), icon: ShieldCheck },
    // { href: "/dashboard/calculator", label: t("nav.calculator"), icon: Calculator },
    { href: "/dashboard/accounts", label: t("nav.accounts"), icon: Wallet },
    { href: "/dashboard/confluences", label: t("nav.confluences"), icon: Layers },
    // { href: "/dashboard/trading", label: t("nav.trading"), icon: MonitorCheck },
  ];

  useRealtimeSync();

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    document.documentElement.classList.toggle("light", theme === "light");
    // Apply saved accent
    const root = document.documentElement;
    root.classList.remove("accent-blue", "accent-green", "accent-orange", "accent-red", "accent-rose", "accent-violet", "accent-yellow", "accent-neutral");
    if (accent !== "blue") root.classList.add(`accent-${accent}`);
  }, []);

  useEffect(() => {
    fetchMe().then(() => {
      // If fetchMe fails (401), api interceptor redirects to /login
    });
  }, []);

  return (
    <TooltipProvider>
      <div className="flex h-screen overflow-hidden">
        {/* Demo banner */}
        {user?.username === "demo" && (
          <div className="fixed top-0 left-0 right-0 z-[100] bg-gradient-to-r from-blue-600 to-violet-600 text-white text-center py-2 text-sm font-medium flex items-center justify-center gap-4">
            <span>You are viewing a demo with sample data</span>
            <a href="/" className="px-3 py-0.5 bg-white/20 hover:bg-white/30 rounded-full text-xs transition-colors">← Back to home</a>
            <a href="/register" className="px-3 py-0.5 bg-white text-blue-700 rounded-full text-xs font-semibold hover:bg-white/90 transition-colors">Sign up free</a>
          </div>
        )}
        {/* Sidebar */}
        <aside className={`w-56 flex-shrink-0 bg-sidebar border-r border-sidebar-border flex flex-col h-screen ${user?.username === "demo" ? "pt-10" : ""}`}>
          <div className="p-5 border-b border-sidebar-border">
            <h1 className="font-bold text-lg text-sidebar-foreground flex items-center gap-2">
              <div className="w-7 h-7 rounded-lg bg-gradient-to-br from-blue-500 to-violet-600 flex items-center justify-center text-white text-xs font-bold shrink-0">T</div>
              TradeLens
            </h1>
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
              {t(theme === "dark" ? "nav.lightTheme" : "nav.darkTheme")}
            </Button>
            <div className="relative">
              <Button
                variant="ghost"
                className="w-full justify-start gap-3 text-sidebar-foreground/60 hover:text-sidebar-accent-foreground"
                onClick={() => setShowAccent((v) => !v)}
              >
                <Palette size={16} />
                {t("nav.themeColor")}
              </Button>
              {showAccent && (
                <AccentPicker current={accent} onSelect={(a) => { setAccent(a); setShowAccent(false); }} onClose={() => setShowAccent(false)} />
              )}
            </div>
            <Button
              variant="ghost"
              className="w-full justify-start gap-3 text-sidebar-foreground/60 hover:text-sidebar-accent-foreground"
              onClick={() => setLang(lang === "ru" ? "en" : "ru")}
            >
              <Languages size={16} />
              {lang === "ru" ? "English" : "Русский"}
            </Button>
            <Button
              variant="ghost"
              className="w-full justify-start gap-3 text-sidebar-foreground/60 hover:text-sidebar-accent-foreground"
              onClick={logout}
            >
              <LogOut size={16} />
              {t("nav.logout")}
            </Button>
          </div>
        </aside>

        {/* Main content */}
        <main className={`flex-1 overflow-auto ${user?.username === "demo" ? "pt-10" : ""}`}>
          {children}
        </main>
      </div>
    </TooltipProvider>
  );
}
