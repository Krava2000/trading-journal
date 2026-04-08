"use client";
import { useState, useEffect } from "react";
import { useParams, useRouter } from "next/navigation";
import { useAuthStore } from "@/store/auth";
import api from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Card, CardContent } from "@/components/ui/card";
import { useT } from "@/lib/useT";
import Logo from "@/components/Logo";

export default function MentorConnectPage() {
  const t = useT();
  const params = useParams();
  const router = useRouter();
  const token = params.token as string;
  const { user, fetchMe } = useAuthStore();
  const [loading, setLoading] = useState(true);
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState(false);
  const [connecting, setConnecting] = useState(false);

  useEffect(() => {
    fetchMe().finally(() => setLoading(false));
  }, []);

  async function handleConnect() {
    setConnecting(true);
    setError("");
    try {
      await api.post("/mentor/connect", { token, password });
      setSuccess(true);
      setTimeout(() => router.push("/dashboard/mentor"), 2000);
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || "Error";
      setError(msg);
    } finally {
      setConnecting(false);
    }
  }

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-background">
        <p className="text-muted-foreground">{t("common.loading")}</p>
      </div>
    );
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-background p-4">
      <Card className="w-full max-w-md">
        <CardContent className="p-8 space-y-6">
          <div className="flex items-center gap-3 justify-center">
            <Logo size={36} />
            <h1 className="text-xl font-bold">DnevnikTrade</h1>
          </div>

          <h2 className="text-lg font-semibold text-center">{t("mentor.connectTitle")}</h2>

          {!user ? (
            <div className="space-y-4 text-center">
              <p className="text-sm text-muted-foreground">{t("mentor.needAccount")}</p>
              <div className="flex flex-col gap-2">
                <a href="/register" className="inline-block">
                  <Button className="w-full">{t("auth.register")}</Button>
                </a>
                <a href="/login" className="inline-block">
                  <Button variant="outline" className="w-full">{t("auth.login")}</Button>
                </a>
              </div>
              <p className="text-xs text-muted-foreground">{t("mentor.freeAccountNote")}</p>
            </div>
          ) : success ? (
            <div className="text-center space-y-3">
              <p className="text-green-400 font-medium">{t("mentor.connectSuccess")}</p>
              <p className="text-xs text-muted-foreground">{t("mentor.redirecting")}</p>
            </div>
          ) : (
            <div className="space-y-4">
              <p className="text-sm text-muted-foreground text-center">
                {t("mentor.connectDesc").replace("{username}", user.username)}
              </p>
              <Input
                type="password"
                placeholder={t("mentor.enterPassword")}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && password && handleConnect()}
              />
              {error && <p className="text-xs text-red-400 text-center">{error}</p>}
              <Button onClick={handleConnect} disabled={!password || connecting} className="w-full">
                {connecting ? t("common.loading") : t("mentor.connect")}
              </Button>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
