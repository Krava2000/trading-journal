import { create } from "zustand";
import { persist } from "zustand/middleware";

export type AccentColor = "blue" | "green" | "orange" | "red" | "rose" | "violet" | "yellow" | "neutral";

interface ThemeStore {
  theme: "dark" | "light";
  accent: AccentColor;
  toggleTheme: () => void;
  setTheme: (t: "dark" | "light") => void;
  setAccent: (a: AccentColor) => void;
}

function applyAccent(accent: AccentColor) {
  const root = document.documentElement;
  // Remove all accent classes
  root.classList.remove("accent-blue", "accent-green", "accent-orange", "accent-red", "accent-rose", "accent-violet", "accent-yellow", "accent-neutral");
  if (accent !== "blue") {
    root.classList.add(`accent-${accent}`);
  }
}

export const useThemeStore = create<ThemeStore>()(
  persist(
    (set) => ({
      theme: "dark",
      accent: "blue",
      toggleTheme: () =>
        set((s) => {
          const next = s.theme === "dark" ? "light" : "dark";
          document.documentElement.classList.toggle("dark", next === "dark");
          document.documentElement.classList.toggle("light", next === "light");
          return { theme: next };
        }),
      setTheme: (t) => {
        document.documentElement.classList.toggle("dark", t === "dark");
        document.documentElement.classList.toggle("light", t === "light");
        set({ theme: t });
      },
      setAccent: (a) => {
        applyAccent(a);
        set({ accent: a });
      },
    }),
    { name: "theme" }
  )
);
