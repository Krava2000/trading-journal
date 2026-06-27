import type { ReactNode } from "react";

// Custom icon set for the dashboard sidebar. Same hand-drawn trading
// metaphors as components/landing/icons.tsx (book + equity curve, grade
// bars, rewind-play, candles), redrawn in a single currentColor so icons
// follow nav states (active/hover/dim/locked) and every accent theme.
// Depth comes from opacity layers instead of extra colors.

export type NavIconProps = { size?: number; className?: string };

function Svg({ size = 16, className, children }: NavIconProps & { children: ReactNode }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      className={className}
      aria-hidden
    >
      {children}
    </svg>
  );
}

/* Обзор — плитки дашборда: KPI, график с кривой, мини-бары */
export function NavOverview({ size, className }: NavIconProps) {
  return (
    <Svg size={size} className={className}>
      <rect x="3.2" y="3.2" width="8.2" height="6.2" rx="1.8" fill="currentColor" fillOpacity="0.14" stroke="currentColor" strokeWidth="1.6" />
      <rect x="13" y="3.2" width="7.8" height="9.6" rx="1.8" stroke="currentColor" strokeWidth="1.6" />
      <path d="M14.9 9.7 L16.3 7.9 L17.5 8.8 L19.1 6.6" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
      <rect x="3.2" y="11" width="8.2" height="9.8" rx="1.8" stroke="currentColor" strokeWidth="1.6" />
      <rect x="5.2" y="16.2" width="1.7" height="2.7" rx="0.5" fill="currentColor" fillOpacity="0.45" />
      <rect x="7.9" y="14.6" width="1.7" height="4.3" rx="0.5" fill="currentColor" fillOpacity="0.85" />
      <rect x="13" y="14.6" width="7.8" height="6.2" rx="1.8" fill="currentColor" fillOpacity="0.14" stroke="currentColor" strokeWidth="1.6" strokeOpacity="0.6" />
    </Svg>
  );
}

/* Дневник — раскрытая книга, на правой странице эквити-кривая */
export function NavJournal({ size, className }: NavIconProps) {
  return (
    <Svg size={size} className={className}>
      <path
        d="M12 5.4 C10.2 4 7.4 3.5 4.4 3.9 V17.8 C7.4 17.4 10.2 17.9 12 19.3 C13.8 17.9 16.6 17.4 19.6 17.8 V3.9 C16.6 3.5 13.8 4 12 5.4 Z"
        fill="currentColor"
        fillOpacity="0.1"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinejoin="round"
      />
      <path d="M12 5.4 V19.3" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeOpacity="0.55" />
      <path d="M6.6 8.3 C7.8 8.2 8.8 8.3 9.7 8.6" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeOpacity="0.55" />
      <path d="M6.6 11.3 C7.8 11.2 8.8 11.3 9.7 11.6" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeOpacity="0.55" />
      <path d="M14.2 12.8 L15.8 11 L16.9 11.9 L18.2 9.9" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="18.2" cy="9.9" r="0.95" fill="currentColor" />
    </Svg>
  );
}

/* Сделки — три свечи: бычьи залиты, медвежья полая */
export function NavTrades({ size, className }: NavIconProps) {
  return (
    <Svg size={size} className={className}>
      <path d="M6.4 6.2 V18.6" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeOpacity="0.6" />
      <rect x="4.8" y="9" width="3.2" height="5.6" rx="0.9" fill="currentColor" fillOpacity="0.88" />
      <path d="M12 3.4 V16" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeOpacity="0.6" />
      <rect x="10.4" y="5.8" width="3.2" height="5.4" rx="0.9" fill="currentColor" fillOpacity="0.14" stroke="currentColor" strokeWidth="1.4" />
      <path d="M17.6 8 V20.6" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeOpacity="0.6" />
      <rect x="16" y="10.8" width="3.2" height="6.2" rx="0.9" fill="currentColor" fillOpacity="0.88" />
    </Svg>
  );
}

/* Сетапы — стопка слоёв-конфлюэнций, нижние растворяются */
export function NavSetups({ size, className }: NavIconProps) {
  return (
    <Svg size={size} className={className}>
      <path
        d="M12 3.6 L20.2 8 L12 12.4 L3.8 8 Z"
        fill="currentColor"
        fillOpacity="0.15"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinejoin="round"
      />
      <path d="M4.4 12.1 L12 16.2 L19.6 12.1" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" strokeOpacity="0.6" />
      <path d="M4.4 16.1 L12 20.2 L19.6 16.1" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" strokeOpacity="0.3" />
    </Svg>
  );
}

/* Правила — планшет-чеклист: два выполнено, одно нарушено */
export function NavRules({ size, className }: NavIconProps) {
  return (
    <Svg size={size} className={className}>
      <rect x="5.2" y="4" width="13.6" height="16.8" rx="2.6" fill="currentColor" fillOpacity="0.08" stroke="currentColor" strokeWidth="1.7" />
      <rect x="9.2" y="2.4" width="5.6" height="3.2" rx="1.4" fill="currentColor" fillOpacity="0.25" stroke="currentColor" strokeWidth="1.4" />
      <path d="M8 10.4 L9.15 11.55 L11.1 9.3" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M13.3 10.5 H16.7" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeOpacity="0.5" />
      <path d="M8 14.6 L9.15 15.75 L11.1 13.5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M13.3 14.7 H16.7" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeOpacity="0.5" />
      <path d="M8.4 17.5 L10.1 19.2 M10.1 17.5 L8.4 19.2" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeOpacity="0.75" />
      <path d="M13.3 18.4 H16.7" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeOpacity="0.3" />
    </Svg>
  );
}

/* Аналитика — бары-оценки с искрой над лучшим */
export function NavAnalytics({ size, className }: NavIconProps) {
  return (
    <Svg size={size} className={className}>
      <rect x="4.6" y="14.6" width="3.6" height="5" rx="1" fill="currentColor" fillOpacity="0.35" />
      <rect x="10.2" y="11" width="3.6" height="8.6" rx="1" fill="currentColor" fillOpacity="0.6" />
      <rect x="15.8" y="6.6" width="3.6" height="13" rx="1" fill="currentColor" fillOpacity="0.95" />
      <path
        d="M17.6 1.9 C17.85 3 18.3 3.45 19.4 3.7 C18.3 3.95 17.85 4.4 17.6 5.5 C17.35 4.4 16.9 3.95 15.8 3.7 C16.9 3.45 17.35 3 17.6 1.9 Z"
        fill="currentColor"
      />
    </Svg>
  );
}

/* Бэк-тест — дуга перемотки вокруг кнопки воспроизведения */
export function NavBacktest({ size, className }: NavIconProps) {
  return (
    <Svg size={size} className={className}>
      <path d="M20 12 a8 8 0 1 1 -1.6 -4.8" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
      <path d="M20.3 9.8 L16.7 8.5 L20.1 5.9 Z" fill="currentColor" />
      <path
        d="M10.2 8.9 v6.2 c0 .55 .6 .9 1.08 .62 l5.1-3.1 c.46-.28 .46-.96 0-1.24 l-5.1-3.1 c-.48-.28-1.08 .07-1.08 .62 Z"
        fill="currentColor"
        fillOpacity="0.2"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
    </Svg>
  );
}

/* Калькулятор риска — на экране калькулятора мини-график */
export function NavCalc({ size, className }: NavIconProps) {
  return (
    <Svg size={size} className={className}>
      <rect x="6" y="3.2" width="12" height="17.6" rx="2.6" fill="currentColor" fillOpacity="0.08" stroke="currentColor" strokeWidth="1.7" />
      <rect x="8.4" y="5.9" width="7.2" height="3.7" rx="1" stroke="currentColor" strokeWidth="1.3" strokeOpacity="0.65" />
      <path d="M9.6 8.5 L10.7 7.4 L11.7 8.1 L13.2 6.7" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="9.6" cy="13.3" r="1.05" fill="currentColor" fillOpacity="0.55" />
      <circle cx="14.4" cy="13.3" r="1.05" fill="currentColor" fillOpacity="0.55" />
      <circle cx="9.6" cy="17.1" r="1.05" fill="currentColor" fillOpacity="0.55" />
      <circle cx="14.4" cy="17.1" r="1.05" fill="currentColor" />
    </Svg>
  );
}

/* Гайд — академическая шапочка с кисточкой */
export function NavGuide({ size, className }: NavIconProps) {
  return (
    <Svg size={size} className={className}>
      <path
        d="M12 4.4 L21 8.5 L12 12.6 L3 8.5 Z"
        fill="currentColor"
        fillOpacity="0.15"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinejoin="round"
      />
      <path d="M6.8 10.8 V14.8 C6.8 16.3 9.1 17.5 12 17.5 C14.9 17.5 17.2 16.3 17.2 14.8 V10.8" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeOpacity="0.75" />
      <path d="M21 8.5 V13.4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeOpacity="0.7" />
      <circle cx="21" cy="14.6" r="0.95" fill="currentColor" />
    </Svg>
  );
}

/* Ментор / Ученик — наставник и растущая кривая ученика */
export function NavMentor({ size, className }: NavIconProps) {
  return (
    <Svg size={size} className={className}>
      <circle cx="9" cy="7.8" r="2.7" fill="currentColor" fillOpacity="0.15" stroke="currentColor" strokeWidth="1.7" />
      <path d="M3.8 19.2 C3.8 15.9 6 14 9 14 C10.7 14 12.1 14.6 13.1 15.7" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
      <path d="M13.6 12.4 L15.7 10 L17.2 11.3 L19.9 8.1" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M17.7 7.9 H20 V10.2" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </Svg>
  );
}

/* Подписка — карта с магнитной полосой */
export function NavBilling({ size, className }: NavIconProps) {
  return (
    <Svg size={size} className={className}>
      <rect x="3.4" y="5.2" width="17.2" height="13.6" rx="2.6" fill="currentColor" fillOpacity="0.08" stroke="currentColor" strokeWidth="1.7" />
      <rect x="3.4" y="8.6" width="17.2" height="2.6" fill="currentColor" fillOpacity="0.35" />
      <path d="M6.4 15 H10.4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeOpacity="0.7" />
      <circle cx="15.4" cy="15" r="1.25" fill="currentColor" fillOpacity="0.85" />
      <circle cx="17.4" cy="15" r="1.25" fill="currentColor" fillOpacity="0.45" />
    </Svg>
  );
}

/* Поддержка — гарнитура с микрофоном */
export function NavSupport({ size, className }: NavIconProps) {
  return (
    <Svg size={size} className={className}>
      <path d="M4.6 13.4 V11.6 A7.4 7.4 0 0 1 19.4 11.6 V13.4" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
      <rect x="3.4" y="12.6" width="3.6" height="5.4" rx="1.7" fill="currentColor" fillOpacity="0.15" stroke="currentColor" strokeWidth="1.6" />
      <rect x="17" y="12.6" width="3.6" height="5.4" rx="1.7" fill="currentColor" fillOpacity="0.15" stroke="currentColor" strokeWidth="1.6" />
      <path d="M18.8 18.4 C18.8 19.9 16.7 20.7 14.5 20.7" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeOpacity="0.7" />
      <circle cx="13.4" cy="20.7" r="1" fill="currentColor" />
    </Svg>
  );
}

/* Импорт сделок — сделки опускаются в кошелёк-счёт через прорезь */
export function NavImport({ size, className }: NavIconProps) {
  return (
    <Svg size={size} className={className}>
      <path
        d="M13 8.2 H17.8 A2.6 2.6 0 0 1 20.4 10.8 V16.9 A2.7 2.7 0 0 1 17.7 19.6 H6.3 A2.7 2.7 0 0 1 3.6 16.9 V10.8 A2.6 2.6 0 0 1 6.2 8.2"
        fill="currentColor"
        fillOpacity="0.08"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinecap="round"
      />
      <path d="M20.4 12.3 H17.3 A1.85 1.85 0 0 0 17.3 16 H20.4" stroke="currentColor" strokeWidth="1.5" strokeOpacity="0.75" />
      <circle cx="17.8" cy="14.15" r="0.95" fill="currentColor" fillOpacity="0.9" />
      <path d="M9.6 3 V6.4" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
      <path d="M9.6 10.4 L6.9 6.8 L12.3 6.8 Z" fill="currentColor" />
    </Svg>
  );
}

/* ИИ-анализ — четырёхлучевая искра с искрой-спутником */
export function NavAI({ size, className }: NavIconProps) {
  return (
    <Svg size={size} className={className}>
      <path
        d="M11 4.5 C11.7 8.6 13.4 10.3 17.5 11 C13.4 11.7 11.7 13.4 11 17.5 C10.3 13.4 8.6 11.7 4.5 11 C8.6 10.3 10.3 8.6 11 4.5 Z"
        fill="currentColor"
        fillOpacity="0.15"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinejoin="round"
      />
      <path
        d="M18.2 14.6 C18.6 16.6 19.4 17.4 21.4 17.8 C19.4 18.2 18.6 19 18.2 21 C17.8 19 17 18.2 15 17.8 C17 17.4 17.8 16.6 18.2 14.6 Z"
        fill="currentColor"
        fillOpacity="0.4"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinejoin="round"
      />
      <circle cx="19" cy="5.4" r="1.1" fill="currentColor" />
    </Svg>
  );
}

/* Партнёрка — партнёр и его процент с приведённых клиентов */
export function NavPartner({ size, className }: NavIconProps) {
  return (
    <Svg size={size} className={className}>
      <circle cx="8.6" cy="8" r="2.7" fill="currentColor" fillOpacity="0.15" stroke="currentColor" strokeWidth="1.7" />
      <path d="M3.6 19.4 C3.6 16.1 5.8 14.2 8.6 14.2 C10.3 14.2 11.8 14.9 12.8 16" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
      <path d="M14.6 11.6 L20 6.2" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
      <circle cx="15.4" cy="7" r="1.5" stroke="currentColor" strokeWidth="1.4" />
      <circle cx="19.2" cy="10.8" r="1.5" stroke="currentColor" strokeWidth="1.4" />
    </Svg>
  );
}

/* Экономический календарь — сетка календаря со столбиком влияния */
export function NavCalendarNews({ size, className }: NavIconProps) {
  return (
    <Svg size={size} className={className}>
      <rect x="3.2" y="4.5" width="17.6" height="15.3" rx="2.2" stroke="currentColor" strokeWidth="1.6" />
      <path d="M3.2 9 H20.8" stroke="currentColor" strokeWidth="1.6" />
      <path d="M7.5 3 V6 M16.5 3 V6" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
      <rect x="6.4" y="12" width="1.7" height="4.6" rx="0.5" fill="currentColor" fillOpacity="0.5" />
      <rect x="9.6" y="13.6" width="1.7" height="3" rx="0.5" fill="currentColor" fillOpacity="0.7" />
      <rect x="12.8" y="11" width="1.7" height="5.6" rx="0.5" fill="currentColor" fillOpacity="0.9" />
    </Svg>
  );
}
