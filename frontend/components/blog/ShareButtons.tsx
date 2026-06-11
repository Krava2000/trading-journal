"use client";

import { useState } from "react";
import { Check, Link2 } from "lucide-react";
import { useLangStore } from "@/store/lang";

// Telegram first — it's the primary channel for the audience.
export default function ShareButtons({ url, title }: { url: string; title: string }) {
  const { lang } = useLangStore();
  const [copied, setCopied] = useState(false);

  const open = (href: string) => window.open(href, "_blank", "noopener,noreferrer");
  const enc = encodeURIComponent;

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      /* clipboard unavailable (http / permissions) — ignore */
    }
  };

  const btn =
    "inline-flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-full border transition-colors border-gray-300 text-gray-600 hover:border-gray-400 hover:text-gray-900 dark:border-white/10 dark:text-gray-400 dark:hover:border-white/25 dark:hover:text-white";

  return (
    <div className="flex flex-wrap items-center gap-2">
      <button onClick={() => open(`https://t.me/share/url?url=${enc(url)}&text=${enc(title)}`)} className={btn} aria-label="Telegram">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor" aria-hidden>
          <path d="M11.944 0A12 12 0 0 0 0 12a12 12 0 0 0 12 12 12 12 0 0 0 12-12A12 12 0 0 0 12 0a12 12 0 0 0-.056 0zm4.962 7.224c.1-.002.321.023.465.14a.506.506 0 0 1 .171.325c.016.093.036.306.02.472-.18 1.898-.962 6.502-1.36 8.627-.168.9-.499 1.201-.82 1.23-.696.065-1.225-.46-1.9-.902-1.056-.693-1.653-1.124-2.678-1.8-1.185-.78-.417-1.21.258-1.91.177-.184 3.247-2.977 3.307-3.23.007-.032.014-.15-.056-.212s-.174-.041-.249-.024c-.106.024-1.793 1.14-5.061 3.345-.48.33-.913.49-1.302.48-.428-.008-1.252-.241-1.865-.44-.752-.245-1.349-.374-1.297-.789.027-.216.325-.437.893-.663 3.498-1.524 5.83-2.529 6.998-3.014 3.332-1.386 4.025-1.627 4.476-1.635z" />
        </svg>
        Telegram
      </button>
      <button onClick={() => open(`https://twitter.com/intent/tweet?url=${enc(url)}&text=${enc(title)}`)} className={btn} aria-label="X (Twitter)">
        <svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor" aria-hidden>
          <path d="M18.901 1.153h3.68l-8.04 9.19L24 22.846h-7.406l-5.8-7.584-6.638 7.584H.474l8.6-9.83L0 1.154h7.594l5.243 6.932ZM17.61 20.644h2.039L6.486 3.24H4.298Z" />
        </svg>
        X
      </button>
      <button onClick={copy} className={btn} aria-label={lang === "ru" ? "Скопировать ссылку" : "Copy link"}>
        {copied ? <Check size={13} className="text-green-500" /> : <Link2 size={13} />}
        {copied ? (lang === "ru" ? "Скопировано" : "Copied") : (lang === "ru" ? "Ссылка" : "Link")}
      </button>
    </div>
  );
}
