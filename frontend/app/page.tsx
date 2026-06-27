import type { Metadata } from "next";
import LandingClient from "./LandingClient";

const title = "DnevnikTrade — Дневник трейдера и журнал сделок с AI-анализом";
const description = "Дневник трейдера и журнал сделок с AI-анализом. Импорт из любого брокера, автоматическая оценка сетапов, аналитика по эмоциям и правилам. Бесплатный план навсегда.";
const url = "https://dnevnik.trade";
const ogImage = "https://dnevnik.trade/og-default.png";

export const metadata: Metadata = {
  title,
  description,
  alternates: { canonical: url },
  openGraph: {
    title,
    description,
    url,
    type: "website",
    locale: "ru_RU",
    siteName: "DnevnikTrade",
    images: [ogImage],
  },
  twitter: {
    card: "summary_large_image",
    title,
    description,
    images: [ogImage],
  },
  robots: { index: true, follow: true },
};

const FAQ_RU: { q: string; a: string }[] = [
  {
    q: "С какими брокерами работает?",
    a: "С любым. Загрузите файл с историей сделок в формате CSV или XLSX — наш маппер автоматически распознает колонки, а свой маппинг можно сохранить как шаблон. Для MetaTrader 5, Bybit, Binance и cTrader (IC Markets, FTMO, Pepperstone и др.) — автоматическая синхронизация: read-only API-ключ для MetaTrader 5/Bybit/Binance или OAuth без пароля для cTrader. Никакого доступа к вашему счёту не требуется.",
  },
  {
    q: "Мои данные в безопасности?",
    a: "Да. Пароли хранятся с bcrypt, API-ключи бирж шифруются (Fernet), соединения защищены httpOnly cookies. Для MetaTrader 5 можно использовать read-only (инвесторский) пароль — он позволяет только читать историю, торговля и вывод средств невозможны.",
  },
  {
    q: "Что такое AI-анализ?",
    a: "AI анализирует связи между вашими сетапами, эмоциями, временем входа и результатом, чтобы находить скрытые закономерности. Например: «OB + FVG без подтверждения H1 стоили вам $2,400 за 2 месяца — тот же сетап с подтверждением дал бы +$3,100» или «После двух убытков подряд вы берёте отыгрыш в 60% случаев — это стоит в среднем $450 дополнительных потерь». Доступно на плане Pro.",
  },
  {
    q: "Можно попробовать перед покупкой?",
    a: "Да. Бесплатный план работает без ограничений по времени. А демо-аккаунт с готовыми данными (44 сделки, дневник, аналитика) можно открыть в один клик — без регистрации.",
  },
  {
    q: "Что если я отменю подписку?",
    a: "Ваши данные останутся. При понижении до Free вся история сохраняется.",
  },
  {
    q: "Как оплатить в USDT?",
    a: "USDT (TRC-20) доступен для любого тарифа — месячного, полугодового и годового. Нажмите «Оформить», выберите «USDT» — вы увидите адрес кошелька и точную сумму. После отправки вставьте хэш транзакции — подписка активируется после подтверждения. Банковской картой тоже можно.",
  },
  {
    q: "Есть мобильное приложение?",
    a: "Веб-приложение адаптировано для мобильных браузеров. Поддержка PWA скоро появится.",
  },
  {
    q: "Моей платформы нет в списке. Что делать?",
    a: "Вы всё равно можете импортировать сделки — загрузите любой CSV/XLSX и вручную сопоставьте колонки с нашими полями. А если хотите автосинхронизацию — напишите в поддержку, мы постоянно добавляем новые интеграции.",
  },
  {
    q: "Есть ли экономический календарь?",
    a: "Да — бесплатный экономический календарь с важными макрособытиями (инфляция, ставки центробанков, занятость): прогноз, факт и предыдущее значение в вашем часовом поясе. Доступен без регистрации. Ведите по этим событиям журнал сделок, чтобы видеть, как новости влияют на ваши результаты.",
  },
  {
    q: "Как можно с вами связаться?",
    a: "Напишите нам на почту info@dnevnik.trade, в Telegram @dt_journal или откройте тикет в поддержке — обычно отвечаем в течение нескольких часов.",
  },
];

const appJsonLd = {
  "@context": "https://schema.org",
  "@type": "SoftwareApplication",
  name: "DnevnikTrade",
  description,
  url,
  image: ogImage,
  applicationCategory: "FinanceApplication",
  operatingSystem: "Web",
  inLanguage: "ru",
  publisher: {
    "@type": "Organization",
    name: "DnevnikTrade",
    url,
  },
  offers: [
    { "@type": "Offer", name: "Free", price: "0", priceCurrency: "USD", category: "Free" },
    { "@type": "Offer", name: "Pro (месяц)", price: "15", priceCurrency: "USD", category: "Subscription" },
    { "@type": "Offer", name: "Pro (6 мес)", price: "79", priceCurrency: "USD", category: "Subscription" },
    { "@type": "Offer", name: "Pro (год)", price: "129", priceCurrency: "USD", category: "Subscription" },
  ],
};

export default function LandingPage() {
  const faqJsonLd = {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    mainEntity: FAQ_RU.map(({ q, a }) => ({
      "@type": "Question",
      name: q,
      acceptedAnswer: { "@type": "Answer", text: a },
    })),
  };

  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(appJsonLd) }}
      />
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(faqJsonLd) }}
      />
      <LandingClient />
    </>
  );
}
