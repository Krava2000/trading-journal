"use client";
import { useState } from "react";
import Link from "next/link";
import { BarChart3, Shield, Zap, Globe, TrendingUp, Calendar, BookOpen, Target, ChevronRight, Check, Menu, X } from "lucide-react";

const NAV = [
  { href: "#features", label: "Features" },
  { href: "#pricing", label: "Pricing" },
  { href: "#faq", label: "FAQ" },
];

const FEATURES = [
  { icon: TrendingUp, title: "Auto-Sync MT5", desc: "Connect your MetaTrader 5 accounts — trades sync automatically in real time." },
  { icon: BarChart3, title: "Deep Analytics", desc: "Equity curve, win rate, profit factor, P&L heatmap, Monte Carlo simulation, and more." },
  { icon: Calendar, title: "Trade Calendar", desc: "Visual calendar with daily P&L, weekly stats, and click-to-view trades." },
  { icon: BookOpen, title: "Trading Journal", desc: "Rich text notes with screenshots, mood tracking, and side-by-side day comparison." },
  { icon: Shield, title: "Rule Checklist", desc: "Define your trading rules. Mark compliance per trade. Track discipline stats." },
  { icon: Target, title: "Goals & Progress", desc: "Set monthly or weekly targets — profit, win rate, trade count. Track progress visually." },
  { icon: Zap, title: "Position Calculator", desc: "Risk-based lot sizing. Enter risk %, SL — get exact position size instantly." },
  { icon: Globe, title: "Multi-Language", desc: "Full English and Russian interface. Switch with one click." },
];

const PRICING = [
  {
    name: "Free",
    price: "$0",
    period: "forever",
    desc: "Get started with the essentials",
    features: ["1 MT5 account", "Basic analytics", "Trade calendar", "Journal", "Position calculator"],
    cta: "Get Started",
    highlighted: false,
  },
  {
    name: "Gold",
    price: "$19",
    period: "/month",
    desc: "For active traders who want more",
    features: ["3 MT5 accounts", "Full analytics & heatmap", "Monte Carlo simulation", "Export & import", "Rule checklist", "Goals tracking"],
    cta: "Start Free Trial",
    highlighted: true,
  },
  {
    name: "Max",
    price: "$39",
    period: "/month",
    desc: "Everything, no limits",
    features: ["Unlimited accounts", "Everything in Gold", "Priority support", "API access", "Early access to new features", "Custom integrations"],
    cta: "Start Free Trial",
    highlighted: false,
  },
];

const FAQ = [
  { q: "Is my trading data secure?", a: "Yes. All data is encrypted, passwords stored with bcrypt, and connections secured with httpOnly cookies. We never share your data." },
  { q: "Does it work with Bybit?", a: "Yes — both Bybit Exchange (crypto) and any broker running MetaTrader 5." },
  { q: "Can I export my data?", a: "Absolutely. Full backup export as ZIP — all trades, journal entries, images, and settings. Import on any device." },
  { q: "What if I cancel?", a: "Your data stays. You can export everything anytime. Downgrading to Free keeps your history." },
  { q: "Is there a mobile app?", a: "The web app works great on mobile browsers. PWA support is coming soon." },
];

export default function LandingPage() {
  const [mobileMenu, setMobileMenu] = useState(false);
  const [openFaq, setOpenFaq] = useState<number | null>(null);

  const demoLogin = async () => {
    try {
      const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"}/auth/demo`, {
        method: "POST",
        credentials: "include",
      });
      if (res.ok) {
        window.location.href = "/dashboard";
      }
    } catch { /* ignore */ }
  };

  return (
    <div className="min-h-screen bg-[#0a0a0f] text-gray-100">
      {/* ── Nav ─────────────────────────────────────────────────────────────── */}
      <nav className="fixed top-0 w-full z-50 bg-[#0a0a0f]/80 backdrop-blur-xl border-b border-white/5">
        <div className="max-w-6xl mx-auto px-6 h-16 flex items-center justify-between">
          <Link href="/" className="flex items-center gap-2 font-bold text-lg">
            <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-blue-500 to-violet-600 flex items-center justify-center text-white text-sm font-bold">T</div>
            TradeLens
          </Link>
          <div className="hidden md:flex items-center gap-8">
            {NAV.map((n) => (
              <a key={n.href} href={n.href} className="text-sm text-gray-400 hover:text-white transition-colors">{n.label}</a>
            ))}
            <button onClick={demoLogin} className="text-sm text-gray-400 hover:text-white transition-colors">Demo</button>
            <Link href="/login" className="text-sm text-gray-400 hover:text-white transition-colors">Log in</Link>
            <Link href="/register" className="px-4 py-2 bg-blue-600 hover:bg-blue-700 rounded-lg text-sm font-medium transition-colors">
              Get Started Free
            </Link>
          </div>
          <button className="md:hidden" onClick={() => setMobileMenu(!mobileMenu)}>
            {mobileMenu ? <X size={24} /> : <Menu size={24} />}
          </button>
        </div>
        {mobileMenu && (
          <div className="md:hidden px-6 pb-4 space-y-3">
            {NAV.map((n) => (
              <a key={n.href} href={n.href} onClick={() => setMobileMenu(false)} className="block text-sm text-gray-400">{n.label}</a>
            ))}
            <button onClick={() => { setMobileMenu(false); demoLogin(); }} className="block text-sm text-gray-400 text-left">Demo</button>
            <Link href="/login" className="block text-sm text-gray-400">Log in</Link>
            <Link href="/register" className="block px-4 py-2 bg-blue-600 rounded-lg text-sm font-medium text-center">Get Started Free</Link>
          </div>
        )}
      </nav>

      {/* ── Hero ────────────────────────────────────────────────────────────── */}
      <section className="pt-32 pb-20 px-6">
        <div className="max-w-4xl mx-auto text-center">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-blue-500/10 border border-blue-500/20 text-blue-400 text-xs font-medium mb-8">
            <Zap size={12} /> Built for MT5 traders
          </div>
          <h1 className="text-4xl md:text-6xl font-bold leading-tight mb-6">
            Your trades deserve
            <br />
            <span className="bg-gradient-to-r from-blue-400 via-violet-400 to-purple-400 bg-clip-text text-transparent">
              better analysis
            </span>
          </h1>
          <p className="text-lg md:text-xl text-gray-400 max-w-2xl mx-auto mb-10">
            Auto-sync your MetaTrader 5 trades. Get deep analytics, visual journals, and insights that help you become a consistently profitable trader.
          </p>
          <div className="flex flex-col sm:flex-row items-center justify-center gap-4">
            <Link href="/register" className="px-8 py-3 bg-blue-600 hover:bg-blue-700 rounded-xl text-base font-semibold transition-colors flex items-center gap-2">
              Start Free <ChevronRight size={18} />
            </Link>
            <button
              onClick={demoLogin}
              className="px-8 py-3 border border-white/10 hover:border-white/20 rounded-xl text-base text-gray-300 transition-colors"
            >
              Try Demo
            </button>
          </div>
          <p className="text-xs text-gray-500 mt-4">No credit card required · Free plan available forever</p>
        </div>
      </section>

      {/* ── Stats bar ──────────────────────────────────────────────────────── */}
      <section className="border-y border-white/5 py-12 px-6">
        <div className="max-w-4xl mx-auto grid grid-cols-2 md:grid-cols-4 gap-8 text-center">
          {[
            { value: "10K+", label: "Trades analyzed" },
            { value: "50+", label: "Analytics metrics" },
            { value: "2 sec", label: "MT5 sync time" },
            { value: "100%", label: "Free to start" },
          ].map((s) => (
            <div key={s.label}>
              <p className="text-2xl md:text-3xl font-bold text-white">{s.value}</p>
              <p className="text-sm text-gray-500 mt-1">{s.label}</p>
            </div>
          ))}
        </div>
      </section>

      {/* ── Features ───────────────────────────────────────────────────────── */}
      <section id="features" className="py-20 px-6">
        <div className="max-w-6xl mx-auto">
          <div className="text-center mb-16">
            <h2 className="text-3xl md:text-4xl font-bold mb-4">Everything you need to improve</h2>
            <p className="text-gray-400 max-w-xl mx-auto">Stop guessing. Start tracking every aspect of your trading with tools built specifically for MT5 traders.</p>
          </div>
          <div className="grid md:grid-cols-2 lg:grid-cols-4 gap-6">
            {FEATURES.map((f) => (
              <div key={f.title} className="p-6 rounded-2xl bg-white/[0.02] border border-white/5 hover:border-white/10 transition-colors">
                <div className="w-10 h-10 rounded-xl bg-blue-500/10 flex items-center justify-center mb-4">
                  <f.icon size={20} className="text-blue-400" />
                </div>
                <h3 className="font-semibold mb-2">{f.title}</h3>
                <p className="text-sm text-gray-400 leading-relaxed">{f.desc}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── Pricing ────────────────────────────────────────────────────────── */}
      <section id="pricing" className="py-20 px-6 bg-white/[0.01]">
        <div className="max-w-5xl mx-auto">
          <div className="text-center mb-16">
            <h2 className="text-3xl md:text-4xl font-bold mb-4">Simple, transparent pricing</h2>
            <p className="text-gray-400">Start free. Upgrade when you need more.</p>
          </div>
          <div className="grid md:grid-cols-3 gap-6">
            {PRICING.map((p) => (
              <div
                key={p.name}
                className={`rounded-2xl p-8 border ${
                  p.highlighted
                    ? "bg-gradient-to-b from-blue-500/10 to-violet-500/5 border-blue-500/30 relative"
                    : "bg-white/[0.02] border-white/5"
                }`}
              >
                {p.highlighted && (
                  <div className="absolute -top-3 left-1/2 -translate-x-1/2 px-3 py-1 bg-blue-600 rounded-full text-xs font-medium">
                    Most Popular
                  </div>
                )}
                <h3 className="text-lg font-semibold mb-1">{p.name}</h3>
                <p className="text-sm text-gray-400 mb-4">{p.desc}</p>
                <div className="flex items-baseline gap-1 mb-6">
                  <span className="text-4xl font-bold">{p.price}</span>
                  <span className="text-gray-500 text-sm">{p.period}</span>
                </div>
                <Link
                  href="/register"
                  className={`block w-full py-3 rounded-xl text-center text-sm font-semibold transition-colors mb-8 ${
                    p.highlighted
                      ? "bg-blue-600 hover:bg-blue-700 text-white"
                      : "bg-white/5 hover:bg-white/10 text-gray-300"
                  }`}
                >
                  {p.cta}
                </Link>
                <ul className="space-y-3">
                  {p.features.map((f) => (
                    <li key={f} className="flex items-start gap-3 text-sm">
                      <Check size={16} className="text-blue-400 mt-0.5 shrink-0" />
                      <span className="text-gray-300">{f}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── FAQ ─────────────────────────────────────────────────────────────── */}
      <section id="faq" className="py-20 px-6">
        <div className="max-w-2xl mx-auto">
          <h2 className="text-3xl md:text-4xl font-bold text-center mb-12">Frequently asked questions</h2>
          <div className="space-y-3">
            {FAQ.map((f, i) => (
              <div key={i} className="border border-white/5 rounded-xl overflow-hidden">
                <button
                  onClick={() => setOpenFaq(openFaq === i ? null : i)}
                  className="w-full px-6 py-4 flex items-center justify-between text-left hover:bg-white/[0.02] transition-colors"
                >
                  <span className="font-medium text-sm">{f.q}</span>
                  <ChevronRight size={16} className={`text-gray-500 transition-transform ${openFaq === i ? "rotate-90" : ""}`} />
                </button>
                {openFaq === i && (
                  <div className="px-6 pb-4 text-sm text-gray-400 leading-relaxed">{f.a}</div>
                )}
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── CTA ─────────────────────────────────────────────────────────────── */}
      <section className="py-20 px-6">
        <div className="max-w-3xl mx-auto text-center">
          <h2 className="text-3xl md:text-4xl font-bold mb-4">Ready to level up your trading?</h2>
          <p className="text-gray-400 mb-8">Join traders who track, analyze, and improve every single trade.</p>
          <Link href="/register" className="inline-flex items-center gap-2 px-8 py-3 bg-blue-600 hover:bg-blue-700 rounded-xl text-base font-semibold transition-colors">
            Get Started Free <ChevronRight size={18} />
          </Link>
        </div>
      </section>

      {/* ── Footer ──────────────────────────────────────────────────────────── */}
      <footer className="border-t border-white/5 py-12 px-6">
        <div className="max-w-6xl mx-auto flex flex-col md:flex-row items-center justify-between gap-4">
          <div className="flex items-center gap-2 text-sm text-gray-500">
            <div className="w-6 h-6 rounded-md bg-gradient-to-br from-blue-500 to-violet-600 flex items-center justify-center text-white text-[10px] font-bold">T</div>
            TradeLens · {new Date().getFullYear()}
          </div>
          <div className="flex items-center gap-6 text-sm text-gray-500">
            <Link href="/privacy" className="hover:text-gray-300 transition-colors">Privacy</Link>
            <Link href="/terms" className="hover:text-gray-300 transition-colors">Terms</Link>
            <a href="mailto:support@tradelens.app" className="hover:text-gray-300 transition-colors">Contact</a>
          </div>
        </div>
      </footer>
    </div>
  );
}
