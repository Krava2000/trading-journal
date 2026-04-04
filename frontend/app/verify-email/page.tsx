"use client";
import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import api from "@/lib/api";
import { useT } from "@/lib/useT";

function VerifyEmailContent() {
  const searchParams = useSearchParams();
  const token = searchParams.get("token");
  const [status, setStatus] = useState<"loading" | "success" | "error">("loading");
  const t = useT();

  useEffect(() => {
    if (!token) { setStatus("error"); return; }
    api.get(`/auth/verify-email?token=${token}`)
      .then(() => setStatus("success"))
      .catch(() => setStatus("error"));
  }, [token]);

  return (
    <div className="min-h-screen bg-background text-foreground flex items-center justify-center">
      <div className="text-center max-w-md px-6">
        <div className="w-12 h-12 rounded-xl bg-gradient-to-br from-blue-500 to-violet-600 flex items-center justify-center text-white text-xl font-bold mx-auto mb-6">T</div>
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
      <div className="min-h-screen bg-background text-foreground flex items-center justify-center">
        <p className="text-muted-foreground">{t("common.loading")}</p>
      </div>
    }>
      <VerifyEmailContent />
    </Suspense>
  );
}
