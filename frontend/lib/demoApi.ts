import axios from "axios";

/**
 * Creates a standalone axios instance for the demo view.
 * Uses Authorization header instead of cookies, so the real
 * user's session cookie is never sent or overwritten.
 */
export function createDemoApi(token: string) {
  const instance = axios.create({
    baseURL: process.env.NEXT_PUBLIC_API_URL,
    withCredentials: false, // Do NOT send cookies
    headers: { Authorization: `Bearer ${token}` },
  });

  instance.interceptors.response.use(
    (res) => res,
    (err) => {
      if (typeof window !== "undefined") {
        if (err.response?.status === 401) {
          // Demo token expired — go home, don't redirect to /login
          window.location.href = "/";
        }
      }
      return Promise.reject(err);
    },
  );

  return instance;
}
