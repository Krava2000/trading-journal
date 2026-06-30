"use client";
import { Suspense, useState, useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import api from "@/lib/api";
import { useAuthStore } from "@/store/auth";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { useT } from "@/lib/useT";
import { getErrorMessage } from "@/lib/errors";
import Logo from "@/components/Logo";
import GoogleSignInButton from "@/components/GoogleSignInButton";

function readRefCookie(): string | null {
  if (typeof document === "undefined") return null;
  const m = document.cookie.match(/(?:^|;\s*)ref_code=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : null;
}

export default function RegisterPage() {
  // useSearchParams требует Suspense boundary для prerender-стадии Next.js build.
  return (
    <Suspense fallback={null}>
      <RegisterPageInner />
    </Suspense>
  );
}

function RegisterPageInner() {
  const [form, setForm] = useState({ email: "", username: "", password: "" });
  const [acceptedTerms, setAcceptedTerms] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [registered, setRegistered] = useState(false);
  const [resending, setResending] = useState(false);
  const [resendMsg, setResendMsg] = useState("");
  const [checking, setChecking] = useState(false);
  const [refCode, setRefCode] = useState<string | null>(null);
  const router = useRouter();
  const searchParams = useSearchParams();
  const t = useT();

  useEffect(() => {
    // Реф-код приоритет: ?ref=CODE → cookie. Сохраняем код в state, чтобы
    // отправить его на /auth/register, но самому юзеру партнёрство не светим.
    const queryRef = searchParams.get("ref");
    const code = queryRef || readRefCookie();
    if (code && /^[A-Za-z0-9_-]{4,16}$/.test(code)) {
      setRefCode(code);
    }
  }, [searchParams]);

  async function handleGoogleCredential(credential: string) {
    setLoading(true);
    setError("");
    try {
      const payload: Record<string, string> = { credential };
      if (refCode) payload.referral_code = refCode;
      await api.post("/auth/google", payload);
      await useAuthStore.getState().fetchMe();
      router.push("/dashboard");
    } catch {
      setError(t("auth.googleFailed"));
    } finally {
      setLoading(false);
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      const payload: Record<string, string> = { ...form };
      if (refCode) payload.referral_code = refCode;
      await api.post("/auth/register", payload);
      setRegistered(true);
    } catch (err: unknown) {
      setError(getErrorMessage(err, "auth.registerError"));
    } finally {
      setLoading(false);
    }
  }

  async function handleResend() {
    setResending(true);
    setResendMsg("");
    try {
      // Login first to get session, then resend
      await api.post("/auth/login", { username: form.username, password: form.password });
      await api.post("/auth/resend-verification");
      setResendMsg(t("auth.verificationResent"));
    } catch {
      setResendMsg(t("auth.resendFailed"));
    } finally {
      setResending(false);
    }
  }

  async function handleCheckVerified() {
    setChecking(true);
    try {
      await api.post("/auth/login", { username: form.username, password: form.password });
      const res = await api.get("/auth/me");
      if (res.data.is_verified) {
        await useAuthStore.getState().fetchMe();
        router.push("/dashboard");
      } else {
        setResendMsg(t("auth.notVerifiedYet"));
      }
    } catch {
      setResendMsg(t("auth.checkFailed"));
    } finally {
      setChecking(false);
    }
  }

  if (registered) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <Card className="w-full max-w-sm">
          <CardHeader className="text-center">
            <Link href="/" className="flex items-center justify-center gap-2 mb-4">
              <Logo size={32} />
              <span className="font-bold text-lg">DnevnikTrade</span>
            </Link>
            <CardTitle className="text-2xl">{t("auth.checkEmail")}</CardTitle>
            <CardDescription>
              {t("auth.checkEmailSent")} <strong>{form.email}</strong>. {t("auth.checkEmailActivate")}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <Button onClick={handleCheckVerified} disabled={checking} className="w-full">
              {checking ? "..." : t("auth.iVerified")}
            </Button>
            <Button variant="outline" onClick={handleResend} disabled={resending} className="w-full">
              {resending ? "..." : t("auth.resendEmail")}
            </Button>
            {resendMsg && <p className="text-sm text-center text-muted-foreground">{resendMsg}</p>}
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <div className="min-h-screen flex items-center justify-center">
      <Card className="w-full max-w-sm">
        <CardHeader className="text-center">
          <Link href="/" className="flex items-center justify-center gap-2 mb-4">
            <Logo size={32} />
            <span className="font-bold text-lg">DnevnikTrade</span>
          </Link>
          <CardTitle className="text-2xl">{t("auth.registerTitle")}</CardTitle>
          <CardDescription>{t("auth.registerSub")}</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="email">{t("auth.email")}</Label>
              <Input
                id="email"
                type="text"
                value={form.email}
                onChange={(e) => setForm({ ...form, email: e.target.value })}
                placeholder="email@example.com"
                required
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="username">{t("auth.username")}</Label>
              <Input
                id="username"
                type="text"
                value={form.username}
                onChange={(e) => setForm({ ...form, username: e.target.value })}
                placeholder="username"
                required
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="password">{t("auth.password")}</Label>
              <Input
                id="password"
                type="password"
                value={form.password}
                onChange={(e) => setForm({ ...form, password: e.target.value })}
                placeholder="••••••••"
                required
              />
            </div>

            <label className="flex items-start gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={acceptedTerms}
                onChange={(e) => setAcceptedTerms(e.target.checked)}
                className="mt-1 accent-primary"
              />
              <span className="text-xs text-muted-foreground">
                {t("auth.acceptTerms")}{" "}
                <a href="/terms" target="_blank" className="text-primary hover:underline">{t("auth.termsLink")}</a>
              </span>
            </label>

            {error && <p className="text-sm text-destructive">{error}</p>}

            <Button type="submit" disabled={loading || !acceptedTerms} className="w-full">
              {loading ? t("auth.registering") : t("auth.registerBtn")}
            </Button>
          </form>

          {process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID && (
            <>
              <div className="relative my-4">
                <div className="absolute inset-0 flex items-center"><Separator /></div>
                <div className="relative flex justify-center text-xs"><span className="bg-card px-2 text-muted-foreground">{t("auth.or")}</span></div>
              </div>
              <GoogleSignInButton onCredential={handleGoogleCredential} label={t("auth.google")} />
            </>
          )}

          <p className="text-center text-sm text-muted-foreground mt-4">
            {t("auth.hasAccount")}{" "}
            <a href="/login" className="text-primary hover:underline">
              {t("auth.login")}
            </a>
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
