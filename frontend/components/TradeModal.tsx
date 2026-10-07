"use client";
import { useState, useRef, useCallback, useEffect, useMemo } from "react";
import { useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { Trade, Account, TradeImage, CheckItem } from "@/lib/types";
import { ChevronDown, Upload, Trash2, ZoomIn, ChevronLeft, ChevronRight, X, Plus, HelpCircle, Play, Share2 } from "lucide-react";
import { useConfluences, useRules, useRuleChecks, useSetupChecks, useMySubscription, useCustomEmotions, useCreateEmotion, useDeleteEmotion } from "@/lib/queries";
import { useReplayResolve } from "@/lib/simulator";
import ReplayModal from "@/components/ReplayModal";
import ShareCardModal from "@/components/ShareCardModal";
import { canShareTrade } from "@/lib/shareCard";
import { Lock } from "lucide-react";
import { useT } from "@/lib/useT";
import { getErrorMessage } from "@/lib/errors";
import { usePaywallStore } from "@/store/paywall";
import { useMentorStore } from "@/store/mentor";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Tooltip, TooltipTrigger, TooltipContent, TooltipProvider } from "@/components/ui/tooltip";
import { utcIsoToWallClock, wallClockToUtcIso } from "@/lib/tradeTime";
import { denoiseStr } from "@/lib/utils";
import { CURRENCIES } from "@/lib/currencies";

interface Props {
  trade: Trade | null;
  accounts: Account[];
  onClose: () => void;
  onSaved: () => void;
  // Force read-only mode regardless of mentor-view state. Used by the
  // locked-account backtest flow where the user kept historical trades
  // but should not be able to edit them (the lock framing implies "this
  // backtest is sealed"). ORed with the existing mentor-view gate.
  readOnly?: boolean;
}

const emptyForm = {
  account_id: "",
  symbol: "",
  direction: "buy",
  entry_price: "",
  exit_price: "",
  stop_loss: "",
  take_profit: "",
  lots: "",
  currency: "",
  profit_loss: "",
  mfe: "",
  open_time: "",
  close_time: "",
  notes: "",
  emotion: "",
  missed_distance: "" as "" | "close" | "normal" | "far",
  missed_entry_zone: "" as "" | "early" | "mid" | "end",
  missed_outcome: "" as "" | "a" | "b" | "c" | "d" | "e" | "f",
};

function toFormValues(t: Trade) {
  return {
    account_id: String(t.account_id),
    symbol: t.symbol,
    direction: t.direction,
    entry_price: denoiseStr(t.entry_price),
    exit_price: t.exit_price != null ? denoiseStr(t.exit_price) : "",
    stop_loss: t.stop_loss != null ? denoiseStr(t.stop_loss) : "",
    take_profit: t.take_profit != null ? denoiseStr(t.take_profit) : "",
    lots: denoiseStr(t.lots),
    currency: t.currency || "",
    profit_loss: t.profit_loss != null ? denoiseStr(t.profit_loss) : "",
    mfe: t.mfe != null ? denoiseStr(t.mfe) : "",
    open_time: utcIsoToWallClock(t.open_time, t.account_timezone),
    close_time: t.close_time ? utcIsoToWallClock(t.close_time, t.account_timezone) : "",
    notes: t.notes || "",
    emotion: t.emotion || "",
    missed_distance: (t.missed_distance ?? "") as "" | "close" | "normal" | "far",
    missed_entry_zone: (t.missed_entry_zone ?? "") as "" | "early" | "mid" | "end",
    missed_outcome: (t.missed_outcome ?? "") as "" | "a" | "b" | "c" | "d" | "e" | "f",
  };
}

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// Visual representations of the six missed-entry scenarios. Three guide
// lines (TP top y=8, Entry middle y=20, SL bottom y=32) plus a price path.
// All paths represent BUY-limit setups: price approaches Entry from above
// (y starts < 20). For single-move (a/b/c) price never crosses Entry on
// the first wick. For two-move (d/e/f) the second wick crosses Entry,
// which would have filled the limit had it not been removed.
const MISSED_OUTCOMES: { id: "a" | "b" | "c" | "d" | "e" | "f"; group: "stalled" | "profit" | "sl"; path: string }[] = [
  // "Цена ушла" — price approached entry but never returned.
  { id: "a", group: "stalled", path: "M3,12 L22,18 L45,3" },                       // large pullback, big bounce past TP, never returns
  // "Сделка бы прошла к TP" — second wick fills, price reaches TP (or beyond).
  { id: "d", group: "profit", path: "M3,12 L9,15 L15,11 L24,25 L45,3" },           // small first bounce, second wick, big push past TP
  { id: "e", group: "profit", path: "M3,12 L10,18 L17,8 L26,25 L45,3" },           // first bounce reaches TP, second wick, big push past TP
  { id: "f", group: "profit", path: "M3,12 L8,15 L13,11 L19,25 L28,8 L45,32" },    // small first bounce, second wick, TP impulse only, reverses to SL
  // "SL бы зацепило" — first bounce, then drift down past entry to SL level.
  { id: "b", group: "sl",     path: "M3,12 L11,17 L21,8 L40,32" },                 // normal pullback, bounce to TP, then to SL
  { id: "c", group: "sl",     path: "M3,12 L10,15 L16,11 L40,32" },                // small pullback, small bounce, to SL
];

function MissedOutcomeIcon({ d, selected, flipped }: { d: string; selected: boolean; flipped?: boolean }) {
  // Paths are drawn for BUY layout (TP top, SL bottom). For SELL the whole
  // setup is vertically mirrored, so flipping the SVG instead of duplicating
  // paths keeps the source of truth in one place.
  return (
    <svg
      viewBox="0 0 48 40"
      preserveAspectRatio="none"
      className={`w-full h-auto block aspect-[6/5] ${flipped ? "scale-y-[-1]" : ""}`}
      aria-hidden
    >
      {/* TP / Entry / SL guides */}
      <line x1="2" y1="8"  x2="46" y2="8"  stroke="currentColor" strokeWidth="0.3" strokeDasharray="2 2" opacity="0.4" vectorEffect="non-scaling-stroke" />
      <line x1="2" y1="20" x2="46" y2="20" stroke="currentColor" strokeWidth="0.4" opacity="0.7" vectorEffect="non-scaling-stroke" />
      <line x1="2" y1="32" x2="46" y2="32" stroke="currentColor" strokeWidth="0.3" strokeDasharray="2 2" opacity="0.4" vectorEffect="non-scaling-stroke" />
      <path d={d} fill="none" stroke={selected ? "#fbbf24" : "currentColor"} strokeWidth="1.4" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

function imgUrl(filePath: string) {
  return `${API_URL}/uploads/${filePath}`;
}

// ── Lightbox ──────────────────────────────────────────────────────────────────
function Lightbox({
  images,
  index,
  onClose,
}: {
  images: { src: string }[];
  index: number;
  onClose: () => void;
}) {
  const [idx, setIdx] = useState(index);

  function prev(e: React.MouseEvent) {
    e.stopPropagation();
    setIdx((i) => (i - 1 + images.length) % images.length);
  }
  function next(e: React.MouseEvent) {
    e.stopPropagation();
    setIdx((i) => (i + 1) % images.length);
  }

  return (
    <div
      className="fixed inset-0 z-[100] bg-black/90 flex items-center justify-center"
      onClick={onClose}
    >
      <Button
        variant="ghost"
        size="icon"
        onClick={onClose}
        className="absolute top-4 right-4 text-white/70 hover:text-white"
      >
        <X size={28} />
      </Button>

      {images.length > 1 && (
        <>
          <Button
            variant="ghost"
            size="icon"
            onClick={prev}
            className="absolute left-4 text-white/70 hover:text-white p-2 bg-black/40 rounded-full"
          >
            <ChevronLeft size={28} />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            onClick={next}
            className="absolute right-4 text-white/70 hover:text-white p-2 bg-black/40 rounded-full"
          >
            <ChevronRight size={28} />
          </Button>
        </>
      )}

      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={images[idx].src}
        alt=""
        className="max-h-[90vh] max-w-[90vw] object-contain rounded-lg"
        onClick={(e) => e.stopPropagation()}
      />

      {images.length > 1 && (
        <div className="absolute bottom-4 text-white/50 text-sm">
          {idx + 1} / {images.length}
        </div>
      )}
    </div>
  );
}

// ── Main component ─────────────────────────────────────────────────────────────
export default function TradeModal({ trade, accounts, onClose, onSaved, readOnly: forceReadOnly = false }: Props) {
  const t = useT();
  const qc = useQueryClient();
  const { data: _sub } = useMySubscription();
  const isMentorView = !!useMentorStore((s) => s.viewingStudentId);
  const readOnly = isMentorView || forceReadOnly;
  const [form, setForm] = useState(trade ? toFormValues(trade) : emptyForm);
  const [selectedConfluences, setSelectedConfluences] = useState<number[]>(
    trade?.confluences?.map((c) => c.id) ?? []
  );
  const [showConfluenceDropdown, setShowConfluenceDropdown] = useState(false);
  const confDropdownRef = useRef<HTMLDivElement>(null);
  const [loading, setLoading] = useState(false);
  const [showReplay, setShowReplay] = useState(false);
  const [showShare, setShowShare] = useState(false);
  // Replay availability:
  //   - Active (paid plan, saved trade, resolvable symbol)
  //   - Locked (free plan, saved trade) → click opens the paywall
  //   - Hidden (no trade, or paid user with unsupported symbol, or
  //     subscription still loading — avoids a "locked → unlocked" flash
  //     for paid users on first paint).
  // The resolve query only fires for paid users with a symbol — free
  // users would just get a 403 anyway.
  const subscriptionLoaded = _sub !== undefined;
  const isPaid = (_sub?.plan || "free") !== "free";
  const replayResolve = useReplayResolve(isPaid && trade?.symbol ? trade.symbol : null);
  const replayActive = subscriptionLoaded && !!trade && isPaid && replayResolve.data?.supported === true;
  const replayLocked = subscriptionLoaded && !!trade && !isPaid;
  const [error, setError] = useState("");

  // Images state
  const [savedImages, setSavedImages] = useState<TradeImage[]>(trade?.images ?? []);
  const [pendingFiles, setPendingFiles] = useState<File[]>([]);
  const [pendingPreviews, setPendingPreviews] = useState<string[]>([]);
  const [dragOver, setDragOver] = useState(false);
  const [lightboxIdx, setLightboxIdx] = useState<number | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const { data: allConfluences = [] } = useConfluences();
  const { data: allRules = [] } = useRules();
  // Memoize the empty-array fallback — a fresh `[]` from destructure defaults
  // breaks the ruleChecks/setupChecks useEffects (ref changes every render →
  // infinite setState loop).
  const { data: rawRuleChecks } = useRuleChecks(trade?.id ?? 0);
  const existingChecks = useMemo(() => rawRuleChecks ?? [], [rawRuleChecks]);
  const { data: rawSetupChecks } = useSetupChecks(trade?.id ?? 0);
  const existingSetupChecks = useMemo(() => rawSetupChecks ?? [], [rawSetupChecks]);
  const { data: customEmotions = [] } = useCustomEmotions();
  const createEmotion = useCreateEmotion();
  const deleteEmotion = useDeleteEmotion();
  const [showEmotionDropdown, setShowEmotionDropdown] = useState(false);
  const [newEmotionInput, setNewEmotionInput] = useState("");
  const [addingEmotion, setAddingEmotion] = useState(false);
  const emotionRef = useRef<HTMLDivElement>(null);

  const defaultEmotions = [
    t("modal.emotionCalm"),
    t("modal.emotionFomo"),
    t("modal.emotionTilt"),
    t("modal.emotionFear"),
    t("modal.emotionGreed"),
  ];
  const allEmotions = [...defaultEmotions, ...customEmotions.map((e) => e.name)];

  // Close emotion dropdown on outside click
  useEffect(() => {
    if (!showEmotionDropdown) return;
    function handleClick(e: MouseEvent) {
      if (emotionRef.current && !emotionRef.current.contains(e.target as Node)) {
        setShowEmotionDropdown(false);
        setAddingEmotion(false);
      }
    }
    document.addEventListener("mousedown", handleClick);
    return () => document.removeEventListener("mousedown", handleClick);
  }, [showEmotionDropdown]);

  // Rule checks: map rule_id -> followed (true/false/undefined=not checked)
  const [ruleChecks, setRuleChecks] = useState<Record<number, boolean>>({});

  useEffect(() => {
    const init: Record<number, boolean> = {};
    for (const c of existingChecks) init[c.rule_id] = c.followed;
    setRuleChecks(init);
  }, [existingChecks]);

  // Setup checks: map check_item_id -> followed (true/false/undefined=not checked)
  const [setupChecks, setSetupChecks] = useState<Record<number, boolean>>({});

  useEffect(() => {
    const init: Record<number, boolean> = {};
    for (const c of existingSetupChecks) init[c.check_item_id] = c.followed;
    setSetupChecks(init);
  }, [existingSetupChecks]);

  // Clean up setup checks when setups are removed
  useEffect(() => {
    const activeItemIds = new Set(
      allConfluences
        .filter((c) => selectedConfluences.includes(c.id))
        .flatMap((c) => (c.check_items ?? []).map((i) => i.id))
    );
    setSetupChecks((prev) => {
      const next: Record<number, boolean> = {};
      for (const [k, v] of Object.entries(prev)) {
        const nk = Number(k);
        if (activeItemIds.has(nk)) next[nk] = v;
      }
      return Object.keys(next).length === Object.keys(prev).length ? prev : next;
    });
  }, [selectedConfluences, allConfluences]);

  useEffect(() => {
    if (!showConfluenceDropdown) return;
    function handler(e: MouseEvent) {
      if (confDropdownRef.current && !confDropdownRef.current.contains(e.target as Node)) setShowConfluenceDropdown(false);
    }
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [showConfluenceDropdown]);

  function set(field: string, value: string) {
    setForm((f) => ({ ...f, [field]: value }));
  }

  function toggleConfluence(id: number) {
    setSelectedConfluences((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  }

  // ── Image helpers ────────────────────────────────────────────────────────────
  function addFiles(files: File[]) {
    const imageFiles = files.filter((f) => f.type.startsWith("image/"));
    if (!imageFiles.length) return;
    setPendingFiles((prev) => [...prev, ...imageFiles]);
    imageFiles.forEach((f) => {
      const url = URL.createObjectURL(f);
      setPendingPreviews((prev) => [...prev, url]);
    });
  }

  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    addFiles(Array.from(e.dataTransfer.files));
  }, []);

  function handleFileChange(e: React.ChangeEvent<HTMLInputElement>) {
    addFiles(Array.from(e.target.files ?? []));
    e.target.value = "";
  }

  useEffect(() => {
    if (readOnly) return;
    if ((_sub?.plan || "free") === "free") return;
    function onPaste(e: ClipboardEvent) {
      const items = e.clipboardData?.items;
      if (!items) return;
      const files: File[] = [];
      for (let i = 0; i < items.length; i++) {
        const item = items[i];
        if (item.kind === "file" && item.type.startsWith("image/")) {
          const f = item.getAsFile();
          if (f) files.push(f);
        }
      }
      if (files.length > 0) {
        e.preventDefault();
        addFiles(files);
      }
    }
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, [readOnly, _sub?.plan]);

  function removePending(idx: number) {
    URL.revokeObjectURL(pendingPreviews[idx]);
    setPendingFiles((prev) => prev.filter((_, i) => i !== idx));
    setPendingPreviews((prev) => prev.filter((_, i) => i !== idx));
  }

  async function deleteImage(e: React.MouseEvent, img: TradeImage) {
    e.stopPropagation();
    try {
      await api.delete(`/trades/${trade!.id}/images/${img.id}`);
      setSavedImages((prev) => prev.filter((i) => i.id !== img.id));
    } catch (e) {
      setError(getErrorMessage(e, "modal.deleteImageError"));
    }
  }

  // ── Lightbox data (saved + pending) ─────────────────────────────────────────
  const lightboxImages = [
    ...savedImages.map((img) => ({ src: imgUrl(img.file_path) })),
    ...pendingPreviews.map((src) => ({ src })),
  ];

  // ── Submit ───────────────────────────────────────────────────────────────────
  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      // Interpret the datetime-local inputs in the selected account's TZ —
      // converted to real UTC before sending. Replaces the older `+"Z"` hack
      // that labelled wall-clock as UTC.
      const acctTz = accounts.find((a) => a.id === Number(form.account_id))?.timezone || "UTC";
      const payload = {
        account_id: Number(form.account_id),
        symbol: form.symbol.toUpperCase(),
        direction: form.direction,
        entry_price: Number(form.entry_price),
        exit_price: form.exit_price ? Number(form.exit_price) : null,
        stop_loss: form.stop_loss ? Number(form.stop_loss) : null,
        take_profit: form.take_profit ? Number(form.take_profit) : null,
        lots: Number(form.lots),
        currency: form.currency || null,
        profit_loss: form.profit_loss ? Number(form.profit_loss) : null,
        mfe: form.mfe ? Number(form.mfe) : null,
        open_time: wallClockToUtcIso(form.open_time, acctTz),
        close_time: form.close_time ? wallClockToUtcIso(form.close_time, acctTz) : null,
        notes: form.notes || null,
        emotion: form.emotion || null,
        status: trade?.status === "cancelled" ? "cancelled" : (form.close_time ? "closed" : "open"),
        confluence_ids: selectedConfluences,
        // Missed-detail fields are only meaningful for trades flagged via the
        // table badge (is_missed=true). The form still sends them so the user
        // can clear values; backend ignores them on non-missed trades.
        missed_distance: form.missed_distance || null,
        missed_entry_zone: form.missed_entry_zone || null,
        missed_outcome: form.missed_outcome || null,
      };

      let tradeId: number;
      if (trade) {
        await api.patch(`/trades/${trade.id}`, payload);
        tradeId = trade.id;
      } else {
        const resp = await api.post<Trade>("/trades/", payload);
        tradeId = resp.data.id;
      }

      // Save rule checks
      const checksToSave = Object.entries(ruleChecks).map(([rule_id, followed]) => ({
        rule_id: Number(rule_id),
        followed,
      }));
      if (checksToSave.length > 0) {
        await api.put(`/rules/checks/${tradeId}`, checksToSave);
      }
      qc.invalidateQueries({ queryKey: ["rule-checks"] });
      qc.invalidateQueries({ queryKey: ["rule-checks-bulk"] });

      // Save setup checks — only for items belonging to currently selected setups
      const activeItemIds = new Set(
        allConfluences
          .filter((c) => selectedConfluences.includes(c.id))
          .flatMap((c) => (c.check_items ?? []).map((i) => i.id))
      );
      const setupChecksToSave = Object.entries(setupChecks)
        .filter(([id]) => activeItemIds.has(Number(id)))
        .map(([check_item_id, followed]) => ({ check_item_id: Number(check_item_id), followed }));
      await api.put(`/confluences/setup-checks/${tradeId}`, setupChecksToSave);
      qc.invalidateQueries({ queryKey: ["setup-checks"] });

      // Upload pending images. The trade itself is already saved at this point,
      // so handle image failures separately — otherwise a reverse-proxy 413 on an
      // oversized file would surface the text-budget message ("delete notes…").
      if (pendingFiles.length > 0) {
        const fd = new FormData();
        pendingFiles.forEach((f) => fd.append("files", f));
        try {
          await api.post(`/trades/${tradeId}/images`, fd, {
            headers: { "Content-Type": "multipart/form-data" },
          });
        } catch (e) {
          onSaved();  // trade saved; only images failed — refresh the list
          setError(getErrorMessage(e, "modal.imageUploadError"));
          return;
        }
      }

      onSaved();
      onClose();
    } catch (err: unknown) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      if (status === 413) {
        setError(t("textBudget.exceeded"));
      } else {
        setError(getErrorMessage(err, "modal.saveError"));
      }
    } finally {
      setLoading(false);
    }
  }

  const selectedNames = allConfluences.filter((c) => selectedConfluences.includes(c.id));

  return (
    <>
      {lightboxIdx !== null && (
        <Lightbox
          images={lightboxImages}
          index={lightboxIdx}
          onClose={() => setLightboxIdx(null)}
        />
      )}

      <Dialog open={!showReplay && !showShare} onOpenChange={(open) => { if (!open && !showReplay && !showShare) onClose(); }}>
        <DialogContent className="w-[95vw] max-w-[95vw] sm:max-w-4xl max-h-[90vh] flex flex-col overflow-hidden" showCloseButton={true} fullScreenOnMobile>
          <DialogHeader>
            <DialogTitle>{trade ? t("modal.editTrade") : t("modal.newTrade")}</DialogTitle>
          </DialogHeader>

          <form onSubmit={handleSubmit} className="flex flex-col flex-1 min-h-0 overflow-hidden">
            <fieldset disabled={readOnly} className="contents">
          <div className="space-y-3 overflow-y-auto flex-1 pr-1">
            {/* ── Trade data (collapsible) ─────────────────────────────────── */}
            <div className="border border-border rounded-xl overflow-hidden">
              <div className="px-4 py-2.5">
                <span className="font-medium text-muted-foreground uppercase tracking-wide text-xs">{t("modal.tradeData")}</span>
              </div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 px-4 pb-4">
              {/* Счёт + Символ + Направление в одну строку */}
              <div className="col-span-2">
                <Label className="text-[10px] text-muted-foreground mb-0.5">{t("modal.accountLabel")}</Label>
                <Select value={form.account_id || null} onValueChange={(v) => set("account_id", v === "none" ? "" : v ?? "")}>
                  <SelectTrigger className="w-full">
                    <SelectValue placeholder={t("modal.selectAccount")}>
                      {(value) => { const acc = accounts.find(a => String(a.id) === value); return acc?.name ?? t("modal.selectAccount"); }}
                    </SelectValue>
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="none" label={t("modal.selectAccount")}>{t("modal.selectAccount")}</SelectItem>
                    {accounts.map((a) => (
                      <SelectItem key={a.id} value={String(a.id)} label={a.name}>{a.name}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div>
                <Label className="text-[10px] text-muted-foreground mb-0.5">{t("modal.symbol")}</Label>
                <Input value={form.symbol} onChange={(e) => set("symbol", e.target.value)}
                  placeholder="EURUSD" required
                  className="uppercase"
                />
              </div>
              <div>
                <Label className="text-[10px] text-muted-foreground mb-0.5">{t("modal.direction")}</Label>
                <Select value={form.direction} onValueChange={(v) => set("direction", v ?? "")}>
                  <SelectTrigger className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="buy" label={t("trades.buy")}>{t("trades.buy")}</SelectItem>
                    <SelectItem value="sell" label={t("trades.sell")}>{t("trades.sell")}</SelectItem>
                  </SelectContent>
                </Select>
              </div>

              {/* Цены — 3 колонки */}
              {[
                { key: "entry_price", labelKey: "modal.entryPrice", required: true },
                { key: "exit_price", labelKey: "modal.exitPrice" },
                { key: "stop_loss", labelKey: "modal.sl" },
                { key: "take_profit", labelKey: "modal.tp" },
                { key: "lots", labelKey: "modal.lots", required: true },
                { key: "profit_loss", labelKey: "modal.pnl" },
                { key: "mfe", labelKey: "modal.mfe" },
              ].map(({ key, labelKey, required }) => (
                <div key={key}>
                  <Label className="text-[10px] text-muted-foreground mb-0.5">{t(labelKey)}</Label>
                  <Input
                    type="number" step="any"
                    value={form[key as keyof typeof form]}
                    onChange={(e) => set(key, e.target.value)}
                    required={required}
                  />
                </div>
              ))}

              {/* Валюта P&L */}
              <div>
                <Label className="text-[10px] text-muted-foreground mb-0.5">{t("modal.currency")}</Label>
                <div className="flex gap-1">
                  {CURRENCIES.map(({ code: c }) => (
                    <button
                      key={c}
                      type="button"
                      onClick={() => set("currency", form.currency === c ? "" : c)}
                      className={`flex-1 px-1 py-1.5 rounded text-xs border transition-colors ${form.currency === c ? "border-primary bg-primary/10 font-medium" : "border-border hover:bg-accent"}`}
                    >
                      {c}
                    </button>
                  ))}
                </div>
              </div>

              {/* Время */}
              <div className="col-span-2">
                <Label className="text-[10px] text-muted-foreground mb-0.5">{t("modal.openTime")}</Label>
                <Input type="datetime-local" value={form.open_time}
                  onChange={(e) => set("open_time", e.target.value)} required
                />
              </div>
              <div className="col-span-2">
                <Label className="text-[10px] text-muted-foreground mb-0.5">{t("modal.closeTime")}</Label>
                <Input type="datetime-local" value={form.close_time}
                  onChange={(e) => set("close_time", e.target.value)}
                />
              </div>
              {/* TZ hint — show the IANA timezone of the currently-selected
                  account so the user knows what wall-clock they're entering. */}
              {(() => {
                const acctTz = accounts.find((a) => a.id === Number(form.account_id))?.timezone;
                if (!acctTz) return null;
                return (
                  <div className="col-span-2 sm:col-span-4 text-[10px] text-muted-foreground -mt-1">
                    {t("modal.timeTzHint", { tz: acctTz })}
                  </div>
                );
              })()}
            </div>
            </div>

            {/* ── Main fields ──────────────────────────────────────────────── */}
            <div className="grid grid-cols-1 sm:grid-cols-5 gap-2">
              {/* Конфлюэнсы */}
              <div className="sm:col-span-4">
                <Label className="text-xs text-muted-foreground mb-1">{t("modal.confluences")}</Label>
                <div className="relative" ref={confDropdownRef}>
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => setShowConfluenceDropdown((v) => !v)}
                    className="w-full justify-between h-auto min-h-[2.25rem] px-3 py-2 text-sm text-left"
                  >
                    {selectedNames.length === 0 ? (
                      <span className="text-muted-foreground">{t("modal.selectConfluences")}</span>
                    ) : (
                      <div className="flex flex-wrap gap-1">
                        {selectedNames.map((c) => (
                          <Badge
                            key={c.id}
                            variant="outline"
                            className="gap-1 px-2 py-0.5 text-xs font-medium"
                            style={{ backgroundColor: c.color + "33", color: c.color, borderColor: c.color + "55" }}
                          >
                            <span className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: c.color }} />
                            {c.name}
                          </Badge>
                        ))}
                      </div>
                    )}
                    <ChevronDown size={14} className="text-muted-foreground flex-shrink-0 ml-2" />
                  </Button>

                  {showConfluenceDropdown && (
                    <div className="absolute z-10 mt-1 w-full bg-popover border border-border rounded-lg shadow-xl max-h-52 overflow-y-auto">
                      {allConfluences.length === 0 ? (
                        <p className="px-3 py-3 text-sm text-muted-foreground">
                          {t("modal.noConfluences")}
                        </p>
                      ) : (
                        allConfluences.map((c) => {
                          const selected = selectedConfluences.includes(c.id);
                          return (
                            <button
                              key={c.id}
                              type="button"
                              onClick={() => toggleConfluence(c.id)}
                              className={`w-full flex items-center gap-2 px-3 py-2 text-sm text-left hover:bg-muted transition-colors ${
                                selected ? "bg-muted/50" : ""
                              }`}
                            >
                              <div className="w-3 h-3 rounded-full flex-shrink-0" style={{ backgroundColor: c.color }} />
                              <span className="flex-1">{c.name}</span>
                              {selected && <span className="text-blue-400 text-xs">&#10003;</span>}
                            </button>
                          );
                        })
                      )}
                    </div>
                  )}
                </div>
              </div>

              {/* Эмоции */}
              <div className="col-span-1 relative" ref={emotionRef}>
                <Label className="text-xs text-muted-foreground mb-1">{t("modal.emotion")}</Label>
                <button
                  type="button"
                  onClick={() => !readOnly && setShowEmotionDropdown((v) => !v)}
                  className={`w-full flex items-center justify-between px-3 py-2 rounded-lg border text-sm text-left transition-colors ${
                    form.emotion ? "text-foreground" : "text-muted-foreground"
                  } ${showEmotionDropdown ? "border-primary ring-1 ring-primary" : "border-border"} bg-card`}
                >
                  <span className="flex-1 truncate">{form.emotion || t("modal.emotionPlaceholder")}</span>
                  {form.emotion && !readOnly ? (
                    <span
                      role="button"
                      onClick={(e) => { e.stopPropagation(); set("emotion", ""); }}
                      className="shrink-0 ml-1 p-0.5 rounded hover:bg-muted text-muted-foreground hover:text-foreground"
                    >
                      <X size={12} />
                    </span>
                  ) : (
                    <ChevronDown size={14} className={`shrink-0 ml-2 transition-transform ${showEmotionDropdown ? "rotate-180" : ""}`} />
                  )}
                </button>
                {showEmotionDropdown && (
                  <div className="absolute left-0 right-0 top-full mt-1 z-30 rounded-lg border border-border bg-popover shadow-lg overflow-hidden max-h-[220px] overflow-y-auto">
                    {allEmotions.map((emo) => {
                      const isCustom = customEmotions.some((c) => c.name === emo);
                      return (
                        <div key={emo} className="flex items-center group">
                          <button
                            type="button"
                            onClick={() => { set("emotion", emo); setShowEmotionDropdown(false); }}
                            className={`flex-1 text-left px-3 py-2 text-sm hover:bg-muted/50 transition-colors ${
                              form.emotion === emo ? "text-primary font-medium" : ""
                            }`}
                          >
                            {emo}
                          </button>
                          {isCustom && (
                            <button
                              type="button"
                              onClick={async () => {
                                const custom = customEmotions.find((c) => c.name === emo);
                                if (custom) await deleteEmotion.mutateAsync(custom.id).catch(() => {});
                                if (form.emotion === emo) set("emotion", "");
                              }}
                              className="opacity-0 group-hover:opacity-100 px-2 text-red-400 hover:text-red-300"
                            >
                              <Trash2 size={12} />
                            </button>
                          )}
                        </div>
                      );
                    })}
                    {/* Add new */}
                    {addingEmotion ? (
                      <div className="flex items-center gap-1 px-2 py-1.5 border-t border-border">
                        <Input
                          value={newEmotionInput}
                          onChange={(e) => setNewEmotionInput(e.target.value)}
                          placeholder={t("modal.emotionAddPlaceholder")}
                          className="h-7 text-sm"
                          autoFocus
                          onKeyDown={async (e) => {
                            if (e.key === "Enter" && newEmotionInput.trim()) {
                              e.preventDefault();
                              const name = newEmotionInput.trim();
                              await createEmotion.mutateAsync(name).catch(() => {});
                              set("emotion", name);
                              setNewEmotionInput("");
                              setAddingEmotion(false);
                              setShowEmotionDropdown(false);
                            }
                            if (e.key === "Escape") { setAddingEmotion(false); setNewEmotionInput(""); }
                          }}
                        />
                        <Button
                          type="button"
                          size="sm"
                          className="h-7 px-2"
                          disabled={!newEmotionInput.trim() || createEmotion.isPending}
                          onClick={async () => {
                            const name = newEmotionInput.trim();
                            if (!name) return;
                            await createEmotion.mutateAsync(name).catch(() => {});
                            set("emotion", name);
                            setNewEmotionInput("");
                            setAddingEmotion(false);
                            setShowEmotionDropdown(false);
                          }}
                        >
                          <Plus size={12} />
                        </Button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setAddingEmotion(true)}
                        className="w-full flex items-center gap-2 px-3 py-2 text-sm text-muted-foreground hover:bg-muted/50 transition-colors border-t border-border"
                      >
                        <Plus size={12} />
                        {t("modal.emotionAddNew")}
                      </button>
                    )}
                  </div>
                )}
              </div>

            </div>

            {/* ── Промах ─────────────────────────────────────────────────────
                Shown only when the trade is flagged as missed via the table
                badge. Lets the trader specify how far price was from entry
                and which of six post-cancel scenarios played out. */}
            {trade?.is_missed && (
              <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-3 py-2.5 space-y-2.5">
                <div className="flex items-center justify-between gap-x-4 gap-y-2 flex-wrap">
                  {/* Left: section label + distance segmented control */}
                  <div className="flex items-center gap-3">
                    <Label className="text-xs text-amber-300 font-medium shrink-0">{t("trades.missedSection")}</Label>
                    <div className="inline-flex rounded-md border border-border overflow-hidden">
                      {(["close", "normal", "far"] as const).map((v) => {
                        const selected = form.missed_distance === v;
                        return (
                          <button
                            key={v}
                            type="button"
                            onClick={() => set("missed_distance", selected ? "" : v)}
                            className={`px-2.5 py-1 text-xs transition-colors border-r border-border last:border-r-0 ${
                              selected
                                ? "bg-amber-500/15 text-amber-300"
                                : "bg-background text-muted-foreground hover:bg-muted/50 hover:text-foreground"
                            }`}
                          >
                            {t(`trades.missedDistance.${v}`)}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                  {/* Right: entry-zone label + segmented control */}
                  <div className="flex items-center gap-2">
                    <Label className="text-xs text-muted-foreground shrink-0">{t("trades.missedEntryZone")}</Label>
                    <div className="inline-flex rounded-md border border-border overflow-hidden">
                      {(["early", "mid", "end"] as const).map((v) => {
                        const selected = form.missed_entry_zone === v;
                        return (
                          <button
                            key={v}
                            type="button"
                            onClick={() => set("missed_entry_zone", selected ? "" : v)}
                            className={`px-2.5 py-1 text-xs transition-colors border-r border-border last:border-r-0 ${
                              selected
                                ? "bg-amber-500/15 text-amber-300"
                                : "bg-background text-muted-foreground hover:bg-muted/50 hover:text-foreground"
                            }`}
                          >
                            {t(`trades.missedEntryZone.${v}`)}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                </div>
                {/* Each group's flex-grow is proportional to its icon count
                    so all six icons end up the same width and the row fills
                    horizontally. */}
                <div className="flex gap-x-3">
                  {/* Order chosen so the icons read a → b → c → d → e → f. */}
                  {(["stalled", "sl", "profit"] as const).map((group) => {
                    const items = MISSED_OUTCOMES.filter((o) => o.group === group);
                    return (
                      <div key={group} className="min-w-0" style={{ flexGrow: items.length, flexBasis: 0 }}>
                        <div className="text-[10px] uppercase tracking-wide text-muted-foreground mb-1">
                          {t(`trades.missedOutcome${group === "stalled" ? "Stalled" : group === "profit" ? "Profit" : "Sl"}Group`)}
                        </div>
                        <div className="flex gap-1.5">
                          {items.map((o) => {
                            const selected = form.missed_outcome === o.id;
                            return (
                              <Tooltip key={o.id}>
                                <TooltipTrigger
                                  render={
                                    <button
                                      type="button"
                                      onClick={() => set("missed_outcome", selected ? "" : o.id)}
                                      className={`flex-1 min-w-0 p-1.5 rounded-md border transition-colors ${
                                        selected
                                          ? "border-amber-500 bg-amber-500/15 text-amber-300"
                                          : "border-border bg-background text-muted-foreground hover:border-amber-500/50 hover:text-foreground"
                                      }`}
                                      aria-label={t(`trades.missedOutcome${o.id.toUpperCase()}`)}
                                    >
                                      <MissedOutcomeIcon d={o.path} selected={selected} flipped={form.direction === "sell"} />
                                    </button>
                                  }
                                />
                                <TooltipContent>{t(`trades.missedOutcome${o.id.toUpperCase()}`)}</TooltipContent>
                              </Tooltip>
                            );
                          })}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Заметки */}
            <div>
              <Label className="text-xs text-muted-foreground mb-1">{t("modal.notes")}</Label>
              <textarea value={form.notes} onChange={(e) => { set("notes", e.target.value); e.target.style.height = "auto"; e.target.style.height = e.target.scrollHeight + "px"; }}
                ref={(el) => { if (el) { el.style.height = "auto"; el.style.height = el.scrollHeight + "px"; } }}
                rows={2} placeholder={t("modal.notesPlaceholder")}
                className="w-full bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-ring resize-none overflow-hidden"
              />
            </div>

            <Separator />

            {/* ── Чеклист правил ──────────────────────────────────────────────── */}
            {allRules.length > 0 && (
              <div>
                <div className="flex items-center gap-1.5 mb-2">
                  <Label className="text-xs text-muted-foreground">{t("modal.ruleChecklist")}</Label>
                  <TooltipProvider>
                    <Tooltip>
                      <TooltipTrigger render={<HelpCircle size={12} className="text-muted-foreground cursor-help" />} />
                      <TooltipContent>{t("modal.ruleHint")}</TooltipContent>
                    </Tooltip>
                  </TooltipProvider>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                  {allRules.map((rule) => {
                    const val = ruleChecks[rule.id];
                    const cycle = () => {
                      if (readOnly) return;
                      setRuleChecks((p) => {
                        if (val === undefined) return { ...p, [rule.id]: true };
                        if (val === true) return { ...p, [rule.id]: false };
                        const n = { ...p }; delete n[rule.id]; return n;
                      });
                    };
                    return (
                      <button
                        key={rule.id}
                        type="button"
                        onClick={cycle}
                        className={`flex items-center gap-2 rounded-lg px-2.5 py-1.5 text-left transition-colors ${
                          val === true ? "bg-green-900/30 border border-green-500/30 text-green-400" :
                          val === false ? "bg-red-900/30 border border-red-500/30 text-red-400" :
                          "bg-muted/40 border border-transparent text-muted-foreground hover:bg-muted/60"
                        }`}
                      >
                        <div className="w-1.5 h-1.5 rounded-full flex-shrink-0" style={{ background: rule.color }} />
                        <span className="flex-1 text-xs truncate">{rule.name}</span>
                        {val === true && <span className="text-[11px] flex-shrink-0">&#10003;</span>}
                        {val === false && <span className="text-[11px] flex-shrink-0">&#10007;</span>}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            {/* ── Чеклист сетапов: своя колонка на каждый выбранный сетап ────── */}
            {(() => {
              const setupGroups = allConfluences.filter(
                (c) => selectedConfluences.includes(c.id) && c.check_items?.length > 0,
              );
              if (setupGroups.length === 0) return null;
              // One setup keeps the 2-column item grid; 2+ setups get a column
              // each (max 3 per row, the rest wrap).
              const single = setupGroups.length === 1;
              const columns = single ? "" : setupGroups.length === 2 ? "sm:grid-cols-2" : "sm:grid-cols-3";
              const renderItem = (item: CheckItem, color: string) => {
                const val = setupChecks[item.id];
                const cycle = () => {
                  if (readOnly) return;
                  setSetupChecks((p) => {
                    if (val === undefined) return { ...p, [item.id]: true };
                    if (val === true) return { ...p, [item.id]: false };
                    const n = { ...p }; delete n[item.id]; return n;
                  });
                };
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={cycle}
                    className={`flex items-center gap-2 rounded-lg px-2.5 py-1.5 text-left transition-colors ${
                      val === true ? "bg-green-900/30 border border-green-500/30 text-green-400" :
                      val === false ? "bg-red-900/30 border border-red-500/30 text-red-400" :
                      "bg-muted/40 border border-transparent text-muted-foreground hover:bg-muted/60"
                    }`}
                  >
                    <div className="w-1.5 h-1.5 rounded-full flex-shrink-0" style={{ background: color }} />
                    <span className="flex-1 text-xs truncate">{item.name}</span>
                    {val === true && <span className="text-[11px] flex-shrink-0">&#10003;</span>}
                    {val === false && <span className="text-[11px] flex-shrink-0">&#10007;</span>}
                  </button>
                );
              };
              return (
                <div>
                  <div className="flex items-center gap-1.5 mb-2">
                    <Label className="text-xs text-muted-foreground">{t("modal.setupChecklist")}</Label>
                    <TooltipProvider>
                      <Tooltip>
                        <TooltipTrigger render={<HelpCircle size={12} className="text-muted-foreground cursor-help" />} />
                        <TooltipContent>{t("modal.setupCheckHint")}</TooltipContent>
                      </Tooltip>
                    </TooltipProvider>
                  </div>
                  <div className={`grid grid-cols-1 gap-3 ${columns}`}>
                    {setupGroups.map((c) => (
                      <div key={c.id} role="group" aria-label={c.name} className="min-w-0">
                        <div className="flex items-center gap-1.5 mb-1.5 text-xs font-medium text-foreground/80">
                          <span className="w-2 h-2 rounded-full flex-shrink-0" style={{ background: c.color }} />
                          <span className="truncate">{c.name}</span>
                        </div>
                        <div className={`grid grid-cols-1 gap-1.5 ${single ? "sm:grid-cols-2" : ""}`}>
                          {c.check_items.map((item) => renderItem(item, c.color))}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              );
            })()}

            <Separator />

            {/* ── Фотографии (Pro only) ────────────────────────────────────── */}
            {(_sub?.plan || "free") === "free" ? (
            <div className="relative">
              <div className="pointer-events-none select-none opacity-40">
                <Label className="text-xs text-muted-foreground mb-2">{t("modal.photos")}</Label>
                <div className="border-2 border-dashed rounded-lg px-4 py-5 text-center border-border">
                  <Upload size={20} className="mx-auto mb-1.5 text-muted-foreground" />
                  <p className="text-sm text-muted-foreground">{t("modal.dropPhotos")}</p>
                </div>
              </div>
              <div className="absolute inset-0 flex items-center justify-center">
                <button onClick={() => usePaywallStore.getState().show("screenshots")} className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-primary/10 border border-primary/20 text-xs text-primary font-medium hover:bg-primary/20 transition-colors">
                  <Lock size={12} />
                  {t("paywall.upgrade")}
                </button>
              </div>
            </div>
            ) : (
            <div>
              <Label className="text-xs text-muted-foreground mb-2">{t("modal.photos")}</Label>

              {/* Existing + pending thumbnails */}
              {(savedImages.length > 0 || pendingPreviews.length > 0) && (
                <div className="flex flex-wrap gap-2 mb-3">
                  {savedImages.map((img, i) => (
                    <div key={img.id} className="relative group w-20 h-20 flex-shrink-0">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={imgUrl(img.file_path)}
                        alt=""
                        className="w-full h-full object-cover rounded-lg border border-border cursor-pointer"
                        onClick={() => setLightboxIdx(i)}
                      />
                      <div className="absolute inset-0 bg-black/0 group-hover:bg-black/40 rounded-lg transition-colors flex items-center justify-center gap-1 opacity-0 group-hover:opacity-100">
                        <Button
                          type="button" size="icon-xs" variant="ghost"
                          onClick={(e) => { e.stopPropagation(); setLightboxIdx(i); }}
                          className="bg-black/60 text-white hover:bg-black/80"
                        >
                          <ZoomIn size={14} />
                        </Button>
                        <Button
                          type="button" size="icon-xs" variant="destructive"
                          onClick={(e) => deleteImage(e, img)}
                          className="bg-red-600/80 text-white hover:bg-red-700"
                        >
                          <Trash2 size={14} />
                        </Button>
                      </div>
                    </div>
                  ))}

                  {pendingPreviews.map((src, i) => (
                    <div key={i} className="relative group w-20 h-20 flex-shrink-0">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={src}
                        alt=""
                        className="w-full h-full object-cover rounded-lg border border-blue-700/60 cursor-pointer"
                        onClick={() => setLightboxIdx(savedImages.length + i)}
                      />
                      <Badge variant="default" className="absolute top-0.5 right-0.5 text-[9px] px-1">new</Badge>
                      <div className="absolute inset-0 bg-black/0 group-hover:bg-black/40 rounded-lg transition-colors flex items-center justify-center opacity-0 group-hover:opacity-100">
                        <Button
                          type="button" size="icon-xs" variant="destructive"
                          onClick={() => removePending(i)}
                          className="bg-red-600/80 text-white hover:bg-red-700"
                        >
                          <Trash2 size={14} />
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {/* Drop zone */}
              <div
                onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
                onDragLeave={() => setDragOver(false)}
                onDrop={handleDrop}
                onClick={() => fileInputRef.current?.click()}
                className={`border-2 border-dashed rounded-lg px-4 py-5 text-center cursor-pointer transition-colors ${
                  dragOver
                    ? "border-blue-500 bg-blue-500/10"
                    : "border-border hover:border-muted-foreground hover:bg-muted/40"
                }`}
              >
                <Upload size={20} className="mx-auto mb-1.5 text-muted-foreground" />
                <p className="text-sm text-muted-foreground">
                  {t("modal.dropPhotos")} <span className="text-blue-400">{t("modal.selectFiles")}</span>
                </p>
                <p className="text-xs text-muted-foreground/60 mt-0.5">PNG, JPG, WebP, GIF · {t("modal.pasteHint")}</p>
              </div>
              <input
                ref={fileInputRef}
                type="file"
                accept="image/*"
                multiple
                className="hidden"
                onChange={handleFileChange}
              />
            </div>
            )}

          </div>

            <Separator className="my-4 shrink-0" />

            <div className="flex items-center justify-between shrink-0">
              <div className="flex items-center gap-3">
                {canShareTrade(trade) && (
                  <Button type="button" variant="outline" onClick={() => setShowShare(true)}>
                    <Share2 size={14} className="mr-1.5" />
                    {t("share.button")}
                  </Button>
                )}
                {readOnly && !isMentorView ? (
                  <div className="flex items-center gap-2 text-muted-foreground text-sm">
                    <Lock size={14} />
                    {t("plan.required", { plan: "PRO" })}
                  </div>
                ) : error ? <p className="text-red-400 text-sm">{error}</p> : null}
              </div>
              <div className="flex gap-3">
                {replayActive && (
                  <Button type="button" variant="outline" onClick={() => setShowReplay(true)}>
                    <Play size={14} className="mr-1.5" />
                    {t("replay.button")}
                  </Button>
                )}
                {replayLocked && (
                  <TooltipProvider>
                    <Tooltip>
                      <TooltipTrigger
                        render={
                          <Button
                            type="button"
                            variant="outline"
                            onClick={() => usePaywallStore.getState().show("replay")}
                          >
                            <Lock size={14} className="mr-1.5" />
                            {t("replay.button")}
                          </Button>
                        }
                      />
                      <TooltipContent>{t("plan.required", { plan: "PRO" })}</TooltipContent>
                    </Tooltip>
                  </TooltipProvider>
                )}
                <Button type="button" variant="ghost" onClick={onClose}>
                  {readOnly ? t("modal.cancel") : t("modal.cancel")}
                </Button>
                {!readOnly && (
                  <Button type="submit" disabled={loading}>
                    {loading ? t("modal.saving") : t("modal.save")}
                  </Button>
                )}
              </div>
            </div>
            </fieldset>
          </form>
        </DialogContent>
      </Dialog>
      {trade && (
        <ReplayModal
          trade={trade}
          open={showReplay}
          onClose={() => setShowReplay(false)}
        />
      )}
      {showShare && canShareTrade(trade) && (
        <ShareCardModal
          trade={trade}
          open={showShare}
          onClose={() => setShowShare(false)}
        />
      )}
    </>
  );
}
