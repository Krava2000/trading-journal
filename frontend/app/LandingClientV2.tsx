"use client";
import { useState, useEffect } from "react";
import Link from "next/link";
import { BarChart3, Shield, Zap, Globe, TrendingUp, Calendar, BookOpen, Target, ChevronRight, Check, Menu, X, Sun, Moon, Crown, Sparkles } from "lucide-react";
import { useT } from "@/lib/useT";
import Logo from "@/components/Logo";
import { useLangStore } from "@/store/lang";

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

  const NAV = [
    { href: "#features", label: t("landing.navFeatures") },
    { href: "#pricing", label: t("landing.navPricing") },
    { href: "#faq", label: t("landing.navFaq") },
    { href: "/blog", label: t("landing.navBlog") },
  ];

  const PRIMARY_FEATURES = [
    { icon: TrendingUp, title: t("landing.featAutoSync"), desc: t("landing.featAutoSyncDesc") },
    { icon: BarChart3, title: t("landing.featDiscipline"), desc: t("landing.featDisciplineDesc") },
    { icon: Sparkles, title: t("landing.featAI"), desc: t("landing.featAIDesc") },
    { icon: BookOpen, title: t("landing.featJournalShort"), desc: t("landing.featJournalDesc") },
  ];

  const SECONDARY_FEATURES = [
    { icon: Zap, title: t("landing.featCalculator") },
    { icon: Shield, title: t("landing.featRules") },
    { icon: Target, title: t("landing.featMentor") },
    { icon: Globe, title: t("landing.featMultiLang") },
  ];

  const FAQ = [
    { q: t("landing.faqQ1"), a: t("landing.faqA1") },
    { q: t("landing.faqQ2"), a: t("landing.faqA2") },
    { q: t("landing.faqQ3"), a: t("landing.faqA3") },
    { q: t("landing.faqQ4"), a: t("landing.faqA4") },
    { q: t("landing.faqQ5"), a: t("landing.faqA5") },
    { q: t("landing.faqQ6"), a: t("landing.faqA6") },
    { q: t("landing.faqQ7"), a: t("landing.faqA7") },
    { q: t("landing.faqQ8"), a: t("landing.faqA8") },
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
    <div className={`min-h-screen ${bg}`}>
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
                  {code.toUpperCase()}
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
        @keyframes dt-float-c { 0%,100%{transform:translateY(0) rotate(-1deg);} 50%{transform:translateY(-5px) rotate(-1deg);} }
        @keyframes dt-float-d { 0%,100%{transform:translateY(0) rotate(2deg);} 50%{transform:translateY(-7px) rotate(2deg);} }
        .dt-float-a { animation: dt-float-a 6s ease-in-out infinite; }
        .dt-float-b { animation: dt-float-b 7s ease-in-out infinite; }
        .dt-float-c { animation: dt-float-c 5.5s ease-in-out infinite; }
        .dt-float-d { animation: dt-float-d 6.5s ease-in-out infinite; }
      `}</style>

      <section className="pt-32 md:pt-36 pb-16 px-6 relative overflow-hidden">
        {/* Ambient glow behind cards */}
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

          {/* Right: floating product cards */}
          <div className="hidden md:block relative h-[480px]">
            {/* Discipline card (main, top-left) */}
            <div
              className={`dt-float-a absolute top-4 left-0 w-[280px] rounded-2xl border backdrop-blur-xl p-4 shadow-2xl ${dark ? "bg-[#0f0f17]/90 border-white/10" : "bg-white/95 border-gray-200"}`}
              style={{ boxShadow: dark ? "0 20px 60px -15px rgba(139,92,246,0.3)" : "0 20px 60px -15px rgba(139,92,246,0.2)" }}
            >
              <div className="flex items-center justify-between mb-3">
                <span className={`text-[10px] uppercase tracking-wider ${dimText}`}>
                  {lang === "ru" ? "Дисциплина" : "Discipline"}
                </span>
                <Target size={14} className="text-violet-400" />
              </div>
              <div className="flex items-baseline gap-2 mb-3">
                <span className="text-3xl font-bold">73%</span>
                <span className={`text-[11px] ${dimText}`}>
                  {lang === "ru" ? "правил соблюдено" : "rules followed"}
                </span>
              </div>
              <div className={`h-1.5 rounded-full mb-4 ${dark ? "bg-white/5" : "bg-gray-200"}`}>
                <div className="h-1.5 rounded-full bg-gradient-to-r from-violet-500 to-blue-500" style={{ width: "73%" }} />
              </div>
              <div className="space-y-1.5">
                {[
                  { ok: true,  text: lang === "ru" ? "Стоп-лосс всегда" : "Stop-loss always" },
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

            {/* Class A+ badge card (top right) */}
            <div
              className={`dt-float-b absolute top-0 right-0 w-[200px] rounded-2xl border backdrop-blur-xl p-4 shadow-2xl ${dark ? "bg-[#0f0f17]/90 border-white/10" : "bg-white/95 border-gray-200"}`}
              style={{ boxShadow: dark ? "0 20px 50px -15px rgba(34,197,94,0.3)" : "0 15px 40px -10px rgba(34,197,94,0.2)" }}
            >
              <div className="flex items-center gap-2 mb-2">
                <span className="w-8 h-8 rounded-lg flex items-center justify-center text-xs font-bold text-white bg-green-500">A+</span>
                <div>
                  <p className="text-xs font-semibold">{lang === "ru" ? "Класс" : "Class"} A+</p>
                  <p className={`text-[10px] ${dimText}`}>{lang === "ru" ? "лучший сетап" : "top setup"}</p>
                </div>
              </div>
              <div className="flex items-baseline gap-1">
                <span className="text-2xl font-bold text-green-400">87%</span>
                <span className={`text-[10px] ${dimText}`}>winrate</span>
              </div>
            </div>

            {/* Mini dashboard preview card (right middle) */}
            <div
              className={`dt-float-c absolute top-[210px] right-0 w-[340px] rounded-2xl border backdrop-blur-xl p-3.5 shadow-2xl ${dark ? "bg-[#0f0f17]/95 border-white/10" : "bg-white/95 border-gray-200"}`}
              style={{ boxShadow: dark ? "0 25px 60px -15px rgba(59,130,246,0.3)" : "0 15px 40px -10px rgba(59,130,246,0.15)" }}
            >
              {/* Dashboard header (mimics real /dashboard page) */}
              <div className="flex items-center justify-between mb-3">
                <div>
                  <p className={`text-sm font-bold leading-tight ${dark ? "text-white" : "text-gray-900"}`}>
                    {lang === "ru" ? "Обзор" : "Overview"}
                  </p>
                  <p className={`text-[9px] ${dimText}`}>
                    {lang === "ru" ? "Общая статистика" : "Overall statistics"}
                  </p>
                </div>
                <span className={`text-[9px] font-mono px-1.5 py-0.5 rounded ${dark ? "bg-white/5 text-gray-400" : "bg-gray-100 text-gray-600"}`}>demo</span>
              </div>

              {/* 4 stat tiles row — like real /dashboard */}
              <div className="grid grid-cols-4 gap-1.5 mb-2">
                <div className={`rounded-md border p-1.5 ${dark ? "border-white/5 bg-white/[0.02]" : "border-gray-200 bg-gray-50"}`}>
                  <p className={`text-[8px] uppercase tracking-wider ${dimText} truncate`}>
                    {lang === "ru" ? "Прибыль" : "Profit"}
                  </p>
                  <p className="text-[11px] font-bold text-green-400 leading-none mt-0.5">+$14,271</p>
                  <p className={`text-[8px] ${dimText} mt-0.5`}>51 {lang === "ru" ? "сдел" : "tr"}</p>
                </div>
                <div className={`rounded-md border p-1.5 ${dark ? "border-white/5 bg-white/[0.02]" : "border-gray-200 bg-gray-50"}`}>
                  <p className={`text-[8px] uppercase tracking-wider ${dimText} truncate`}>
                    {lang === "ru" ? "Винрейт" : "Winrate"}
                  </p>
                  <p className={`text-[11px] font-bold leading-none mt-0.5 ${dark ? "text-white" : "text-gray-900"}`}>64.71%</p>
                  <div className={`h-0.5 rounded-full mt-1 ${dark ? "bg-white/5" : "bg-gray-200"}`}>
                    <div className="h-0.5 rounded-full bg-green-500" style={{ width: "64.71%" }} />
                  </div>
                </div>
                <div className={`rounded-md border p-1.5 ${dark ? "border-white/5 bg-white/[0.02]" : "border-gray-200 bg-gray-50"}`}>
                  <p className={`text-[8px] uppercase tracking-wider ${dimText} truncate`}>
                    {lang === "ru" ? "П-фактор" : "P-factor"}
                  </p>
                  <p className={`text-[11px] font-bold leading-none mt-0.5 ${dark ? "text-white" : "text-gray-900"}`}>2.91</p>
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

            {/* AI insight card (bottom left of right column) */}
            <div
              className={`dt-float-d absolute bottom-0 left-8 w-[280px] rounded-2xl border backdrop-blur-xl p-4 shadow-2xl ${dark ? "bg-gradient-to-br from-violet-500/[0.12] to-violet-500/[0.04] border-violet-400/25" : "bg-gradient-to-br from-violet-50 to-white border-violet-200"}`}
              style={{ boxShadow: dark ? "0 20px 50px -15px rgba(139,92,246,0.35)" : "0 15px 40px -10px rgba(139,92,246,0.2)" }}
            >
              <div className="flex items-center gap-2 mb-2">
                <Sparkles size={14} className="text-violet-400" />
                <span className={`text-[10px] uppercase tracking-wider font-semibold ${dark ? "text-violet-300/80" : "text-violet-600/80"}`}>
                  {lang === "ru" ? "AI-инсайт" : "AI insight"}
                </span>
              </div>
              <p className={`text-xs leading-relaxed ${dark ? "text-gray-200" : "text-gray-800"}`}>
                {lang === "ru" ? (
                  <>После двух убытков подряд ваша 3-я сделка закрывается в минус <span className="font-semibold text-red-400">в 80% случаев</span>. Пропустите её — и за месяц сохраните <span className="font-semibold text-green-400">+$3,700</span>.</>
                ) : (
                  <>After two losses in a row, your 3rd trade closes in the red <span className="font-semibold text-red-400">80% of the time</span>. Skip it — and you save <span className="font-semibold text-green-400">+$3,700</span> a month.</>
                )}
              </p>
            </div>
          </div>
        </div>

        {/* ── Before / After proof ─────────────────────────────────────── */}
        <div className="max-w-6xl mx-auto mt-16 grid md:grid-cols-[1fr_auto_1fr] gap-6 md:gap-4 items-stretch">
          {/* Before: raw broker rows */}
          <div className={`rounded-2xl border p-5 ${dark ? "bg-white/[0.02] border-white/5" : "bg-[#e6e6ea] border-gray-300/50"}`}>
            <p className={`text-[10px] font-semibold uppercase tracking-[1.5px] mb-4 ${dimText}`}>
              {lang === "ru" ? "В брокере: просто цифры" : "In your broker: just numbers"}
            </p>
            <div className={`rounded-lg border ${dark ? "border-white/5 bg-black/30" : "border-gray-300/70 bg-white/60"} overflow-hidden font-mono text-[10px] leading-[1.8]`}>
              <div className={`grid grid-cols-[1fr_1fr_0.7fr_1fr_1fr] gap-2 px-3 py-1.5 border-b ${dark ? "border-white/5 text-gray-500" : "border-gray-300/70 text-gray-500"} font-semibold uppercase tracking-wider text-[9px]`}>
                <span>Ticket</span><span>Symbol</span><span>Vol</span><span>P&L</span><span>Comm</span>
              </div>
              {[
                ["8234521", "EURUSD",  "0.5",  "+42.10",  "-2.50"],
                ["8234530", "GBPJPY",  "0.3",  "-28.40",  "-1.80"],
                ["8234541", "XAUUSD",  "0.1",  "+113.50", "-3.20"],
                ["8234558", "BTCUSDT", "0.02", "-204.30", "-4.10"],
                ["8234562", "EURUSD",  "0.5",  "-18.70",  "-2.50"],
                ["8234571", "US30",    "0.2",  "+67.00",  "-1.90"],
                ["8234580", "NAS100",  "0.2",  "+142.80", "-1.90"],
                ["8234595", "XAUUSD",  "0.1",  "-51.20",  "-3.20"],
                ["8234601", "EURUSD",  "0.5",  "+8.40",   "-2.50"],
                ["8234614", "GBPJPY",  "0.3",  "+89.60",  "-1.80"],
                ["8234622", "BTCUSDT", "0.02", "+310.00", "-4.10"],
                ["8234635", "US30",    "0.2",  "-34.50",  "-1.90"],
                ["8234648", "EURUSD",  "0.5",  "-62.10",  "-2.50"],
                ["8234659", "NAS100",  "0.2",  "+55.30",  "-1.90"],
                ["8234672", "XAUUSD",  "0.1",  "+27.80",  "-3.20"],
              ].map((row, i) => (
                <div
                  key={i}
                  className={`grid grid-cols-[1fr_1fr_0.7fr_1fr_1fr] gap-2 px-3 ${i % 2 === 0 ? "" : dark ? "bg-white/[0.015]" : "bg-black/[0.02]"} ${dark ? "text-gray-500" : "text-gray-500"}`}
                >
                  <span>{row[0]}</span>
                  <span>{row[1]}</span>
                  <span>{row[2]}</span>
                  <span>{row[3]}</span>
                  <span>{row[4]}</span>
                </div>
              ))}
            </div>
            <p className={`text-xs ${dimText} mt-4 italic`}>
              {lang === "ru" ? "15 сделок. Что из этого работает?" : "15 trades. Which of these actually work?"}
            </p>
          </div>

          {/* Arrow (desktop) / caret (mobile) */}
          <div className="hidden md:flex items-center justify-center px-2">
            <ChevronRight size={32} className={dark ? "text-blue-400/60" : "text-blue-500/50"} />
          </div>

          {/* After: Classes breakdown */}
          <div className={`rounded-2xl border p-5 ${dark ? "bg-gradient-to-br from-blue-500/[0.04] to-violet-500/[0.02] border-blue-500/20" : "bg-white border-gray-200 shadow-sm"}`}>
            <p className={`text-[10px] font-semibold uppercase tracking-[1.5px] mb-4 ${dark ? "text-blue-400/70" : "text-blue-600/70"}`}>
              {lang === "ru" ? "В DnevnikTrade: видно, что работает" : "In DnevnikTrade: you see what works"}
            </p>
            <p className={`text-sm font-semibold mb-5 ${dark ? "text-gray-200" : "text-gray-800"}`}>
              {lang === "ru" ? "Winrate по классам сетапов" : "Win rate by setup class"}
            </p>
            <div className="space-y-4">
              {[
                { cls: "A+", wr: "87%", color: "#22c55e", w: "87%", note: lang === "ru" ? "торгуем чаще" : "trade more" },
                { cls: "A",  wr: "71%", color: "#3b82f6", w: "71%", note: "" },
                { cls: "B",  wr: "45%", color: "#eab308", w: "45%", note: "" },
                { cls: "C",  wr: "22%", color: "#ef4444", w: "22%", note: lang === "ru" ? "убираем" : "cut out" },
              ].map((r) => (
                <div key={r.cls} className="flex items-center gap-3">
                  <span className="w-9 h-9 rounded-lg flex items-center justify-center text-xs font-bold text-white shrink-0" style={{ background: r.color }}>{r.cls}</span>
                  <div className="flex-1">
                    <div className={`h-2.5 rounded-full ${dark ? "bg-white/5" : "bg-gray-200"}`}>
                      <div className="h-2.5 rounded-full transition-all" style={{ width: r.w, background: r.color }} />
                    </div>
                  </div>
                  <span className="text-sm font-semibold w-12 text-right tabular-nums">{r.wr}</span>
                  <span className={`text-[10px] w-20 text-right ${dimText} hidden sm:inline`}>{r.note}</span>
                </div>
              ))}
            </div>
            <div className={`mt-5 pt-4 border-t ${dark ? "border-white/5" : "border-gray-200"}`}>
              <p className={`text-base font-bold mb-2 ${dark ? "text-white" : "text-gray-900"}`}>
                {t("landing.story1Title")}
              </p>
              <p className={`text-xs leading-relaxed ${dark ? "text-gray-400" : "text-gray-600"}`}>
                {t("landing.story1Text")}
              </p>
            </div>
          </div>
        </div>
      </section>

      {/* ── Platforms logo strip ──────────────────────────────────────────── */}
      <section className={`border-y ${borderColor} py-8 px-6`}>
        <div className="max-w-5xl mx-auto flex flex-wrap items-center justify-center gap-x-10 gap-y-4">
          <p className={`text-xs uppercase tracking-[2px] ${dimText} w-full text-center md:w-auto md:border-r ${dark ? "md:border-white/10" : "md:border-gray-300"} md:pr-10`}>
            {lang === "ru" ? "Работает с" : "Works with"}
          </p>
          {["MT5", "cTrader", "Bybit", "Binance"].map((name) => (
            <span key={name} className={`text-xl md:text-2xl font-semibold ${dark ? "text-gray-400 hover:text-white" : "text-gray-500 hover:text-gray-900"} transition-colors`}>
              {name}
            </span>
          ))}
          <span className={`text-sm ${dimText}`}>
            {lang === "ru" ? "· и любой CSV/XLSX" : "· and any CSV/XLSX"}
          </span>
        </div>
      </section>


      {/* ── Story 1: Classification analytics ────────────────────────────── */}
      <section className="py-20 px-6">
        <div className="max-w-5xl mx-auto grid md:grid-cols-2 gap-12 items-center">
          <div>
            <h2 className="text-3xl font-bold mb-4">{t("landing.story1Title")}</h2>
            <p className={`${mutedText} leading-relaxed mb-6`}>{t("landing.story1Text")}</p>
          </div>
          <div className={`rounded-2xl border p-6 ${storyCard}`}>
            <div className="space-y-3">
              {[
                { cls: "A+", wr: "87%", color: "bg-green-500", w: "87%" },
                { cls: "A", wr: "71%", color: "bg-blue-500", w: "71%" },
                { cls: "B", wr: "45%", color: "bg-yellow-500", w: "45%" },
                { cls: "C", wr: "22%", color: "bg-red-500", w: "22%" },
              ].map((r) => (
                <div key={r.cls} className="flex items-center gap-3">
                  <span className={`w-8 h-8 rounded-lg flex items-center justify-center text-xs font-bold text-white ${r.color}`}>{r.cls}</span>
                  <div className="flex-1">
                    <div className={`h-2 rounded-full ${dark ? "bg-white/5" : "bg-gray-200"}`}>
                      <div className="h-2 rounded-full" style={{ width: r.w, background: r.color === "bg-green-500" ? "#22c55e" : r.color === "bg-blue-500" ? "#3b82f6" : r.color === "bg-yellow-500" ? "#eab308" : "#ef4444" }} />
                    </div>
                  </div>
                  <span className="text-sm font-medium w-12 text-right">{r.wr}</span>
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
        </div>
      </section>

      {/* ── Before / After ──────────────────────────────────────────────── */}
      <section className={`py-20 px-6 ${sectionBg}`}>
        <div className="max-w-5xl mx-auto">
          <h2 className="text-3xl md:text-4xl font-bold text-center mb-12">{t("landing.beforeAfterTitle")}</h2>
          <div className="grid md:grid-cols-2 gap-6">
            {/* Before */}
            <div className={`rounded-2xl border p-6 ${dark ? "bg-red-500/[0.02] border-red-500/10" : "bg-red-50/50 border-red-200/50"}`}>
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
            {/* After */}
            <div className={`rounded-2xl border p-6 ${dark ? "bg-green-500/[0.03] border-green-500/15" : "bg-green-50/50 border-green-200/50 shadow-sm"}`}>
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
          </div>
        </div>
      </section>

      {/* ── Story 2: Rules discipline ────────────────────────────────────── */}
      <section className="py-20 px-6">
        <div className="max-w-5xl mx-auto grid md:grid-cols-2 gap-12 items-center">
          <div className={`rounded-2xl border p-6 ${storyCard} order-2 md:order-1`}>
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
                <div className={`h-1.5 rounded-full ${dark ? "bg-white/5" : "bg-gray-200"}`}>
                  <div className="h-1.5 rounded-full bg-green-500" style={{ width: "68%" }} />
                </div>
              </div>
              <div className={`rounded-xl p-3 border ${dark ? "border-red-500/20 bg-red-500/5" : "border-red-300 bg-red-50"}`}>
                <div className="flex items-center gap-2 mb-1">
                  <X size={14} className="text-red-400" />
                  <span className="text-xs font-medium text-red-400">{t("landing.story2Broken")}</span>
                </div>
                <div className={`h-1.5 rounded-full ${dark ? "bg-white/5" : "bg-gray-200"}`}>
                  <div className="h-1.5 rounded-full bg-red-500" style={{ width: "25%" }} />
                </div>
              </div>
            </div>
          </div>
          <div className="order-1 md:order-2">
            <h2 className="text-3xl font-bold mb-4">{t("landing.story2Title")}</h2>
            <p className={`${mutedText} leading-relaxed`}>{t("landing.story2Text")}</p>
          </div>
        </div>
      </section>

      {/* ── Story 3: Journal + emotions ──────────────────────────────────── */}
      <section className={`py-20 px-6 ${sectionBg}`}>
        <div className="max-w-5xl mx-auto grid md:grid-cols-2 gap-12 items-center">
          <div>
            <h2 className="text-3xl font-bold mb-4">{t("landing.story3Title")}</h2>
            <p className={`${mutedText} leading-relaxed mb-6`}>{t("landing.story3Text")}</p>
            <p className={`text-xs ${dimText} italic`}>{t("landing.story3Lesson")}</p>
          </div>
          <div className={`rounded-2xl border p-6 ${storyCard}`}>
            <div className="space-y-4">
              <div className="flex items-center gap-3">
                <span className="text-2xl">&#128578;</span>
                <div className="flex-1">
                  <p className="text-sm font-medium text-green-400">{t("landing.story3Calm")}</p>
                  <div className={`h-2 rounded-full mt-1 ${dark ? "bg-white/5" : "bg-gray-200"}`}>
                    <div className="h-2 rounded-full bg-green-500" style={{ width: "72%" }} />
                  </div>
                </div>
              </div>
              <div className="flex items-center gap-3">
                <span className="text-2xl">&#128544;</span>
                <div className="flex-1">
                  <p className="text-sm font-medium text-red-400">{t("landing.story3Frustrated")}</p>
                  <div className={`h-2 rounded-full mt-1 ${dark ? "bg-white/5" : "bg-gray-200"}`}>
                    <div className="h-2 rounded-full bg-red-500" style={{ width: "35%" }} />
                  </div>
                </div>
              </div>
            </div>
            <div className={`mt-5 pt-4 border-t ${dark ? "border-white/5" : "border-gray-200"}`}>
              <div className="flex gap-1 justify-center">
                {["&#128578;","&#128578;","&#128528;","&#128578;","&#128544;","&#128578;","&#128578;","&#128528;","&#128578;","&#128578;","&#128544;","&#128578;","&#128578;","&#128578;"].map((e, i) => (
                  <span key={i} className="text-xs" dangerouslySetInnerHTML={{ __html: e }} />
                ))}
              </div>
              <p className={`text-[10px] ${dimText} text-center mt-1`}>14 {lang === "ru" ? "дней" : "days"}</p>
            </div>
          </div>
        </div>
      </section>

      {/* ── AI Feature Section ──────────────────────────────────────────── */}
      <section className="py-20 px-6">
        <div className="max-w-5xl mx-auto grid md:grid-cols-2 gap-12 items-center">
          <div>
            <h2 className="text-3xl font-bold mb-4">{t("landing.aiTitle")}</h2>
            <p className={`${mutedText} leading-relaxed mb-6`}>{t("landing.aiSub")}</p>
            <div className="space-y-4 mb-6">
              {[t("landing.aiBenefit1"), t("landing.aiBenefit2"), t("landing.aiBenefit3")].map((b, i) => (
                <div key={i} className="flex gap-3">
                  <Sparkles size={16} className="text-violet-400 shrink-0 mt-1" />
                  <p className={`text-sm ${featureText} leading-relaxed`}>{b}</p>
                </div>
              ))}
            </div>
            <p className={`text-xs ${dimText}`}>{t("landing.aiNote")}</p>
          </div>
          <div className="space-y-3">
            <div className={`flex gap-3 p-4 rounded-xl border ${dark ? "bg-violet-500/5 border-violet-500/10" : "bg-violet-50 border-violet-200"}`}>
              <Sparkles size={16} className="text-violet-400 shrink-0 mt-0.5" />
              <p className="text-sm leading-relaxed">{t("landing.aiInsight1")}</p>
            </div>
            <div className={`flex gap-3 p-4 rounded-xl border ${dark ? "bg-violet-500/5 border-violet-500/10" : "bg-violet-50 border-violet-200"}`}>
              <Sparkles size={16} className="text-violet-400 shrink-0 mt-0.5" />
              <p className="text-sm leading-relaxed">{t("landing.aiInsight2")}</p>
            </div>
            <div className={`flex gap-3 p-4 rounded-xl border blur-[4px] opacity-40 ${dark ? "bg-violet-500/5 border-violet-500/10" : "bg-violet-50 border-violet-200"}`}>
              <Sparkles size={16} className="text-violet-400 shrink-0 mt-0.5" />
              <p className="text-sm leading-relaxed">{t("landing.aiInsight3")}</p>
            </div>
          </div>
        </div>
      </section>

      {/* ── Demo CTA ─────────────────────────────────────────────────────── */}
      <section className={`py-16 px-6 ${sectionBg}`}>
        <div id="features" className="-mt-32 pt-32" />
        <div className="max-w-3xl mx-auto text-center">
          <h2 className="text-2xl font-bold mb-2">{t("landing.demoCta")}</h2>
          <p className={`${mutedText} mb-6`}>{t("landing.demoCtaSub")}</p>
          <button
            onClick={demoLogin}
            className="inline-flex items-center gap-2 px-8 py-3.5 bg-gradient-to-r from-blue-600 to-violet-600 hover:from-blue-700 hover:to-violet-700 rounded-xl text-base font-semibold text-white transition-colors"
          >
            {t("landing.demoCtaBtn")}
          </button>
        </div>
      </section>

      {/* ── Features grid (4 primary + 4 compact) ─────────────────────────── */}
      <section className="py-20 px-6">
        <div className="max-w-6xl mx-auto">
          <div className="text-center mb-16">
            <h2 className="text-3xl md:text-4xl font-bold mb-4">{t("landing.featuresTitle")}</h2>
            <p className={`${mutedText} max-w-xl mx-auto`}>{t("landing.featuresSub")}</p>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 sm:gap-6 mb-8">
            {PRIMARY_FEATURES.map((f) => (
              <div key={f.title} className={`p-6 rounded-2xl border ${cardBg} transition-colors`}>
                <div className={`w-10 h-10 rounded-xl ${cardIcon} flex items-center justify-center mb-4`}>
                  <f.icon size={20} className="text-blue-400" />
                </div>
                <h3 className="font-semibold mb-2">{f.title}</h3>
                <p className={`text-sm ${mutedText} leading-relaxed`}>{f.desc}</p>
              </div>
            ))}
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 sm:gap-4">
            {SECONDARY_FEATURES.map((f) => (
              <div key={f.title} className={`flex items-center gap-3 px-4 py-3 rounded-xl border ${cardBg} transition-colors`}>
                <f.icon size={16} className="text-blue-400 shrink-0" />
                <span className={`text-sm ${mutedText}`}>{f.title}</span>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── Pricing ────────────────────────────────────────────────────────── */}
      <section id="pricing" className="py-20 px-6">
        <div className="max-w-5xl mx-auto">
          <div className="text-center mb-16">
            <h2 className="text-3xl md:text-4xl font-bold mb-4">{t("landing.pricingTitle")}</h2>
            <p className={mutedText}>{t("landing.pricingSub")}</p>
          </div>
          <div className="grid md:grid-cols-2 gap-6 max-w-3xl mx-auto">
            {/* Free */}
            <div className={`rounded-2xl p-5 sm:p-8 border ${dark ? "bg-white/[0.02] border-white/5" : "bg-white border-gray-200 shadow-sm"}`}>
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
                {[1,2,3,4,5,6].map((i) => (
                  <li key={i} className="flex items-start gap-3 text-sm">
                    <Check size={16} className="text-blue-400 mt-0.5 shrink-0" />
                    <span className={featureText}>{t(`landing.pricingFeatFree${i}`)}</span>
                  </li>
                ))}
              </ul>
            </div>

            {/* Premium */}
            <div className="rounded-2xl p-5 sm:p-8 border bg-gradient-to-b from-blue-500/10 to-violet-500/5 border-blue-500/30 relative">
              <div className="absolute -top-3 left-1/2 -translate-x-1/2 px-3 py-1 bg-blue-600 rounded-full text-xs font-medium text-white">
                {t("landing.mostPopular")}
              </div>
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

              <div className="flex items-baseline gap-1 mb-1">
                <span className="text-4xl font-bold">{premiumPrice}</span>
                <span className={`${dimText} text-sm`}>{premiumPeriod}</span>
              </div>
              {premiumSub && <p className="text-xs text-green-400 mb-5">{premiumSub}</p>}
              {!premiumSub && <div className="mb-5" />}

              <Link href="/register" className="block w-full py-3 rounded-xl text-center text-sm font-semibold transition-colors mb-8 bg-blue-600 hover:bg-blue-700 text-white">
                {t("landing.ctaSubscribe")}
              </Link>
              <ul className="space-y-3">
                {[1,2,3,4,5,6,7].map((i) => (
                  <li key={i} className="flex items-start gap-3 text-sm">
                    <Check size={16} className="text-blue-400 mt-0.5 shrink-0" />
                    <span className={featureText}>{t(`landing.pricingFeatPro${i}`)}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
          <p className={`text-xs ${dimText} text-center mt-6`}>{t("landing.paymentNote")}</p>
        </div>
      </section>

      {/* ── FAQ ─────────────────────────────────────────────────────────────── */}
      <section id="faq" className={`py-20 px-6 ${sectionBg}`}>
        <div className="max-w-2xl mx-auto">
          <h2 className="text-3xl md:text-4xl font-bold text-center mb-12">{t("landing.faqTitle")}</h2>
          <div className="space-y-3">
            {FAQ.map((f, i) => (
              <div key={i} className={`border ${faqBorder} rounded-xl overflow-hidden`}>
                <button
                  onClick={() => setOpenFaq(openFaq === i ? null : i)}
                  className={`w-full px-6 py-4 flex items-center justify-between text-left ${faqHover} transition-colors`}
                >
                  <span className="font-medium text-sm">{f.q}</span>
                  <ChevronRight size={16} className={`${dimText} transition-transform ${openFaq === i ? "rotate-90" : ""}`} />
                </button>
                {openFaq === i && (
                  <div className={`px-6 pb-4 text-sm ${mutedText} leading-relaxed`}>{f.a}</div>
                )}
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── Final CTA ──────────────────────────────────────────────────────── */}
      <section className={`py-20 px-6 ${sectionBg}`}>
        <div className="max-w-3xl mx-auto text-center">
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
        </div>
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
          </div>
          <p className={`text-xs ${dimText}`}>{t("landing.footerSecurity")}</p>
        </div>
        <div className={`max-w-6xl mx-auto mt-6 pt-6 border-t ${borderColor} text-center text-sm ${dimText}`}>
          Вопросы и предложения: <a href="mailto:info@dnevnik.trade" className={`${dark ? "hover:text-gray-300" : "hover:text-gray-700"} transition-colors`}>info@dnevnik.trade</a> · Telegram: <a href="https://t.me/dt_journal" target="_blank" rel="noopener noreferrer" className={`${dark ? "hover:text-gray-300" : "hover:text-gray-700"} transition-colors`}>@dt_journal</a>
        </div>
      </footer>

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
  );
}
