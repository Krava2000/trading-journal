import axios from "axios";
import { useMentorStore } from "@/store/mentor";
import { notifyError } from "@/lib/errors";

const api = axios.create({
  baseURL: process.env.NEXT_PUBLIC_API_URL,
  withCredentials: true, // Send httpOnly cookies with every request
});

// Append student_id for mentor viewing mode (GET requests only)
api.interceptors.request.use((config) => {
  const studentId = useMentorStore.getState().viewingStudentId;
  if (studentId && config.method === "get") {
    config.params = { ...config.params, student_id: studentId };
  }
  return config;
});

// Global response error handler
api.interceptors.response.use(
  (res) => res,
  (err) => {
    if (typeof window !== "undefined") {
      if (err.response?.status === 401 && !err.config?.url?.startsWith("/auth/")) {
        window.location.href = "/login";
      } else if (err.response?.status === 403 && err.response?.data?.detail === "Demo account is read-only") {
        notifyError(err);
      }
    }
    return Promise.reject(err);
  }
);

export default api;
