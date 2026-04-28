"use client";
import { useEffect } from "react";
import { useT } from "@/lib/useT";
import { useAuthStore } from "@/store/auth";
import { useMySubscription } from "@/lib/queries";
import api from "@/lib/api";
import Link from "next/link";
import { BookOpen, Target, Pencil, BarChart2, Camera, ShieldCheck, Layers, Sun, ArrowRight, Eye, Upload, Tag, Sparkles } from "lucide-react";

function Section({ icon: Icon, title, children }: { icon: React.ElementType; title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-border bg-card p-6 space-y-3">
      <div className="flex items-center gap-3">
        <div className="flex items-center justify-center w-9 h-9 rounded-lg bg-primary/10 text-primary shrink-0">
          <Icon size={20} />
        </div>
        <h2 className="text-lg font-semibold">{title}</h2>
      </div>
      <div className="text-sm text-foreground/80 leading-relaxed space-y-3">
        {children}
      </div>
    </div>
  );
}

function Tip({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex gap-2 rounded-lg bg-primary/5 border border-primary/10 px-4 py-3 text-sm">
      <span className="text-primary shrink-0 mt-0.5">*</span>
      <span>{children}</span>
    </div>
  );
}

export default function GuidePage() {
  const t = useT();
  const { user, fetchMe } = useAuthStore();
  const { data: sub } = useMySubscription();
  const isPro = (sub?.plan || "free") !== "free";

  useEffect(() => {
    if (user && !user.has_viewed_tutorial) {
      api.post("/auth/me/viewed-tutorial").then(() => fetchMe()).catch(() => {});
    }
  }, [user?.has_viewed_tutorial]);

  return (
    <div className="max-w-3xl mx-auto py-8 px-4 space-y-6">
      {/* Header */}
      <div className="space-y-2">
        <h1 className="text-2xl font-bold">{t("guide.title")}</h1>
        <p className="text-foreground/60">{t("guide.subtitle")}</p>
        <p className="text-sm text-neutral-500 italic">{t("guide.credibility")}</p>
      </div>

      {/* YouTube banner */}
      <a
        href="https://www.youtube.com/watch?v=o-7Ysa60ibw"
        target="_blank"
        rel="noopener noreferrer"
        className="flex items-center gap-3 px-4 py-3 rounded-xl border border-red-500/20 bg-red-500/5 hover:bg-red-500/10 transition-colors"
      >
        <svg width="20" height="20" viewBox="0 0 24 24" fill="#ef4444" className="shrink-0"><path d="M23.498 6.186a3.016 3.016 0 0 0-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 0 0 .502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 0 0 2.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 0 0 2.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z"/></svg>
        <span className="text-sm text-foreground/80">{t("guide.youtubeLink")}</span>
        <ArrowRight size={14} className="text-foreground/40 ml-auto shrink-0" />
      </a>

      {/* Why journal */}
      <Section icon={Target} title={t("guide.whyTitle")}>
        <p>{t("guide.whyP1")}</p>
        <p>{t("guide.whyP2")}</p>
        <ul className="list-disc list-inside space-y-1 pl-1">
          <li>{t("guide.whyL1")}</li>
          <li>{t("guide.whyL2")}</li>
          <li>{t("guide.whyL3")}</li>
          <li>{t("guide.whyL4")}</li>
        </ul>
      </Section>

      {/* How it works — the chain */}
      <div className="rounded-xl border border-border bg-card p-6 space-y-4">
        <h2 className="text-lg font-semibold">{t("guide.flowTitle")}</h2>
        <p className="text-sm text-foreground/80">{t("guide.flowIntro")}</p>
        <div className="space-y-3">
          {([
            { icon: Upload, step: "1", title: t("guide.flowStep1Title"), desc: t("guide.flowStep1Desc") },
            { icon: Tag, step: "2", title: t("guide.flowStep2Title"), desc: t("guide.flowStep2Desc") },
            { icon: BookOpen, step: "3", title: t("guide.flowStep3Title"), desc: t("guide.flowStep3Desc") },
            { icon: BarChart2, step: "4", title: t("guide.flowStep4Title"), desc: t("guide.flowStep4Desc") },
            { icon: Sparkles, step: "5", title: t("guide.flowStep5Title"), desc: t("guide.flowStep5Desc") },
          ] as const).map(({ icon: Icon, step, title, desc }) => (
            <div key={step} className="flex gap-3 items-start">
              <div className="flex items-center justify-center w-7 h-7 rounded-md bg-primary/10 text-primary text-xs font-bold shrink-0 mt-0.5">
                {step}
              </div>
              <div>
                <p className="text-sm font-medium">{title}</p>
                <p className="text-sm text-foreground/60">{desc}</p>
              </div>
            </div>
          ))}
        </div>
        <Tip>{t("guide.flowTip")}</Tip>
      </div>

      {/* Daily routine */}
      <Section icon={Pencil} title={t("guide.routineTitle")}>
        <p>{t("guide.routineIntro")}</p>
        <div className="space-y-4">
          <div>
            <p className="font-medium text-foreground">{t("guide.routineMorning")}</p>
            <ul className="list-disc list-inside space-y-1 pl-1 mt-1">
              <li>{t("guide.routineMorning1")}</li>
              <li>{t("guide.routineMorning2")}</li>
              <li>{t("guide.routineMorning3")}</li>
            </ul>
          </div>
          <div>
            <p className="font-medium text-foreground">{t("guide.routineDuring")}</p>
            <ul className="list-disc list-inside space-y-1 pl-1 mt-1">
              <li>{t("guide.routineDuring1")}</li>
              <li>{t("guide.routineDuring2")}</li>
              <li>{t("guide.routineDuring3")}</li>
            </ul>
          </div>
          <div>
            <p className="font-medium text-foreground">{t("guide.routineEvening")}</p>
            <ul className="list-disc list-inside space-y-1 pl-1 mt-1">
              <li>{t("guide.routineEvening1")}</li>
              <li>{t("guide.routineEvening2")}</li>
              <li>{t("guide.routineEvening3")}</li>
            </ul>
          </div>
        </div>
        <Tip>{t("guide.routineTip")}</Tip>
      </Section>

      {/* Using the journal page */}
      <Section icon={BookOpen} title={t("guide.journalTitle")}>
        <p>{t("guide.journalP1")}</p>
        <ul className="list-disc list-inside space-y-1 pl-1">
          <li>{t("guide.journalL1")}</li>
          <li>{t("guide.journalL2")}</li>
          <li>{t("guide.journalL3")}</li>
          <li>{t("guide.journalL4")}</li>
        </ul>
        <Tip>{t("guide.journalTip")}</Tip>
      </Section>

      {/* Screenshots */}
      <Section icon={Camera} title={t("guide.screenshotsTitle")}>
        <p>{t("guide.screenshotsP1")}</p>
        <ul className="list-disc list-inside space-y-1 pl-1">
          <li>{t("guide.screenshotsL1")}</li>
          <li>{t("guide.screenshotsL2")}</li>
          <li>{t("guide.screenshotsL3")}</li>
        </ul>
        <Tip>{t("guide.screenshotsTip")}</Tip>
      </Section>

      {/* Entry reasons */}
      <Section icon={Layers} title={t("guide.entryTitle")}>
        <p>{t("guide.entryP1")}</p>
        <ul className="list-disc list-inside space-y-1 pl-1">
          <li>{t("guide.entryL1")}</li>
          <li>{t("guide.entryL2")}</li>
          <li>{t("guide.entryL3")}</li>
          <li>{t("guide.entryL4")}</li>
        </ul>
        <p>{t("guide.entryP2")}</p>
        <p className="font-medium text-foreground">{t("guide.entryP3")}</p>
      </Section>

      {/* Rules checklist */}
      <Section icon={ShieldCheck} title={t("guide.rulesTitle")}>
        <p>{t("guide.rulesP1")}</p>
        <ul className="list-disc list-inside space-y-1 pl-1">
          <li>{t("guide.rulesL1")}</li>
          <li>{t("guide.rulesL2")}</li>
          <li>{t("guide.rulesL3")}</li>
        </ul>
        <Tip>{t("guide.rulesTip")}</Tip>
      </Section>

      {/* Analytics */}
      <Section icon={BarChart2} title={t("guide.analyticsTitle")}>
        <p>{t("guide.analyticsP1")}</p>
        <ul className="list-disc list-inside space-y-1 pl-1">
          <li>{t("guide.analyticsL1")}</li>
          <li>{t("guide.analyticsL2")}</li>
          <li>{t("guide.analyticsL3")}</li>
          <li>{t("guide.analyticsL4")}</li>
          <li>{t("guide.analyticsL5")}</li>
        </ul>
      </Section>

      {/* AI Tips */}
      <Section icon={Sparkles} title={t("guide.aiTipsTitle")}>
        <ul className="list-disc list-inside space-y-1 pl-1">
          <li>{t("guide.aiTipsL1")}</li>
          <li>{t("guide.aiTipsL2")}</li>
          <li>{t("guide.aiTipsL3")}</li>
          <li>{t("guide.aiTipsL4")}</li>
          <li>{t("guide.aiTipsL5")}</li>
        </ul>
      </Section>

      {/* Mindset */}
      <Section icon={Sun} title={t("guide.mindsetTitle")}>
        <p>{t("guide.mindsetP1")}</p>
        <ul className="list-disc list-inside space-y-1 pl-1">
          <li>{t("guide.mindsetL1")}</li>
          <li>{t("guide.mindsetL2")}</li>
          <li>{t("guide.mindsetL3")}</li>
          <li>{t("guide.mindsetL4")}</li>
        </ul>
        <Tip>{t("guide.mindsetTip")}</Tip>
      </Section>

      {/* CTA — two cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        {/* Left: See demo example */}
        <div className="rounded-xl border border-border bg-card p-6 space-y-3">
          <div className="flex items-center justify-center gap-2">
            <Eye size={18} className="text-muted-foreground" />
            <p className="text-lg font-semibold">{t("guide.demoTitle")}</p>
          </div>
          <p className="text-sm text-muted-foreground text-center">{t("guide.demoSub")}</p>
          <ul className="text-sm text-muted-foreground space-y-1.5 pl-1">
            <li className="flex items-start gap-2"><span className="text-primary mt-0.5">•</span>{t("guide.demoL1")}</li>
            <li className="flex items-start gap-2"><span className="text-primary mt-0.5">•</span>{t("guide.demoL2")}</li>
            <li className="flex items-start gap-2"><span className="text-primary mt-0.5">•</span>{t("guide.demoL3")}</li>
          </ul>
          <div className="text-center">
            <a
              href="/demo"
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg border border-border text-sm font-medium hover:bg-muted transition-colors"
            >
              {t("guide.demoBtn")}
              <ArrowRight size={16} />
            </a>
          </div>
        </div>

        {/* Right: Start / Upgrade */}
        <div className="rounded-xl border border-primary/20 bg-gradient-to-b from-primary/10 to-primary/5 p-6 space-y-3">
          <p className="text-lg font-semibold text-center">{t("guide.ctaTitle")}</p>
          <p className="text-sm text-muted-foreground text-center">{isPro ? t("guide.ctaProSub") : t("guide.ctaFreeSub")}</p>
          <ul className="text-sm text-muted-foreground space-y-1.5 pl-1">
            <li className="flex items-start gap-2"><span className="text-primary mt-0.5">•</span>{isPro ? t("guide.ctaProL1") : t("guide.ctaFreeL1")}</li>
            <li className="flex items-start gap-2"><span className="text-primary mt-0.5">•</span>{isPro ? t("guide.ctaProL2") : t("guide.ctaFreeL2")}</li>
            <li className="flex items-start gap-2"><span className="text-primary mt-0.5">•</span>{isPro ? t("guide.ctaProL3") : t("guide.ctaFreeL3")}</li>
          </ul>
          <div className="text-center">
            <Link
              href={isPro ? "/dashboard/journal" : "/dashboard/billing"}
              className="inline-flex items-center gap-2 px-6 py-3 rounded-lg bg-primary text-primary-foreground text-sm font-semibold hover:opacity-90 transition-opacity shadow-lg shadow-primary/20"
            >
              {isPro ? t("guide.ctaProBtn") : t("guide.ctaFreeBtn")}
              <ArrowRight size={16} />
            </Link>
          </div>
        </div>
      </div>

      {/* Blog link */}
      <p className="text-sm text-muted-foreground text-center pt-2">
        {t("guide.blogLinkText")}{" "}
        <a href="/blog" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">
          {t("guide.blogLinkCta")}
        </a>
      </p>
    </div>
  );
}
