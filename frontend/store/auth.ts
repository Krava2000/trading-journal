import { create } from "zustand";
import api from "@/lib/api";

interface User {
  id: number;
  email: string;
  username: string;
  is_verified: boolean;
  is_admin: boolean;
  base_currency: string;
  has_viewed_tutorial: boolean;
}

interface AuthState {
  user: User | null;
  loading: boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => void;
  fetchMe: () => Promise<void>;
}

export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  loading: false,

  login: async (username, password) => {
    // Backend sets httpOnly cookie automatically
    await api.post("/auth/login", { username, password });
    const { queryClient } = await import("@/lib/queryClient");
    queryClient.clear();
    const me = await api.get("/auth/me");
    set({ user: me.data });
  },

  logout: () => {
    const isDemo = typeof window !== "undefined" && !!sessionStorage.getItem("demo_token");
    if (isDemo) {
      sessionStorage.removeItem("demo_token");
      import("@/lib/api").then(({ setApiOverride }) => setApiOverride(null));
    } else {
      api.post("/auth/logout").catch(() => {});
    }
    set({ user: null });
    import("@/lib/queryClient").then(({ queryClient }) => queryClient.clear());
    window.location.href = isDemo ? "/" : "/login";
  },

  fetchMe: async () => {
    try {
      const res = await api.get("/auth/me");
      set({ user: res.data });
    } catch {
      set({ user: null });
    }
  },
}));
