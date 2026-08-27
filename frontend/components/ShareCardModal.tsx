"use client";
import { useEffect, useRef, useState } from "react";
import { toPng, toBlob } from "html-to-image";
import { format as fmtDate } from "date-fns";
import { ru, enUS } from "date-fns/locale";
import { Settings, Download, Copy, Check } from "lucide-react";
import { Trade } from "@/lib/types";
import { useT } from "@/lib/useT";
import { useLangStore } from "@/store/lang";
import { useCurrency } from "@/lib/useCurrency";
import { toAccountTime } from "@/lib/tradeTime";
import { denoiseStr } from "@/lib/utils";
import {
  ShareShow, loadSharePrefs, saveSharePrefs, computeR, computePricePct,
  formatR, formatPct, shareFileName,
} from "@/lib/shareCard";
import TradeShareCard, { ShareSetup } from "@/components/TradeShareCard";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";

export default function ShareCardModal({ trade, open, onClose }: { trade: Trade; open: boolean; onClose: () => void }) {
  const t = useT();
  const lang = useLangStore((s) => s.lang);
  const { format } = useCurrency();
  const cardRef = useRef<HTMLDivElement>(null);
  const settingsRef = useRef<HTMLDivElement>(null);
  const previewRef = useRef<HTMLDivElement>(null);
  const [show, setShow] = useState<ShareShow>(() => loadSharePrefs());
  const [showSettings, setShowSettings] = useState(false);
  const [copied, setCopied] = useState(false);
  // Card renders at a fixed 1080px; the preview scales it down to fit its
  // container, capped at 360 (the original fixed preview size) so desktop
  // is unchanged — only narrow dialogs (mobile: DialogContent goes
  // max-sm:w-screen) shrink it further to avoid overflow.
  const [previewW, setPreviewW] = useState(360);
  const copyTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => { saveSharePrefs(show); }, [show]);
  useEffect(() => () => { if (copyTimer.current) clearTimeout(copyTimer.current); }, []);
  useEffect(() => {
    const el = previewRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setPreviewW(Math.min(360, el.clientWidth)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    if (!showSettings) return;
    function onClick(e: MouseEvent) {
      if (settingsRef.current && !settingsRef.current.contains(e.target as Node)) setShowSettings(false);
    }
    function onKey(e: KeyboardEvent) { if (e.key === "Escape") setShowSettings(false); }
    document.addEventListener("mousedown", onClick);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onClick); document.removeEventListener("keydown", onKey); };
  }, [showSettings]);

  const r = computeR(trade);
  const pct = computePricePct(trade);
  const pnlVal = trade.net_pnl ?? trade.profit_loss ?? 0;
  const dateLabel = trade.close_time
    ? fmtDate(toAccountTime(trade.close_time, trade.account_timezone), "d MMM yyyy", { locale: lang === "ru" ? ru : enUS })
    : "";
  const setups: ShareSetup[] = trade.confluences.map((c) => ({ name: c.name, color: c.color }));

  const cardProps = {
    symbol: trade.symbol,
    direction: trade.direction,
    isWin: pnlVal >= 0,
    dateLabel,
    pnlText: format(pnlVal, trade.currency),
    rText: r != null ? formatR(r) : null,
    pctText: pct != null ? formatPct(pct) : null,
    entry: denoiseStr(trade.entry_price),
    exit: trade.exit_price != null ? denoiseStr(trade.exit_price) : "",
    stop: trade.stop_loss != null ? denoiseStr(trade.stop_loss) : "",
    lots: denoiseStr(trade.lots),
    setups,
    labels: {
      entry: t("share.label.entry"), exit: t("share.label.exit"), stop: t("share.label.stop"),
      lots: t("share.label.lots"), buy: t("trades.buy"), sell: t("trades.sell"), tagline: t("share.tagline"),
    },
    show,
  };

  async function handleDownload() {
    if (!cardRef.current) return;
    try {
      const dataUrl = await toPng(cardRef.current, { pixelRatio: 2, cacheBust: true });
      const a = document.createElement("a");
      a.href = dataUrl;
      a.download = shareFileName(trade.symbol, trade.close_time);
      a.click();
    } catch { /* rasterization failed */ }
  }

  async function handleCopy() {
    if (!cardRef.current) return;
    try {
      const blob = await toBlob(cardRef.current, { pixelRatio: 2, cacheBust: true });
      if (!blob) return;
      await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
      setCopied(true);
      if (copyTimer.current) clearTimeout(copyTimer.current);
      copyTimer.current = setTimeout(() => setCopied(false), 1500);
    } catch { /* clipboard denied/unsupported */ }
  }

  const canCopy = typeof window !== "undefined" && typeof window.ClipboardItem !== "undefined";

  const toggles: { key: keyof ShareShow; label: string }[] = [
    { key: "date", label: t("share.toggle.date") },
    { key: "direction", label: t("share.toggle.direction") },
    { key: "amount", label: t("share.toggle.amount") },
    { key: "r", label: t("share.toggle.r") },
    { key: "prices", label: t("share.toggle.prices") },
    { key: "lots", label: t("share.toggle.lots") },
    { key: "setups", label: t("share.toggle.setups") },
  ];

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="sm:max-w-[460px]" showCloseButton={true}>
        <DialogHeader>
          <div className="flex items-center justify-between pr-8">
            <DialogTitle>{t("share.title")}</DialogTitle>
            <div className="relative" ref={settingsRef}>
              <Button type="button" variant="outline" size="sm" onClick={() => setShowSettings((v) => !v)}>
                <Settings size={14} className="mr-1.5" />
                {t("share.settings")}
              </Button>
              {showSettings && (
                <div className="absolute right-0 top-full mt-2 z-50 w-60 rounded-xl border border-border bg-popover shadow-xl p-3">
                  <div className="text-xs uppercase tracking-wide text-muted-foreground mb-1.5">{t("share.customize")}</div>
                  {toggles.map((tg) => (
                    <label key={tg.key} className="flex items-center justify-between py-1.5 cursor-pointer">
                      <span className="text-sm">{tg.label}</span>
                      <Switch checked={show[tg.key]} onCheckedChange={(v) => setShow((s) => ({ ...s, [tg.key]: v }))} />
                    </label>
                  ))}
                </div>
              )}
            </div>
          </div>
        </DialogHeader>

        <div ref={previewRef} className="w-full flex justify-center py-2">
          <div style={{ width: previewW, height: previewW, overflow: "hidden" }}>
            <div style={{ transform: `scale(${previewW / 1080})`, transformOrigin: "top left" }}>
              <TradeShareCard ref={cardRef} {...cardProps} />
            </div>
          </div>
        </div>

        <div className="flex flex-wrap gap-2 justify-end pt-2">
          <Button type="button" variant="outline" onClick={handleDownload}>
            <Download size={14} className="mr-1.5" />{t("share.download")}
          </Button>
          {canCopy && (
            <Button type="button" variant="outline" onClick={handleCopy}>
              {copied ? <Check size={14} className="mr-1.5" /> : <Copy size={14} className="mr-1.5" />}
              {copied ? t("share.copied") : t("share.copy")}
            </Button>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
