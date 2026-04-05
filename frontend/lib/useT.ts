import { useLangStore } from "@/store/lang";
import { translations } from "@/lib/i18n";

export function useT() {
  const lang = useLangStore((s) => s.lang);
  return (key: string, params?: Record<string, string | number>) => {
    let str = translations[lang][key] ?? key;
    if (params) {
      Object.entries(params).forEach(([k, v]) => {
        str = str.replaceAll(`{${k}}`, String(v));
      });
    }
    return str;
  };
}
