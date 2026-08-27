"use client";
import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import api from "@/lib/api";
import { useT } from "@/lib/useT";
import Logo from "@/components/Logo";

function VerifyEmailContent() {
  const searchParams = useSearchParams();
  const token = searchParams.get("token");
  // No token in the URL can never verify — start in "error" instead of
  // flipping state synchronously inside the effect.
  const [status, setStatus] = useState<"loading" | "success" | "error">(token ? "loading" : "error");
  const t = useT();

  useEffect(() => {
    if (!token) return;
    api.get(`/auth/verify-email?token=${token}`)
      .then(() => setStatus("success"))
      .catch(() => setStatus("error"));
  }, [token]);

  return (
    <div className="min-h-screen bg-background text-foreground flex items-center justify-center p-4">
      <div className="text-center max-w-md px-6">
        <div className="mx-auto mb-6 w-12 h-12"><Logo size={48} /></div>
        {status === "loading" && <p className="text-muted-foreground">{t("auth.verifyingEmail")}</p>}
        {status === "success" && (
          <>
            <h1 className="text-2xl font-bold mb-2">{t("auth.emailVerified")}</h1>
            <p className="text-muted-foreground mb-6">{t("auth.emailVerifiedSub")}</p>
            <Link href="/login" className="px-6 py-3 bg-blue-600 hover:bg-blue-700 rounded-xl font-semibold text-white transition-colors inline-block">
              {t("auth.goToLogin")}
            </Link>
          </>
        )}
        {status === "error" && (
          <>
            <h1 className="text-2xl font-bold mb-2">{t("auth.verificationFailed")}</h1>
            <p className="text-muted-foreground mb-6">{t("auth.verificationFailedSub")}</p>
            <Link href="/login" className="px-6 py-3 bg-blue-600 hover:bg-blue-700 rounded-xl font-semibold text-white transition-colors inline-block">
              {t("auth.goToLogin")}
            </Link>
          </>
        )}
      </div>
    </div>
  );
}

export default function VerifyEmailPage() {
  const t = useT();
  return (
    <Suspense fallback={
      <div className="min-h-screen bg-background text-foreground flex items-center justify-center p-4">
        <p className="text-muted-foreground">{t("common.loading")}</p>
      </div>
    }>
      <VerifyEmailContent />
    </Suspense>
  );
}
