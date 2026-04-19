"use client";

import { useState, useEffect } from "react";
import Link from "next/link";
import { Sun, Moon, Menu, X } from "lucide-react";
import { useT } from "@/lib/useT";
import Logo from "@/components/Logo";
import { useLangStore } from "@/store/lang";

export default function BlogLayout({ children }: { children: React.ReactNode }) {
  const [mobileMenu, setMobileMenu] = useState(false);
  const [dark, setDark] = useState(true);
  const t = useT();
  const { lang, setLang } = useLangStore();

  useEffect(() => {
    const root = document.documentElement;
    setDark(root.classList.contains("dark") || !root.classList.contains("light"));
  }, []);

  // Set lang attribute for SEO (Yandex weights this heavily)
  useEffect(() => {
    document.documentElement.lang = lang === "ru" ? "ru" : "en";
    return () => { document.documentElement.lang = "en"; };
  }, [lang]);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    document.documentElement.classList.toggle("light", !dark);
  }, [dark]);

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
          </div>
        </div>
        <div className={`max-w-6xl mx-auto mt-6 pt-6 border-t ${borderColor} text-center text-sm ${dimText}`}>
          Вопросы и предложения: <a href="mailto:info@dnevnik.trade" className={`${dark ? "hover:text-gray-300" : "hover:text-gray-700"} transition-colors`}>info@dnevnik.trade</a> · Telegram: <a href="https://t.me/dt_journal" target="_blank" rel="noopener noreferrer" className={`${dark ? "hover:text-gray-300" : "hover:text-gray-700"} transition-colors`}>@dt_journal</a>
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
  );
}
