"use client";
import { useEffect } from "react";
import { useT } from "@/lib/useT";
import { useAuthStore } from "@/store/auth";
import { useMySubscription } from "@/lib/queries";
import api from "@/lib/api";
import Link from "next/link";
import { BookOpen, Target, Pencil, BarChart2, Camera, ShieldCheck, Layers, Sun, ArrowRight } from "lucide-react";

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

      {/* CTA */}
      <div className="rounded-xl border border-primary/20 bg-primary/5 p-6 text-center space-y-3">
        <p className="text-lg font-semibold">{t("guide.ctaTitle")}</p>
        <p className="text-sm text-muted-foreground">{isPro ? t("guide.ctaProSub") : t("guide.ctaFreeSub")}</p>
        <Link
          href={isPro ? "/dashboard/journal" : "/dashboard/billing"}
          className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-primary text-primary-foreground text-sm font-medium hover:opacity-90 transition-opacity"
        >
          {isPro ? t("guide.ctaProBtn") : t("guide.ctaFreeBtn")}
          <ArrowRight size={16} />
        </Link>
        <p className="text-xs text-muted-foreground">
          <a href="/demo" target="_blank" rel="noopener noreferrer" className="hover:text-foreground transition-colors underline underline-offset-2">
            {isPro ? t("guide.ctaProLink") : t("guide.ctaFreeLink")}
          </a>
        </p>
      </div>
    </div>
  );
}
