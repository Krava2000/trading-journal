"use client";
import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { useAuthStore } from "@/store/auth";
import api from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { useT } from "@/lib/useT";
import Logo from "@/components/Logo";
import GoogleSignInButton from "@/components/GoogleSignInButton";

export default function LoginPage() {
  // useSearchParams требует Suspense boundary для prerender-стадии Next.js build.
  return (
    <Suspense fallback={null}>
      <LoginPageInner />
    </Suspense>
  );
}

function LoginPageInner() {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  // Backend answers 403 "email_not_verified" for a correct password on an
  // unconfirmed account — offer to resend the link instead of a generic error.
  const [notVerified, setNotVerified] = useState(false);
  const [resending, setResending] = useState(false);
  const [resendMsg, setResendMsg] = useState("");
  const login = useAuthStore((s) => s.login);
  const router = useRouter();
  const searchParams = useSearchParams();
  const t = useT();

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError("");
    setNotVerified(false);
    setResendMsg("");
    try {
      await login(username, password);
      // Возврат на страницу, с которой proxy.ts отправил на логин
      // (/login?next=/dashboard/support). Только внутренние пути: одиночный
      // ведущий слэш, иначе next=//evil.com стал бы open redirect.
      const next = searchParams.get("next");
      router.push(next && /^\/(?![/\\])/.test(next) ? next : "/dashboard");
    } catch (err: unknown) {
      const resp = (err as { response?: { status?: number; data?: { detail?: string } } })?.response;
      if (resp?.status === 403 && resp.data?.detail === "email_not_verified") {
        setNotVerified(true);
        setError(t("auth.notVerifiedYet"));
      } else {
        setError(resp?.status === 429 ? t("auth.tooManyAttempts") : t("auth.loginError"));
      }
    } finally {
      setLoading(false);
    }
  }

  async function handleResend() {
    setResending(true);
    setResendMsg("");
    try {
      await api.post("/auth/resend-verification", { username });
      setResendMsg(t("auth.verificationResent"));
    } catch {
      setResendMsg(t("auth.resendFailed"));
    } finally {
      setResending(false);
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center p-4">
      <Card className="w-full max-w-sm">
        <CardHeader className="text-center">
          <Link href="/" className="flex items-center justify-center gap-2 mb-4">
            <Logo size={32} />
            <span className="font-bold text-lg">DnevnikTrade</span>
          </Link>
          <CardTitle className="text-2xl">{t("auth.loginTitle")}</CardTitle>
          <CardDescription>{t("auth.loginSub")}</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="username">{t("auth.username")}</Label>
              <Input
                id="username"
                type="text"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="username"
                required
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="password">{t("auth.password")}</Label>
              <Input
                id="password"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                required
              />
            </div>

            <div className="flex justify-end">
              <Link href="/forgot-password" className="text-xs text-primary hover:underline">
                {t("auth.forgotPassword")}
              </Link>
            </div>

            {error && <p className="text-sm text-destructive">{error}</p>}
            {notVerified && (
              <div className="space-y-2">
                <Button type="button" variant="outline" onClick={handleResend} disabled={resending} className="w-full">
                  {resending ? "..." : t("auth.resendEmail")}
                </Button>
                {resendMsg && <p className="text-sm text-center text-muted-foreground">{resendMsg}</p>}
              </div>
            )}

            <Button type="submit" disabled={loading} className="w-full">
              {loading ? t("auth.logging") : t("auth.loginBtn")}
            </Button>
          </form>

          {process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID && (
            <>
              <div className="relative my-4">
                <div className="absolute inset-0 flex items-center"><Separator /></div>
                <div className="relative flex justify-center text-xs"><span className="bg-card px-2 text-muted-foreground">{t("auth.or")}</span></div>
              </div>
              <GoogleSignInButton label={t("auth.google")} />
            </>
          )}

          <p className="text-center text-sm text-muted-foreground mt-4">
            {t("auth.noAccount")}{" "}
            <a href="/register" className="text-primary hover:underline">
              {t("auth.register")}
            </a>
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
