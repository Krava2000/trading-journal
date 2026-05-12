import { create } from "zustand";
import api from "@/lib/api";

interface User {
  id: number;
  email: string;
  username: string;
  is_verified: boolean;
  is_admin: boolean;
  is_partner?: boolean;
  base_currency: string;
  has_viewed_tutorial: boolean;
}

// Demo accounts are seeded server-side and known by exact username. ``demo``
// is the Russian-language demo, ``demo_en`` is the English one. A previous
// ``username.startsWith("demo")`` check leaked the read-only treatment onto
// any user whose handle began with those letters (e.g. ``demon``, ``demoss``).
// Centralised here so the matching rule stays in lockstep with the backend's
// ``DEMO_USERNAMES`` set.
export const DEMO_USERNAMES: ReadonlySet<string> = new Set(["demo", "demo_en"]);

export function isDemoUser(user: { username?: string } | null | undefined): boolean {
  if (!user?.username) return false;
  return DEMO_USERNAMES.has(user.username);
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
    api.post("/auth/logout").catch(() => {});
    set({ user: null });
    import("@/lib/queryClient").then(({ queryClient }) => queryClient.clear());
    window.location.href = "/login";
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
