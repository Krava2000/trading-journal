import { create } from "zustand";
import { persist } from "zustand/middleware";
import { Lang } from "@/lib/i18n";

interface LangStore {
  lang: Lang;
  setLang: (l: Lang) => void;
}

export const useLangStore = create<LangStore>()(
  persist(
    (set) => ({
      lang: "en",
      setLang: (l) => set({ lang: l }),
    }),
    { name: "lang" }
  )
);
