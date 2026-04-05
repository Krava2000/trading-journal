"use client";
import { Lock } from "lucide-react";
import { useMySubscription } from "@/lib/queries";
import { useT } from "@/lib/useT";
import Link from "next/link";

interface Props {
  requiredPlan: "gold" | "max";
  children: React.ReactNode;
}

export default function PlanGate({ requiredPlan, children }: Props) {
  const { data: sub } = useMySubscription();
  const t = useT();
  const plan = sub?.plan || "free";
  const planOrder = { free: 0, gold: 1, max: 2 };
  const hasAccess = (planOrder[plan as keyof typeof planOrder] ?? 0) >= planOrder[requiredPlan];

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
          {t("plan.required", { plan: requiredPlan.toUpperCase() })}
        </p>
        <Link href="/dashboard/support" className="text-xs text-primary hover:underline">
          {t("plan.upgrade")}
        </Link>
      </div>
    </div>
  );
}
