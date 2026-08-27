"use client";
import Link from "next/link";
import { useT } from "@/lib/useT";
import Logo from "@/components/Logo";

export default function TermsPage() {
  const t = useT();

  return (
    <div className="min-h-screen bg-background text-foreground">
      <nav className="border-b border-border py-4 px-6">
        <div className="max-w-3xl mx-auto flex items-center justify-between">
          <Link href="/" className="flex items-center gap-2 font-bold">
            <Logo size={28} />
            DnevnikTrade
          </Link>
          <Link href="/" className="text-sm text-muted-foreground hover:text-foreground">{t("terms.back")}</Link>
        </div>
      </nav>

      <main className="max-w-3xl mx-auto px-4 py-10 sm:px-6 sm:py-16">
        <h1 className="text-3xl font-bold mb-2">{t("terms.title")}</h1>
        <p className="text-sm text-muted-foreground mb-10">{t("terms.lastUpdated")} April 17, 2026</p>

        <div className="space-y-5 text-sm text-muted-foreground leading-relaxed">
          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("terms.s1title")}</h2>
            <p>{t("terms.s1text")}</p>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("terms.s2title")}</h2>
            <p>{t("terms.s2intro")}</p>
            <ul className="list-disc pl-6 space-y-2 mt-3">
              <li>{t("terms.s2p1")}</li>
              <li>{t("terms.s2p2")}</li>
              <li>{t("terms.s2p3")}</li>
              <li>{t("terms.s2p4")}</li>
              <li>{t("terms.s2p5")}</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("terms.s3title")}</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>{t("terms.s3p1")}</li>
              <li>{t("terms.s3p2")}</li>
              <li>{t("terms.s3p3")}</li>
              <li>{t("terms.s3p4")}</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("terms.s4title")}</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>{t("terms.s4p1")}</li>
              <li>{t("terms.s4p2")}</li>
              <li>{t("terms.s4p3")}</li>
              <li>{t("terms.s4p4")}</li>
              <li>{t("terms.s4p5")}</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("terms.s5title")}</h2>
            <p>{t("terms.s5intro")}</p>
            <ul className="list-disc pl-6 space-y-2 mt-3">
              <li>{t("terms.s5p1")}</li>
              <li>{t("terms.s5p2")}</li>
              <li>{t("terms.s5p3")}</li>
              <li>{t("terms.s5p4")}</li>
              <li>{t("terms.s5p5")}</li>
              <li>{t("terms.s5p6")}</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("terms.s6title")}</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>{t("terms.s6p1")}</li>
              <li>{t("terms.s6p3")}</li>
              <li>{t("terms.s6p4ai")}</li>
              <li>{t("terms.s6p4")} <Link href="/privacy" className="text-blue-400 hover:underline">{t("terms.s6privacyLink")}</Link> {t("terms.s6p4end")}</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("terms.s7title")}</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>{t("terms.s7p1")}</li>
              <li>{t("terms.s7p1ai")}</li>
              <li>{t("terms.s7p2")}</li>
              <li>{t("terms.s7p3")}</li>
              <li>{t("terms.s7p4")}</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("terms.s8title")}</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>{t("terms.s8p1")}</li>
              <li>{t("terms.s8p2")}</li>
              <li>{t("terms.s8p3")}</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("terms.s9title")}</h2>
            <p>{t("terms.s9text")}</p>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("terms.s10title")}</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>{t("terms.s10p1")}</li>
              <li>{t("terms.s10p2")}</li>
              <li>{t("terms.s10p3")}</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("terms.s11title")}</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>{t("terms.s11p1")}</li>
              <li>{t("terms.s11p2")}</li>
              <li>{t("terms.s11p3")}</li>
              <li>{t("terms.s11p4")}</li>
              <li>{t("terms.s11p5")}</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("terms.s12title")}</h2>
            <p>{t("terms.s12text")}</p>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("terms.s13title")}</h2>
            <p>{t("terms.s13text")}</p>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("terms.s14title")}</h2>
            <p>{t("terms.s14text")}</p>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-foreground mb-3">{t("terms.s15title")}</h2>
            <p>{t("terms.s15text")}</p>
          </section>
        </div>
      </main>
    </div>
  );
}
