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

      {/* ── Hero ────────────────────────────────────────────────────────────── */}
      <section className="pt-32 pb-20 px-6">
        <div className="max-w-4xl mx-auto text-center">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-blue-500/10 border border-blue-500/20 text-blue-400 text-xs font-medium mb-8">
            <Zap size={12} /> {t("landing.badge")}
          </div>
          <h1 className="text-4xl md:text-6xl font-bold leading-tight mb-6">
            {t("landing.heroTitle1")}
            <br />
            <span className="bg-gradient-to-r from-blue-400 via-violet-400 to-purple-400 bg-clip-text text-transparent">
              {t("landing.heroTitle2")}
            </span>
          </h1>
          <p className={`text-lg md:text-xl ${mutedText} max-w-2xl mx-auto mb-10`}>
            {t("landing.heroSub")}
          </p>
          <div className="flex flex-col sm:flex-row items-center justify-center gap-4">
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
          <p className={`text-xs ${dimText} mt-4`}>{t("landing.noCreditCard")}</p>
          <p className={`text-xs ${dimText} mt-1`}>{t("landing.madeByTrader")}</p>
        </div>
      </section>

      {/* ── Stats bar ──────────────────────────────────────────────────────── */}
      <section className={`border-y ${borderColor} py-12 px-6`}>
        <div className="max-w-4xl mx-auto grid grid-cols-1 sm:grid-cols-3 gap-6 sm:gap-8 text-center">
          <div>
            <p className="text-lg md:text-xl font-bold">{t("landing.statsPlatforms")}</p>
            <p className={`text-sm ${dimText} mt-1`}>{t("landing.statsPlatformsLabel")}<br />{t("landing.statsPlatformsList")}</p>
          </div>
          <div>
            <p className="text-2xl md:text-3xl font-bold">{t("landing.statsMetrics")}</p>
            <p className={`text-sm ${dimText} mt-1`}>{t("landing.statsMetricsLabel")}</p>
          </div>
          <div>
            <p className="text-2xl md:text-3xl font-bold">{t("landing.statsFree")}</p>
            <p className={`text-sm ${dimText} mt-1`}>{t("landing.statsFreeLabel")}</p>
          </div>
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
