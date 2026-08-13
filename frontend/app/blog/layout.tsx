"use client";

import { useState, useEffect, useSyncExternalStore } from "react";
import Link from "next/link";
import { Sun, Moon, Menu, X } from "lucide-react";
import { LazyMotion, MotionConfig, domAnimation } from "motion/react";
import { useT } from "@/lib/useT";
import Logo from "@/components/Logo";
import { useLangStore } from "@/store/lang";

// The root layout's inline <script> applies the dark/light class from
// localStorage before hydration, so the <html> class list is the source of
// truth for the blog theme. useSyncExternalStore reads it hydration-safely
// (server snapshot = dark) and re-renders via MutationObserver when the
// toggle below rewrites the classes.
const subscribeRootClass = (cb: () => void) => {
  const obs = new MutationObserver(cb);
  obs.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  return () => obs.disconnect();
};
const readRootDark = () => {
  const root = document.documentElement;
  return root.classList.contains("dark") || !root.classList.contains("light");
};
const serverDark = () => true;

export default function BlogLayout({ children }: { children: React.ReactNode }) {
  const [mobileMenu, setMobileMenu] = useState(false);
  const dark = useSyncExternalStore(subscribeRootClass, readRootDark, serverDark);
  const t = useT();
  const { lang, setLang } = useLangStore();

  const setDark = (v: boolean) => {
    document.documentElement.classList.toggle("dark", v);
    document.documentElement.classList.toggle("light", !v);
  };

  // Set lang attribute for SEO (Yandex weights this heavily)
  useEffect(() => {
    document.documentElement.lang = lang === "ru" ? "ru" : "en";
    return () => { document.documentElement.lang = "en"; };
  }, [lang]);

  const navBg = dark ? "bg-[#0a0a0f]/80" : "bg-[#e8e8ec]/80";
  const navBorder = dark ? "border-white/5" : "border-gray-300/50";
  const navLink = dark ? "text-gray-400 hover:text-white" : "text-gray-500 hover:text-gray-900";
  const mutedText = dark ? "text-gray-400" : "text-gray-600";
  const dimText = dark ? "text-gray-500" : "text-gray-500";
  const borderColor = dark ? "border-white/5" : "border-gray-300/50";
  const bg = dark ? "bg-[#0a0a0f] text-gray-100" : "bg-[#f0f0f3] text-gray-900";

  const demoLogin = async () => {
    try {
      const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api"}/auth/demo?lang=${lang}`, {
        method: "POST", credentials: "include",
      });
      if (res.ok) window.location.href = "/dashboard";
    } catch { /* ignore */ }
  };

  return (
    <LazyMotion features={domAnimation} strict>
    <MotionConfig reducedMotion="user">
    <div className={`min-h-screen flex flex-col ${bg}`}>
      {/* Nav */}
      <nav className={`fixed top-0 w-full z-50 ${navBg} backdrop-blur-xl border-b ${navBorder}`}>
        <div className="max-w-6xl mx-auto px-6 h-16 flex items-center justify-between">
          <Link href="/" className="flex items-center gap-2 font-bold text-lg">
            <Logo size={32} />
            DnevnikTrade
          </Link>
          <div className="hidden md:flex items-center gap-8">
            <Link href="/blog" className={`text-sm ${navLink} transition-colors`}>{t("landing.navBlog")}</Link>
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
            <Link href="/blog" onClick={() => setMobileMenu(false)} className={`block text-sm ${mutedText}`}>{t("landing.navBlog")}</Link>
            <button onClick={() => { setMobileMenu(false); demoLogin(); }} className={`block text-sm ${mutedText} text-left`}>{t("landing.demo")}</button>
            <Link href="/login" className={`block text-sm ${mutedText}`}>{t("landing.logIn")}</Link>
            <Link href="/register" className="block px-4 py-2 bg-blue-600 rounded-lg text-sm font-medium text-center text-white">{t("landing.getStartedFree")}</Link>
            <button onClick={() => { setLang(lang === "ru" ? "en" : "ru"); setMobileMenu(false); }} className={`block text-sm ${mutedText}`}>
              {lang === "ru" ? "English" : "Русский"}
            </button>
          </div>
        )}
      </nav>

      {/* Content */}
      <main className="pt-16 flex-1">{children}</main>

      {/* Footer */}
      <footer className={`border-t ${borderColor} py-12 px-6`}>
        <div className="max-w-6xl mx-auto flex flex-col md:flex-row items-center justify-between gap-6">
          <div className={`flex items-center gap-2 text-sm ${dimText}`}>
            <Logo size={24} />
            DnevnikTrade · {new Date().getFullYear()}
          </div>
          <div className={`flex items-center gap-6 text-sm ${dimText}`}>
            <Link href="/blog" className={`${dark ? "hover:text-gray-300" : "hover:text-gray-700"} transition-colors`}>{t("landing.navBlog")}</Link>
            <Link href="/privacy" className={`${dark ? "hover:text-gray-300" : "hover:text-gray-700"} transition-colors`}>{t("landing.footerPrivacy")}</Link>
            <Link href="/terms" className={`${dark ? "hover:text-gray-300" : "hover:text-gray-700"} transition-colors`}>{t("landing.footerTerms")}</Link>
            <a href="https://www.trustpilot.com/review/dnevnik.trade" target="_blank" rel="noopener" className={`${dark ? "hover:text-gray-300" : "hover:text-gray-700"} transition-colors`}>Trustpilot</a>
          </div>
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

      {/* Theme toggle */}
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
