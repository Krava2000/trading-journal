"use client";
import { useEffect } from "react";
import { useLangStore } from "@/store/lang";

export default function DemoRedirect() {
  const lang = useLangStore((s) => s.lang);

  useEffect(() => {
    (async () => {
      try {
        const res = await fetch(
          `${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api"}/auth/demo?lang=${lang}`,
          { method: "POST", credentials: "include" },
        );
        if (res.ok) {
          window.location.href = "/dashboard";
          return;
        }
      } catch { /* ignore */ }
      window.location.href = "/";
    })();
  }, [lang]);

  return (
    <div className="flex items-center justify-center min-h-screen">
      <p className="text-muted-foreground animate-pulse">Loading demo...</p>
    </div>
  );
}
