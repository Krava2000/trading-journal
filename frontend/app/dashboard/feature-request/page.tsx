"use client";
import { useState } from "react";
import { Lightbulb, Send, CheckCircle } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useT } from "@/lib/useT";
import api from "@/lib/api";

export default function FeatureRequestPage() {
  const t = useT();
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [loading, setLoading] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      await api.post("/auth/feature-request", { title, description });
      setSent(true);
      setTitle("");
      setDescription("");
    } catch {
      setError(t("feature.error"));
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="p-6 max-w-2xl mx-auto space-y-6">
      <div>
        <h2 className="text-xl font-bold">{t("nav.featureRequest")}</h2>
        <p className="text-sm text-muted-foreground mt-1">{t("feature.subtitle")}</p>
      </div>

      {sent ? (
        <Card>
          <CardContent className="p-8 text-center">
            <CheckCircle size={48} className="text-green-400 mx-auto mb-4" />
            <h3 className="font-semibold text-lg mb-2">{t("feature.successTitle")}</h3>
            <p className="text-sm text-muted-foreground mb-6">{t("feature.successDesc")}</p>
            <Button variant="outline" onClick={() => setSent(false)}>
              {t("feature.another")}
            </Button>
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardContent className="p-6">
            <div className="flex items-center gap-3 mb-6">
              <div className="p-2.5 rounded-lg bg-yellow-500/10">
                <Lightbulb size={20} className="text-yellow-400" />
              </div>
              <p className="text-sm text-muted-foreground">{t("feature.hint")}</p>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4">
              <div className="space-y-2">
                <Label htmlFor="title">{t("feature.titleLabel")}</Label>
                <Input
                  id="title"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder={t("feature.titlePlaceholder")}
                  required
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="desc">{t("feature.descLabel")}</Label>
                <textarea
                  id="desc"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder={t("feature.descPlaceholder")}
                  required
                  rows={5}
                  className="flex w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
                />
              </div>
              {error && <p className="text-sm text-destructive">{error}</p>}
              <Button type="submit" disabled={!title.trim() || loading} className="gap-2">
                <Send size={14} />
                {loading ? t("feature.sending") : t("feature.send")}
              </Button>
            </form>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
