import type { Metadata, Viewport } from "next";
import "./globals.css";
import QueryProvider from "@/providers/QueryProvider";
import Script from "next/script";
import Analytics from "@/components/Analytics";
import { Onest } from "next/font/google";
import { cn } from "@/lib/utils";

// Onest ships native Cyrillic — Geist had latin only, so all Russian text
// (the primary locale) was silently falling back to the system font.
const onest = Onest({subsets:['latin','cyrillic'],variable:'--font-sans'});

const siteTitle = "DnevnikTrade — Дневник трейдера и журнал сделок с AI-анализом";
const siteDescription = "Дневник трейдера и журнал сделок с AI-анализом. Импорт из любого брокера, автоматическая оценка сетапов, аналитика по эмоциям и правилам. Бесплатный план навсегда.";
const siteUrl = "https://dnevnik.trade";
const siteOgImage = "https://dnevnik.trade/og-default.png";

export const metadata: Metadata = {
  metadataBase: new URL(siteUrl),
  title: siteTitle,
  description: siteDescription,
  openGraph: {
    title: siteTitle,
    description: siteDescription,
    url: siteUrl,
    siteName: "DnevnikTrade",
    type: "website",
    locale: "ru_RU",
    images: [siteOgImage],
  },
  twitter: {
    card: "summary_large_image",
    title: siteTitle,
    description: siteDescription,
    images: [siteOgImage],
  },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#e8ebf1" },
    { media: "(prefers-color-scheme: dark)", color: "#1c1c1c" },
  ],
};

const orgJsonLd = {
  "@context": "https://schema.org",
  "@type": "Organization",
  name: "DnevnikTrade",
  url: siteUrl,
  logo: `${siteUrl}/icon.svg`,
};

const siteJsonLd = {
  "@context": "https://schema.org",
  "@type": "WebSite",
  name: "DnevnikTrade",
  url: siteUrl,
  inLanguage: "ru",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ru" className={cn("font-sans", onest.variable)} suppressHydrationWarning>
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
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(orgJsonLd) }}
        />
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(siteJsonLd) }}
        />
      </head>
      <body className="bg-background text-foreground min-h-screen antialiased">
        <QueryProvider>{children}</QueryProvider>
        <Analytics />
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
