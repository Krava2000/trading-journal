"use client";
import { useState } from "react";
import Link from "next/link";
import api from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { useT } from "@/lib/useT";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const t = useT();

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      await api.post("/auth/forgot-password", { email });
      setSent(true);
    } catch (err: unknown) {
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      setError(typeof detail === "string" ? detail : t("auth.somethingWrong"));
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center">
      <Card className="w-full max-w-sm">
        <CardHeader className="text-center">
          <Link href="/" className="flex items-center justify-center gap-2 mb-4">
            <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-blue-500 to-violet-600 flex items-center justify-center text-white text-sm font-bold">T</div>
            <span className="font-bold text-lg">TradeLens</span>
          </Link>
          {sent ? (
            <>
              <CardTitle className="text-2xl">{t("auth.checkEmail")}</CardTitle>
              <CardDescription>{t("auth.resetPasswordSent")}</CardDescription>
            </>
          ) : (
            <>
              <CardTitle className="text-2xl">{t("auth.resetPassword")}</CardTitle>
              <CardDescription>{t("auth.resetPasswordSub")}</CardDescription>
            </>
          )}
        </CardHeader>
        <CardContent>
          {sent ? (
            <Link href="/login">
              <Button variant="outline" className="w-full">{t("auth.backToLogin")}</Button>
            </Link>
          ) : (
            <form onSubmit={handleSubmit} className="space-y-4">
              <div className="space-y-2">
                <Label htmlFor="email">{t("auth.email")}</Label>
                <Input id="email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" required />
              </div>
              {error && <p className="text-sm text-destructive">{error}</p>}
              <Button type="submit" disabled={loading} className="w-full">
                {loading ? t("auth.sending") : t("auth.sendResetLink")}
              </Button>
            </form>
          )}
          {!sent && (
            <p className="text-center text-sm text-muted-foreground mt-4">
              <Link href="/login" className="text-primary hover:underline">{t("auth.backToLogin")}</Link>
            </p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
