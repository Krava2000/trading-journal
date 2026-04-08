"use client";
import dynamic from "next/dynamic";

const AnalyticsContent = dynamic(() => import("./AnalyticsContent"), {
  ssr: false,
  loading: () => (
    <div className="p-6 flex items-center justify-center h-[60vh]">
      <div className="text-muted-foreground text-sm">Loading analytics...</div>
    </div>
  ),
});

export default function AnalyticsPage() {
  return <AnalyticsContent />;
}
