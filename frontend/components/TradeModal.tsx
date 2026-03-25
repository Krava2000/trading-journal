"use client";
import { useState, useRef, useCallback, useEffect } from "react";
import api from "@/lib/api";
import { Trade, Account, TradeImage } from "@/lib/types";
import { X, ChevronDown, Upload, Trash2, ZoomIn, ChevronLeft, ChevronRight } from "lucide-react";
import { useConfluences, useRules, useRuleChecks, useSaveRuleChecks } from "@/lib/queries";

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
      <button
        onClick={onClose}
        className="absolute top-4 right-4 text-white/70 hover:text-white"
      >
        <X size={28} />
      </button>

      {images.length > 1 && (
        <>
          <button
            onClick={prev}
            className="absolute left-4 text-white/70 hover:text-white p-2 bg-black/40 rounded-full"
          >
            <ChevronLeft size={28} />
          </button>
          <button
            onClick={next}
            className="absolute right-4 text-white/70 hover:text-white p-2 bg-black/40 rounded-full"
          >
            <ChevronRight size={28} />
          </button>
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
      setError("Не удалось удалить изображение");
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
      setError(typeof msg === "string" ? msg : "Ошибка сохранения");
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

      <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-[70] p-4">
        <div className="bg-gray-900 border border-gray-800 rounded-xl w-full max-w-2xl max-h-[90vh] flex flex-col">
          <div className="flex items-center justify-between p-5 border-b border-gray-800 flex-shrink-0">
            <h3 className="font-semibold">{trade ? "Редактировать сделку" : "Новая сделка"}</h3>
            <button onClick={onClose} className="text-gray-400 hover:text-white"><X size={20} /></button>
          </div>

          <form onSubmit={handleSubmit} className="flex flex-col flex-1 min-h-0">
          <div className="p-5 space-y-3 overflow-y-auto flex-1">
            {/* ── Compact top block ──────────────────────────────────────────── */}
            <div className="grid grid-cols-4 gap-2">
              {/* Счёт + Символ + Направление в одну строку */}
              <div className="col-span-2">
                <label className="block text-[10px] text-gray-500 mb-0.5">Счёт *</label>
                <select
                  value={form.account_id}
                  onChange={(e) => set("account_id", e.target.value)}
                  className="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm focus:outline-none focus:border-blue-500"
                  required
                >
                  <option value="">Выберите счёт</option>
                  {accounts.map((a) => (
                    <option key={a.id} value={a.id}>{a.name}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-[10px] text-gray-500 mb-0.5">Символ *</label>
                <input value={form.symbol} onChange={(e) => set("symbol", e.target.value)}
                  placeholder="EURUSD" required
                  className="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm focus:outline-none focus:border-blue-500 uppercase"
                />
              </div>
              <div>
                <label className="block text-[10px] text-gray-500 mb-0.5">Напр. *</label>
                <select value={form.direction} onChange={(e) => set("direction", e.target.value)}
                  className="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm focus:outline-none focus:border-blue-500"
                >
                  <option value="buy">BUY</option>
                  <option value="sell">SELL</option>
                </select>
              </div>

              {/* Цены — 3 колонки */}
              {[
                { key: "entry_price", label: "Вход *", required: true },
                { key: "exit_price", label: "Выход" },
                { key: "stop_loss", label: "SL" },
                { key: "take_profit", label: "TP" },
                { key: "lots", label: "Лоты *", required: true },
                { key: "profit_loss", label: "P&L ($)" },
                { key: "mfe", label: "MFE ($)" },
              ].map(({ key, label, required }) => (
                <div key={key}>
                  <label className="block text-[10px] text-gray-500 mb-0.5">{label}</label>
                  <input
                    type="number" step="any"
                    value={form[key as keyof typeof form]}
                    onChange={(e) => set(key, e.target.value)}
                    required={required}
                    className="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm focus:outline-none focus:border-blue-500"
                  />
                </div>
              ))}

              {/* Время */}
              <div className="col-span-2">
                <label className="block text-[10px] text-gray-500 mb-0.5">Открытие *</label>
                <input type="datetime-local" value={form.open_time}
                  onChange={(e) => set("open_time", e.target.value)} required
                  className="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm focus:outline-none focus:border-blue-500"
                />
              </div>
              <div className="col-span-2">
                <label className="block text-[10px] text-gray-500 mb-0.5">Закрытие</label>
                <input type="datetime-local" value={form.close_time}
                  onChange={(e) => set("close_time", e.target.value)}
                  className="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm focus:outline-none focus:border-blue-500"
                />
              </div>

              {/* Конфлюэнсы */}
              <div className="col-span-4">
                <label className="block text-xs text-gray-400 mb-1">Конфлюэнсы / Сетап</label>
                <div className="relative">
                  <button
                    type="button"
                    onClick={() => setShowConfluenceDropdown((v) => !v)}
                    className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm text-left flex items-center justify-between focus:outline-none focus:border-blue-500"
                  >
                    {selectedNames.length === 0 ? (
                      <span className="text-gray-500">Выберите конфлюэнсы...</span>
                    ) : (
                      <div className="flex flex-wrap gap-1">
                        {selectedNames.map((c) => (
                          <span
                            key={c.id}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-xs font-medium"
                            style={{ backgroundColor: c.color + "33", color: c.color }}
                          >
                            <span className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: c.color }} />
                            {c.name}
                          </span>
                        ))}
                      </div>
                    )}
                    <ChevronDown size={14} className="text-gray-500 flex-shrink-0 ml-2" />
                  </button>

                  {showConfluenceDropdown && (
                    <div className="absolute z-10 mt-1 w-full bg-gray-800 border border-gray-700 rounded-lg shadow-xl max-h-52 overflow-y-auto">
                      {allConfluences.length === 0 ? (
                        <p className="px-3 py-3 text-sm text-gray-500">
                          Нет конфлюэнсов. Создайте их во вкладке "Конфлюэнсы".
                        </p>
                      ) : (
                        allConfluences.map((c) => {
                          const selected = selectedConfluences.includes(c.id);
                          return (
                            <button
                              key={c.id}
                              type="button"
                              onClick={() => toggleConfluence(c.id)}
                              className={`w-full flex items-center gap-2 px-3 py-2 text-sm text-left hover:bg-gray-700 transition-colors ${
                                selected ? "bg-gray-700/50" : ""
                              }`}
                            >
                              <div className="w-3 h-3 rounded-full flex-shrink-0" style={{ backgroundColor: c.color }} />
                              <span className="flex-1">{c.name}</span>
                              {selected && <span className="text-blue-400 text-xs">✓</span>}
                            </button>
                          );
                        })
                      )}
                    </div>
                  )}
                </div>
              </div>

              {/* Эмоции */}
              <div className="col-span-4">
                <label className="block text-xs text-gray-400 mb-1">Эмоциональное состояние</label>
                <input value={form.emotion} onChange={(e) => set("emotion", e.target.value)}
                  placeholder="Спокойный, Уверенный..."
                  className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
                />
              </div>

              {/* Оценка исполнения */}
              <div className="col-span-4">
                <label className="block text-xs text-gray-400 mb-2">Оценка исполнения</label>
                <div className="flex gap-2">
                  {[1, 2, 3, 4, 5].map((score) => {
                    const labels = ["", "Плохо", "Слабо", "Норм", "Хорошо", "Отлично"];
                    const colors = ["", "bg-red-600", "bg-orange-600", "bg-yellow-600", "bg-blue-600", "bg-green-600"];
                    const selected = form.execution_score === String(score);
                    return (
                      <button
                        key={score}
                        type="button"
                        onClick={() => set("execution_score", selected ? "" : String(score))}
                        className={`flex-1 py-2 rounded-lg text-sm font-medium transition-colors border ${
                          selected
                            ? `${colors[score]} border-transparent text-white`
                            : "bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-500"
                        }`}
                      >
                        <div>{score}</div>
                        <div className="text-xs opacity-70">{labels[score]}</div>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Ряд 1: Класс + Источник */}
              <div className="col-span-4">
                <label className="block text-[10px] text-gray-500 mb-0.5">Класс / Источник</label>
                <div className="flex gap-1">
                  {[
                    { v: "A+", label: "A+", cls: "bg-green-600", field: "classification" as const },
                    { v: "A",  label: "A",  cls: "bg-emerald-600", field: "classification" as const },
                    { v: "B",  label: "B",  cls: "bg-yellow-600", field: "classification" as const },
                  ].map(({ v, label, cls, field }) => {
                    const selected = form.classification === v;
                    return (
                      <button key={v} type="button"
                        onClick={() => set(field, selected ? "" : v)}
                        className={`flex-1 py-1 rounded text-[10px] font-medium border transition-colors ${
                          selected ? `${cls} border-transparent text-white` : "bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-500"
                        }`}
                      >{label}</button>
                    );
                  })}
                  <div className="w-px bg-gray-700" />
                  {[
                    { v: "ai",        label: "AI",         cls: "bg-blue-600" },
                    { v: "manual",    label: "Manual",     cls: "bg-orange-600" },
                    { v: "ai_manual", label: "AI + Manual", cls: "bg-indigo-600" },
                  ].map(({ v, label, cls }) => {
                    const selected = form.source === v;
                    return (
                      <button key={v} type="button"
                        onClick={() => set("source", selected ? "" : v)}
                        className={`flex-1 py-1 rounded text-[10px] font-medium border transition-colors ${
                          selected ? `${cls} border-transparent text-white` : "bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-500"
                        }`}
                      >{label}</button>
                    );
                  })}
                </div>
              </div>
              {/* Ряд 2: Статус */}
              <div className="col-span-4">
                <label className="block text-[10px] text-gray-500 mb-0.5">Статус</label>
                <div className="flex gap-1">
                  {[
                    { v: "miss_delivered",   label: "Miss Delivered",    cls: "bg-purple-600" },
                    { v: "miss_breached",    label: "Miss Breached",     cls: "bg-purple-700" },
                    { v: "cancel_delivered", label: "Cancel Delivered",   cls: "bg-gray-600" },
                    { v: "cancel_breached",  label: "Cancel Breached",   cls: "bg-gray-700" },
                  ].map(({ v, label, cls }) => {
                    const selected = form.status_class === v;
                    return (
                      <button key={v} type="button"
                        onClick={() => set("status_class", selected ? "" : v)}
                        className={`flex-1 py-1 rounded text-[10px] font-medium border transition-colors ${
                          selected ? `${cls} border-transparent text-white` : "bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-500"
                        }`}
                      >{label}</button>
                    );
                  })}
                </div>
              </div>
            </div>

            {/* Заметки */}
            <div>
              <label className="block text-xs text-gray-400 mb-1">Заметки</label>
              <textarea value={form.notes} onChange={(e) => set("notes", e.target.value)}
                rows={2} placeholder="Описание сетапа, что пошло не так..."
                className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500 resize-none"
              />
            </div>

            {/* ── Контекст сделки (для анализа / бота) ───────────────────────── */}
            <div className="space-y-3 border border-gray-800 rounded-xl p-4">
              <p className="text-xs font-medium text-gray-400 uppercase tracking-wide">Контекст сделки</p>

              {/* Таймфрейм */}
              <div>
                <label className="block text-xs text-gray-500 mb-1.5">Таймфрейм входа</label>
                <div className="flex flex-wrap gap-1.5">
                  {["M1","M5","M15","M30","H1","H4","D1","W1"].map((tf) => (
                    <button key={tf} type="button"
                      onClick={() => set("timeframe", form.timeframe === tf ? "" : tf)}
                      className={`px-2.5 py-1 rounded text-xs font-medium border transition-colors ${
                        form.timeframe === tf ? "bg-blue-600 border-blue-600 text-white" : "bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-500"
                      }`}
                    >{tf}</button>
                  ))}
                </div>
              </div>

              {/* Качество входа */}
              <div>
                <label className="block text-xs text-gray-500 mb-1.5">Качество входа</label>
                <div className="flex gap-1.5">
                  {[
                    { v: "exact",  label: "Точно в зону",   cls: "text-green-400" },
                    { v: "ok",     label: "Нормально",      cls: "text-blue-400"  },
                    { v: "early",  label: "Рано",           cls: "text-yellow-400"},
                    { v: "late",   label: "Поздно",         cls: "text-red-400"   },
                  ].map(({ v, label, cls }) => (
                    <button key={v} type="button"
                      onClick={() => set("entry_quality", form.entry_quality === v ? "" : v)}
                      className={`flex-1 py-1.5 rounded text-xs border transition-colors ${
                        form.entry_quality === v ? `bg-gray-700 border-gray-500 ${cls} font-medium` : "bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-500"
                      }`}
                    >{label}</button>
                  ))}
                </div>
              </div>

              {/* Причина выхода */}
              <div>
                <label className="block text-xs text-gray-500 mb-1.5">Причина выхода</label>
                <div className="flex flex-wrap gap-1.5">
                  {[
                    { v: "hit_tp",        label: "Hit TP",         cls: "text-green-400" },
                    { v: "hit_sl",        label: "Hit SL",         cls: "text-red-400"   },
                    { v: "manual_profit", label: "Руки (профит)",  cls: "text-blue-400"  },
                    { v: "manual_fear",   label: "Руки (страх)",   cls: "text-yellow-400"},
                    { v: "manual_other",  label: "Руки (другое)",  cls: "text-gray-400"  },
                  ].map(({ v, label, cls }) => (
                    <button key={v} type="button"
                      onClick={() => set("exit_reason", form.exit_reason === v ? "" : v)}
                      className={`px-2.5 py-1.5 rounded text-xs border transition-colors ${
                        form.exit_reason === v ? `bg-gray-700 border-gray-500 ${cls} font-medium` : "bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-500"
                      }`}
                    >{label}</button>
                  ))}
                </div>
              </div>

              {/* Рыночный контекст */}
              <div>
                <label className="block text-xs text-gray-500 mb-1.5">Рыночный контекст</label>
                <div className="flex gap-1.5">
                  {[
                    { v: "trend",     label: "Тренд"     },
                    { v: "flat",      label: "Флэт"      },
                    { v: "reversal",  label: "Разворот"  },
                    { v: "breakout",  label: "Пробой"    },
                  ].map(({ v, label }) => (
                    <button key={v} type="button"
                      onClick={() => set("market_context", form.market_context === v ? "" : v)}
                      className={`flex-1 py-1.5 rounded text-xs border transition-colors ${
                        form.market_context === v ? "bg-blue-600 border-blue-600 text-white font-medium" : "bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-500"
                      }`}
                    >{label}</button>
                  ))}
                </div>
              </div>

              {/* Сессия */}
              <div>
                <label className="block text-xs text-gray-500 mb-1.5">Торговая сессия</label>
                <div className="flex gap-1.5">
                  {[
                    { v: "asian",      label: "Азия"        },
                    { v: "london",     label: "Лондон"      },
                    { v: "new_york",   label: "Нью-Йорк"   },
                    { v: "london_ny",  label: "Перекрытие"  },
                  ].map(({ v, label }) => (
                    <button key={v} type="button"
                      onClick={() => set("session", form.session === v ? "" : v)}
                      className={`flex-1 py-1.5 rounded text-xs border transition-colors ${
                        form.session === v ? "bg-blue-600 border-blue-600 text-white font-medium" : "bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-500"
                      }`}
                    >{label}</button>
                  ))}
                </div>
              </div>
            </div>

            {/* ── Чеклист правил ──────────────────────────────────────────────── */}
            {allRules.length > 0 && (
              <div>
                <label className="block text-xs text-gray-400 mb-2">Чеклист правил</label>
                <div className="space-y-2">
                  {allRules.map((rule) => {
                    const val = ruleChecks[rule.id];
                    return (
                      <div key={rule.id} className="flex items-center gap-3 bg-gray-800/60 rounded-lg px-3 py-2">
                        <div className="w-2 h-2 rounded-full flex-shrink-0" style={{ background: rule.color }} />
                        <span className="flex-1 text-sm text-gray-300">{rule.name}</span>
                        <div className="flex gap-1">
                          <button
                            type="button"
                            onClick={() => setRuleChecks((p) => ({ ...p, [rule.id]: true }))}
                            className={`px-2 py-0.5 rounded text-xs font-medium transition-colors ${
                              val === true ? "bg-green-600 text-white" : "bg-gray-700 text-gray-400 hover:bg-gray-600"
                            }`}
                          >✓ Соблюдал</button>
                          <button
                            type="button"
                            onClick={() => setRuleChecks((p) => ({ ...p, [rule.id]: false }))}
                            className={`px-2 py-0.5 rounded text-xs font-medium transition-colors ${
                              val === false ? "bg-red-600 text-white" : "bg-gray-700 text-gray-400 hover:bg-gray-600"
                            }`}
                          >✗ Нарушил</button>
                          {val !== undefined && (
                            <button
                              type="button"
                              onClick={() => setRuleChecks((p) => { const n = { ...p }; delete n[rule.id]; return n; })}
                              className="px-1.5 py-0.5 rounded text-xs text-gray-600 hover:text-gray-400"
                            >×</button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* ── Фотографии ──────────────────────────────────────────────────── */}
            <div>
              <label className="block text-xs text-gray-400 mb-2">Фотографии сетапа</label>

              {/* Existing + pending thumbnails */}
              {(savedImages.length > 0 || pendingPreviews.length > 0) && (
                <div className="flex flex-wrap gap-2 mb-3">
                  {savedImages.map((img, i) => (
                    <div key={img.id} className="relative group w-20 h-20 flex-shrink-0">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={imgUrl(img.file_path)}
                        alt=""
                        className="w-full h-full object-cover rounded-lg border border-gray-700 cursor-pointer"
                        onClick={() => setLightboxIdx(i)}
                      />
                      <div className="absolute inset-0 bg-black/0 group-hover:bg-black/40 rounded-lg transition-colors flex items-center justify-center gap-1 opacity-0 group-hover:opacity-100">
                        <button
                          type="button"
                          onClick={(e) => { e.stopPropagation(); setLightboxIdx(i); }}
                          className="p-1 bg-black/60 rounded text-white"
                        >
                          <ZoomIn size={14} />
                        </button>
                        <button
                          type="button"
                          onClick={(e) => deleteImage(e, img)}
                          className="p-1 bg-red-600/80 rounded text-white"
                        >
                          <Trash2 size={14} />
                        </button>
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
                      <div className="absolute top-0.5 right-0.5 bg-blue-600 rounded text-white text-[9px] px-1">new</div>
                      <div className="absolute inset-0 bg-black/0 group-hover:bg-black/40 rounded-lg transition-colors flex items-center justify-center opacity-0 group-hover:opacity-100">
                        <button
                          type="button"
                          onClick={() => removePending(i)}
                          className="p-1 bg-red-600/80 rounded text-white"
                        >
                          <Trash2 size={14} />
                        </button>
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
                    : "border-gray-700 hover:border-gray-500 hover:bg-gray-800/40"
                }`}
              >
                <Upload size={20} className="mx-auto mb-1.5 text-gray-500" />
                <p className="text-sm text-gray-400">
                  Перетащи скриншоты сюда или <span className="text-blue-400">выбери файлы</span>
                </p>
                <p className="text-xs text-gray-600 mt-0.5">PNG, JPG, WebP, GIF</p>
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

          </div>

            <div className="flex-shrink-0 border-t border-gray-800 p-4 flex items-center justify-between">
              {error ? <p className="text-red-400 text-sm">{error}</p> : <div />}
              <div className="flex gap-3">
                <button type="button" onClick={onClose}
                  className="px-4 py-2 text-sm text-gray-400 hover:text-white transition-colors"
                >
                  Отмена
                </button>
                <button type="submit" disabled={loading}
                  className="px-4 py-2 bg-blue-600 hover:bg-blue-700 disabled:opacity-50 rounded-lg text-sm font-medium transition-colors"
                >
                  {loading ? "Сохранение..." : "Сохранить"}
                </button>
              </div>
            </div>
          </form>
        </div>
      </div>
    </>
  );
}
