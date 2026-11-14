"use client";
import { useEffect, useState, useRef } from "react";
import { createPortal } from "react-dom";
import { useRouter, usePathname } from "next/navigation";
import Link from "next/link";
import { useAuthStore, isDemoUser } from "@/store/auth";
import api from "@/lib/api";
import { useRealtimeSync } from "@/hooks/useRealtimeSync";
import { useThemeStore } from "@/store/theme";
import { LogOut, LogIn, Check, Info, X, Shield, Lock, Settings, PanelLeftClose, PanelLeftOpen, Mail } from "lucide-react";
import { NavOverview, NavJournal, NavTrades, NavSetups, NavRules, NavAnalytics, NavBacktest, NavCalc, NavGuide, NavMentor, NavBilling, NavSupport, NavImport, NavAI, NavPartner, NavCalendarNews, type NavIconProps } from "@/components/navIcons";
import { IconAI } from "@/components/landing/icons";
import { useMentorStore } from "@/store/mentor";
import { usePaywallStore } from "@/store/paywall";
import type { AccentColor } from "@/store/theme";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { TooltipProvider } from "@/components/ui/tooltip";
import { useQueryClient } from "@tanstack/react-query";
import { useT } from "@/lib/useT";
import { useLangStore } from "@/store/lang";
import { useMySubscription, useAccounts, useUnreadTicketCount, useAIAnalysis, useAdminUnreadTicketCount } from "@/lib/queries";
import Logo from "@/components/Logo";
import ErrorBoundary from "@/components/ErrorBoundary";
import BottomNav from "@/components/BottomNav";
import ShutdownNotice from "@/components/ShutdownNotice";

// Per-icon hover animation for the sidebar nav. Plays on row hover (each row is a
// Tailwind `group`), `motion-safe` so it respects prefers-reduced-motion. One-shot.
const NAV_POP = "motion-safe:group-hover:[animation:nav-pop_0.5s_ease]";
const NAV_ANIM: Record<string, string> = {
  "/dashboard": NAV_POP,
  "/dashboard/journal": NAV_POP,
  "/dashboard/trades": "motion-safe:group-hover:[animation:nav-bob_0.5s_ease]",
  "/dashboard/confluences": "motion-safe:group-hover:[animation:nav-float_0.6s_ease]",
  "/dashboard/rules": NAV_POP,
  "/dashboard/analytics": NAV_POP,
  "/dashboard/backtest": "motion-safe:group-hover:[animation:nav-spin_0.6s_ease]",
  "/dashboard/calculator": NAV_POP,
  "/dashboard/economic-calendar": NAV_POP,
  "/dashboard/guide": "motion-safe:group-hover:[animation:nav-wiggle_0.55s_ease]",
  "/dashboard/mentor": NAV_POP,
  "/dashboard/billing": NAV_POP,
  "/dashboard/support": "motion-safe:group-hover:[animation:nav-wiggle_0.55s_ease]",
  "/dashboard/accounts": "motion-safe:group-hover:[animation:nav-drop_0.5s_ease]",
  "/dashboard/ai-free": "motion-safe:group-hover:[animation:nav-spin_0.6s_ease]",
  "/dashboard/partner": NAV_POP,
};
const navAnim = (href: string) => NAV_ANIM[href] ?? NAV_POP;

type NavItem = {
  href: string;
  label: string;
  icon: React.ComponentType<NavIconProps>;
  infoKey?: string;
  requiredPlan?: "pro";
  sparkle?: boolean;
  showBadge?: boolean;
  badgeColor?: "blue" | "green" | "violet";
  present?: boolean;
};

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

export default function DashboardLayoutClient({ children }: { children: React.ReactNode }) {
  const { user, fetchMe, logout } = useAuthStore();
  const { theme, accent, toggleTheme, setAccent } = useThemeStore();
  const [showAccent, setShowAccent] = useState(false);
  const [showLang, setShowLang] = useState(false);
  const router = useRouter();
  const pathname = usePathname();
  const t = useT();
  const { lang, setLang } = useLangStore();
  const { data: sub } = useMySubscription();
  const { data: accounts = [] } = useAccounts();
  const { data: unreadSupport = 0 } = useUnreadTicketCount("support");
  const { data: unreadFeature = 0 } = useUnreadTicketCount("feature");
  const { data: aiData } = useAIAnalysis();
  const aiFreeAvailable = (aiData?.used_this_week ?? 0) < (aiData?.max_per_week ?? 1);
  const plan = sub?.plan || "free";
  const accountLimit = plan === "free" ? 1 : 999;
  const overLimit = accounts.length > accountLimit;
  const [dismissBanner, setDismissBanner] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const { viewingStudentId, viewingStudentName, clearViewing, isAdminView } = useMentorStore();
  const showAdminLink = !viewingStudentId && !!user?.is_admin;
  const { data: adminUnread } = useAdminUnreadTicketCount(showAdminLink);
  const adminUnreadTotal = showAdminLink ? adminUnread?.total ?? 0 : 0;
  const qc = useQueryClient();

  // Close mobile sidebar on route change
  useEffect(() => {
    setMobileOpen(false);
  }, [pathname]);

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

  // Admin "View data" sessions unlock every PRO-gated nav item / screen, so the
  // admin can reach analytics, backtest, etc. regardless of the viewed user's plan.
  const isPro = plan === "pro" || plan === "gold" || plan === "max" || isAdminView;

  // Group 1: Trading (with section label)
  const tradingItems: NavItem[] = [
    { href: "/dashboard", label: t("nav.overview"), icon: NavOverview, infoKey: "navInfo.overview" },
    { href: "/dashboard/journal", label: t("nav.journal"), icon: NavJournal, infoKey: "navInfo.journal" },
    { href: "/dashboard/trades", label: t("nav.trades"), icon: NavTrades, infoKey: "navInfo.trades" },
    { href: "/dashboard/confluences", label: t("nav.confluences"), icon: NavSetups, infoKey: "navInfo.confluences" },
    { href: "/dashboard/rules", label: t("nav.rules"), icon: NavRules, infoKey: "navInfo.rules" },
  ];

  // Group 2: Tools (spacing gap, no label)
  const toolItems: NavItem[] = [
    // No requiredPlan: the analytics page self-gates per tab (Overview is free;
    // other tabs show the upsell), so the nav must stay reachable for free users.
    { href: "/dashboard/analytics", label: t("nav.analytics"), icon: NavAnalytics, infoKey: "navInfo.analytics", sparkle: true },
    { href: "/dashboard/backtest", label: t("nav.backtest"), icon: NavBacktest, infoKey: "navInfo.backtest", requiredPlan: "pro" as const },
    { href: "/dashboard/calculator", label: t("nav.calculator"), icon: NavCalc, infoKey: "navInfo.calculator" },
    { href: "/dashboard/economic-calendar", label: t("nav.economicCalendar"), icon: NavCalendarNews },
    { href: "/dashboard/guide", label: t("nav.guide"), icon: NavGuide, showBadge: !user?.has_viewed_tutorial, badgeColor: "blue" as const },
  ];

  // Group 3: Bottom utility (larger gap)
  const utilItems: NavItem[] = [
    ...(!viewingStudentId ? [{ href: "/dashboard/mentor", label: t("nav.mentor"), icon: NavMentor, requiredPlan: "pro" as const }] : []),
    ...(!isPro ? [{ href: "/dashboard/billing", label: t("nav.billing"), icon: NavBilling, infoKey: "navInfo.billing" }] : []),
    ...(!viewingStudentId ? [{ href: "/dashboard/support", label: t("nav.support"), icon: NavSupport, infoKey: "navInfo.support" }] : []),
    { href: "/dashboard/accounts", label: t("nav.accounts"), icon: NavImport, infoKey: "navInfo.accounts", showBadge: accounts.length === 0, badgeColor: "green" as const },
    ...(!isPro && !viewingStudentId ? [{ href: "/dashboard/ai-free", label: t("nav.aiFree"), icon: NavAI, showBadge: aiFreeAvailable, badgeColor: "violet" as const, present: true }] : []),
    ...(user?.is_partner && !viewingStudentId ? [{ href: "/dashboard/partner", label: t("nav.partner"), icon: NavPartner, infoKey: "navInfo.partner" }] : []),
  ];

  const allNavGroups = [
    { label: t("nav.sectionTrading"), items: tradingItems, gap: "" },
    { label: null, items: toolItems, gap: "mt-4" },
    { label: null, items: utilItems, gap: "mt-6" },
  ];

  const [openInfo, setOpenInfo] = useState<string | null>(null);
  const [mounted, setMounted] = useState(false);
  useEffect(() => { setMounted(true); }, []);
  const [verifyResending, setVerifyResending] = useState(false);
  const [verifyMsg, setVerifyMsg] = useState("");
  const { feature: paywallFeature, show: showPaywall, hide: hidePaywall } = usePaywallStore();

  // Demo welcome modal — show every time demo user enters
  const isDemo = isDemoUser(user);
  const [showDemoWelcome, setShowDemoWelcome] = useState(false);
  useEffect(() => {
    if (isDemo) setShowDemoWelcome(true);
  }, [isDemo]);

  const hrefToPaywallFeature: Record<string, string> = {
    "/dashboard/analytics": "analytics",
    "/dashboard/mentor": "mentor",
  };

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
      <div className="app-shell flex h-screen overflow-hidden">
        {/* Demo banner — compact single line on mobile (descriptive text is
             hidden) so it doesn't wrap into 3 lines and bury the hamburger. */}
        {isDemoUser(user) && (
          <div className="fixed top-0 left-0 right-0 z-[75] bg-gradient-to-r from-blue-600 to-violet-600 text-white text-center py-1.5 sm:py-2 text-xs sm:text-sm font-medium flex items-center justify-center gap-2 sm:gap-4 px-2 whitespace-nowrap">
            <span className="hidden sm:inline">{t("demo.banner")}</span>
            <span className="sm:hidden">DEMO</span>
            <Link href="/" className="px-2 sm:px-3 py-0.5 bg-white/20 hover:bg-white/30 rounded-full text-[10px] sm:text-xs transition-colors">{t("demo.backHome")}</Link>
            <a href="/login" className="px-2 sm:px-3 py-0.5 bg-white/20 hover:bg-white/30 rounded-full text-[10px] sm:text-xs transition-colors">{t("demo.signIn")}</a>
            <a href="/register" className="px-2 sm:px-3 py-0.5 bg-white text-blue-700 rounded-full text-[10px] sm:text-xs font-semibold hover:bg-white/90 transition-colors">{t("demo.signUp")}</a>
          </div>
        )}

        {/* Mobile overlay */}
        {mobileOpen && (
          <div className="fixed inset-0 z-[60] bg-black/50 md:hidden" onClick={() => setMobileOpen(false)} />
        )}

        {/* Sidebar — hidden on mobile, slide-out drawer when mobileOpen */}
        <aside
          role={mobileOpen ? "dialog" : undefined}
          aria-modal={mobileOpen || undefined}
          className={`
          ${collapsed ? "w-[52px]" : "w-60"} flex-shrink-0 bg-sidebar border-r border-sidebar-border flex flex-col h-[100dvh] md:h-screen transition-all duration-200
          ${isDemoUser(user) ? "pt-10" : ""}
          fixed md:static inset-y-0 left-0 z-[70] ${mobileOpen ? "translate-x-0" : "-translate-x-full"} md:translate-x-0
        `}>
          <div className={`border-b border-sidebar-border ${collapsed ? "p-2 flex justify-center" : "p-5"}`}>
            {collapsed ? (
              <Link href="/"><Logo size={28} /></Link>
            ) : (
              <>
                <Link href="/" className="font-bold text-lg text-sidebar-foreground flex items-center gap-2 hover:opacity-80 transition-opacity">
                  <Logo size={28} />
                  DnevnikTrade
                </Link>
                {user && (
                  <div className="flex items-center gap-2 mt-1">
                    <p className="text-xs text-muted-foreground">@{user.username}</p>
                    {sub && (
                      <span className={`text-[10px] px-1.5 py-0.5 rounded ${sub.plan === "pro" || sub.plan === "gold" || sub.plan === "max" ? "font-bold bg-violet-500/20 text-violet-400" : "font-medium bg-muted/50 text-muted-foreground/50"}`}>
                        {sub.plan === "gold" || sub.plan === "max" ? "PRO" : sub.plan.toUpperCase()}
                      </span>
                    )}
                  </div>
                )}
              </>
            )}
          </div>

          <nav className={`flex-1 overflow-y-auto ${collapsed ? "p-1.5" : "p-3"}`}>
            {allNavGroups.map((group, gi) => (
              <div key={gi} className={group.gap}>
                {group.label && !collapsed && (
                  <p className="px-3 pt-1 pb-2 text-[10px] font-semibold uppercase tracking-[1.5px] text-neutral-500">{group.label}</p>
                )}
                <div className="space-y-1">
                  {group.items.map(({ href, label, icon: Icon, infoKey, requiredPlan: rp, sparkle, showBadge, badgeColor, present }) => {
                    const active = pathname === href;
                    const locked = rp && !isPro;
                    return (
                      <div key={href} className="relative group">
                        {locked ? (
                          <button
                            onClick={() => showPaywall(hrefToPaywallFeature[href] || "default")}
                            className={`flex items-center w-full ${collapsed ? "justify-center px-0 py-2" : "gap-3 px-3 py-2"} rounded-lg text-sm text-sidebar-foreground/30 hover:text-sidebar-foreground/50 hover:bg-sidebar-accent/30 transition-colors cursor-pointer`}
                            title={collapsed ? label : undefined}
                          >
                            <Icon size={16} className={navAnim(href)} />
                            {!collapsed && (
                              <span className="flex-1 min-w-0 text-left flex items-center gap-1.5">
                                <span className="truncate">{label}</span>
                                {sparkle && <IconAI size={12} className="shrink-0" />}
                              </span>
                            )}
                            {!collapsed && <Lock size={12} className="shrink-0" />}
                          </button>
                        ) : (
                        <Link
                          href={href}
                          title={collapsed ? label : undefined}
                          className={`flex items-center ${collapsed ? "justify-center px-0 py-2" : "gap-3 px-3 py-2"} rounded-lg text-sm transition-colors ${
                            active
                              ? "bg-sidebar-primary text-sidebar-primary-foreground"
                              : showBadge && badgeColor === "green"
                                ? "bg-green-500/15 text-green-400 hover:bg-green-500/25"
                              : showBadge && badgeColor === "blue"
                                ? "bg-blue-500/15 text-blue-400 hover:bg-blue-500/25"
                              : showBadge && badgeColor === "violet"
                                ? "bg-violet-500/15 text-violet-400 hover:bg-violet-500/25"
                                : "text-sidebar-foreground/60 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
                          }`}
                        >
                          <Icon size={16} className={navAnim(href)} />
                          {!collapsed && (
                            <span className="flex-1 min-w-0 flex items-center gap-1.5">
                              <span className="truncate">{label}</span>
                              {sparkle && <IconAI size={12} className="shrink-0" />}
                              {present && <span className="text-xs shrink-0" aria-hidden>🎁</span>}
                            </span>
                          )}
                          {!collapsed && href === "/dashboard/support" && unreadSupport > 0 && (
                            <span className="min-w-[18px] h-[18px] flex items-center justify-center rounded-full bg-red-500 text-white text-[10px] font-bold px-1 shrink-0">
                              {unreadSupport}
                            </span>
                          )}
                          {!collapsed && href === "/dashboard/feature-request" && unreadFeature > 0 && (
                            <span className="min-w-[18px] h-[18px] flex items-center justify-center rounded-full bg-red-500 text-white text-[10px] font-bold px-1 shrink-0">
                              {unreadFeature}
                            </span>
                          )}
                          {!collapsed && infoKey && (
                            <button
                              onClick={(e) => { e.preventDefault(); e.stopPropagation(); setOpenInfo(openInfo === href ? null : href); }}
                              className="opacity-0 group-hover:opacity-100 transition-opacity p-0.5 rounded-full hover:bg-white/10 shrink-0"
                            >
                              <Info size={12} />
                            </button>
                          )}
                        </Link>
                        )}
                        {openInfo === href && infoKey && mounted && createPortal(
                          <div className="fixed inset-0 z-[200] flex items-center justify-center bg-black/50" onClick={() => setOpenInfo(null)}>
                            <div className="w-[calc(100%-2rem)] max-w-xl max-h-[80vh] overflow-y-auto rounded-xl border border-border bg-popover p-6 shadow-2xl" onClick={(e) => e.stopPropagation()}>
                              <div className="flex items-start justify-between mb-3">
                                <div className="flex items-center gap-2">
                                  <Icon size={18} className="text-primary" />
                                  <p className="font-semibold text-base">{label}</p>
                                </div>
                                <button onClick={() => setOpenInfo(null)} className="text-muted-foreground hover:text-foreground p-1 rounded-lg hover:bg-muted transition-colors">
                                  <X size={16} />
                                </button>
                              </div>
                              <div className="text-sm text-muted-foreground leading-relaxed whitespace-pre-line">
                                {t(infoKey)}
                              </div>
                            </div>
                          </div>,
                          document.body
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            ))}
          </nav>

          {!viewingStudentId && (
            <div className={`${collapsed ? "p-1.5" : "p-3"} pt-0`}>
              <Link href="/dashboard/settings" className="group">
                <Button variant="ghost" title={collapsed ? t("nav.settings") : undefined} className={`w-full ${collapsed ? "justify-center px-0" : "justify-start gap-3"} ${pathname === "/dashboard/settings" ? "bg-sidebar-primary text-sidebar-primary-foreground" : "text-sidebar-foreground/60 hover:text-sidebar-accent-foreground"}`}>
                  <Settings size={16} className="motion-safe:group-hover:[animation:nav-spin_0.6s_ease]" />
                  {!collapsed && t("nav.settings")}
                </Button>
              </Link>
            </div>
          )}

          <Separator className="bg-sidebar-border" />
          <div className={`${collapsed ? "p-1.5" : "p-3"} space-y-1`}>
            {showAdminLink && (
              <Link href="/admin" className="group">
                <Button variant="ghost" title={collapsed ? "Admin Panel" : undefined} className={`relative w-full ${collapsed ? "justify-center px-0" : "justify-start gap-3"} text-red-400/60 hover:text-red-400`}>
                  <Shield size={16} className={NAV_POP} />
                  {!collapsed && <span className="flex-1 text-left">Admin Panel</span>}
                  {adminUnreadTotal > 0 && (collapsed ? (
                    <span className="absolute top-1 right-2 w-2 h-2 rounded-full bg-red-500" aria-label={`${adminUnreadTotal} unread tickets`} />
                  ) : (
                    <span className="min-w-[18px] h-[18px] flex items-center justify-center rounded-full bg-red-500 text-white text-[10px] font-bold px-1 shrink-0" aria-label={`${adminUnreadTotal} unread tickets`}>
                      {adminUnreadTotal}
                    </span>
                  ))}
                </Button>
              </Link>
            )}
            {isDemo ? (
              <Link href="/login" className="group">
                <Button
                  variant="ghost"
                  title={collapsed ? t("nav.loginAccount") : undefined}
                  className={`w-full ${collapsed ? "justify-center px-0" : "justify-start gap-3"} text-primary hover:text-primary`}
                >
                  <LogIn size={16} className="motion-safe:group-hover:[animation:nav-slide_0.5s_ease]" />
                  {!collapsed && t("nav.loginAccount")}
                </Button>
              </Link>
            ) : (
              <Button
                variant="ghost"
                title={collapsed ? t("nav.logout") : undefined}
                className={`group w-full ${collapsed ? "justify-center px-0" : "justify-start gap-3"} text-sidebar-foreground/60 hover:text-sidebar-accent-foreground`}
                onClick={logout}
              >
                <LogOut size={16} className="motion-safe:group-hover:[animation:nav-slide_0.5s_ease]" />
                {!collapsed && t("nav.logout")}
              </Button>
            )}
          </div>
        </aside>

        {/* Main content */}
        <main className={`flex-1 overflow-auto px-4 sm:px-6 lg:px-10 pb-[var(--app-bottom)] ${isDemoUser(user) ? "pt-10" : ""}`}>
          {/* Mobile top bar */}
          <div className="sticky top-0 z-50 -mx-4 sm:-mx-6 flex md:hidden items-center gap-3 px-4 py-3 bg-sidebar border-b border-sidebar-border">
            <button onClick={() => setMobileOpen(true)} aria-label={t("nav.more")} aria-expanded={mobileOpen} className="p-1 text-sidebar-foreground/60">
              <PanelLeftOpen size={20} />
            </button>
            <Link href="/" className="flex items-center gap-1.5 hover:opacity-80 transition-opacity">
              <Logo size={24} />
              <span className="font-semibold text-sm">DnevnikTrade</span>
            </Link>
          </div>
          {/* Desktop collapse button */}
          <button
            onClick={() => setCollapsed(!collapsed)}
            aria-label={collapsed ? t("nav.expandSidebar") : t("nav.collapseSidebar")}
            title={collapsed ? t("nav.expandSidebar") : t("nav.collapseSidebar")}
            className="fixed top-[68px] z-50 -translate-x-1/2 h-7 w-7 flex items-center justify-center rounded-full border border-sidebar-border bg-sidebar text-sidebar-foreground/70 shadow-sm hover:text-foreground hover:bg-muted hover:border-foreground/30 hover:scale-110 transition-all hidden md:flex"
            style={{ left: collapsed ? 52 : 240 }}
          >
            {collapsed ? <PanelLeftOpen size={14} /> : <PanelLeftClose size={14} />}
          </button>
          {/* Service shutdown (2026-11-30): daily popup + banner with the data
              export. Not for the shared demo — it has no data of its own and
              already opens with its welcome modal. */}
          {user && !isDemo && <ShutdownNotice />}
          {viewingStudentId && (
            <div className="bg-primary/10 border-b border-primary/20 px-6 py-2.5 flex items-center justify-between">
              <p className="text-sm">
                {t("mentor.viewing").replace("{username}", viewingStudentName || "")}
              </p>
              <Button variant="outline" size="sm" onClick={() => {
                const sid = viewingStudentId;
                const wasAdmin = isAdminView;
                clearViewing();
                qc.invalidateQueries();
                // Admin sessions came from the admin panel — send them back there.
                if (wasAdmin) router.push(`/admin/users/${sid}`);
              }}>
                {isAdminView ? t("mentor.backToAdmin") : t("mentor.backToMyData")}
              </Button>
            </div>
          )}
          {overLimit && (
            <div className="bg-yellow-500/10 border-b border-yellow-500/20 px-6 py-3 flex items-center justify-between">
              <div className="flex items-center gap-3">
                <Lock size={16} className="text-yellow-400 shrink-0" />
                <p className="text-sm text-yellow-300">
                  {t("plan.accountOverLimit", { count: String(accounts.length), limit: String(accountLimit) })}
                </p>
              </div>
              <a href="/dashboard/billing" className="text-xs text-primary hover:underline shrink-0">{t("plan.upgrade")}</a>
            </div>
          )}
          <ErrorBoundary resetKey={pathname}>
            {children}
          </ErrorBoundary>
        </main>
        <BottomNav onMore={() => setMobileOpen(true)} moreBadge={unreadSupport > 0 || unreadFeature > 0 || adminUnreadTotal > 0} />
      </div>

      {/* Email verification blocking modal */}
      {user && !user.is_verified && !isDemoUser(user) && (
        <div className="fixed inset-0 z-[300] flex items-center justify-center bg-black/60">
          <div className="w-[calc(100%-2rem)] max-w-sm rounded-xl border border-border bg-popover p-6 shadow-2xl space-y-4" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-full bg-amber-500/10 flex items-center justify-center shrink-0">
                <Mail className="w-5 h-5 text-amber-500" />
              </div>
              <div>
                <h3 className="font-semibold text-lg">{t("verify.title")}</h3>
                <p className="text-xs text-muted-foreground">{user.email}</p>
              </div>
            </div>
            <p className="text-sm text-muted-foreground">{t("verify.description")}</p>
            <div className="space-y-2">
              <Button className="w-full" onClick={async () => {
                await fetchMe();
                const u = useAuthStore.getState().user;
                if (u && !u.is_verified) setVerifyMsg(t("verify.notYet"));
                else setVerifyMsg("");
              }}>
                {t("verify.iVerified")}
              </Button>
              <Button variant="outline" className="w-full" disabled={verifyResending} onClick={async () => {
                setVerifyResending(true);
                setVerifyMsg("");
                try {
                  await api.post("/auth/resend-verification");
                  setVerifyMsg(t("verify.resent"));
                } catch {
                  setVerifyMsg(t("verify.resendFailed"));
                } finally {
                  setVerifyResending(false);
                }
              }}>
                {verifyResending ? "..." : t("verify.resend")}
              </Button>
              {verifyMsg && <p className="text-sm text-center text-muted-foreground">{verifyMsg}</p>}
            </div>
          </div>
        </div>
      )}

      {/* Contextual paywall popup */}
      {paywallFeature && (
        <div className="fixed inset-0 z-[200] flex items-center justify-center bg-black/50" onClick={hidePaywall}>
          <div className="w-[calc(100%-2rem)] max-w-sm rounded-xl border border-border bg-popover p-6 shadow-2xl space-y-4" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between">
              <h3 className="font-semibold text-lg">{t(`paywall.${paywallFeature}.title`)}</h3>
              <button onClick={hidePaywall} className="text-muted-foreground hover:text-foreground p-1 rounded-lg hover:bg-muted transition-colors">
                <X size={16} />
              </button>
            </div>
            <p className="text-sm text-muted-foreground">{t(`paywall.${paywallFeature}.desc`)}</p>
            <div className="space-y-3">
              <Button className="w-full" onClick={() => { hidePaywall(); window.location.href = "/dashboard/billing"; }}>{t(`paywall.${paywallFeature}.cta`)}</Button>
              <p className="text-xs text-muted-foreground text-center">
                <a href="/dashboard/billing" onClick={hidePaywall} className="hover:text-foreground transition-colors underline underline-offset-2">{t("paywall.annual")}</a>
              </p>
              <p className="text-xs text-muted-foreground/60 text-center">
                <button onClick={hidePaywall} className="hover:text-muted-foreground transition-colors underline underline-offset-2">{t("paywall.dismiss")}</button>
              </p>
            </div>
          </div>
        </div>
      )}
      {/* Demo welcome modal */}
      {showDemoWelcome && (
        <div className="fixed inset-0 z-[200] flex items-center justify-center bg-black/50 backdrop-blur-sm" onClick={() => setShowDemoWelcome(false)}>
          <div className="w-[calc(100%-2rem)] max-w-md max-h-[90vh] overflow-y-auto rounded-xl border border-border bg-popover p-6 shadow-xl space-y-5" onClick={(e) => e.stopPropagation()}>
            <div>
              <h2 className="text-base font-semibold">{t("demo.welcomeTitle")}</h2>
              <p className="text-sm text-muted-foreground mt-1">{t("demo.welcomeSub")}</p>
            </div>

            <div className="space-y-3.5">
              {([
                { icon: NavJournal, title: t("demo.welcomeJournalTitle"), desc: t("demo.welcomeJournalDesc"), sparkle: false },
                { icon: NavRules, title: t("demo.welcomeRulesTitle"), desc: t("demo.welcomeRulesDesc"), sparkle: false },
                { icon: NavTrades, title: t("demo.welcomeTradesTitle"), desc: t("demo.welcomeTradesDesc"), sparkle: false },
                { icon: NavAnalytics, title: t("demo.welcomeAnalyticsTitle"), desc: t("demo.welcomeAnalyticsDesc"), sparkle: true },
              ] as const).map(({ icon: Icon, title, desc, sparkle }, i) => (
                <div key={i} className="flex gap-3">
                  <Icon size={15} className="text-muted-foreground/60 shrink-0 mt-0.5" />
                  <div>
                    <p className="text-sm font-medium">{title}{sparkle && <IconAI size={12} className="inline ml-1" />}</p>
                    <p className="text-xs text-muted-foreground leading-relaxed">{desc}</p>
                  </div>
                </div>
              ))}
            </div>

            <div className="pt-1">
              <button
                onClick={() => setShowDemoWelcome(false)}
                className="w-full py-2.5 rounded-lg bg-primary text-primary-foreground text-sm font-medium hover:opacity-90 transition-opacity"
              >
                {t("demo.welcomeBtn")}
              </button>
            </div>
          </div>
        </div>
      )}
    </TooltipProvider>
  );
}
