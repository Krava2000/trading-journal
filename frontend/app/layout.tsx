import type { Metadata } from "next";
import "./globals.css";
import QueryProvider from "@/providers/QueryProvider";
import { Geist } from "next/font/google";
import { cn } from "@/lib/utils";

const geist = Geist({subsets:['latin'],variable:'--font-sans'});

export const metadata: Metadata = {
  title: "DnevnikTrade — Trading Journal & Analytics",
  description: "Auto-sync MT5 trades, deep analytics, visual journal. Built for traders.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={cn("font-sans", geist.variable)} suppressHydrationWarning>
      <head>
        {/* Apply saved theme before first paint to avoid flash */}
        <script dangerouslySetInnerHTML={{ __html: `
          try {
            const t = JSON.parse(localStorage.getItem('theme') || '{}');
            if (t.state?.theme === 'light') document.documentElement.classList.add('light');
            else document.documentElement.classList.add('dark');
            const a = t.state?.accent;
            if (a && a !== 'blue') document.documentElement.classList.add('accent-' + a);
          } catch(e) {}
        `}} />
      </head>
      <body className="bg-background text-foreground min-h-screen antialiased">
        <QueryProvider>{children}</QueryProvider>
      </body>
    </html>
  );
}
