import { create } from "zustand";
import { persist } from "zustand/middleware";

interface ActiveAccountState {
  enabled: boolean;
  accountId: number | null;
  setEnabled: (v: boolean) => void;
  setAccountId: (id: number | null) => void;
}

export const useActiveAccount = create<ActiveAccountState>()(
  persist(
    (set) => ({
      enabled: false,
      accountId: null,
      setEnabled: (v) => set({ enabled: v }),
      setAccountId: (id) => set({ accountId: id }),
    }),
    { name: "active-account" }
  )
);
