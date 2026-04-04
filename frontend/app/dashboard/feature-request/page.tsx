"use client";
import { useState } from "react";
import { Lightbulb, Send } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useT } from "@/lib/useT";

export default function FeatureRequestPage() {
  const t = useT();
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [sent, setSent] = useState(false);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    // Open mailto with pre-filled subject and body
    const subject = encodeURIComponent(`[Feature Request] ${title}`);
    const body = encodeURIComponent(description);
    window.open(`mailto:support@tradelens.app?subject=${subject}&body=${body}`, "_blank");
    setSent(true);
    setTimeout(() => setSent(false), 3000);
  }

  return (
    <div className="p-6 max-w-2xl mx-auto space-y-6">
      <div>
        <h2 className="text-xl font-bold">{t("nav.featureRequest")}</h2>
        <p className="text-sm text-muted-foreground mt-1">{t("feature.subtitle")}</p>
      </div>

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
            <Button type="submit" disabled={!title.trim()} className="gap-2">
              <Send size={14} />
              {sent ? t("feature.sent") : t("feature.send")}
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
