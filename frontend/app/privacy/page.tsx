"use client";
import Link from "next/link";
import { useT } from "@/lib/useT";
import Logo from "@/components/Logo";

export default function PrivacyPage() {
  const t = useT();

  return (
    <div className="min-h-screen bg-background text-foreground">
      <nav className="border-b border-border py-4 px-6">
        <div className="max-w-3xl mx-auto flex items-center justify-between">
          <Link href="/" className="flex items-center gap-2 font-bold">
            <Logo size={28} />
            DnevnikTrade
          </Link>
          <Link href="/" className="text-sm text-muted-foreground hover:text-foreground">{t("privacy.back")}</Link>
        </div>
      </nav>

      <main className="max-w-3xl mx-auto px-6 py-16">
        <h1 className="text-3xl font-bold mb-2">{t("privacy.title")}</h1>
        <p className="text-sm text-muted-foreground mb-10">{t("privacy.lastUpdated")} April 17, 2026</p>

        <div className="space-y-8 text-sm text-muted-foreground leading-relaxed">
          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("privacy.s1title")}</h2>
            <p className="mb-3">{t("privacy.s1intro")}</p>
            <ul className="list-disc pl-6 space-y-2">
              <li>{t("privacy.s1account")}</li>
              <li>{t("privacy.s1trading")}</li>
              <li>{t("privacy.s1journal")}</li>
              <li>{t("privacy.s1credentials")}</li>
              <li>{t("privacy.s1usage")}</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("privacy.s2title")}</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>{t("privacy.s2p1")}</li>
              <li>{t("privacy.s2p2")}</li>
              <li>{t("privacy.s2p3")}</li>
              <li>{t("privacy.s2p3ai")}</li>
              <li>{t("privacy.s2p4")}</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("privacy.s3title")}</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>{t("privacy.s3p1")}</li>
              <li>{t("privacy.s3p2")}</li>
              <li>{t("privacy.s3p3")}</li>
              <li>{t("privacy.s3p4")}</li>
              <li>{t("privacy.s3p5")}</li>
              <li>{t("privacy.s3p6")}</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("privacy.s4title")}</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>{t("privacy.s4p1")}</li>
              <li>{t("privacy.s4p2")}</li>
              <li>{t("privacy.s4p3")}</li>
              <li>{t("privacy.s4p4")}</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("privacy.s5title")}</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>{t("privacy.s5google")}</li>
              <li>{t("privacy.s5mt5")}</li>
              <li>{t("privacy.s5exchanges")}</li>
              <li>{t("privacy.s5anthropic")} <a href="https://www.anthropic.com/privacy" target="_blank" rel="noopener noreferrer" className="text-blue-400 hover:underline">anthropic.com/privacy</a></li>
              <li>{t("privacy.s5stripe")}</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("privacy.s6title")}</h2>
            <p>{t("privacy.s6text")}</p>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("privacy.s7title")}</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>{t("privacy.s7access")}</li>
              <li>{t("privacy.s7export")}</li>
              <li>{t("privacy.s7deletion")}</li>
              <li>{t("privacy.s7correction")}</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("privacy.s8title")}</h2>
            <p>{t("privacy.s8text")}</p>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("privacy.s9title")}</h2>
            <p>{t("privacy.s9text")}</p>
          </section>
        </div>
      </main>
    </div>
  );
}
