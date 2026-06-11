"use client";
import { useId } from "react";
import type { ReactNode } from "react";

// Custom duotone icon set for the landing feature grid. Hand-drawn paths —
// trading metaphors (candles, equity curves, grade bars) instead of stock
// shapes. All icons share the 24x24 grid, a brand gradient stroke and
// translucent fills; grade/profit elements use the green/yellow/red palette.

export type LandingIconProps = { size?: number; className?: string };

function Svg({ size = 20, className, children }: LandingIconProps & { children: ReactNode }) {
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

function Grad({ id, from = "#3b82f6", to = "#8b5cf6" }: { id: string; from?: string; to?: string }) {
  return (
    <defs>
      <linearGradient id={id} x1="4" y1="20" x2="20" y2="4" gradientUnits="userSpaceOnUse">
        <stop stopColor={from} />
        <stop offset="1" stopColor={to} />
      </linearGradient>
    </defs>
  );
}

/* ИИ-анализ — мягкая четырёхлучевая искра с искрой-спутником */
export function IconAI({ size, className }: LandingIconProps) {
  const id = useId();
  return (
    <Svg size={size} className={className}>
      <Grad id={id} from="#8b5cf6" to="#60a5fa" />
      <path
        d="M11 4.5 C11.7 8.6 13.4 10.3 17.5 11 C13.4 11.7 11.7 13.4 11 17.5 C10.3 13.4 8.6 11.7 4.5 11 C8.6 10.3 10.3 8.6 11 4.5 Z"
        fill={`url(#${id})`}
        fillOpacity="0.2"
        stroke={`url(#${id})`}
        strokeWidth="1.7"
        strokeLinejoin="round"
      />
      <path
        d="M18.2 14.6 C18.6 16.6 19.4 17.4 21.4 17.8 C19.4 18.2 18.6 19 18.2 21 C17.8 19 17 18.2 15 17.8 C17 17.4 17.8 16.6 18.2 14.6 Z"
        fill={`url(#${id})`}
        fillOpacity="0.4"
        stroke={`url(#${id})`}
        strokeWidth="1.4"
        strokeLinejoin="round"
      />
      <circle cx="19" cy="5.4" r="1.1" fill={`url(#${id})`} />
    </Svg>
  );
}

/* Автоимпорт сделок — стрелка влетает в растущие свечи */
export function IconAutoImport({ size, className }: LandingIconProps) {
  const id = useId();
  return (
    <Svg size={size} className={className}>
      <Grad id={id} />
      <path d="M3.2 4.2 C6.5 3.8 8.6 5.5 9.9 8.4" stroke={`url(#${id})`} strokeWidth="1.7" strokeLinecap="round" />
      <path d="M7.7 7.8 L9.9 8.4 L10.4 6.2" stroke={`url(#${id})`} strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M6.4 11.2 V19.4" stroke="#22c55e" strokeWidth="1.4" strokeLinecap="round" />
      <rect x="4.8" y="12.8" width="3.2" height="4.8" rx="0.9" fill="#22c55e" fillOpacity="0.9" />
      <path d="M11.9 8.8 V18" stroke="#ef4444" strokeWidth="1.4" strokeLinecap="round" />
      <rect x="10.3" y="10.4" width="3.2" height="5.8" rx="0.9" fill="#ef4444" fillOpacity="0.9" />
      <path d="M17.4 5.6 V15.4" stroke="#22c55e" strokeWidth="1.4" strokeLinecap="round" />
      <rect x="15.8" y="7.3" width="3.2" height="6.3" rx="0.9" fill="#22c55e" fillOpacity="0.9" />
    </Svg>
  );
}

/* Аналитика и рейтинг сетапов — бары-оценки C/B/A со звёздочкой над лучшим */
export function IconRating({ size, className }: LandingIconProps) {
  return (
    <Svg size={size} className={className}>
      <rect x="4.6" y="14.6" width="3.6" height="5" rx="1" fill="#ef4444" fillOpacity="0.85" />
      <rect x="10.2" y="11" width="3.6" height="8.6" rx="1" fill="#eab308" fillOpacity="0.85" />
      <rect x="15.8" y="6.6" width="3.6" height="13" rx="1" fill="#22c55e" fillOpacity="0.95" />
      <path
        d="M17.6 1.9 C17.85 3 18.3 3.45 19.4 3.7 C18.3 3.95 17.85 4.4 17.6 5.5 C17.35 4.4 16.9 3.95 15.8 3.7 C16.9 3.45 17.35 3 17.6 1.9 Z"
        fill="#22c55e"
      />
    </Svg>
  );
}

/* Бэктест на истории — дуга перемотки вокруг кнопки воспроизведения */
export function IconBacktest({ size, className }: LandingIconProps) {
  const id = useId();
  return (
    <Svg size={size} className={className}>
      <Grad id={id} />
      <path d="M20 12 a8 8 0 1 1 -2.34 -5.66" stroke={`url(#${id})`} strokeWidth="1.7" strokeLinecap="round" />
      <path d="M16.7 3.9 L17.7 6.4 L20.3 5.6" stroke={`url(#${id})`} strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
      <path
        d="M10.2 8.9 v6.2 c0 .55 .6 .9 1.08 .62 l5.1-3.1 c.46-.28 .46-.96 0-1.24 l-5.1-3.1 c-.48-.28-1.08 .07-1.08 .62 Z"
        fill={`url(#${id})`}
        fillOpacity="0.25"
        stroke={`url(#${id})`}
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
    </Svg>
  );
}

/* Дневник трейдера — раскрытая книга, на правой странице эквити-кривая */
export function IconJournal({ size, className }: LandingIconProps) {
  const id = useId();
  return (
    <Svg size={size} className={className}>
      <Grad id={id} />
      <path
        d="M12 5.4 C10.2 4 7.4 3.5 4.4 3.9 V17.8 C7.4 17.4 10.2 17.9 12 19.3 C13.8 17.9 16.6 17.4 19.6 17.8 V3.9 C16.6 3.5 13.8 4 12 5.4 Z"
        fill={`url(#${id})`}
        fillOpacity="0.12"
        stroke={`url(#${id})`}
        strokeWidth="1.7"
        strokeLinejoin="round"
      />
      <path d="M12 5.4 V19.3" stroke={`url(#${id})`} strokeWidth="1.5" strokeLinecap="round" />
      <path d="M6.6 8.3 C7.8 8.2 8.8 8.3 9.7 8.6" stroke={`url(#${id})`} strokeWidth="1.4" strokeLinecap="round" strokeOpacity="0.7" />
      <path d="M6.6 11.3 C7.8 11.2 8.8 11.3 9.7 11.6" stroke={`url(#${id})`} strokeWidth="1.4" strokeLinecap="round" strokeOpacity="0.7" />
      <path d="M14.2 12.8 L15.8 11 L16.9 11.9 L18.2 9.9" stroke="#22c55e" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="18.2" cy="9.9" r="0.95" fill="#22c55e" />
    </Svg>
  );
}

/* Калькулятор позиции — на экране калькулятора мини-график */
export function IconCalc({ size, className }: LandingIconProps) {
  const id = useId();
  return (
    <Svg size={size} className={className}>
      <Grad id={id} />
      <rect x="6" y="3.2" width="12" height="17.6" rx="2.6" fill={`url(#${id})`} fillOpacity="0.08" stroke={`url(#${id})`} strokeWidth="1.7" />
      <rect x="8.4" y="5.9" width="7.2" height="3.7" rx="1" stroke={`url(#${id})`} strokeWidth="1.3" />
      <path d="M9.6 8.5 L10.7 7.4 L11.7 8.1 L13.2 6.7" stroke="#22c55e" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="9.6" cy="13.3" r="1.05" fill={`url(#${id})`} />
      <circle cx="14.4" cy="13.3" r="1.05" fill={`url(#${id})`} />
      <circle cx="9.6" cy="17.1" r="1.05" fill={`url(#${id})`} />
      <circle cx="14.4" cy="17.1" r="1.05" fill="#22c55e" />
    </Svg>
  );
}

/* Правила, чеклист и сетапы — планшет: два выполнено, одно нарушено */
export function IconRules({ size, className }: LandingIconProps) {
  const id = useId();
  return (
    <Svg size={size} className={className}>
      <Grad id={id} />
      <rect x="5.2" y="4" width="13.6" height="16.8" rx="2.6" fill={`url(#${id})`} fillOpacity="0.08" stroke={`url(#${id})`} strokeWidth="1.7" />
      <rect x="9.2" y="2.4" width="5.6" height="3.2" rx="1.4" fill={`url(#${id})`} fillOpacity="0.3" stroke={`url(#${id})`} strokeWidth="1.4" />
      <path d="M8 10.4 L9.15 11.55 L11.1 9.3" stroke="#22c55e" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M13.3 10.5 H16.7" stroke={`url(#${id})`} strokeWidth="1.5" strokeLinecap="round" strokeOpacity="0.8" />
      <path d="M8 14.6 L9.15 15.75 L11.1 13.5" stroke="#22c55e" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M13.3 14.7 H16.7" stroke={`url(#${id})`} strokeWidth="1.5" strokeLinecap="round" strokeOpacity="0.8" />
      <path d="M8.4 17.5 L10.1 19.2 M10.1 17.5 L8.4 19.2" stroke="#ef4444" strokeWidth="1.5" strokeLinecap="round" />
      <path d="M13.3 18.4 H16.7" stroke={`url(#${id})`} strokeWidth="1.5" strokeLinecap="round" strokeOpacity="0.5" />
    </Svg>
  );
}

/* Менторство — наставник и растущая кривая ученика */
export function IconMentor({ size, className }: LandingIconProps) {
  const id = useId();
  return (
    <Svg size={size} className={className}>
      <Grad id={id} />
      <circle cx="9" cy="7.8" r="2.7" fill={`url(#${id})`} fillOpacity="0.15" stroke={`url(#${id})`} strokeWidth="1.7" />
      <path d="M3.8 19.2 C3.8 15.9 6 14 9 14 C10.7 14 12.1 14.6 13.1 15.7" stroke={`url(#${id})`} strokeWidth="1.7" strokeLinecap="round" />
      <path d="M13.6 12.4 L15.7 10 L17.2 11.3 L19.9 8.1" stroke="#22c55e" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M17.7 7.9 H20 V10.2" stroke="#22c55e" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </Svg>
  );
}

/* Русский и English — пузырь сообщения с глобусом внутри */
export function IconLang({ size, className }: LandingIconProps) {
  const id = useId();
  return (
    <Svg size={size} className={className}>
      <Grad id={id} />
      <path
        d="M19.8 6 a2.6 2.6 0 0 0 -2.6 -2.6 H6.8 A2.6 2.6 0 0 0 4.2 6 v7.6 a2.6 2.6 0 0 0 2.6 2.6 h.7 v2.9 c0 .5 .6 .78 1 .45 l4.1 -3.35 h4.6 a2.6 2.6 0 0 0 2.6 -2.6 Z"
        fill={`url(#${id})`}
        fillOpacity="0.1"
        stroke={`url(#${id})`}
        strokeWidth="1.7"
        strokeLinejoin="round"
      />
      <circle cx="12" cy="9.8" r="3.3" stroke={`url(#${id})`} strokeWidth="1.4" />
      <ellipse cx="12" cy="9.8" rx="1.45" ry="3.3" stroke={`url(#${id})`} strokeWidth="1.1" strokeOpacity="0.9" />
      <path d="M8.7 9.8 H15.3" stroke={`url(#${id})`} strokeWidth="1.1" strokeOpacity="0.9" />
    </Svg>
  );
}
