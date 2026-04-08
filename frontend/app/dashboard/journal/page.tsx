"use client";
import dynamic from "next/dynamic";

const JournalContent = dynamic(() => import("./JournalContent"), {
  ssr: false,
  loading: () => (
    <div className="p-6 flex items-center justify-center h-[60vh]">
      <div className="text-muted-foreground text-sm">Loading journal...</div>
    </div>
  ),
});

export default function JournalPage() {
  return <JournalContent />;
}
