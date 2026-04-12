"use client";
import { useState, useRef, useCallback, useEffect } from "react";
import api from "@/lib/api";
import { Trade, Account, TradeImage } from "@/lib/types";
import { ChevronDown, Upload, Trash2, ZoomIn, ChevronLeft, ChevronRight, X, Plus } from "lucide-react";
import { useConfluences, useRules, useRuleChecks, useSaveRuleChecks, useMySubscription, useCustomEmotions, useCreateEmotion, useDeleteEmotion } from "@/lib/queries";
import { Lock } from "lucide-react";
import { useT } from "@/lib/useT";
import { usePaywallStore } from "@/store/paywall";
import { useMentorStore } from "@/store/mentor";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

interface Props {
  trade: Trade | null;
  accounts: Account[];
  onClose: () => void;
  onSaved: () => void;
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
  execution_score: "",
  timeframe: "",
  entry_quality: "",
  exit_reason: "",
  market_context: "",
  session: "",
  classification: "",
  status_class: "",
  source: "",
};

function toFormValues(t: Trade) {
  return {
    account_id: String(t.account_id),
    symbol: t.symbol,
    direction: t.direction,
    entry_price: String(t.entry_price),
    exit_price: t.exit_price != null ? String(t.exit_price) : "",
    stop_loss: t.stop_loss != null ? String(t.stop_loss) : "",
    take_profit: t.take_profit != null ? String(t.take_profit) : "",
    lots: String(t.lots),
    currency: t.currency || "",
    profit_loss: t.profit_loss != null ? String(t.profit_loss) : "",
    mfe: t.mfe != null ? String(t.mfe) : "",
    open_time: t.open_time.slice(0, 16),
    close_time: t.close_time ? t.close_time.slice(0, 16) : "",
    notes: t.notes || "",
    emotion: t.emotion || "",
    execution_score: t.execution_score != null ? String(t.execution_score) : "",
    timeframe: t.timeframe || "",
    entry_quality: t.entry_quality || "",
    exit_reason: t.exit_reason || "",
    market_context: t.market_context || "",
    session: t.session || "",
    classification: t.classification || "",
    status_class: t.status_class || "",
    source: t.source || "",
  };
}

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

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
export default function TradeModal({ trade, accounts, onClose, onSaved }: Props) {
  const t = useT();
  const { data: _sub } = useMySubscription();
  const isMentorView = !!useMentorStore((s) => s.viewingStudentId);
  const readOnly = isMentorView || (trade != null && (_sub?.plan || "free") === "free");
  const [form, setForm] = useState(trade ? toFormValues(trade) : emptyForm);
  const [selectedConfluences, setSelectedConfluences] = useState<number[]>(
    trade?.confluences?.map((c) => c.id) ?? []
  );
  const [showConfluenceDropdown, setShowConfluenceDropdown] = useState(false);
  const [loading, setLoading] = useState(false);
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
  const { data: existingChecks = [] } = useRuleChecks(trade?.id ?? 0);
  const saveChecks = useSaveRuleChecks(trade?.id ?? 0);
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
    if (existingChecks.length > 0) {
      const init: Record<number, boolean> = {};
      for (const c of existingChecks) init[c.rule_id] = c.followed;
      setRuleChecks(init);
    }
  }, [existingChecks]);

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
    } catch {
      setError(t("modal.deleteImageError"));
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
        open_time: new Date(form.open_time).toISOString(),
        close_time: form.close_time ? new Date(form.close_time).toISOString() : null,
        notes: form.notes || null,
        emotion: form.emotion || null,
        execution_score: form.execution_score ? Number(form.execution_score) : null,
        timeframe: form.timeframe || null,
        entry_quality: form.entry_quality || null,
        exit_reason: form.exit_reason || null,
        market_context: form.market_context || null,
        session: form.session || null,
        classification: form.classification || null,
        status_class: form.status_class || null,
        source: form.source || null,
        status: trade?.status === "cancelled" ? "cancelled" : (form.close_time ? "closed" : "open"),
        confluence_ids: selectedConfluences,
      };

      let tradeId: number;
      if (trade) {
        await api.patch(`/trades/${trade.id}`, payload);
        tradeId = trade.id;
      } else {
        const resp = await api.post<Trade>("/trades/", payload);
        tradeId = resp.data.id;
      }

      // Save rule checks (only for existing trades with ID)
      const checksToSave = Object.entries(ruleChecks).map(([rule_id, followed]) => ({
        rule_id: Number(rule_id),
        followed,
      }));
      if (checksToSave.length > 0) {
        await api.put(`/rules/checks/${tradeId}`, checksToSave);
      }

      // Upload pending images
      if (pendingFiles.length > 0) {
        const fd = new FormData();
        pendingFiles.forEach((f) => fd.append("files", f));
        await api.post(`/trades/${tradeId}/images`, fd, {
          headers: { "Content-Type": "multipart/form-data" },
        });
      }

      onSaved();
      onClose();
    } catch (err: unknown) {
      const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      setError(typeof msg === "string" ? msg : t("modal.saveError"));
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

      <Dialog open={true} onOpenChange={(open) => { if (!open) onClose(); }}>
        <DialogContent className="w-[95vw] max-w-[95vw] sm:max-w-4xl max-h-[90vh] flex flex-col overflow-hidden" showCloseButton={true}>
          <DialogHeader>
            <DialogTitle>{trade ? t("modal.editTrade") : t("modal.newTrade")}</DialogTitle>
          </DialogHeader>

          <form onSubmit={handleSubmit} className="flex flex-col flex-1 min-h-0 overflow-hidden">
            <fieldset disabled={readOnly} className="contents">
          <div className="space-y-3 overflow-y-auto flex-1 pr-1">
            {/* ── Compact top block ──────────────────────────────────────────── */}
            <div className="grid grid-cols-4 gap-2">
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
                  {["USD", "RUB", "EUR"].map((c) => (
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

              {/* Конфлюэнсы */}
              <div className="col-span-4">
                <Label className="text-xs text-muted-foreground mb-1">{t("modal.confluences")}</Label>
                <div className="relative">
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
              <div className="col-span-4 relative" ref={emotionRef}>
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

              {/* Оценка исполнения */}
              <div className="col-span-4">
                <Label className="text-xs text-muted-foreground mb-2">{t("modal.executionScore")}</Label>
                <div className="flex gap-2">
                  {[1, 2, 3, 4, 5].map((score) => {
                    const labels = ["", t("modal.scoreBad"), t("modal.scoreWeak"), t("modal.scoreOk"), t("modal.scoreGood"), t("modal.scoreGreat")];
                    const colors = ["", "bg-red-600", "bg-orange-600", "bg-yellow-600", "bg-blue-600", "bg-green-600"];
                    const selected = form.execution_score === String(score);
                    return (
                      <Button
                        key={score}
                        type="button"
                        variant={selected ? "default" : "outline"}
                        onClick={() => set("execution_score", selected ? "" : String(score))}
                        className={`flex-1 py-2 h-auto flex-col ${
                          selected ? `${colors[score]} border-transparent text-white hover:opacity-90` : ""
                        }`}
                      >
                        <div>{score}</div>
                        <div className="text-xs opacity-70">{labels[score]}</div>
                      </Button>
                    );
                  })}
                </div>
              </div>

              {/* Класс сделки */}
              <div className="col-span-4">
                <Label className="text-[10px] text-muted-foreground mb-0.5">{t("modal.class")}</Label>
                <div className="flex gap-1">
                  {[
                    { v: "A+", label: "A+", cls: "bg-green-600" },
                    { v: "A",  label: "A",  cls: "bg-emerald-600" },
                    { v: "B",  label: "B",  cls: "bg-yellow-600" },
                    { v: "C",  label: "C",  cls: "bg-red-600" },
                  ].map(({ v, label, cls }) => {
                    const selected = form.classification === v;
                    return (
                      <Badge key={v}
                        variant={selected ? "default" : "outline"}
                        className={`flex-1 justify-center cursor-pointer py-2 text-sm font-medium transition-colors ${
                          selected ? `${cls} border-transparent text-white` : "text-muted-foreground hover:text-foreground"
                        }`}
                        onClick={() => set("classification", selected ? "" : v)}
                      >{label}</Badge>
                    );
                  })}
                </div>
              </div>
            </div>

            {/* Заметки */}
            <div>
              <Label className="text-xs text-muted-foreground mb-1">{t("modal.notes")}</Label>
              <textarea value={form.notes} onChange={(e) => set("notes", e.target.value)}
                rows={2} placeholder={t("modal.notesPlaceholder")}
                className="w-full bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-ring resize-none"
              />
            </div>

            <Separator />

            {/* ── Контекст сделки (для анализа / бота) ───────────────────────── */}
            <div className="space-y-3 border border-border rounded-xl p-4">
              <p className="text-xs font-medium text-muted-foreground uppercase tracking-wide">{t("modal.tradeContext")}</p>

              {/* Таймфрейм */}
              <div>
                <Label className="text-xs text-muted-foreground mb-1.5">{t("modal.timeframe")}</Label>
                <div className="flex flex-wrap gap-1.5">
                  {["M1","M5","M15","M30","H1","H4","D1","W1"].map((tf) => (
                    <Button key={tf} type="button" size="sm"
                      variant={form.timeframe === tf ? "default" : "outline"}
                      onClick={() => set("timeframe", form.timeframe === tf ? "" : tf)}
                      className="px-2.5 py-1 text-xs font-medium"
                    >{tf}</Button>
                  ))}
                </div>
              </div>

              {/* Качество входа */}
              <div>
                <Label className="text-xs text-muted-foreground mb-1.5">{t("modal.entryQuality")}</Label>
                <div className="flex gap-1.5">
                  {[
                    { v: "exact",  label: t("modal.entryExact"),   cls: "text-green-400" },
                    { v: "ok",     label: t("modal.entryOk"),      cls: "text-blue-400"  },
                    { v: "early",  label: t("modal.entryEarly"),           cls: "text-yellow-400"},
                    { v: "late",   label: t("modal.entryLate"),         cls: "text-red-400"   },
                  ].map(({ v, label, cls }) => (
                    <Button key={v} type="button" size="sm"
                      variant={form.entry_quality === v ? "default" : "outline"}
                      onClick={() => set("entry_quality", form.entry_quality === v ? "" : v)}
                      className={`flex-1 py-1.5 text-xs ${
                        form.entry_quality === v ? `${cls} font-medium` : ""
                      }`}
                    >{label}</Button>
                  ))}
                </div>
              </div>

              {/* Причина выхода */}
              <div>
                <Label className="text-xs text-muted-foreground mb-1.5">{t("modal.exitReason")}</Label>
                <div className="flex flex-wrap gap-1.5">
                  {[
                    { v: "hit_tp",        label: "Hit TP",                    cls: "text-green-400" },
                    { v: "hit_sl",        label: "Hit SL",                    cls: "text-red-400"   },
                    { v: "manual_profit", label: t("modal.exitManualProfit"), cls: "text-blue-400"  },
                    { v: "manual_fear",   label: t("modal.exitManualFear"),   cls: "text-yellow-400"},
                    { v: "manual_other",  label: t("modal.exitManualOther"),  cls: "text-muted-foreground"  },
                  ].map(({ v, label, cls }) => (
                    <Button key={v} type="button" size="sm"
                      variant={form.exit_reason === v ? "default" : "outline"}
                      onClick={() => set("exit_reason", form.exit_reason === v ? "" : v)}
                      className={`px-2.5 py-1.5 text-xs ${
                        form.exit_reason === v ? `${cls} font-medium` : ""
                      }`}
                    >{label}</Button>
                  ))}
                </div>
              </div>

              {/* Рыночный контекст */}
              <div>
                <Label className="text-xs text-muted-foreground mb-1.5">{t("modal.marketContext")}</Label>
                <div className="flex gap-1.5">
                  {[
                    { v: "trend",     label: t("modal.trend")     },
                    { v: "flat",      label: t("modal.flat")      },
                    { v: "reversal",  label: t("modal.reversal")  },
                    { v: "breakout",  label: t("modal.breakout")  },
                  ].map(({ v, label }) => (
                    <Button key={v} type="button" size="sm"
                      variant={form.market_context === v ? "default" : "outline"}
                      onClick={() => set("market_context", form.market_context === v ? "" : v)}
                      className="flex-1 py-1.5 text-xs"
                    >{label}</Button>
                  ))}
                </div>
              </div>

              {/* Сессия */}
              <div>
                <Label className="text-xs text-muted-foreground mb-1.5">{t("modal.session")}</Label>
                <div className="flex gap-1.5">
                  {[
                    { v: "asian",      label: t("modal.sessionAsian")    },
                    { v: "london",     label: t("modal.sessionLondon")   },
                    { v: "new_york",   label: t("modal.sessionNY")       },
                    { v: "london_ny",  label: t("modal.sessionOverlap")  },
                  ].map(({ v, label }) => (
                    <Button key={v} type="button" size="sm"
                      variant={form.session === v ? "default" : "outline"}
                      onClick={() => set("session", form.session === v ? "" : v)}
                      className="flex-1 py-1.5 text-xs"
                    >{label}</Button>
                  ))}
                </div>
              </div>
            </div>

            <Separator />

            {/* ── Чеклист правил ──────────────────────────────────────────────── */}
            {allRules.length > 0 && (
              <div>
                <Label className="text-xs text-muted-foreground mb-2">{t("modal.ruleChecklist")}</Label>
                <div className="space-y-2">
                  {allRules.map((rule) => {
                    const val = ruleChecks[rule.id];
                    return (
                      <div key={rule.id} className="flex items-center gap-3 bg-muted/40 rounded-lg px-3 py-2">
                        <div className="w-2 h-2 rounded-full flex-shrink-0" style={{ background: rule.color }} />
                        <span className="flex-1 text-sm">{rule.name}</span>
                        <div className="flex gap-1">
                          <Button
                            type="button" size="xs"
                            variant={val === true ? "default" : "outline"}
                            onClick={() => setRuleChecks((p) => ({ ...p, [rule.id]: true }))}
                            className={val === true ? "bg-green-600 text-white hover:bg-green-700" : ""}
                          >&#10003; {t("rules.followed")}</Button>
                          <Button
                            type="button" size="xs"
                            variant={val === false ? "destructive" : "outline"}
                            onClick={() => setRuleChecks((p) => ({ ...p, [rule.id]: false }))}
                            className={val === false ? "bg-red-600 text-white hover:bg-red-700" : ""}
                          >&#10007; {t("rules.violated")}</Button>
                          {val !== undefined && (
                            <Button
                              type="button" size="xs" variant="ghost"
                              onClick={() => setRuleChecks((p) => { const n = { ...p }; delete n[rule.id]; return n; })}
                              className="text-muted-foreground hover:text-foreground"
                            >&times;</Button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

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
                <p className="text-xs text-muted-foreground/60 mt-0.5">PNG, JPG, WebP, GIF</p>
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
              {readOnly && !isMentorView ? (
                <div className="flex items-center gap-2 text-muted-foreground text-sm">
                  <Lock size={14} />
                  {t("plan.required", { plan: "PRO" })}
                </div>
              ) : error ? <p className="text-red-400 text-sm">{error}</p> : <div />}
              <div className="flex gap-3">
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
    </>
  );
}
