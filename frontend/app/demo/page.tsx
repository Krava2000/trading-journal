"use client";
import { useEffect } from "react";

export default function DemoRedirect() {
  useEffect(() => {
    (async () => {
      try {
        const res = await fetch(
          `${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"}/auth/demo`,
          { method: "POST", credentials: "include" },
        );
        if (res.ok) {
          window.location.href = "/dashboard";
          return;
        }
      } catch { /* ignore */ }
      window.location.href = "/";
    })();
  }, []);

  return (
    <div className="flex items-center justify-center min-h-screen">
      <p className="text-muted-foreground animate-pulse">Loading demo...</p>
    </div>
  );
}
