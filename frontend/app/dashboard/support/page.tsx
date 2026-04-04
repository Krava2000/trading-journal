"use client";
import { HelpCircle, Mail, MessageSquare } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { useT } from "@/lib/useT";

export default function SupportPage() {
  const t = useT();

  return (
    <div className="p-6 max-w-2xl mx-auto space-y-6">
      <div>
        <h2 className="text-xl font-bold">{t("nav.support")}</h2>
        <p className="text-sm text-muted-foreground mt-1">{t("support.subtitle")}</p>
      </div>

      <Card>
        <CardContent className="p-6 flex items-start gap-4">
          <div className="p-2.5 rounded-lg bg-blue-500/10">
            <Mail size={20} className="text-blue-400" />
          </div>
          <div className="flex-1">
            <h3 className="font-semibold mb-1">{t("support.emailTitle")}</h3>
            <p className="text-sm text-muted-foreground mb-3">{t("support.emailDesc")}</p>
            <a href="mailto:support@tradelens.app">
              <Button variant="outline" size="sm">support@tradelens.app</Button>
            </a>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardContent className="p-6 flex items-start gap-4">
          <div className="p-2.5 rounded-lg bg-violet-500/10">
            <MessageSquare size={20} className="text-violet-400" />
          </div>
          <div className="flex-1">
            <h3 className="font-semibold mb-1">{t("support.telegramTitle")}</h3>
            <p className="text-sm text-muted-foreground mb-3">{t("support.telegramDesc")}</p>
            <a href="https://t.me/tradelens_support" target="_blank" rel="noopener noreferrer">
              <Button variant="outline" size="sm">Telegram</Button>
            </a>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardContent className="p-6 flex items-start gap-4">
          <div className="p-2.5 rounded-lg bg-green-500/10">
            <HelpCircle size={20} className="text-green-400" />
          </div>
          <div className="flex-1">
            <h3 className="font-semibold mb-1">{t("support.faqTitle")}</h3>
            <p className="text-sm text-muted-foreground">{t("support.faqDesc")}</p>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
