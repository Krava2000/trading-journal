"use client";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { useT } from "@/lib/useT";
import { useMentorStore } from "@/store/mentor";
import { useRouter } from "next/navigation";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Link2, Copy, Trash2, Eye, UserPlus, ShieldCheck, AlertCircle, Check } from "lucide-react";

const APP_URL = typeof window !== "undefined" ? window.location.origin : "";

export default function MentorPage() {
  const t = useT();
  const qc = useQueryClient();
  const router = useRouter();
  const { setViewingStudent } = useMentorStore();

  // Student side — my link
  const { data: myLink } = useQuery({
    queryKey: ["mentor", "my-link"],
    queryFn: () => api.get("/mentor/my-link").then((r) => r.data),
  });

  // Mentor side — my students
  const { data: students = [] } = useQuery({
    queryKey: ["mentor", "students"],
    queryFn: () => api.get<{ student_user_id: number; username: string; connected_at: string; plan: string }[]>("/mentor/students").then((r) => r.data),
  });

  const [generatedPassword, setGeneratedPassword] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [connectToken, setConnectToken] = useState("");
  const [connectPassword, setConnectPassword] = useState("");
  const [connectError, setConnectError] = useState("");
  const [connectSuccess, setConnectSuccess] = useState("");

  const [generateError, setGenerateError] = useState("");
  const generateLink = useMutation({
    mutationFn: () => api.post("/mentor/generate-link"),
    onSuccess: (res) => {
      setGeneratedPassword(res.data.password);
      setGenerateError("");
      qc.invalidateQueries({ queryKey: ["mentor", "my-link"] });
    },
    onError: (e: { response?: { data?: { detail?: string } } }) => {
      setGenerateError(e.response?.data?.detail || "Error generating link");
    },
  });

  const revokeLink = useMutation({
    mutationFn: () => api.delete("/mentor/my-link"),
    onSuccess: () => {
      setGeneratedPassword(null);
      qc.invalidateQueries({ queryKey: ["mentor", "my-link"] });
    },
  });

  const connectMutation = useMutation({
    mutationFn: (body: { token: string; password: string }) => api.post("/mentor/connect", body),
    onSuccess: (res) => {
      setConnectError("");
      setConnectSuccess(t("mentor.connected").replace("{username}", res.data.student_username));
      setConnectToken("");
      setConnectPassword("");
      qc.invalidateQueries({ queryKey: ["mentor", "students"] });
    },
    onError: (e: { response?: { data?: { detail?: string } } }) => {
      setConnectSuccess("");
      setConnectError(e.response?.data?.detail || "Error");
    },
  });

  const disconnectMutation = useMutation({
    mutationFn: (studentId: number) => api.delete(`/mentor/students/${studentId}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["mentor", "students"] }),
  });

  function handleViewStudent(s: { student_user_id: number; username: string; plan: string }) {
    setViewingStudent(s.student_user_id, s.username, s.plan);
    router.push("/dashboard");
  }

  function copyLink(token: string) {
    navigator.clipboard.writeText(`${APP_URL}/mentor/connect/${token}`);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  const link = myLink?.link;
  const mentors = myLink?.connected_mentors || [];

  return (
    <div className="p-3 sm:p-6 max-w-2xl mx-auto space-y-4 sm:space-y-6">
      <div>
        <h1 className="text-2xl font-bold">{t("mentor.title")}</h1>
        <p className="text-sm text-muted-foreground mt-1">{t("mentor.subtitle")}</p>
      </div>

      {/* ── As Student ───────────────────────────────────────────── */}
      <Card>
        <CardContent className="p-5 space-y-4">
          <h2 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide">{t("mentor.asStudent")}</h2>

          {link?.is_active ? (
            <div className="space-y-3">
              <div className="flex items-center gap-2 text-sm">
                <ShieldCheck size={16} className="text-green-400 shrink-0" />
                <span className="text-green-400">{t("mentor.linkActive")}</span>
              </div>

              <div className="flex items-center gap-2">
                <Input readOnly value={`${APP_URL}/mentor/connect/${link.token}`} className="text-xs" />
                <Button variant="outline" size="sm" onClick={() => copyLink(link.token)}>
                  {copied ? <Check size={14} /> : <Copy size={14} />}
                </Button>
              </div>

              {generatedPassword && (
                <div className="flex items-start gap-2 bg-yellow-500/10 border border-yellow-500/20 rounded-lg p-3">
                  <AlertCircle size={16} className="text-yellow-400 mt-0.5 shrink-0" />
                  <div>
                    <p className="text-sm font-medium">{t("mentor.password")}: <code className="bg-muted px-2 py-0.5 rounded">{generatedPassword}</code></p>
                    <p className="text-xs text-muted-foreground mt-1">{t("mentor.passwordOnce")}</p>
                  </div>
                </div>
              )}

              {mentors.length > 0 && (
                <div>
                  <p className="text-xs text-muted-foreground mb-2">{t("mentor.connectedMentors")}:</p>
                  {mentors.map((m: { mentor_user_id: number; username: string }) => (
                    <div key={m.mentor_user_id} className="flex items-center gap-2 text-sm py-1">
                      <span>@{m.username}</span>
                    </div>
                  ))}
                </div>
              )}

              <Button variant="outline" size="sm" className="text-red-400 border-red-500/30 hover:bg-red-500/10" onClick={() => revokeLink.mutate()}>
                <Trash2 size={14} className="mr-1" />
                {t("mentor.revokeAccess")}
              </Button>
            </div>
          ) : (
            <div className="space-y-3">
              <p className="text-sm text-muted-foreground">{t("mentor.noLinkDesc")}</p>
              <Button onClick={() => generateLink.mutate()} disabled={generateLink.isPending}>
                <Link2 size={14} className="mr-2" />
                {t("mentor.generateLink")}
              </Button>
              {generateError && <p className="text-xs text-red-400">{generateError}</p>}
            </div>
          )}
        </CardContent>
      </Card>

      {/* ── As Mentor ────────────────────────────────────────────── */}
      <Card>
        <CardContent className="p-5 space-y-4">
          <h2 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide">{t("mentor.asMentor")}</h2>

          {/* Connect form */}
          <div className="space-y-2">
            <p className="text-xs text-muted-foreground">{t("mentor.connectHint")}</p>
            <div className="flex gap-2">
              <Input
                placeholder={t("mentor.tokenPlaceholder")}
                value={connectToken}
                onChange={(e) => setConnectToken(e.target.value)}
                className="text-sm"
              />
              <Input
                type="password"
                placeholder={t("mentor.enterPassword")}
                value={connectPassword}
                onChange={(e) => setConnectPassword(e.target.value)}
                className="text-sm w-36"
              />
              <Button
                onClick={() => connectMutation.mutate({ token: connectToken, password: connectPassword })}
                disabled={!connectToken || !connectPassword || connectMutation.isPending}
                size="sm"
              >
                <UserPlus size={14} />
              </Button>
            </div>
            {connectError && <p className="text-xs text-red-400">{connectError}</p>}
            {connectSuccess && <p className="text-xs text-green-400">{connectSuccess}</p>}
          </div>

          {/* Student list */}
          {students.length > 0 ? (
            <div className="space-y-2">
              <p className="text-xs text-muted-foreground">{t("mentor.students")}:</p>
              {students.map((s) => (
                <div key={s.student_user_id} className="flex items-center justify-between bg-muted/50 rounded-lg px-3 py-2">
                  <div>
                    <span className="text-sm font-medium">@{s.username}</span>
                    <span className="text-xs text-muted-foreground ml-2">{s.plan.toUpperCase()}</span>
                  </div>
                  <div className="flex gap-2">
                    <Button variant="outline" size="sm" onClick={() => handleViewStudent(s)}>
                      <Eye size={14} className="mr-1" />
                      {t("mentor.viewData")}
                    </Button>
                    <Button variant="ghost" size="icon-xs" className="text-muted-foreground hover:text-destructive" onClick={() => disconnectMutation.mutate(s.student_user_id)}>
                      <Trash2 size={14} />
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">{t("mentor.noStudents")}</p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
