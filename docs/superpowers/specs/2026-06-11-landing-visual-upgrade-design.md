# Лендинг: визуальный апгрейд (вариант Б)

Дата: 2026-06-11. Согласовано: вариант Б — полировка анимациями + готовые
анимированные блоки, без 3D. Инструменты на усмотрение исполнителя,
итерации по результату.

## Инструменты

- **Motion v12** (`motion`, бывший framer-motion) через `LazyMotion
  features={domAnimation}` + `m.`-компоненты — лёгкая сборка (~20 КБ gz).
  `MotionConfig reducedMotion="user"` на корне лендинга.
- Блоки в стиле Magic UI / Aceternity пишем сами (copy-paste-философия,
  без зависимостей): Marquee, NumberTicker, GridPattern, ShineBorder, Reveal,
  TiltGroup.
- Никакого three.js/Spline — лендинг это SEO-вход, LCP/TTI не трогаем.

## Что меняется по секциям

| Секция | Изменение |
|---|---|
| Hero фон | SVG-сетка (биржевой вайб) с лёгким мерцанием отдельных клеток + существующие glow-пятна |
| Hero карточки | Вход blur-in со stagger; наклон всей группы за курсором (TiltGroup, ±5°); счётчики NumberTicker (73%, +$14,271, 64.71%, 2.91); прогресс-бары растут (scaleX) |
| Hero текст слева | НЕ анимируется (LCP) |
| «Работает с» | Бегущая строка (Marquee) с fade-краями, пауза на hover |
| Story-секции, До/После, AI | Reveal при скролле (fade-up, stagger), бары роста scaleX, проценты NumberTicker |
| Бэктест-чарт | Свечи появляются последовательно при скролле |
| Demo CTA | Кнопка с переливающимся градиентом (background-position) |
| Фичи | BentoGrid: AI-карточка первой на 2 колонки с фиолетовым градиентом; hover-подъём + масштаб иконки; reveal со stagger |
| Тарифы | Pro-карточка: ShineBorder (вращающийся conic-gradient по периметру); смена цены через AnimatePresence; reveal |
| FAQ | Плавное открытие/закрытие (height auto) вместо резкого |
| Финальный CTA | Reveal |

## Ограничения

- `prefers-reduced-motion`: MotionConfig (Motion) + media-query для CSS-keyframes
  (marquee, float, мерцание сетки).
- Обе темы (dark/light): новые элементы используют `dark:`-варианты —
  лендинг синхронизирует класс на `<html>`.
- Мобильные: hero-кластер и так скрыт (`hidden md:block`), tilt только мышь,
  bento складывается в одну колонку.
- SSR/гидрация: NumberTicker рендерит финальное значение на сервере,
  анимирует от нуля при входе в кадр; GridPattern — детерминированные
  координаты (без Math.random в рендере).
- i18n: новых строк нет, используются существующие ключи.

## Файлы

- `frontend/components/landing/{Reveal,NumberTicker,Marquee,GridPattern,TiltGroup}.tsx` — новые
- `frontend/app/LandingClient.tsx` — подключение
- `frontend/app/globals.css` — keyframes (marquee, мерцание, градиент) + reduced-motion
- `frontend/package.json` — `motion`

## Проверка

`npx tsc --noEmit`, `npm run lint`, скриншоты: desktop dark/light, mobile,
все секции. Без коммита (по правилу пользователя — коммит только по запросу).
