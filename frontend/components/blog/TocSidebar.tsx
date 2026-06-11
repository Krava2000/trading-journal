"use client";

import { useEffect, useState } from "react";
import { useLangStore } from "@/store/lang";

export interface TocItem {
  id: string;
  label: string;
}

// Floating table of contents for long articles. Hidden below xl — the
// 720px article column plus this 224px rail needs the side space. Scrollspy
// highlights the section currently at the top of the viewport.
export default function TocSidebar({ items }: { items: TocItem[] }) {
  const { lang } = useLangStore();
  const [active, setActive] = useState<string | null>(null);

  useEffect(() => {
    const observer = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          if (e.isIntersecting) {
            setActive(e.target.id);
            break;
          }
        }
      },
      // Trigger when a heading enters the top third of the viewport
      { rootMargin: "-80px 0px -65% 0px" },
    );
    items.forEach(({ id }) => {
      const el = document.getElementById(id);
      if (el) observer.observe(el);
    });
    return () => observer.disconnect();
  }, [items]);

  if (items.length < 3) return null;

  return (
    // w-52 + left-8 = 240px — fits the ~265px gutter beside the 720px column
    // even at exactly 1280px viewport with a scrollbar.
    <aside className="hidden xl:block fixed left-8 top-32 w-52" aria-label={lang === "ru" ? "Содержание" : "Table of contents"}>
      <p className="text-[11px] font-semibold uppercase tracking-[1.5px] text-gray-500 mb-3">
        {lang === "ru" ? "Содержание" : "Contents"}
      </p>
      <ul className="space-y-1.5 border-l border-gray-300 dark:border-white/10">
        {items.map((it) => (
          <li key={it.id}>
            <a
              href={`#${it.id}`}
              className={`block pl-3 -ml-px border-l text-[13px] leading-snug py-0.5 transition-colors ${
                active === it.id
                  ? "border-blue-500 text-blue-600 dark:text-blue-400"
                  : "border-transparent text-gray-500 hover:text-gray-900 dark:hover:text-gray-200"
              }`}
            >
              {it.label}
            </a>
          </li>
        ))}
      </ul>
    </aside>
  );
}
