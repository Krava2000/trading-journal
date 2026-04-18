# cTrader Blog Article Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Publish a Russian SEO-optimized blog post «Как экспортировать сделки из cTrader в дневник трейдера», mirroring the structure of the existing MT5 export article.

**Architecture:** Single MDX file added to `content/blog/`, registered in `frontend/lib/blog.ts` ordering array, consumed by the existing MDX pipeline ([frontend/app/blog/[slug]/page.tsx](../../frontend/app/blog/[slug]/page.tsx)). No new routes, no new components — just content and a one-line registration. Deployment gate: `NEXT_PUBLIC_CTRADER_ENABLED=true` must be set on prod before publish so the in-app picker actually shows the cTrader option readers are directed to.

**Tech Stack:** Next.js 16 App Router, MDX (`next-mdx-remote`), `gray-matter` frontmatter, `remark-gfm` for GFM tables, existing shared `mdxComponents`.

**Reference spec:** [docs/superpowers/specs/2026-04-18-blog-ctrader-integration-design.md](../specs/2026-04-18-blog-ctrader-integration-design.md)

**Reference post (to mirror):** [content/blog/eksport-sdelok-iz-mt5.mdx](../../content/blog/eksport-sdelok-iz-mt5.mdx)

---

## File Structure

- **Create:** `content/blog/eksport-sdelok-iz-ctrader.mdx` — full article (frontmatter + MDX body).
- **Modify:** `frontend/lib/blog.ts` — add slug to the top of `POST_ORDER`.
- **Assets (already present, verify):**
  - `frontend/public/blog/ctrader-broker-picker.png`
  - `frontend/public/blog/ctrader-oauth-screen.png`
  - `frontend/public/blog/ctrader-account-picker.png`

No new components. No tests (blog is content-only, no runtime logic added; existing blog pages are covered by `npm run build` static generation which will fail loudly if the MDX is malformed or frontmatter is missing).

---

### Task 1: Create the MDX article file

**Files:**
- Create: `content/blog/eksport-sdelok-iz-ctrader.mdx`

- [ ] **Step 1: Verify screenshots exist**

Run: `ls frontend/public/blog/ctrader-*.png`
Expected: three files listed — `ctrader-account-picker.png`, `ctrader-broker-picker.png`, `ctrader-oauth-screen.png`. If any missing, STOP and report — article cannot reference missing assets.

- [ ] **Step 2: Write the MDX file**

Create `content/blog/eksport-sdelok-iz-ctrader.mdx` with exactly this content:

````markdown
---
title: "Как экспортировать сделки из cTrader в дневник трейдера"
description: "Два способа перенести историю сделок из cTrader в торговый дневник — ручной экспорт Statement и OAuth-синхронизация без пароля."
category: "Импорт"
readingTime: 5
slug: "eksport-sdelok-iz-ctrader"
keywords: ["экспорт сделок cTrader", "cTrader дневник трейдера", "импорт сделок из cTrader", "синхронизация cTrader", "cTrader statement", "торговый дневник cTrader", "cTrader OAuth", "cTrader история сделок"]
relatedPosts: ["eksport-sdelok-iz-mt5", "zagruzka-csv-xlsx", "kak-vesti-torgovyj-dnevnik"]
---

У вас есть история сделок в cTrader, и вы хотите перенести её в торговый дневник для анализа. Есть два способа экспортировать сделки из cTrader: ручной экспорт Statement-отчёта и OAuth-синхронизация без пароля. Разберём оба — от простого к удобному.

## Способ 1: Ручной экспорт Statement

Этот способ работает с любым дневником и не требует OAuth-доступа к вашему аккаунту.

### Шаг 1. Откройте вкладку History

В нижней панели cTrader перейдите в **Trade Watch** → вкладка **History**. Если её не видно — правый клик на панели вкладок и включите.

### Шаг 2. Выберите период

В верхней части вкладки History задайте диапазон **From / To**. Для полной истории — максимальный возможный период.

### Шаг 3. Создайте Statement

Правый клик внутри History → **Create Statement** → выберите формат **CSV** (или XLSX) → сохраните файл.

### Шаг 4. Загрузите в дневник

В [DnevnikTrade](https://dnevnik.trade/register) перейдите в **«Счета»**, создайте новый счёт и загрузите файл. Формат cTrader Statement распознаётся автоматически — ручной маппинг колонок не нужен. Система распарсит тикеты, цены входа и выхода, объёмы, P&L, комиссии и свопы.

**Минусы ручного экспорта:**

- Нужно повторять каждый раз, когда появляются новые сделки
- Легко забыть и потерять непрерывность данных
- Открытые позиции не попадают в Statement
- Изменения SL/TP после входа не фиксируются

## Способ 2: OAuth-синхронизация (рекомендуем)

Синхронизация решает главные проблемы ручного экспорта. Вы подключаете счёт один раз через безопасный OAuth, а потом просто нажимаете «Синхронизировать» — или сделки подтягиваются автоматически в фоне.

### Как это работает

Вы нажимаете «Подключить cTrader» — открывается окно Spotware, вы логинитесь в cTrader ID и подтверждаете доступ. DnevnikTrade получает read-only токен и подтягивает историю сделок напрямую через cTrader Open API. **Пароль от cTrader мы не видим и не храним.**

### Чем OAuth безопаснее пароля

- **Read-only скоуп** — токен даёт право только читать историю и открытые позиции. Ввод/вывод средств и торговля от имени приложения невозможны
- **Отзыв в один клик** — cTrader ID → Connected Apps → Revoke. Доступ обрывается мгновенно
- **Шифрование на нашей стороне** — токен хранится в БД зашифрованным ключом Fernet, расшифровывается только в момент синхронизации

### Настройка в DnevnikTrade

**1. Создайте счёт и выберите cTrader:**

![Выбор брокера — MetaTrader 5, Binance, Bybit, cTrader](/blog/ctrader-broker-picker.png)

**2. Авторизуйтесь в Spotware:**

![Экран авторизации Spotware — cTrader ID](/blog/ctrader-oauth-screen.png)

После клика на cTrader откроется popup Spotware. Войдите в cTrader ID, подтвердите доступ приложения DnevnikTrade — popup закроется автоматически, и вы вернётесь в дневник.

**3. Выберите, какие счета подключить:**

![Picker счетов cTrader — live, demo, балансы, брокер](/blog/ctrader-account-picker.png)

Под вашим cTrader ID может быть несколько торговых счетов — live и demo, у разных брокеров. Отметьте те, которые хотите вести в дневнике. Каждый сохранится как отдельный счёт и будет синхронизироваться независимо.

### Что происходит после подключения

- Первая синхронизация подтянет всю историю сразу
- Дальше фоновая автосинхра подтягивает новые сделки
- Кнопка **«Синхронизировать»** на карточке счёта — для немедленного обновления
- Повторная синхра не создаёт дубликатов
- Открытые позиции отображаются в реальном времени

## Какой способ выбрать

| | Ручной Statement | OAuth cTrader |
|---|---|---|
| Новые сделки | Выгружать вручную каждый раз | Автосинхра + кнопка |
| Открытые позиции | Не попадают | Отображаются |
| Несколько счетов | Отдельный файл на каждый | Выбор из списка в одну сессию |
| Безопасность | Файл на вашем диске | OAuth read-only + шифрование |
| Подходит для | Разовый анализ | Постоянное ведение дневника |

Ручной Statement подходит, если вы хотите разово проанализировать старые сделки. Для регулярной работы [OAuth-синхронизация cTrader](https://dnevnik.trade/register) экономит время и гарантирует, что ни одна сделка не потеряется.

## Частые вопросы

**Работает ли с FxPro, Pepperstone, IC Markets и другими cTrader-брокерами?**

Да. OAuth работает на уровне cTrader ID — брокер не важен. Если у вашего брокера есть cTrader-платформа, интеграция работает.

**Что если у меня несколько счетов cTrader?**

Picker после OAuth покажет все торговые счета под вашим cTrader ID — live, demo, у всех брокеров. Отмечаете нужные — каждый сохраняется как отдельный счёт в дневнике и синхронизируется независимо.

**Безопасно ли давать OAuth-доступ?**

Да. Скоуп `trading` — только чтение истории и открытых позиций. Ни ввод/вывод средств, ни торговля от имени приложения невозможны. Отозвать доступ можно в один клик: cTrader ID → Connected Apps → Revoke.

**Нужно ли периодически переподключаться?**

Иногда. Система автоматически обновляет токен в фоне, но при долгом простое или смене пароля в cTrader ID токен может протухнуть. На карточке счёта появится значок **⚠ переподключите** — один клик, новая OAuth-сессия, вся история остаётся на месте.

**А если у меня MT5, а не cTrader?**

У нас есть [отдельный гайд по экспорту из MT5](/blog/eksport-sdelok-iz-mt5) — там разобраны ручной CSV и синхронизация через инвесторский пароль.

## Итог

Ручной Statement из cTrader — это 4 клика и CSV-файл. OAuth-синхронизация — это 1 раз настроить и забыть. Выбирайте то, что подходит под ваш стиль работы.
````

- [ ] **Step 3: Verify frontmatter parses**

Run: `cd frontend && node -e "const fs=require('fs'),m=require('gray-matter');const r=m(fs.readFileSync('../content/blog/eksport-sdelok-iz-ctrader.mdx','utf-8'));console.log(JSON.stringify(r.data,null,2))"`

Expected: JSON object with `title`, `description`, `category: "Импорт"`, `readingTime: 5`, `slug: "eksport-sdelok-iz-ctrader"`, `keywords` array (8 items), `relatedPosts` array (3 items). No errors.

- [ ] **Step 4: Commit**

```bash
git add content/blog/eksport-sdelok-iz-ctrader.mdx
git commit -m "blog: add cTrader export article (MDX)

Mirrors MT5 export post structure. Two methods: manual Statement CSV
and OAuth sync. SEO frontmatter targets 'экспорт сделок cTrader'
and adjacent long-tail keywords.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

### Task 2: Register the post in the blog index

**Files:**
- Modify: `frontend/lib/blog.ts:19-25`

- [ ] **Step 1: Read the current POST_ORDER**

Read [frontend/lib/blog.ts:19-25](../../frontend/lib/blog.ts#L19-L25). Confirm the constant looks like:

```ts
const POST_ORDER: string[] = [
  "luchshij-zhurnal-sdelok-2026",
  "zagruzka-csv-xlsx",
  "ai-analiz-sdelok",
  "eksport-sdelok-iz-mt5",
  "kak-vesti-torgovyj-dnevnik",
];
```

- [ ] **Step 2: Add the new slug at the top**

Edit `frontend/lib/blog.ts` — replace the block above with:

```ts
const POST_ORDER: string[] = [
  "eksport-sdelok-iz-ctrader",
  "luchshij-zhurnal-sdelok-2026",
  "zagruzka-csv-xlsx",
  "ai-analiz-sdelok",
  "eksport-sdelok-iz-mt5",
  "kak-vesti-torgovyj-dnevnik",
];
```

- [ ] **Step 3: Verify the module still parses and exports the new slug**

Run: `cd frontend && npx tsc --noEmit`

Expected: zero errors. If errors appear, check indentation / trailing commas.

Run: `cd frontend && node -e "const b=require('./lib/blog.ts');"` is **not** expected to work (TypeScript), so instead verify via the build in Task 3.

- [ ] **Step 4: Commit**

```bash
git add frontend/lib/blog.ts
git commit -m "blog: register cTrader article in POST_ORDER

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

### Task 3: Verify the build and visual rendering

**Files:** none modified; verification only.

- [ ] **Step 1: Run production build**

Run: `cd frontend && npm run build`

Expected:
- Build completes without errors
- `/blog/eksport-sdelok-iz-ctrader` appears in the static routes list
- No MDX compile errors
- No 404s for the three `/blog/ctrader-*.png` images

If build fails on MDX compilation: re-check that the backtick-heavy code fences are correctly escaped and there are no stray `<` characters interpreted as JSX tags.

- [ ] **Step 2: Start production server and fetch the page**

Run in one terminal: `cd frontend && npm start`

Run in another:
```bash
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:3000/blog/eksport-sdelok-iz-ctrader
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:3000/blog
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:3000/blog/ctrader-broker-picker.png
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:3000/blog/ctrader-oauth-screen.png
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:3000/blog/ctrader-account-picker.png
```

Expected: `200` for all five.

- [ ] **Step 3: Visual check in browser**

Open http://localhost:3000/blog — verify the new cTrader post card appears **first** in the list with the correct title, description, "Импорт" category badge, and "5 мин чтения" tag.

Open http://localhost:3000/blog/eksport-sdelok-iz-ctrader — verify:
- H1 renders with correct title
- Lede paragraph shows
- All three images load (not broken-image icons)
- Comparison table renders with proper headers/rows (GFM)
- FAQ questions are bold, answers follow
- Related posts block at the bottom shows MT5 export, CSV/XLSX import, and the trading diary guide
- Both light and dark theme render cleanly (toggle via the theme switcher)

Stop the server when done: Ctrl+C.

- [ ] **Step 4: Lint**

Run: `cd frontend && npm run lint`

Expected: no new warnings or errors from `lib/blog.ts` changes.

- [ ] **Step 5: No commit**

Verification task — no files changed in this task.

---

### Task 4: Pre-publish deployment gate (documentation only)

**Files:** none modified; this task is a checklist entry for whoever deploys.

- [ ] **Step 1: Record the deploy gate**

Before pushing this change to prod (or immediately after), the deployer **must** set `NEXT_PUBLIC_CTRADER_ENABLED=true` in the prod frontend environment. Otherwise readers of the article will click through to the app and find no cTrader option in the account platform picker (see [frontend/app/dashboard/accounts/page.tsx:44-48](../../frontend/app/dashboard/accounts/page.tsx#L44-L48)).

Recommended verification after deploy:
1. Visit `https://dnevnik.trade/dashboard/accounts` on a logged-in account
2. Click "Добавить счёт" → "Автосинхронизация"
3. Confirm cTrader tile appears alongside MT5, Binance, Bybit
4. Visit `https://dnevnik.trade/blog/eksport-sdelok-iz-ctrader` and confirm 200 + correct rendering

- [ ] **Step 2: (Optional but recommended) Update the stale KYC comment**

The comment at [frontend/app/dashboard/accounts/page.tsx:44-48](../../frontend/app/dashboard/accounts/page.tsx#L44-L48) describes a pending Spotware KYC review that is now complete. A future cleanup PR should either remove the flag entirely or update the comment. Out of scope for this plan — mention to the user separately.

---

## Self-Review Pass

**Spec coverage check:**

| Spec section | Task |
|---|---|
| Frontmatter | Task 1 Step 2 |
| Лид (SEO keywords in first paragraph) | Task 1 Step 2 (first paragraph) |
| H2. Способ 1 + Шаги 1-4 + Минусы | Task 1 Step 2 |
| H2. Способ 2 + подразделы | Task 1 Step 2 |
| Сравнительная таблица | Task 1 Step 2 |
| FAQ (5 вопросов) | Task 1 Step 2 |
| Итог + CTA | Task 1 Step 2 |
| 3 скриншота | Task 1 Step 1 (verify) + references in Step 2 |
| Registration in `POST_ORDER` | Task 2 |
| Internal linking (`/register` × 2, MT5-пост, CSV-пост via relatedPosts) | Task 1 Step 2 |
| Deployment gate (`NEXT_PUBLIC_CTRADER_ENABLED`) | Task 4 |
| Success criteria (MDX parses, build passes, images 200) | Task 1 Step 3 + Task 3 |

All spec sections covered.

**Placeholder scan:** none found — every step has concrete commands or full content blocks.

**Type/name consistency:** slug `eksport-sdelok-iz-ctrader` used consistently in frontmatter, `POST_ORDER`, URLs, and filenames. Frontmatter fields match the `BlogPost` interface in [frontend/lib/blog.ts:7-16](../../frontend/lib/blog.ts#L7-L16).
