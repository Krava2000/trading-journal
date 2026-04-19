"use client";
import { useEffect } from "react";
import { useLangStore } from "@/store/lang";
import { setApiOverride } from "@/lib/api";
import { createDemoApi } from "@/lib/demoApi";

export default function DemoRedirect() {
  const lang = useLangStore((s) => s.lang);

  useEffect(() => {
    (async () => {
      try {
        const res = await fetch(
          `${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api"}/auth/demo-token?lang=${lang}`,
          { method: "POST" },
        );
        if (!res.ok) throw new Error("Failed to get demo token");
        const { access_token } = await res.json();

        // Store in sessionStorage (tab-scoped, survives navigation)
        sessionStorage.setItem("demo_token", access_token);

        // Install demo API instance — Bearer header, no cookies
        setApiOverride(createDemoApi(access_token));

        window.location.href = "/dashboard";
        return;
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
