import { create } from "zustand";

interface PaywallState {
  feature: string | null;
  show: (feature: string) => void;
  hide: () => void;
}

export const usePaywallStore = create<PaywallState>((set) => ({
  feature: null,
  show: (feature) => set({ feature }),
  hide: () => set({ feature: null }),
}));
