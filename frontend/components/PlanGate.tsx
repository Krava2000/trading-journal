"use client";
import { Lock } from "lucide-react";
import { useMySubscription } from "@/lib/queries";
import { useMentorStore } from "@/store/mentor";
import { useT } from "@/lib/useT";
import Link from "next/link";

interface Props {
  requiredPlan: "pro";
  children: React.ReactNode;
}

export default function PlanGate({ requiredPlan, children }: Props) {
  const { data: sub } = useMySubscription();
  const isAdminView = useMentorStore((s) => s.isAdminView);
  const t = useT();
  const plan = sub?.plan || "free";
  const isPro = plan === "pro" || plan === "gold" || plan === "max"; // backward compat
  // Admins viewing a user (support/diagnostics) see every PRO screen regardless
  // of the viewed user's plan.
  const hasAccess = isPro || isAdminView;

  if (hasAccess) return <>{children}</>;

  return (
    <div className="relative">
      <div className="pointer-events-none select-none blur-sm opacity-30">
        {children}
      </div>
      <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 z-10">
        <div className="p-3 rounded-full bg-muted/80">
          <Lock size={24} className="text-muted-foreground" />
        </div>
        <p className="text-sm font-medium text-muted-foreground">
          {t("plan.required", { plan: "Pro" })}
        </p>
        <Link href="/dashboard/billing" className="text-xs text-primary hover:underline">
          {t("plan.upgrade")}
        </Link>
      </div>
    </div>
  );
}
