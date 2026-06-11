"use client";
import { useState, useEffect } from "react";
import Link from "next/link";
import { Target, ChevronRight, ChevronUp, Check, Menu, X, Sun, Moon, Crown, Play } from "lucide-react";
import type { ComponentType } from "react";
import { AnimatePresence, LazyMotion, m, MotionConfig, domAnimation, useScroll, useSpring } from "motion/react";
import { useT } from "@/lib/useT";
import Logo from "@/components/Logo";
import { useLangStore } from "@/store/lang";
import Reveal from "@/components/landing/Reveal";
import NumberTicker from "@/components/landing/NumberTicker";
import Marquee from "@/components/landing/Marquee";
import GridPattern from "@/components/landing/GridPattern";
import TiltGroup from "@/components/landing/TiltGroup";
import { IconAI, IconAutoImport, IconBacktest, IconCalc, IconJournal, IconLang, IconMentor, IconRating, IconRules } from "@/components/landing/icons";
import type { LandingIconProps } from "@/components/landing/icons";

export default function LandingPage() {
  const [mobileMenu, setMobileMenu] = useState(false);
  const [openFaq, setOpenFaq] = useState<number | null>(null);
  const [showLangPicker, setShowLangPicker] = useState(false);
  const [dark, setDark] = useState(true);
  const [billingPeriod, setBillingPeriod] = useState<"month" | "6mo" | "12mo">("12mo");
  const t = useT();
  const { lang, setLang } = useLangStore();

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    document.documentElement.classList.toggle("light", !dark);
  }, [dark]);

  // Scroll progress bar + back-to-top visibility
  const { scrollYProgress } = useScroll();
  const progressX = useSpring(scrollYProgress, { stiffness: 220, damping: 36 });
  const [showTop, setShowTop] = useState(false);
  useEffect(() => {
    const onScroll = () => setShowTop(window.scrollY > 600);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  const NAV = [
    { href: "#features", label: t("landing.navFeatures") },
    { href: "#pricing", label: t("landing.navPricing") },
    { href: "#faq", label: t("landing.navFaq") },
    { href: "/blog", label: t("landing.navBlog") },
  ];

  // AI goes first and spans 2 columns in the bento grid — it's the flagship.
  const PRIMARY_FEATURES: { icon: ComponentType<LandingIconProps>; title: string; desc: string; featured?: boolean }[] = [
    { icon: IconAI, title: t("landing.featAI"), desc: t("landing.featAIDesc"), featured: true },
    { icon: IconAutoImport, title: t("landing.featAutoSync"), desc: t("landing.featAutoSyncDesc") },
    { icon: IconRating, title: t("landing.featDiscipline"), desc: t("landing.featDisciplineDesc") },
    { icon: IconBacktest, title: t("landing.featBacktest"), desc: t("landing.featBacktestDesc") },
    { icon: IconJournal, title: t("landing.featJournalShort"), desc: t("landing.featJournalDesc") },
  ];

  const SECONDARY_FEATURES = [
    { icon: IconCalc, title: t("landing.featCalculator") },
    { icon: IconRules, title: t("landing.featRules") },
    { icon: IconMentor, title: t("landing.featMentor") },
    { icon: IconLang, title: t("landing.featMultiLang") },
  ];

  // Splits a translated string on known contact tokens and replaces them with
  // anchor elements. Tokens are identical across languages, so this works for
  // both RU and EN without duplicating the surrounding copy.
  const linkifyContacts = (text: string): React.ReactNode => {
    const tokens = [
      { match: "info@dnevnik.trade", href: "mailto:info@dnevnik.trade", external: false },
      { match: "@dt_journal", href: "https://t.me/dt_journal", external: true },
      { match: "в поддержке", href: "/dashboard/support", external: false },
      { match: "the support page", href: "/dashboard/support", external: false },
      { match: "Trustpilot", href: "https://www.trustpilot.com/review/dnevnik.trade", external: true },
    ];
    let parts: React.ReactNode[] = [text];
    tokens.forEach((tok) => {
      const next: React.ReactNode[] = [];
      parts.forEach((p, pi) => {
        if (typeof p !== "string") { next.push(p); return; }
        p.split(tok.match).forEach((seg, i, arr) => {
          if (seg) next.push(seg);
          if (i < arr.length - 1) {
            next.push(
              <a
                key={`${tok.match}-${pi}-${i}`}
                href={tok.href}
                {...(tok.external ? { target: "_blank", rel: "noopener noreferrer" } : {})}
                className="underline hover:no-underline"
              >
                {tok.match}
              </a>,
            );
          }
        });
      });
      parts = next;
    });
    return <>{parts}</>;
  };

  const FAQ: { q: string; a: React.ReactNode }[] = [
    { q: t("landing.faqQ1"), a: t("landing.faqA1") },
    { q: t("landing.faqQ2"), a: t("landing.faqA2") },
    { q: t("landing.faqQ3"), a: t("landing.faqA3") },
    { q: t("landing.faqQ4"), a: t("landing.faqA4") },
    { q: t("landing.faqQ5"), a: t("landing.faqA5") },
    { q: t("landing.faqQ6"), a: t("landing.faqA6") },
    { q: t("landing.faqQ7"), a: t("landing.faqA7") },
    { q: t("landing.faqQ8"), a: t("landing.faqA8") },
    { q: t("landing.faqQ9"), a: linkifyContacts(t("landing.faqA9")) },
  ];

  const premiumPrice = billingPeriod === "month" ? t("landing.pricePremiumMonth") : billingPeriod === "6mo" ? t("landing.pricePremium6") : t("landing.pricePremium12");
  const premiumPeriod = billingPeriod === "month" ? t("landing.periodMonth") : billingPeriod === "6mo" ? t("landing.period6mo") : t("landing.period12mo");
  const premiumSub = billingPeriod === "6mo" ? `${t("landing.perMonth6")} · ${t("landing.save6")}` : billingPeriod === "12mo" ? `${t("landing.perMonth12")} · ${t("landing.save12")}` : null;

  const demoLogin = async () => {
    try {
      const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api"}/auth/demo?lang=${lang}`, {
        method: "POST", credentials: "include",
      });
      if (res.ok) window.location.href = "/dashboard";
    } catch { /* ignore */ }
  };

  const bg = dark ? "bg-[#0a0a0f] text-gray-100" : "bg-[#f0f0f3] text-gray-900";
  const navBg = dark ? "bg-[#0a0a0f]/80" : "bg-[#e8e8ec]/80";
  const navBorder = dark ? "border-white/5" : "border-gray-300/50";
  const navLink = dark ? "text-gray-400 hover:text-white" : "text-gray-500 hover:text-gray-900";
  const cardBg = dark ? "bg-white/[0.02] border-white/5 hover:border-white/10" : "bg-[#e6e6ea] border-gray-300/50 hover:border-gray-400/50";
  const cardIcon = dark ? "bg-blue-500/10" : "bg-blue-100/60";
  const mutedText = dark ? "text-gray-400" : "text-gray-600";
  const dimText = dark ? "text-gray-500" : "text-gray-500";
  const sectionBg = dark ? "bg-white/[0.01]" : "bg-[#e8e8ec]/50";
  const borderColor = dark ? "border-white/5" : "border-gray-300/50";
  const faqBorder = dark ? "border-white/5" : "border-gray-300/50";
  const faqHover = dark ? "hover:bg-white/[0.02]" : "hover:bg-[#e4e4e8]";
  const featureText = dark ? "text-gray-300" : "text-gray-600";
  const storyCard = dark ? "bg-white/[0.03] border-white/5" : "bg-white border-gray-200 shadow-sm";

  return (
    <LazyMotion features={domAnimation} strict>
    <MotionConfig reducedMotion="user">
    <div className={`min-h-screen ${bg}`}>
      {/* ── Scroll progress bar ─────────────────────────────────────────── */}
      <m.div
        style={{ scaleX: progressX }}
        className="fixed top-0 left-0 right-0 h-[2px] origin-left z-[60] bg-gradient-to-r from-blue-500 to-violet-500"
      />
      {/* ── Nav ─────────────────────────────────────────────────────────────── */}
      <nav className={`fixed top-0 w-full z-50 ${navBg} backdrop-blur-xl border-b ${navBorder}`}>
        <div className="max-w-6xl mx-auto px-6 h-16 flex items-center justify-between">
          <Link href="/" className="flex items-center gap-2 font-bold text-lg">
            <Logo size={32} />
            DnevnikTrade
          </Link>
          <div className="hidden md:flex items-center gap-8">
            {NAV.map((n) => (
              <a key={n.href} href={n.href} className={`text-sm ${navLink} transition-colors`}>{n.label}</a>
            ))}
            <button onClick={demoLogin} className={`text-sm ${navLink} transition-colors`}>{t("landing.demo")}</button>
            <Link href="/login" className={`text-sm ${navLink} transition-colors`}>{t("landing.logIn")}</Link>
            <Link href="/register" className="px-4 py-2 bg-blue-600 hover:bg-blue-700 rounded-lg text-sm font-medium text-white transition-colors">
              {t("landing.getStartedFree")}
            </Link>
            <div className={`inline-flex rounded-lg border p-0.5 ${dark ? "border-white/10 bg-white/5" : "border-gray-300 bg-gray-100"}`}>
              {(["en", "ru"] as const).map((code) => (
                <button
                  key={code}
                  onClick={() => setLang(code)}
                  className={`text-xs font-medium px-2.5 py-1 rounded-md transition-colors ${
                    lang === code
                      ? dark ? "bg-white/10 text-white" : "bg-white text-gray-900 shadow-sm"
                      : dark ? "text-gray-400 hover:text-white" : "text-gray-500 hover:text-gray-900"
                  }`}
                >
                  {code === "en" ? "English" : "Russian"}
                </button>
              ))}
            </div>
          </div>
          <button className="md:hidden" onClick={() => setMobileMenu(!mobileMenu)}>
            {mobileMenu ? <X size={24} /> : <Menu size={24} />}
          </button>
        </div>
        {mobileMenu && (
          <div className="md:hidden px-6 pb-4 space-y-3">
            {NAV.map((n) => (
              <a key={n.href} href={n.href} onClick={() => setMobileMenu(false)} className={`block text-sm ${mutedText}`}>{n.label}</a>
            ))}
            <button onClick={() => { setMobileMenu(false); demoLogin(); }} className={`block text-sm ${mutedText} text-left`}>{t("landing.demo")}</button>
            <Link href="/login" className={`block text-sm ${mutedText}`}>{t("landing.logIn")}</Link>
            <Link href="/register" className="block px-4 py-2 bg-blue-600 rounded-lg text-sm font-medium text-center text-white">{t("landing.getStartedFree")}</Link>
            <button onClick={() => { setLang(lang === "ru" ? "en" : "ru"); setMobileMenu(false); }} className={`block text-sm ${mutedText}`}>
              {lang === "ru" ? "English" : "Русский"}
            </button>
          </div>
        )}
      </nav>

      {/* ── Hero (Terminal) ─────────────────────────────────────────────── */}
      <style>{`
        @keyframes dt-float-a { 0%,100%{transform:translateY(0) rotate(-2deg);} 50%{transform:translateY(-6px) rotate(-2deg);} }
        @keyframes dt-float-b { 0%,100%{transform:translateY(0) rotate(3deg);} 50%{transform:translateY(-8px) rotate(3deg);} }
        @keyframes dt-float-c { 0%,100%{transform:translate(-50%,-50%);} 50%{transform:translate(-50%,calc(-50% - 4px));} }
        @keyframes dt-float-d { 0%,100%{transform:translateY(0) rotate(2deg);} 50%{transform:translateY(-7px) rotate(2deg);} }
        @keyframes dt-float-e { 0%,100%{transform:translateY(0) rotate(-1.5deg);} 50%{transform:translateY(-6px) rotate(-1.5deg);} }
        @keyframes dt-card-in { from { opacity: 0; filter: blur(8px); } to { opacity: 1; filter: blur(0); } }
        .dt-float-a { animation: dt-float-a 6s ease-in-out infinite, dt-card-in .7s cubic-bezier(.21,.47,.32,.98) .05s both; }
        .dt-float-b { animation: dt-float-b 7s ease-in-out infinite, dt-card-in .7s cubic-bezier(.21,.47,.32,.98) .15s both; }
        .dt-float-c { animation: dt-float-c 5.5s ease-in-out infinite, dt-card-in .7s cubic-bezier(.21,.47,.32,.98) .25s both; }
        .dt-float-d { animation: dt-float-d 6.5s ease-in-out infinite, dt-card-in .7s cubic-bezier(.21,.47,.32,.98) .35s both; }
        .dt-float-e { animation: dt-float-e 6.2s ease-in-out infinite, dt-card-in .7s cubic-bezier(.21,.47,.32,.98) .45s both; }
        @media (prefers-reduced-motion: reduce) {
          .dt-float-a, .dt-float-b, .dt-float-d, .dt-float-e { animation: none; }
          .dt-float-c { animation: none; transform: translate(-50%, -50%); }
        }
      `}</style>

      <section className="pt-32 md:pt-36 pb-16 px-6 relative overflow-hidden">
        {/* Chart-paper grid + ambient glow behind cards */}
        <GridPattern
          className={`${dark ? "text-white/[0.05]" : "text-gray-900/[0.06]"} [mask-image:radial-gradient(640px_circle_at_70%_32%,white,transparent)]`}
        />
        <div className="absolute top-20 right-0 w-[500px] h-[500px] rounded-full bg-blue-500/5 blur-[120px] pointer-events-none" />
        <div className="absolute top-40 right-40 w-[400px] h-[400px] rounded-full bg-violet-500/5 blur-[120px] pointer-events-none" />

        <div className="max-w-6xl mx-auto grid md:grid-cols-[1.15fr_1fr] gap-12 items-center relative">
          {/* Left: text */}
          <div>
            {/* Editorial eyebrow — no pill, no icon */}
            <div className={`flex items-center gap-3 mb-8 text-[11px] font-mono uppercase tracking-[2.5px] ${dimText}`}>
              <span className={`h-px w-8 shrink-0 ${dark ? "bg-white/20" : "bg-gray-400/40"}`} />
              <span>{t("landing.badge")}</span>
            </div>

            <h1 className={`text-[36px] md:text-[44px] lg:text-[52px] font-bold leading-[1.12] tracking-tight mb-8 ${dark ? "text-white" : "text-gray-900"}`}>
              {lang === "ru" ? (
                <>
                  Вы торгуете лучше, чем показывает ваш P&amp;L.
                  <br />
                  Осталось убрать то, что его <span className={dark ? "text-red-400" : "text-red-500"}>портит</span>.
                </>
              ) : (
                <>
                  You trade better than your P&amp;L shows.
                  <br />
                  Time to cut what&apos;s <span className={dark ? "text-red-400" : "text-red-500"}>dragging it down</span>.
                </>
              )}
            </h1>

            <p className={`text-lg ${mutedText} max-w-xl mb-10`}>
              {lang === "ru"
                ? "DnevnikTrade показывает, какие паттерны сливают ваш счёт, а какие приносят прибыль. Наша система делает анализ по классам сделок, правилам, эмоциям и сессиям — всё, чтобы вы перестали торговать вслепую."
                : "DnevnikTrade reveals which patterns drain your account and which ones make you money. Our system analyzes by trade class, rules, emotions, and sessions — everything to stop trading blind."}
            </p>
            <div className="w-fit">
              <div className="flex flex-col sm:flex-row gap-4">
                <Link href="/register" className="px-8 py-3.5 bg-blue-600 hover:bg-blue-700 rounded-xl text-base font-semibold text-white transition-colors flex items-center gap-2">
                  {t("landing.startFree")} <ChevronRight size={18} />
                </Link>
                <button
                  onClick={demoLogin}
                  className={`px-8 py-3.5 border ${borderColor} ${dark ? "hover:border-white/20 text-gray-300" : "hover:border-gray-400 text-gray-600"} rounded-xl text-base transition-colors`}
                >
                  {t("landing.tryDemo")}
                </button>
              </div>
              <p className={`text-xs ${dimText} mt-4 text-center leading-relaxed`}>
                {lang === "ru" ? (
                  <>
                    Без карты · Бесплатный план навсегда
                    <br />
                    Создан трейдером для трейдеров
                  </>
                ) : (
                  <>
                    No card · Free plan forever
                    <br />
                    Built by a trader for traders
                  </>
                )}
              </p>
            </div>
          </div>

          {/* Right: floating product cards.
              Layout is a 2-1-2 grid with Overview as the centered anchor:
                row 1 (top): Discipline left, Setup Rating right
                row 2 (mid): Overview (wider, centered)
                row 3 (bot): Backtest left, AI Insight right
              Side cards keep their slight rotations for the floating feel;
              Overview stays level so the eye lands on it. */}
          <TiltGroup max={5} className="hidden md:block relative h-[560px]">
            {/* Discipline card (top-left). z-10 so its bottom rules
                ("Без revenge-trading") render over Overview's top edge where
                they overlap — otherwise the centered Overview obscures it. */}
            <div
              className={`dt-float-a absolute top-0 left-0 z-10 w-[240px] rounded-2xl border backdrop-blur-xl p-4 shadow-2xl ${dark ? "bg-[#0f0f17]/90 border-white/10" : "bg-white/95 border-gray-200"}`}
              style={{ boxShadow: dark ? "0 20px 60px -15px rgba(139,92,246,0.3)" : "0 20px 60px -15px rgba(139,92,246,0.2)" }}
            >
              <div className="flex items-center justify-between mb-3">
                <span className={`text-[10px] uppercase tracking-wider ${dimText}`}>
                  {lang === "ru" ? "Дисциплина" : "Discipline"}
                </span>
                <Target size={14} className="text-violet-400" />
              </div>
              <div className="flex items-baseline gap-2 mb-3">
                <NumberTicker value={73} suffix="%" className="text-3xl font-bold" />
                <span className={`text-[11px] ${dimText}`}>
                  {lang === "ru" ? "правил соблюдено" : "rules followed"}
                </span>
              </div>
              <div className={`h-1.5 rounded-full mb-4 overflow-hidden ${dark ? "bg-white/5" : "bg-gray-200"}`}>
                <m.div
                  className="h-1.5 rounded-full bg-gradient-to-r from-violet-500 to-blue-500 origin-left"
                  style={{ width: "73%" }}
                  initial={{ scaleX: 0 }}
                  animate={{ scaleX: 1 }}
                  transition={{ duration: 1, delay: 0.5, ease: "easeOut" }}
                />
              </div>
              <div className="space-y-1.5">
                {[
                  { ok: true,  text: lang === "ru" ? "Не усреднять убыточную позицию" : "Don't average down a losing position" },
                  { ok: true,  text: lang === "ru" ? "Только сетапы A+/A" : "Only A+/A setups" },
                  { ok: false, text: lang === "ru" ? "Без revenge-trading" : "No revenge trading" },
                ].map((r, i) => (
                  <div key={i} className="flex items-center gap-2 text-[11px]">
                    {r.ok
                      ? <Check size={12} className="text-green-400 shrink-0" />
                      : <X size={12} className="text-red-400 shrink-0" />}
                    <span className={r.ok ? (dark ? "text-gray-300" : "text-gray-700") : (dark ? "text-gray-500 line-through" : "text-gray-400 line-through")}>{r.text}</span>
                  </div>
                ))}
              </div>
            </div>

            {/* Setup ratings card (top right) */}
            <div
              className={`dt-float-b absolute top-0 right-0 w-[240px] rounded-2xl border backdrop-blur-xl p-3 shadow-2xl ${dark ? "bg-[#0f0f17]/90 border-white/10" : "bg-white/95 border-gray-200"}`}
              style={{ boxShadow: dark ? "0 20px 50px -15px rgba(34,197,94,0.3)" : "0 15px 40px -10px rgba(34,197,94,0.2)" }}
            >
              <p className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground mb-2">{lang === "ru" ? "Рейтинг сетапов" : "Setup Rating"}</p>
              <div className="space-y-1.5">
                {[
                  { grade: "A+", color: "bg-green-500", name: "Order Block", wr: "87%", pnl: "+$4,800", pos: true },
                  { grade: "A", color: "bg-blue-500", name: "FVG + Fibonacci", wr: "71%", pnl: "+$2,100", pos: true },
                  { grade: "B", color: "bg-yellow-500", name: lang === "ru" ? "Отбой от уровня" : "Level bounce", wr: "45%", pnl: "-$300", pos: false },
                  { grade: "C", color: "bg-red-500", name: lang === "ru" ? "Вход на импульсе" : "Impulse entry", wr: "22%", pnl: "-$1,900", pos: false },
                ].map((r) => (
                  <div key={r.grade} className="flex items-center gap-2">
                    <span className={`w-6 h-5 rounded text-[10px] font-bold text-white flex items-center justify-center ${r.color}`}>{r.grade}</span>
                    <span className="flex-1 text-[10px] truncate">{r.name}</span>
                    <span className={`text-[10px] font-medium ${dimText}`}>{r.wr}</span>
                    <span className={`text-[10px] font-semibold ${r.pos ? "text-green-400" : "text-red-400"}`}>{r.pnl}</span>
                  </div>
                ))}
              </div>
            </div>

            {/* Mini dashboard preview card — centered anchor of the 2-1-2
                layout. Wider than the corner cards so it visually weighs
                more, sits between the top row (corner cards) and bottom row
                (Backtest + AI Insight). */}
            <div
              className={`dt-float-c absolute top-1/2 left-1/2 w-[340px] rounded-2xl border backdrop-blur-xl p-3.5 shadow-2xl ${dark ? "bg-[#0f0f17]/95 border-white/10" : "bg-white/95 border-gray-200"}`}
              style={{ boxShadow: dark ? "0 25px 60px -15px rgba(59,130,246,0.3)" : "0 15px 40px -10px rgba(59,130,246,0.15)" }}
            >
              {/* Dashboard header — title sits on the right so it doesn't
                  compete with the stat tiles on the left side of the layout. */}
              <div className="flex items-start justify-end mb-3">
                <div className="text-right">
                  <p className={`text-sm font-bold leading-tight ${dark ? "text-white" : "text-gray-900"}`}>
                    {lang === "ru" ? "Обзор" : "Overview"}
                  </p>
                  <p className={`text-[9px] ${dimText}`}>
                    {lang === "ru" ? "Общая статистика" : "Overall statistics"}
                  </p>
                </div>
              </div>

              {/* 4 stat tiles row — like real /dashboard */}
              <div className="grid grid-cols-4 gap-1.5 mb-2">
                <div className={`rounded-md border p-1.5 ${dark ? "border-white/5 bg-white/[0.02]" : "border-gray-200 bg-gray-50"}`}>
                  <p className={`text-[8px] uppercase tracking-wider ${dimText} truncate`}>
                    {lang === "ru" ? "Прибыль" : "Profit"}
                  </p>
                  <p className="text-[11px] font-bold text-green-400 leading-none mt-0.5"><NumberTicker value={14271} prefix="+$" /></p>
                  <p className={`text-[8px] ${dimText} mt-0.5`}>51 {lang === "ru" ? "сдел" : "tr"}</p>
                </div>
                <div className={`rounded-md border p-1.5 ${dark ? "border-white/5 bg-white/[0.02]" : "border-gray-200 bg-gray-50"}`}>
                  <p className={`text-[8px] uppercase tracking-wider ${dimText} truncate`}>
                    {lang === "ru" ? "Винрейт" : "Winrate"}
                  </p>
                  <p className={`text-[11px] font-bold leading-none mt-0.5 ${dark ? "text-white" : "text-gray-900"}`}><NumberTicker value={64.71} decimals={2} suffix="%" /></p>
                  <div className={`h-0.5 rounded-full mt-1 overflow-hidden ${dark ? "bg-white/5" : "bg-gray-200"}`}>
                    <m.div
                      className="h-0.5 rounded-full bg-green-500 origin-left"
                      style={{ width: "64.71%" }}
                      initial={{ scaleX: 0 }}
                      animate={{ scaleX: 1 }}
                      transition={{ duration: 1, delay: 0.6, ease: "easeOut" }}
                    />
                  </div>
                </div>
                <div className={`rounded-md border p-1.5 ${dark ? "border-white/5 bg-white/[0.02]" : "border-gray-200 bg-gray-50"}`}>
                  <p className={`text-[8px] uppercase tracking-wider ${dimText} truncate`}>
                    {lang === "ru" ? "П-фактор" : "P-factor"}
                  </p>
                  <p className={`text-[11px] font-bold leading-none mt-0.5 ${dark ? "text-white" : "text-gray-900"}`}><NumberTicker value={2.91} decimals={2} /></p>
                  <p className={`text-[8px] ${dimText} mt-0.5`}>62.2% <span className={dark ? "text-green-400" : "text-green-600"}>+</span></p>
                </div>
                <div className={`rounded-md border p-1.5 ${dark ? "border-white/5 bg-white/[0.02]" : "border-gray-200 bg-gray-50"}`}>
                  <p className={`text-[8px] uppercase tracking-wider ${dimText} truncate`}>
                    {lang === "ru" ? "Серия" : "Streak"}
                  </p>
                  <p className="text-[11px] font-bold leading-none mt-0.5 text-green-400">2 W</p>
                  <p className={`text-[8px] ${dimText} mt-0.5`}>+$2,866</p>
                </div>
              </div>

              {/* Daily result bars (the recognizable chart) */}
              <div className={`rounded-lg border p-2 ${dark ? "border-white/5 bg-white/[0.02]" : "border-gray-200 bg-gray-50"}`}>
                <div className="flex items-center justify-between mb-1.5">
                  <p className={`text-[9px] uppercase tracking-wider ${dimText}`}>
                    {lang === "ru" ? "Дневной результат" : "Daily result"}
                  </p>
                  <p className="text-[9px] font-semibold text-green-400">+$6.70K</p>
                </div>
                {/* Daily bars around a baseline (like real /dashboard) */}
                <div className="relative h-12">
                  {/* Zero baseline */}
                  <div className={`absolute left-0 right-0 top-1/2 h-px ${dark ? "bg-white/10" : "bg-gray-300"}`} />
                  <div className="flex items-stretch justify-between h-full gap-[1.5px]">
                    {(() => {
                      const bars = [
                        12, -6, 18, 8, -4, 22, 15, -10, 14, 9,
                        -5, 20, 11, 17, -8, 13, 24, -3, 10, 16,
                        -12, 19, 7, 14, 21, -6, 18, 11, 23, 9,
                      ];
                      const maxH = 24;
                      return bars.map((v, i) => {
                        const isPos = v >= 0;
                        const hPct = (Math.abs(v) / maxH) * 100;
                        return (
                          <div key={i} className="flex-1 flex flex-col h-full">
                            <div className="h-1/2 flex items-end">
                              {isPos && <div className="w-full bg-green-500" style={{ height: `${hPct}%` }} />}
                            </div>
                            <div className="h-1/2 flex items-start">
                              {!isPos && <div className="w-full bg-red-500" style={{ height: `${hPct}%` }} />}
                            </div>
                          </div>
                        );
                      });
                    })()}
                  </div>
                </div>
                <div className={`flex justify-between text-[8px] font-mono mt-1 ${dimText}`}>
                  <span>02/13</span><span>03/12</span><span>04/17</span>
                </div>
              </div>
            </div>

            {/* AI insight card (bottom left corner) */}
            <div
              className={`dt-float-d absolute bottom-0 left-0 w-[240px] rounded-2xl border backdrop-blur-xl p-4 shadow-2xl ${dark ? "bg-gradient-to-br from-violet-500/[0.12] to-violet-500/[0.04] border-violet-400/25" : "bg-gradient-to-br from-violet-50 to-white border-violet-200"}`}
              style={{ boxShadow: dark ? "0 20px 50px -15px rgba(139,92,246,0.35)" : "0 15px 40px -10px rgba(139,92,246,0.2)" }}
            >
              <div className="flex items-center gap-2 mb-2">
                <IconAI size={14} />
                <span className={`text-[10px] uppercase tracking-wider font-semibold ${dark ? "text-violet-300/80" : "text-violet-600/80"}`}>
                  {lang === "ru" ? "ИИ-анализ" : "AI insight"}
                </span>
              </div>
              <p className={`text-xs leading-relaxed ${dark ? "text-gray-200" : "text-gray-800"}`}>
                {lang === "ru" ? (
                  <>После двух убытков подряд в один день ваша 3-я сделка закрывается в минус <span className="font-semibold text-red-400">в 80% случаев</span>. Пропустите её — и за месяц сохраните <span className="font-semibold text-green-400">+$3,700</span>.</>
                ) : (
                  <>After two losses in a row on the same day, your 3rd trade closes in the red <span className="font-semibold text-red-400">80% of the time</span>. Skip it — and you save <span className="font-semibold text-green-400">+$3,700</span> a month.</>
                )}
              </p>
            </div>

            {/* Backtest preview card (bottom right corner) */}
            <div
              className={`dt-float-e absolute bottom-0 right-0 w-[240px] rounded-2xl border backdrop-blur-xl p-3.5 shadow-2xl ${dark ? "bg-[#0f0f17]/90 border-white/10" : "bg-white/95 border-gray-200"}`}
              style={{ boxShadow: dark ? "0 20px 50px -15px rgba(59,130,246,0.35)" : "0 15px 40px -10px rgba(59,130,246,0.18)" }}
            >
              {/* Header */}
              <div className="flex items-center justify-between mb-2">
                <div className="flex items-center gap-1.5">
                  <Play size={11} fill="currentColor" className="text-blue-400" />
                  <span className={`text-[10px] uppercase tracking-wider font-semibold ${dimText}`}>
                    {lang === "ru" ? "Бэктест" : "Backtest"}
                  </span>
                </div>
                <div className="flex items-center gap-1">
                  <span className="relative flex h-1 w-1">
                    <span className="absolute inline-flex h-full w-full rounded-full bg-green-400 opacity-75 animate-ping" />
                    <span className="relative inline-flex rounded-full h-1 w-1 bg-green-500" />
                  </span>
                  <span className={`text-[9px] font-mono ${dimText}`}>XAUUSD · H1</span>
                </div>
              </div>

              {/* Mini chart — 9 ascending candles with TP/Entry/SL dashed lines.
                  Aspect 240×60 keeps it compact enough to read at this size. */}
              <svg viewBox="0 0 240 60" className="w-full h-14 mb-2" preserveAspectRatio="none">
                <line x1="0" y1="8" x2="240" y2="8" stroke={dark ? "rgb(74 222 128)" : "rgb(34 197 94)"} strokeWidth="0.6" strokeDasharray="3 2" strokeOpacity="0.6" />
                <line x1="0" y1="42" x2="240" y2="42" stroke={dark ? "rgb(96 165 250)" : "rgb(59 130 246)"} strokeWidth="0.6" strokeDasharray="3 2" strokeOpacity="0.55" />
                <line x1="0" y1="54" x2="240" y2="54" stroke={dark ? "rgb(248 113 113)" : "rgb(239 68 68)"} strokeWidth="0.6" strokeDasharray="3 2" strokeOpacity="0.6" />
                {[
                  { x: 15,  openY: 46, closeY: 43, highY: 41, lowY: 49 },
                  { x: 40,  openY: 43, closeY: 45, highY: 41, lowY: 48 },
                  { x: 65,  openY: 45, closeY: 38, highY: 36, lowY: 47 },
                  { x: 90,  openY: 38, closeY: 40, highY: 36, lowY: 42 },
                  { x: 115, openY: 40, closeY: 32, highY: 30, lowY: 42 },
                  { x: 140, openY: 32, closeY: 27, highY: 25, lowY: 34 },
                  { x: 165, openY: 27, closeY: 22, highY: 20, lowY: 29 },
                  { x: 190, openY: 22, closeY: 16, highY: 14, lowY: 24 },
                  { x: 215, openY: 16, closeY: 10, highY: 8,  lowY: 18 },
                ].map((c) => {
                  const up = c.closeY < c.openY;
                  const fill = up ? (dark ? "rgb(74 222 128)" : "rgb(34 197 94)") : (dark ? "rgb(248 113 113)" : "rgb(239 68 68)");
                  const bodyTop = Math.min(c.openY, c.closeY);
                  const bodyH = Math.abs(c.openY - c.closeY) || 0.8;
                  return (
                    <g key={c.x}>
                      <line x1={c.x} y1={c.highY} x2={c.x} y2={c.lowY} stroke={fill} strokeWidth="0.7" />
                      <rect x={c.x - 3} y={bodyTop} width="6" height={bodyH} fill={fill} rx="0.3" />
                    </g>
                  );
                })}
              </svg>

              {/* Trade summary */}
              <div className={`flex items-center justify-between text-[11px] rounded-lg px-2.5 py-1.5 ${dark ? "bg-green-500/10" : "bg-green-50"}`}>
                <div className="flex items-center gap-1.5">
                  <span className={`text-[9px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded ${dark ? "bg-green-500/20 text-green-300" : "bg-green-100 text-green-700"}`}>
                    Long
                  </span>
                  <span className={`font-mono ${dark ? "text-gray-300" : "text-gray-700"}`}>2.0</span>
                </div>
                <span className="font-mono font-bold text-green-400">+$6,800</span>
              </div>
            </div>
          </TiltGroup>
        </div>

      </section>

      {/* ── Platforms logo strip (marquee) ────────────────────────────────── */}
      <section className={`border-y ${borderColor} py-8 px-6 overflow-hidden`}>
        <div className="max-w-5xl mx-auto flex flex-col md:flex-row items-center gap-5 md:gap-8">
          <p className={`text-xs uppercase tracking-[2px] ${dimText} shrink-0 md:border-r ${dark ? "md:border-white/10" : "md:border-gray-300"} md:pr-8`}>
            {lang === "ru" ? "Работает с" : "Works with"}
          </p>
          <Marquee className="w-full md:flex-1" duration="26s">
            {["MetaTrader 5", "cTrader", "Bybit", "Binance"].map((name) => (
              <span key={name} className={`text-xl md:text-2xl font-semibold whitespace-nowrap ${dark ? "text-gray-400" : "text-gray-500"}`}>
                {name}
              </span>
            ))}
            <span className={`text-sm whitespace-nowrap ${dimText}`}>
              {lang === "ru" ? "и любой CSV/XLSX" : "and any CSV/XLSX"}
            </span>
          </Marquee>
        </div>
      </section>

      {/* ── How it works (3 steps) ────────────────────────────────────────── */}
      <section className={`py-20 px-6 ${sectionBg}`}>
        <div className="max-w-5xl mx-auto">
          <Reveal className="text-center mb-14">
            <h2 className="text-3xl md:text-4xl font-bold mb-4">{t("landing.howTitle")}</h2>
            <p className={mutedText}>{t("landing.howSub")}</p>
          </Reveal>
          <div className="relative grid md:grid-cols-3 gap-10 md:gap-8">
            {/* Connector line between step badges (desktop only). top-7 = half
                of the 56px badge, so the line runs through badge centers. */}
            <div aria-hidden className="hidden md:block absolute top-7 left-[16.67%] right-[16.67%]">
              <m.div
                className="h-px w-full origin-left bg-gradient-to-r from-blue-500/50 via-violet-500/50 to-blue-500/50"
                initial={{ scaleX: 0 }}
                whileInView={{ scaleX: 1 }}
                viewport={{ once: true }}
                transition={{ duration: 0.9, delay: 0.35, ease: "easeOut" }}
              />
            </div>
            {[
              { n: "01", title: t("landing.how1Title"), desc: t("landing.how1Desc") },
              { n: "02", title: t("landing.how2Title"), desc: t("landing.how2Desc") },
              { n: "03", title: t("landing.how3Title"), desc: t("landing.how3Desc") },
            ].map((s, i) => (
              <Reveal key={s.n} delay={i * 0.12} className="flex flex-col items-center text-center">
                <div className={`relative z-10 w-14 h-14 rounded-2xl flex items-center justify-center mb-5 border ${dark ? "bg-[#0d0d15] border-white/10" : "bg-white border-gray-200 shadow-sm"}`}>
                  <span className="text-lg font-bold bg-gradient-to-br from-blue-400 to-violet-400 bg-clip-text text-transparent">{s.n}</span>
                </div>
                <h3 className="font-semibold mb-2">{s.title}</h3>
                <p className={`text-sm ${mutedText} leading-relaxed max-w-xs`}>{s.desc}</p>
              </Reveal>
            ))}
          </div>
        </div>
      </section>


      {/* ── Story 1: Classification analytics ────────────────────────────── */}
      <section className="py-20 px-6">
        <div className="max-w-5xl mx-auto grid md:grid-cols-2 gap-12 items-center">
          <Reveal>
            <h2 className="text-3xl font-bold mb-4">{t("landing.story1Title")}</h2>
            <p className={`${mutedText} leading-relaxed mb-6`}>{t("landing.story1Text")}</p>
          </Reveal>
          <Reveal delay={0.12}>
          <div className={`rounded-2xl border p-6 ${storyCard}`}>
            <div className="space-y-3">
              {[
                { cls: "A+", wr: 87, color: "bg-green-500", w: "87%" },
                { cls: "A", wr: 71, color: "bg-blue-500", w: "71%" },
                { cls: "B", wr: 45, color: "bg-yellow-500", w: "45%" },
                { cls: "C", wr: 22, color: "bg-red-500", w: "22%" },
              ].map((r, i) => (
                <div key={r.cls} className="flex items-center gap-3">
                  <span className={`w-8 h-8 rounded-lg flex items-center justify-center text-xs font-bold text-white ${r.color}`}>{r.cls}</span>
                  <div className="flex-1">
                    <div className={`h-2 rounded-full overflow-hidden ${dark ? "bg-white/5" : "bg-gray-200"}`}>
                      <m.div
                        className="h-2 rounded-full origin-left"
                        style={{ width: r.w, background: r.color === "bg-green-500" ? "#22c55e" : r.color === "bg-blue-500" ? "#3b82f6" : r.color === "bg-yellow-500" ? "#eab308" : "#ef4444" }}
                        initial={{ scaleX: 0 }}
                        whileInView={{ scaleX: 1 }}
                        viewport={{ once: true }}
                        transition={{ duration: 0.8, delay: 0.25 + i * 0.08, ease: "easeOut" }}
                      />
                    </div>
                  </div>
                  <NumberTicker value={r.wr} suffix="%" className="text-sm font-medium w-12 text-right inline-block" />
                </div>
              ))}
            </div>
            <div className={`mt-4 pt-4 border-t ${dark ? "border-white/5" : "border-gray-200"} grid grid-cols-3 gap-2`}>
              {[
                { l: t("landing.story1Stat1Label"), v: t("landing.story1Stat1Value"), c: "text-green-400" },
                { l: t("landing.story1Stat2Label"), v: t("landing.story1Stat2Value"), c: "text-red-400" },
                { l: t("landing.story1Stat3Label"), v: t("landing.story1Stat3Value"), c: "text-blue-400" },
              ].map((s) => (
                <div key={s.l} className="text-center">
                  <p className={`text-[10px] ${dimText}`}>{s.l}</p>
                  <p className={`text-xs font-semibold ${s.c}`}>{s.v}</p>
                </div>
              ))}
            </div>
          </div>
          </Reveal>
        </div>
      </section>

      {/* ── Before / After ──────────────────────────────────────────────── */}
      <section className={`py-20 px-6 ${sectionBg}`}>
        <div className="max-w-5xl mx-auto">
          <Reveal>
            <h2 className="text-3xl md:text-4xl font-bold text-center mb-12">{t("landing.beforeAfterTitle")}</h2>
          </Reveal>
          <div className="grid md:grid-cols-2 gap-6">
            {/* Before */}
            <Reveal>
            <div className={`h-full rounded-2xl border p-6 ${dark ? "bg-red-500/[0.02] border-red-500/10" : "bg-red-50/50 border-red-200/50"}`}>
              <p className={`text-[10px] font-semibold uppercase tracking-[1.5px] mb-4 ${dark ? "text-red-400/60" : "text-red-500/60"}`}>{t("landing.beforeLabel")}</p>
              <div className="space-y-3">
                {[t("landing.beforeP1"), t("landing.beforeP2"), t("landing.beforeP3")].map((p, i) => (
                  <div key={i} className="flex gap-3">
                    <X size={16} className={`shrink-0 mt-0.5 ${dark ? "text-red-400/50" : "text-red-400/70"}`} />
                    <p className={`text-sm ${dark ? "text-gray-400" : "text-gray-500"}`}>{p}</p>
                  </div>
                ))}
              </div>
            </div>
            </Reveal>
            {/* After */}
            <Reveal delay={0.12}>
            <div className={`h-full rounded-2xl border p-6 ${dark ? "bg-green-500/[0.03] border-green-500/15" : "bg-green-50/50 border-green-200/50 shadow-sm"}`}>
              <p className={`text-[10px] font-semibold uppercase tracking-[1.5px] mb-4 ${dark ? "text-green-400/70" : "text-green-600/70"}`}>{t("landing.afterLabel")}</p>
              <div className="space-y-3">
                {[t("landing.afterP1"), t("landing.afterP2"), t("landing.afterP3")].map((p, i) => (
                  <div key={i} className="flex gap-3">
                    <Check size={16} className="text-green-400 shrink-0 mt-0.5" />
                    <p className={`text-sm ${dark ? "text-gray-200" : "text-gray-700"}`}>{p}</p>
                  </div>
                ))}
              </div>
            </div>
            </Reveal>
          </div>
        </div>
      </section>

      {/* ── Story 2: Rules discipline ────────────────────────────────────── */}
      <section className="py-20 px-6">
        <div className="max-w-5xl mx-auto grid md:grid-cols-2 gap-12 items-center">
          <Reveal delay={0.12} className="order-2 md:order-1">
          <div className={`rounded-2xl border p-6 ${storyCard}`}>
            <div className="flex items-center gap-2 mb-4">
              <span className="w-3 h-3 rounded-full bg-yellow-500" />
              <span className="text-sm font-semibold">{t("landing.story2RuleName")}</span>
            </div>
            <div className="space-y-3">
              <div className={`rounded-xl p-3 border ${dark ? "border-green-500/20 bg-green-500/5" : "border-green-300 bg-green-50"}`}>
                <div className="flex items-center gap-2 mb-1">
                  <Check size={14} className="text-green-400" />
                  <span className="text-xs font-medium text-green-400">{t("landing.story2Followed")}</span>
                </div>
                <div className={`h-1.5 rounded-full overflow-hidden ${dark ? "bg-white/5" : "bg-gray-200"}`}>
                  <m.div
                    className="h-1.5 rounded-full bg-green-500 origin-left"
                    style={{ width: "68%" }}
                    initial={{ scaleX: 0 }}
                    whileInView={{ scaleX: 1 }}
                    viewport={{ once: true }}
                    transition={{ duration: 0.8, delay: 0.25, ease: "easeOut" }}
                  />
                </div>
              </div>
              <div className={`rounded-xl p-3 border ${dark ? "border-red-500/20 bg-red-500/5" : "border-red-300 bg-red-50"}`}>
                <div className="flex items-center gap-2 mb-1">
                  <X size={14} className="text-red-400" />
                  <span className="text-xs font-medium text-red-400">{t("landing.story2Broken")}</span>
                </div>
                <div className={`h-1.5 rounded-full overflow-hidden ${dark ? "bg-white/5" : "bg-gray-200"}`}>
                  <m.div
                    className="h-1.5 rounded-full bg-red-500 origin-left"
                    style={{ width: "25%" }}
                    initial={{ scaleX: 0 }}
                    whileInView={{ scaleX: 1 }}
                    viewport={{ once: true }}
                    transition={{ duration: 0.8, delay: 0.35, ease: "easeOut" }}
                  />
                </div>
              </div>
            </div>
          </div>
          </Reveal>
          <Reveal className="order-1 md:order-2">
            <h2 className="text-3xl font-bold mb-4">{t("landing.story2Title")}</h2>
            <p className={`${mutedText} leading-relaxed`}>{t("landing.story2Text")}</p>
          </Reveal>
        </div>
      </section>

      {/* ── Backtest Feature Section ────────────────────────────────────── */}
      <section className={`py-20 px-6 ${sectionBg}`}>
        <div className="max-w-5xl mx-auto grid md:grid-cols-2 gap-12 items-center">
          <Reveal>
            <h2 className="text-3xl font-bold mb-4">{t("landing.backtestTitle")}</h2>
            <p className={`${mutedText} leading-relaxed mb-6`}>{t("landing.backtestSub")}</p>
            <div className="space-y-4 mb-6">
              {[t("landing.backtestBenefit1"), t("landing.backtestBenefit2"), t("landing.backtestBenefit3")].map((b, i) => (
                <div key={i} className="flex gap-3">
                  <Play size={16} className="text-blue-400 shrink-0 mt-1" fill="currentColor" />
                  <p className={`text-sm ${featureText} leading-relaxed`}>{b}</p>
                </div>
              ))}
            </div>
            <p className={`text-xs ${dimText}`}>{t("landing.backtestNote")}</p>
          </Reveal>
          {/* Chart mock — candlesticks + SL/TP lines + replay control. Designed
              to read at a glance: an uptrend pattern, an entry on the breakout
              candle, an exit near the TP. Area gradient under the close line
              gives it the "real chart" feel without busy axes. */}
          <Reveal delay={0.12}>
          <div className={`rounded-2xl border p-4 ${storyCard}`}>
            {/* Header */}
            <div className="flex items-center justify-between mb-3">
              <div className="flex items-center gap-2">
                <span className="text-xs font-mono font-semibold">XAUUSD</span>
                <span className={`text-[10px] px-1.5 py-0.5 rounded ${dark ? "bg-white/[0.06] text-gray-400" : "bg-gray-100 text-gray-600"}`}>H1</span>
              </div>
              <div className="flex items-center gap-2">
                {/* Pulsing dot — visual cue that this is a live replay player,
                    not a static screenshot. */}
                <div className="flex items-center gap-1.5">
                  <span className="relative flex h-1.5 w-1.5">
                    <span className="absolute inline-flex h-full w-full rounded-full bg-green-400 opacity-75 animate-ping" />
                    <span className="relative inline-flex rounded-full h-1.5 w-1.5 bg-green-500" />
                  </span>
                  <span className={`text-[10px] ${dimText}`}>Replay</span>
                </div>
                <div className={`flex items-center gap-1 px-2 py-1 rounded-md text-[10px] font-medium ${dark ? "bg-blue-500/15 text-blue-300" : "bg-blue-50 text-blue-700"}`}>
                  <Play size={9} fill="currentColor" />
                  <span>{t("landing.backtestNext")}</span>
                </div>
              </div>
            </div>

            {/* SVG chart — viewBox 360×180. Reserved ~50px on the right for the
                price axis labels; chart area lives in x=10..305. */}
            <svg viewBox="0 0 360 180" className="w-full h-44 mb-3" preserveAspectRatio="none">
              <defs>
                <linearGradient id="bt-area" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={dark ? "rgb(74 222 128)" : "rgb(34 197 94)"} stopOpacity="0.22" />
                  <stop offset="100%" stopColor={dark ? "rgb(74 222 128)" : "rgb(34 197 94)"} stopOpacity="0" />
                </linearGradient>
              </defs>

              {/* Grid */}
              {[30, 60, 90, 120, 150].map((y) => (
                <line key={y} x1="0" y1={y} x2="305" y2={y} stroke={dark ? "rgb(255 255 255)" : "rgb(0 0 0)"} strokeOpacity="0.05" strokeWidth="0.6" />
              ))}

              {/* TP, entry, and SL — drawn behind the candles so wicks read
                  over them. Entry line is parallel to TP/SL so the trader
                  immediately sees the risk:reward geometry of the trade. */}
              <line x1="0" y1="30" x2="305" y2="30" stroke={dark ? "rgb(74 222 128)" : "rgb(34 197 94)"} strokeWidth="0.9" strokeDasharray="5 3" strokeOpacity="0.75" />
              <line x1="0" y1="122" x2="305" y2="122" stroke={dark ? "rgb(96 165 250)" : "rgb(59 130 246)"} strokeWidth="0.9" strokeDasharray="5 3" strokeOpacity="0.7" />
              <line x1="0" y1="150" x2="305" y2="150" stroke={dark ? "rgb(248 113 113)" : "rgb(239 68 68)"} strokeWidth="0.9" strokeDasharray="5 3" strokeOpacity="0.75" />

              {/* Filled area under the closing-price path — gives the chart
                  weight without competing with the candles. */}
              <path
                d="M 20,128 L 45,132 L 70,118 L 95,122 L 120,105 L 145,110 L 170,92 L 195,86 L 220,80 L 245,72 L 270,60 L 295,48 L 295,180 L 20,180 Z"
                fill="url(#bt-area)"
              />

              {/* Candles — 12 bars ascending into the TP. The breakout candle
                  at x=120 is where the trade was opened; the rightmost candle
                  at x=295 is the exit. */}
              {[
                { x: 20,  openY: 135, closeY: 128, highY: 120, lowY: 140 },
                { x: 45,  openY: 128, closeY: 132, highY: 124, lowY: 138 },
                { x: 70,  openY: 132, closeY: 118, highY: 114, lowY: 137 },
                { x: 95,  openY: 118, closeY: 122, highY: 115, lowY: 128 },
                { x: 120, openY: 122, closeY: 105, highY: 100, lowY: 126 },
                { x: 145, openY: 105, closeY: 110, highY: 102, lowY: 115 },
                { x: 170, openY: 110, closeY: 92,  highY: 88,  lowY: 113 },
                { x: 195, openY: 92,  closeY: 86,  highY: 82,  lowY: 96 },
                { x: 220, openY: 86,  closeY: 80,  highY: 76,  lowY: 92 },
                { x: 245, openY: 80,  closeY: 72,  highY: 68,  lowY: 84 },
                { x: 270, openY: 72,  closeY: 60,  highY: 55,  lowY: 76 },
                { x: 295, openY: 60,  closeY: 48,  highY: 42,  lowY: 64 },
              ].map((c, ci) => {
                const up = c.closeY < c.openY;
                const fill = up ? (dark ? "rgb(74 222 128)" : "rgb(34 197 94)") : (dark ? "rgb(248 113 113)" : "rgb(239 68 68)");
                const bodyTop = Math.min(c.openY, c.closeY);
                const bodyH = Math.abs(c.openY - c.closeY) || 1;
                return (
                  <m.g
                    key={c.x}
                    initial={{ opacity: 0 }}
                    whileInView={{ opacity: 1 }}
                    viewport={{ once: true }}
                    transition={{ duration: 0.25, delay: 0.3 + ci * 0.06 }}
                  >
                    <line x1={c.x} y1={c.highY} x2={c.x} y2={c.lowY} stroke={fill} strokeWidth="1" />
                    <rect x={c.x - 5} y={bodyTop} width="10" height={bodyH} fill={fill} rx="0.5" />
                  </m.g>
                );
              })}

              {/* Entry marker — small arrow pointing up at the breakout candle.
                  Tip lands on the dashed entry line at y=122 so the two visual
                  cues reinforce each other. ENTRY label is on the horizontal
                  line at the left edge, not under the arrow (avoids duplication). */}
              <g>
                <line x1="120" y1="170" x2="120" y2="130" stroke={dark ? "rgb(96 165 250)" : "rgb(59 130 246)"} strokeWidth="0.9" />
                <polygon points="115,130 125,130 120,122" fill={dark ? "rgb(96 165 250)" : "rgb(59 130 246)"} />
              </g>

              {/* Exit marker — arrow at the final close, near TP */}
              <g>
                <polygon points="290,42 300,42 295,34" fill={dark ? "rgb(74 222 128)" : "rgb(34 197 94)"} />
                <text x="295" y="22" textAnchor="middle" fontSize="7" fill={dark ? "rgb(74 222 128)" : "rgb(22 163 74)"} fontFamily="ui-monospace" fontWeight="600">EXIT</text>
              </g>

              {/* Price axis on the right edge */}
              <text x="358" y="33" textAnchor="end" fontSize="8" fill={dark ? "rgb(156 163 175)" : "rgb(107 114 128)"} fontFamily="ui-monospace">2,640</text>
              <text x="358" y="63" textAnchor="end" fontSize="8" fill={dark ? "rgb(156 163 175)" : "rgb(107 114 128)"} fontFamily="ui-monospace">2,630</text>
              <text x="358" y="93" textAnchor="end" fontSize="8" fill={dark ? "rgb(156 163 175)" : "rgb(107 114 128)"} fontFamily="ui-monospace">2,620</text>
              <text x="358" y="123" textAnchor="end" fontSize="8" fill={dark ? "rgb(156 163 175)" : "rgb(107 114 128)"} fontFamily="ui-monospace">2,610</text>
              <text x="358" y="153" textAnchor="end" fontSize="8" fill={dark ? "rgb(156 163 175)" : "rgb(107 114 128)"} fontFamily="ui-monospace">2,600</text>

              {/* TP/Entry/SL inline labels — placed at the start of each
                  dashed line for stronger context than just colored lines */}
              <text x="4" y="27" fontSize="7" fill={dark ? "rgb(74 222 128)" : "rgb(22 163 74)"} fontFamily="ui-monospace" fontWeight="600">TP</text>
              <text x="4" y="119" fontSize="7" fill={dark ? "rgb(96 165 250)" : "rgb(59 130 246)"} fontFamily="ui-monospace" fontWeight="600">ENTRY</text>
              <text x="4" y="160" fontSize="7" fill={dark ? "rgb(248 113 113)" : "rgb(220 38 38)"} fontFamily="ui-monospace" fontWeight="600">SL</text>
            </svg>

            {/* Trade summary — richer than a chip; shows side, entry→exit,
                duration, and the resulting P&L in two formats (pips + USD). */}
            <div className={`rounded-xl border p-3 ${dark ? "bg-green-500/5 border-green-500/15" : "bg-green-50/60 border-green-200"}`}>
              <div className="flex items-center justify-between mb-2">
                <div className="flex items-center gap-2">
                  <span className={`text-[9px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded ${dark ? "bg-green-500/20 text-green-300" : "bg-green-100 text-green-700"}`}>{t("landing.backtestSideLabel")}</span>
                  <span className="text-xs font-mono">XAUUSD · 2.0</span>
                </div>
                <span className={`text-[10px] ${dimText}`}>{t("landing.backtestDuration")}</span>
              </div>
              <div className="flex items-end justify-between">
                <div className="text-[11px] font-mono space-x-1">
                  <span className={dimText}>2,612.40</span>
                  <span className={dimText}>→</span>
                  <span className={dark ? "text-gray-200" : "text-gray-900"}>2,646.40</span>
                </div>
                <div className="flex items-center gap-2">
                  <span className={`text-[10px] font-mono ${dark ? "text-green-400/70" : "text-green-600/80"}`}>+340 pips</span>
                  <span className="text-sm font-mono font-bold text-green-400">+$6,800</span>
                </div>
              </div>
            </div>
          </div>
          </Reveal>
        </div>
      </section>

      {/* ── AI Feature Section ──────────────────────────────────────────── */}
      <section className="py-20 px-6">
        <div className="max-w-5xl mx-auto grid md:grid-cols-2 gap-12 items-center">
          <Reveal>
            <h2 className="text-3xl font-bold mb-4">{t("landing.aiTitle")}</h2>
            <p className={`${mutedText} leading-relaxed mb-6`}>{t("landing.aiSub")}</p>
            <div className="space-y-4 mb-6">
              {[t("landing.aiBenefit1"), t("landing.aiBenefit2"), t("landing.aiBenefit3")].map((b, i) => (
                <div key={i} className="flex gap-3">
                  <IconAI size={16} className="shrink-0 mt-1" />
                  <p className={`text-sm ${featureText} leading-relaxed`}>{b}</p>
                </div>
              ))}
            </div>
            <p className={`text-xs ${dimText}`}>{t("landing.aiNote")}</p>
          </Reveal>
          <div className="space-y-3">
            <Reveal delay={0.1}>
            <div className={`flex gap-3 p-4 rounded-xl border ${dark ? "bg-violet-500/5 border-violet-500/10" : "bg-violet-50 border-violet-200"}`}>
              <IconAI size={16} className="shrink-0 mt-0.5" />
              <p className="text-sm leading-relaxed">{t("landing.aiInsight1")}</p>
            </div>
            </Reveal>
            <Reveal delay={0.2}>
            <div className={`flex gap-3 p-4 rounded-xl border ${dark ? "bg-violet-500/5 border-violet-500/10" : "bg-violet-50 border-violet-200"}`}>
              <IconAI size={16} className="shrink-0 mt-0.5" />
              <p className="text-sm leading-relaxed">{t("landing.aiInsight2")}</p>
            </div>
            </Reveal>
            <Reveal delay={0.3}>
            <div className={`flex gap-3 p-4 rounded-xl border blur-[4px] opacity-40 ${dark ? "bg-violet-500/5 border-violet-500/10" : "bg-violet-50 border-violet-200"}`}>
              <IconAI size={16} className="shrink-0 mt-0.5" />
              <p className="text-sm leading-relaxed">{t("landing.aiInsight3")}</p>
            </div>
            </Reveal>
          </div>
        </div>
      </section>

      {/* ── Demo CTA ─────────────────────────────────────────────────────── */}
      <section className={`py-16 px-6 ${sectionBg}`}>
        <div id="features" className="-mt-32 pt-32" />
        <Reveal className="max-w-3xl mx-auto text-center">
          <h2 className="text-2xl font-bold mb-2">{t("landing.demoCta")}</h2>
          <p className={`${mutedText} mb-6`}>{t("landing.demoCtaSub")}</p>
          <button
            onClick={demoLogin}
            className="dt-gradient-pan inline-flex items-center gap-2 px-8 py-3.5 [background-image:linear-gradient(90deg,#2563eb,#7c3aed,#2563eb)] hover:brightness-110 rounded-xl text-base font-semibold text-white transition-[filter]"
          >
            {t("landing.demoCtaBtn")}
          </button>
        </Reveal>
      </section>

      {/* ── Features grid (4 primary + 4 compact) ─────────────────────────── */}
      <section className="py-20 px-6">
        <div className="max-w-6xl mx-auto">
          <Reveal className="text-center mb-16">
            <h2 className="text-3xl md:text-4xl font-bold mb-4">{t("landing.featuresTitle")}</h2>
            <p className={`${mutedText} max-w-xl mx-auto`}>{t("landing.featuresSub")}</p>
          </Reveal>
          {/* Bento: AI card spans 2 columns, the rest fill 1 each (2-1 / 1-1-1) */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 sm:gap-6 mb-8">
            {PRIMARY_FEATURES.map((f, i) => (
              <Reveal key={f.title} delay={i * 0.06} className={f.featured ? "md:col-span-2" : ""}>
                <div
                  className={`group h-full p-6 rounded-2xl border transition-all duration-300 hover:-translate-y-1 ${
                    f.featured
                      ? dark
                        ? "bg-gradient-to-br from-violet-500/[0.12] via-blue-500/[0.06] to-transparent border-violet-400/20 hover:border-violet-400/40"
                        : "bg-gradient-to-br from-violet-50 via-blue-50/50 to-white border-violet-200 hover:border-violet-300 shadow-sm"
                      : cardBg
                  }`}
                >
                  <div className={`w-10 h-10 rounded-xl ${f.featured ? (dark ? "bg-violet-500/15" : "bg-violet-100/80") : cardIcon} flex items-center justify-center mb-4 transition-transform duration-300 group-hover:scale-110`}>
                    <f.icon size={22} />
                  </div>
                  <h3 className="font-semibold mb-2">{f.title}</h3>
                  <p className={`text-sm ${mutedText} leading-relaxed`}>{f.desc}</p>
                </div>
              </Reveal>
            ))}
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 sm:gap-4">
            {SECONDARY_FEATURES.map((f, i) => (
              <Reveal key={f.title} delay={0.1 + i * 0.05}>
                <div className={`h-full flex items-center gap-3 px-4 py-3 rounded-xl border ${cardBg} transition-all duration-300 hover:-translate-y-0.5`}>
                  <f.icon size={18} className="shrink-0" />
                  <span className={`text-sm ${mutedText}`}>{f.title}</span>
                </div>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      {/* ── Pricing ────────────────────────────────────────────────────────── */}
      <section id="pricing" className="py-20 px-6">
        <div className="max-w-5xl mx-auto">
          <Reveal className="text-center mb-16">
            <h2 className="text-3xl md:text-4xl font-bold mb-4">{t("landing.pricingTitle")}</h2>
            <p className={mutedText}>{t("landing.pricingSub")}</p>
          </Reveal>
          <div className="grid md:grid-cols-2 gap-6 max-w-3xl mx-auto">
            {/* Free */}
            <Reveal>
            <div className={`h-full rounded-2xl p-5 sm:p-8 border ${dark ? "bg-white/[0.02] border-white/5" : "bg-white border-gray-200 shadow-sm"}`}>
              <h3 className="text-lg font-semibold mb-1">{t("landing.planFree")}</h3>
              <p className={`text-sm ${mutedText} mb-4`}>{t("landing.descFree")}</p>
              <div className="flex items-baseline gap-1 mb-6">
                <span className="text-4xl font-bold">{t("landing.priceFree")}</span>
                <span className={`${dimText} text-sm`}>{t("landing.periodForever")}</span>
              </div>
              <Link href="/register" className={`block w-full py-3 rounded-xl text-center text-sm font-semibold transition-colors mb-8 ${dark ? "bg-white/5 hover:bg-white/10 text-gray-300" : "bg-gray-100 hover:bg-gray-200 text-gray-700"}`}>
                {t("landing.ctaGetStarted")}
              </Link>
              <ul className="space-y-3">
                {[1,2,3,4,5,6,7].map((i) => (
                  <li key={i} className="flex items-start gap-3 text-sm">
                    <Check size={16} className="text-blue-400 mt-0.5 shrink-0" />
                    <span className={featureText}>{t(`landing.pricingFeatFree${i}`)}</span>
                  </li>
                ))}
              </ul>
            </div>
            </Reveal>

            {/* Premium — animated conic border ring (badge sits outside the
                overflow-hidden wrapper so it doesn't get clipped) */}
            <Reveal delay={0.1} className="relative">
            <div className="absolute -top-3 left-1/2 -translate-x-1/2 z-10 px-3 py-1 bg-blue-600 rounded-full text-xs font-medium text-white">
              {t("landing.mostPopular")}
            </div>
            <div className="relative h-full rounded-2xl p-px overflow-hidden">
              <div aria-hidden className="dt-border-spin absolute inset-[-100%] [background:conic-gradient(from_0deg,transparent_0deg,#3b82f6_55deg,#8b5cf6_110deg,transparent_165deg)]" />
              <div aria-hidden className={`absolute inset-px rounded-[15px] ${dark ? "bg-[#0c0c14]" : "bg-white"}`} />
              <div className="relative h-full rounded-[15px] p-5 sm:p-8 bg-gradient-to-b from-blue-500/10 to-violet-500/5">
              <h3 className="text-lg font-semibold mb-1 flex items-center gap-2">
                <Crown size={18} className="text-violet-400" />
                {t("landing.planPremium")}
              </h3>
              <p className={`text-sm ${mutedText} mb-4`}>{t("landing.descPremium")}</p>

              {/* Billing toggle */}
              <div className={`flex rounded-lg p-0.5 mb-4 ${dark ? "bg-white/5" : "bg-gray-100"}`}>
                {([["month", t("landing.billingMonth")], ["6mo", t("landing.billing6mo")], ["12mo", t("landing.billing12mo")]] as const).map(([key, label]) => (
                  <button
                    key={key}
                    onClick={() => setBillingPeriod(key)}
                    className={`flex-1 py-1.5 rounded-md text-xs font-medium transition-colors ${billingPeriod === key ? "bg-blue-600 text-white" : `${dark ? "text-gray-400 hover:text-white" : "text-gray-500 hover:text-gray-900"}`}`}
                  >{label}</button>
                ))}
              </div>

              <div className="flex items-baseline gap-1 mb-1 min-h-10">
                <AnimatePresence mode="wait" initial={false}>
                  <m.span
                    key={billingPeriod}
                    initial={{ y: 10, opacity: 0 }}
                    animate={{ y: 0, opacity: 1 }}
                    exit={{ y: -10, opacity: 0 }}
                    transition={{ duration: 0.18 }}
                    className="text-4xl font-bold inline-block"
                  >
                    {premiumPrice}
                  </m.span>
                </AnimatePresence>
                <span className={`${dimText} text-sm`}>{premiumPeriod}</span>
              </div>
              {premiumSub && <p className="text-xs text-green-400 mb-5">{premiumSub}</p>}
              {!premiumSub && <div className="mb-5" />}

              <Link href="/register" className="block w-full py-3 rounded-xl text-center text-sm font-semibold transition-colors mb-8 bg-blue-600 hover:bg-blue-700 text-white">
                {t("landing.ctaSubscribe")}
              </Link>
              <ul className="space-y-3">
                {[1,2,3,4,5,6,7,8].map((i) => (
                  <li key={i} className="flex items-start gap-3 text-sm">
                    <Check size={16} className="text-blue-400 mt-0.5 shrink-0" />
                    <span className={featureText}>{t(`landing.pricingFeatPro${i}`)}</span>
                  </li>
                ))}
              </ul>
              </div>
            </div>
            </Reveal>
          </div>
          <p className={`text-xs ${dimText} text-center mt-6`}>{t("landing.paymentNote")}</p>
        </div>
      </section>

      {/* ── FAQ ─────────────────────────────────────────────────────────────── */}
      <section id="faq" className={`py-20 px-6 ${sectionBg}`}>
        <div className="max-w-2xl mx-auto">
          <Reveal>
            <h2 className="text-3xl md:text-4xl font-bold text-center mb-12">{t("landing.faqTitle")}</h2>
          </Reveal>
          <div className="space-y-3">
            {FAQ.map((f, i) => (
              <Reveal key={i} delay={Math.min(i * 0.04, 0.3)}>
              <div className={`border ${faqBorder} rounded-xl overflow-hidden`}>
                <button
                  onClick={() => setOpenFaq(openFaq === i ? null : i)}
                  className={`w-full px-6 py-4 flex items-center justify-between text-left ${faqHover} transition-colors`}
                >
                  <span className="font-medium text-sm">{f.q}</span>
                  <ChevronRight size={16} className={`${dimText} transition-transform duration-200 ${openFaq === i ? "rotate-90" : ""}`} />
                </button>
                <AnimatePresence initial={false}>
                  {openFaq === i && (
                    <m.div
                      key="content"
                      initial={{ height: 0, opacity: 0 }}
                      animate={{ height: "auto", opacity: 1 }}
                      exit={{ height: 0, opacity: 0 }}
                      transition={{ duration: 0.28, ease: "easeInOut" }}
                      className="overflow-hidden"
                    >
                      <div className={`px-6 pb-4 text-sm ${mutedText} leading-relaxed`}>{f.a}</div>
                    </m.div>
                  )}
                </AnimatePresence>
              </div>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      {/* ── Final CTA ──────────────────────────────────────────────────────── */}
      <section className={`py-20 px-6 ${sectionBg}`}>
        <Reveal className="max-w-3xl mx-auto text-center">
          <h2 className="text-3xl md:text-4xl font-bold mb-4">{t("landing.ctaTitle")}</h2>
          <p className={`${mutedText} mb-8`}>{t("landing.ctaSub")}</p>
          <div className="flex flex-col sm:flex-row items-center justify-center gap-4">
            <Link href="/register" className="inline-flex items-center gap-2 px-8 py-3.5 bg-blue-600 hover:bg-blue-700 rounded-xl text-base font-semibold text-white transition-colors">
              {t("landing.getStartedFree")} <ChevronRight size={18} />
            </Link>
            <button onClick={demoLogin} className={`px-8 py-3.5 border ${borderColor} ${dark ? "hover:border-white/20 text-gray-300" : "hover:border-gray-400 text-gray-600"} rounded-xl text-base transition-colors`}>
              {t("landing.tryDemo")}
            </button>
          </div>
        </Reveal>
      </section>

      {/* ── Footer ──────────────────────────────────────────────────────────── */}
      <footer className={`border-t ${borderColor} py-12 px-6`}>
        <div className="max-w-6xl mx-auto flex flex-col md:flex-row items-center justify-between gap-6">
          <div className={`flex items-center gap-2 text-sm ${dimText}`}>
            <Logo size={24} />
            DnevnikTrade · {new Date().getFullYear()}
          </div>
          <div className={`flex items-center gap-6 text-sm ${dimText}`}>
            <Link href="/privacy" className={`${dark ? "hover:text-gray-300" : "hover:text-gray-700"} transition-colors`}>{t("landing.footerPrivacy")}</Link>
            <Link href="/terms" className={`${dark ? "hover:text-gray-300" : "hover:text-gray-700"} transition-colors`}>{t("landing.footerTerms")}</Link>
            <a href="https://www.trustpilot.com/review/dnevnik.trade" target="_blank" rel="noopener" className={`${dark ? "hover:text-gray-300" : "hover:text-gray-700"} transition-colors`}>Trustpilot</a>
          </div>
          <p className={`text-xs ${dimText}`}>{t("landing.footerSecurity")}</p>
        </div>
        <div className={`max-w-6xl mx-auto mt-6 pt-6 border-t ${borderColor} flex flex-col sm:flex-row items-center justify-between gap-4 text-sm ${dimText}`}>
          <span>
            Вопросы и предложения: <a href="mailto:info@dnevnik.trade" className={`${dark ? "hover:text-gray-300" : "hover:text-gray-700"} transition-colors`}>info@dnevnik.trade</a> · Telegram: <a href="https://t.me/dt_journal" target="_blank" rel="noopener noreferrer" className={`${dark ? "hover:text-gray-300" : "hover:text-gray-700"} transition-colors`}>@dt_journal</a>
          </span>
          <div className="flex items-center gap-4">
            <a href="https://www.youtube.com/@DnevnikTradeJournal" target="_blank" rel="noopener noreferrer" className={`${dimText} ${dark ? "hover:text-gray-300" : "hover:text-gray-700"} transition-colors`} aria-label="YouTube">
              <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor"><path d="M23.498 6.186a3.016 3.016 0 0 0-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 0 0 .502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 0 0 2.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 0 0 2.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z"/></svg>
            </a>
            <a href="https://www.tiktok.com/@dnevniktrade" target="_blank" rel="noopener noreferrer" className={`${dimText} ${dark ? "hover:text-gray-300" : "hover:text-gray-700"} transition-colors`} aria-label="TikTok">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M12.525.02c1.31-.02 2.61-.01 3.91-.02.08 1.53.63 3.09 1.75 4.17 1.12 1.11 2.7 1.62 4.24 1.79v4.03c-1.44-.05-2.89-.35-4.2-.97-.57-.26-1.1-.59-1.62-.93-.01 2.92.01 5.84-.02 8.75-.08 1.4-.54 2.79-1.35 3.94-1.31 1.92-3.58 3.17-5.91 3.21-1.43.08-2.86-.31-4.08-1.03-2.02-1.19-3.44-3.37-3.65-5.71-.02-.5-.03-1-.01-1.49.18-1.9 1.12-3.72 2.58-4.96 1.66-1.44 3.98-2.13 6.15-1.72.02 1.48-.04 2.96-.04 4.44-.99-.32-2.15-.23-3.02.37-.63.41-1.11 1.04-1.36 1.75-.21.51-.15 1.07-.14 1.61.24 1.64 1.82 3.02 3.5 2.87 1.12-.01 2.19-.66 2.77-1.61.19-.33.4-.67.41-1.06.1-1.79.06-3.57.07-5.36.01-4.03-.01-8.05.02-12.07z"/></svg>
            </a>
            <a href="https://t.me/dt_journal" target="_blank" rel="noopener noreferrer" className={`${dimText} ${dark ? "hover:text-gray-300" : "hover:text-gray-700"} transition-colors`} aria-label="Telegram">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M11.944 0A12 12 0 0 0 0 12a12 12 0 0 0 12 12 12 12 0 0 0 12-12A12 12 0 0 0 12 0a12 12 0 0 0-.056 0zm4.962 7.224c.1-.002.321.023.465.14a.506.506 0 0 1 .171.325c.016.093.036.306.02.472-.18 1.898-.962 6.502-1.36 8.627-.168.9-.499 1.201-.82 1.23-.696.065-1.225-.46-1.9-.902-1.056-.693-1.653-1.124-2.678-1.8-1.185-.78-.417-1.21.258-1.91.177-.184 3.247-2.977 3.307-3.23.007-.032.014-.15-.056-.212s-.174-.041-.249-.024c-.106.024-1.793 1.14-5.061 3.345-.48.33-.913.49-1.302.48-.428-.008-1.252-.241-1.865-.44-.752-.245-1.349-.374-1.297-.789.027-.216.325-.437.893-.663 3.498-1.524 5.83-2.529 6.998-3.014 3.332-1.386 4.025-1.627 4.476-1.635z"/></svg>
            </a>
          </div>
        </div>
      </footer>

      {/* ── Back to top (appears after 600px of scroll) ─────────────────── */}
      <AnimatePresence>
        {showTop && (
          <m.button
            key="totop"
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 12 }}
            transition={{ duration: 0.2 }}
            onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })}
            className={`fixed bottom-4 right-4 z-50 p-2.5 rounded-full border backdrop-blur-md ${dark ? "border-white/10 bg-black/60 hover:bg-white/10 text-gray-300" : "border-gray-300 bg-white/80 hover:bg-gray-100 text-gray-600"} transition-colors`}
            aria-label={lang === "ru" ? "Наверх" : "Back to top"}
          >
            <ChevronUp size={16} />
          </m.button>
        )}
      </AnimatePresence>

      {/* ── Fixed bottom-left theme toggle ──────────────────────────────── */}
      <div className="fixed bottom-4 left-4 z-50">
        <button
          onClick={() => setDark(!dark)}
          className={`p-1.5 rounded-lg border backdrop-blur-md ${dark ? "border-white/10 bg-black/60 hover:bg-white/10 text-gray-300" : "border-gray-300 bg-white/80 hover:bg-gray-100 text-gray-600"} transition-colors`}
          title={dark ? t("landing.lightMode") : t("landing.darkMode")}
        >
          {dark ? <Sun size={14} /> : <Moon size={14} />}
        </button>
      </div>
    </div>
    </MotionConfig>
    </LazyMotion>
  );
}
