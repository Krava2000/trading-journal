"use client";
import { useState, useSyncExternalStore } from "react";
import { AlertTriangle, Download } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { useT } from "@/lib/useT";
import { useLocalStoragePref } from "@/lib/useLocalStoragePref";
import { useDataExport } from "@/lib/useDataExport";
import { daysUntilShutdown, localDayKey } from "@/lib/shutdown";

// Day ("YYYY-MM-DD", local) the popup was last closed. The popup comes back on
// any other day; while it is closed, a slim banner keeps the notice in view.
const DISMISSED_KEY = "shutdownNoticeDismissedDay";

const noopSubscribe = () => () => {};

/** Service-shutdown notice for the dashboard: daily popup + persistent banner. */
export default function ShutdownNotice() {
  const t = useT();
  // Client-only: SSR renders nothing, so the server's clock/timezone never
  // reaches the markup and a popup closed today never flashes on hydration.
  const mounted = useSyncExternalStore(noopSubscribe, () => true, () => false);
  const [dismissedDay, setDismissedDay] = useLocalStoragePref(DISMISSED_KEY);
  // Lazy initializers are the one place react-hooks/purity allows `new Date()`.
  const [today] = useState(() => localDayKey(new Date()));
  const [daysLeft] = useState(() => daysUntilShutdown(new Date()));
  const [reopened, setReopened] = useState(false);
  const { download, loading } = useDataExport();

  if (!mounted) return null;

  const open = reopened || dismissedDay !== today;
  const close = () => {
    setReopened(false);
    setDismissedDay(today);
  };
  const daysText = daysLeft > 0 ? t("shutdown.daysLeft", { n: daysLeft }) : t("shutdown.lastDay");

  return (
    <>
      {!open && (
        <div
          role="status"
          className="bg-amber-500/10 border-b border-amber-500/20 px-4 sm:px-6 py-2.5 flex flex-wrap items-center justify-between gap-x-4 gap-y-2"
        >
          <button
            type="button"
            onClick={() => setReopened(true)}
            className="flex items-center gap-2 text-left text-sm text-amber-700 dark:text-amber-300 hover:underline"
          >
            <AlertTriangle size={16} className="shrink-0" />
            <span>
              {t("shutdown.bannerText")} · {daysText}
            </span>
          </button>
          <Button size="sm" variant="outline" onClick={download} disabled={loading} className="gap-2 shrink-0">
            <Download size={14} />
            {loading ? t("shutdown.exportLoading") : t("shutdown.exportButton")}
          </Button>
        </div>
      )}

      <Dialog open={open} onOpenChange={(next) => { if (!next) close(); }}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-full bg-amber-500/10 flex items-center justify-center shrink-0">
                <AlertTriangle className="w-5 h-5 text-amber-500" />
              </div>
              <DialogTitle className="text-lg leading-snug">{t("shutdown.title")}</DialogTitle>
            </div>
          </DialogHeader>
          <DialogDescription render={<div />} className="space-y-3 text-sm">
            <p>{t("shutdown.body")}</p>
            <p>{t("shutdown.exportHint")}</p>
            <p>{t("shutdown.noPurchases")}</p>
            <p className="font-semibold text-foreground">{daysText}</p>
          </DialogDescription>
          <DialogFooter>
            <Button variant="outline" onClick={close}>{t("shutdown.remindLater")}</Button>
            <Button onClick={download} disabled={loading} className="gap-2">
              <Download size={14} />
              {loading ? t("shutdown.exportLoading") : t("shutdown.exportButton")}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
