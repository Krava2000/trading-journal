import type { Metadata } from "next";
import "./globals.css";
import QueryProvider from "@/providers/QueryProvider";
import Script from "next/script";
import { Geist } from "next/font/google";
import { cn } from "@/lib/utils";

const geist = Geist({subsets:['latin'],variable:'--font-sans'});

export const metadata: Metadata = {
  title: "DnevnikTrade — Дневник трейдера и журнал сделок с AI-анализом",
  description: "Дневник трейдера и журнал сделок с AI-анализом. Импорт из любого брокера, автоматическая оценка сетапов, аналитика по эмоциям и правилам. Бесплатный план навсегда.",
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
        {/* Yandex.Metrika */}
        <Script id="yandex-metrika" strategy="afterInteractive">{`
          (function(m,e,t,r,i,k,a){
            m[i]=m[i]||function(){(m[i].a=m[i].a||[]).push(arguments)};
            m[i].l=1*new Date();
            for(var j=0;j<document.scripts.length;j++){if(document.scripts[j].src===r){return;}}
            k=e.createElement(t),a=e.getElementsByTagName(t)[0],k.async=1,k.src=r,a.parentNode.insertBefore(k,a)
          })(window,document,'script','https://mc.yandex.ru/metrika/tag.js?id=108501900','ym');
          ym(108501900,'init',{clickmap:true,trackLinks:true,accurateTrackBounce:true,webvisor:true});
        `}</Script>
        <noscript><img src="https://mc.yandex.ru/watch/108501900" style={{position:'absolute',left:'-9999px'}} alt="" /></noscript>
      </body>
    </html>
  );
}
