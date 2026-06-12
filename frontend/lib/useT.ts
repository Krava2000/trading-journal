import { useCallback } from "react";
import { useLangStore } from "@/store/lang";
import { translations } from "@/lib/i18n";

export function useT() {
  const lang = useLangStore((s) => s.lang);
  // Stable identity per language: without useCallback this returned a fresh
  // function every render, so every `useMemo(..., [t])` across the app silently
  // recomputed on each render (e.g. the trades table's column model).
  return useCallback(
    (key: string, params?: Record<string, string | number>) => {
      let str = translations[lang][key] ?? key;
      if (params) {
        Object.entries(params).forEach(([k, v]) => {
          str = str.replaceAll(`{${k}}`, String(v));
        });
      }
      return str;
    },
    [lang],
  );
}
