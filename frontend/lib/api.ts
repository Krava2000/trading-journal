import axios, { type AxiosInstance } from "axios";
import { useMentorStore } from "@/store/mentor";

const _defaultApi = axios.create({
  baseURL: process.env.NEXT_PUBLIC_API_URL,
  withCredentials: true, // Send httpOnly cookies with every request
});

// Append student_id for mentor viewing mode (GET requests only)
_defaultApi.interceptors.request.use((config) => {
  const studentId = useMentorStore.getState().viewingStudentId;
  if (studentId && config.method === "get") {
    config.params = { ...config.params, student_id: studentId };
  }
  return config;
});

// Global response error handler
_defaultApi.interceptors.response.use(
  (res) => res,
  (err) => {
    if (typeof window !== "undefined") {
      if (err.response?.status === 401 && !err.config?.url?.startsWith("/auth/")) {
        window.location.href = "/login";
      } else if (err.response?.status === 403 && err.response?.data?.detail === "Demo account is read-only") {
        alert("Demo account is read-only. Register to use all features.");
      }
    }
    return Promise.reject(err);
  }
);

/**
 * Module-level API override. When set, all imports of `api` use this
 * instance instead of the default cookie-based one. Used by the demo
 * dashboard to inject a Bearer-token-based instance that doesn't
 * touch the real user's auth cookie.
 *
 * On page load, checks sessionStorage for a demo token (tab-scoped,
 * survives navigations within the tab but not new tabs/windows).
 */
let _override: AxiosInstance | null = null;

export function setApiOverride(instance: AxiosInstance | null) {
  _override = instance;
}

// Auto-restore demo override from sessionStorage on module load
if (typeof window !== "undefined") {
  const demoToken = sessionStorage.getItem("demo_token");
  if (demoToken) {
    // Inline — cannot use async import here, must be synchronous
    const demoInstance = axios.create({
      baseURL: process.env.NEXT_PUBLIC_API_URL,
      withCredentials: false,
      headers: { Authorization: `Bearer ${demoToken}` },
    });
    demoInstance.interceptors.response.use(
      (res) => res,
      (err) => {
        if (typeof window !== "undefined" && err.response?.status === 401) {
          sessionStorage.removeItem("demo_token");
          window.location.href = "/";
        }
        return Promise.reject(err);
      },
    );
    _override = demoInstance;
  }
}

/** Proxy that delegates to override if set, otherwise default. */
const api = new Proxy(_defaultApi, {
  get(target, prop, receiver) {
    const inst = _override ?? target;
    const val = Reflect.get(inst, prop, receiver);
    return typeof val === "function" ? val.bind(inst) : val;
  },
});

export default api;
