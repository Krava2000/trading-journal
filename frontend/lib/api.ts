import axios from "axios";

const api = axios.create({
  baseURL: process.env.NEXT_PUBLIC_API_URL,
  withCredentials: true, // Send httpOnly cookies with every request
});

// Global response error handler
api.interceptors.response.use(
  (res) => res,
  (err) => {
    if (typeof window !== "undefined") {
      if (err.response?.status === 401) {
        window.location.href = "/login";
      } else if (err.response?.status === 403 && err.response?.data?.detail === "Demo account is read-only") {
        alert("Demo account is read-only. Register to use all features.");
      }
    }
    return Promise.reject(err);
  }
);

export default api;
