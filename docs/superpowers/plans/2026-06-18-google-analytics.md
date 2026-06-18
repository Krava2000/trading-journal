# Google Analytics 4 (no consent banner) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add Google Analytics 4 to the whole Next.js site, loaded unconditionally (like the existing Yandex.Metrika), with correct App Router SPA pageview tracking — and update the privacy policy to truthfully reflect analytics-cookie use.

**Architecture:** Raw `gtag.js` injected via `next/script` (`afterInteractive`) from a small `"use client"` `<Analytics>` component mounted in the root layout. The Measurement ID comes from `NEXT_PUBLIC_GA_ID`; when unset the component renders nothing. GA's auto pageview is disabled (`send_page_view: false`) and a `usePathname`/`useSearchParams` effect fires `page_view` on every navigation.

**Tech Stack:** Next.js 16 (App Router), React 19, `next/script`, Jest + Testing Library, TypeScript.

> **Commit policy for this repo:** the user batches commits and never auto-commits. Do NOT commit per task. Implement all tasks, run the full verification (Task 6), then make a SINGLE commit only when the user explicitly asks. The per-task "Commit" steps from the generic plan format are intentionally omitted.

---

### Task 1: `gtag` helper

**Files:**
- Create: `frontend/lib/gtag.ts`
- Test: `frontend/__tests__/gtag.test.ts`

- [ ] **Step 1: Write the failing test**

```ts
// frontend/__tests__/gtag.test.ts
import { pageview } from "@/lib/gtag";

describe("pageview", () => {
  afterEach(() => {
    delete (window as unknown as { gtag?: unknown }).gtag;
  });

  it("sends a page_view event with the url to window.gtag", () => {
    const gtag = jest.fn();
    (window as unknown as { gtag: unknown }).gtag = gtag;

    pageview("/dashboard?tab=overview");

    expect(gtag).toHaveBeenCalledWith(
      "event",
      "page_view",
      expect.objectContaining({ page_path: "/dashboard?tab=overview" }),
    );
  });

  it("does not throw when window.gtag is absent", () => {
    expect(() => pageview("/anything")).not.toThrow();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npx jest gtag --silent`
Expected: FAIL — cannot find module `@/lib/gtag`.

- [ ] **Step 3: Write minimal implementation**

```ts
// frontend/lib/gtag.ts
// Google Analytics 4 measurement id. Unset in dev → <Analytics> renders nothing.
export const GA_ID = process.env.NEXT_PUBLIC_GA_ID;

declare global {
  interface Window {
    gtag?: (...args: unknown[]) => void;
    dataLayer?: unknown[];
  }
}

// Manual SPA page_view. App Router client navigations don't reload the page, so
// without this GA only ever sees the first url of a visit. Gated on window.gtag
// (not GA_ID) so it stays unit-testable; <Analytics> decides whether to mount.
export function pageview(url: string) {
  if (typeof window === "undefined" || !window.gtag) return;
  window.gtag("event", "page_view", {
    page_path: url,
    page_location: window.location.href,
    page_title: document.title,
  });
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd frontend && npx jest gtag --silent`
Expected: PASS (2 tests).

---

### Task 2: `<Analytics>` component

**Files:**
- Create: `frontend/components/Analytics.tsx`
- Test: `frontend/__tests__/Analytics.test.tsx`

- [ ] **Step 1: Write the failing test**

```tsx
// frontend/__tests__/Analytics.test.tsx
import React from "react";
import { render } from "@testing-library/react";

// next/script: render a plain <script> so we can assert on src/children.
jest.mock("next/script", () => ({
  __esModule: true,
  default: (props: Record<string, unknown>) => {
    const { children, strategy, ...rest } = props;
    void strategy;
    return <script {...rest}>{children as React.ReactNode}</script>;
  },
}));

// Route hooks are deterministic for the test.
jest.mock("next/navigation", () => ({
  usePathname: () => "/dashboard",
  useSearchParams: () => new URLSearchParams("tab=overview"),
}));

// GA configured + spy on pageview.
const pageview = jest.fn();
jest.mock("@/lib/gtag", () => ({ GA_ID: "G-TEST123", pageview: (u: string) => pageview(u) }));

import Analytics from "@/components/Analytics";

describe("Analytics", () => {
  beforeEach(() => pageview.mockClear());

  it("renders the gtag.js loader script with the measurement id", () => {
    const { container } = render(<Analytics />);
    const loader = Array.from(container.querySelectorAll("script")).find((s) =>
      (s.getAttribute("src") || "").includes("googletagmanager.com/gtag/js"),
    );
    expect(loader).toBeTruthy();
    expect(loader!.getAttribute("src")).toContain("G-TEST123");
  });

  it("fires a page_view for the current path+query on mount", () => {
    render(<Analytics />);
    expect(pageview).toHaveBeenCalledWith("/dashboard?tab=overview");
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npx jest Analytics --silent`
Expected: FAIL — cannot find module `@/components/Analytics`.

- [ ] **Step 3: Write minimal implementation**

```tsx
// frontend/components/Analytics.tsx
"use client";
import Script from "next/script";
import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";
import { GA_ID, pageview } from "@/lib/gtag";

// useSearchParams must live under a Suspense boundary in the App Router.
function PageViewTracker() {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  useEffect(() => {
    const qs = searchParams.toString();
    pageview(pathname + (qs ? `?${qs}` : ""));
  }, [pathname, searchParams]);
  return null;
}

export default function Analytics() {
  if (!GA_ID) return null;
  return (
    <>
      <Script
        src={`https://www.googletagmanager.com/gtag/js?id=${GA_ID}`}
        strategy="afterInteractive"
      />
      <Script id="ga-config" strategy="afterInteractive">{`
        window.dataLayer = window.dataLayer || [];
        function gtag(){dataLayer.push(arguments);}
        gtag('js', new Date());
        gtag('config', '${GA_ID}', { send_page_view: false });
      `}</Script>
      <Suspense fallback={null}>
        <PageViewTracker />
      </Suspense>
    </>
  );
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd frontend && npx jest Analytics --silent`
Expected: PASS (2 tests).

---

### Task 3: Mount in the root layout

**Files:**
- Modify: `frontend/app/layout.tsx`

- [ ] **Step 1: Add the import**

At the top of `frontend/app/layout.tsx`, alongside the existing imports (after the `Script` import on line 4):

```tsx
import Analytics from "@/components/Analytics";
```

- [ ] **Step 2: Mount the component**

In the `<body>`, immediately after `<QueryProvider>{children}</QueryProvider>` (currently line 78) and before the `{/* Yandex.Metrika */}` comment, add:

```tsx
        <Analytics />
```

Leave the existing Yandex.Metrika `<Script>` / `<noscript>` block unchanged.

- [ ] **Step 3: Verify it compiles**

Run: `cd frontend && npx tsc --noEmit`
Expected: no errors.

---

### Task 4: Privacy policy — analytics line + cookies text (RU + EN)

**Files:**
- Modify: `frontend/lib/i18n.ts` (RU block ~line 1408-1414, EN block ~line 3180-3186)
- Modify: `frontend/app/privacy/page.tsx`

- [ ] **Step 1: Add the RU analytics key + fix RU cookies text**

In `frontend/lib/i18n.ts`, in the `ru` block, add a new key right after the
`"privacy.s5stripe": ...` line (1412):

```ts
    "privacy.s5analytics": "Google Analytics и Яндекс.Метрика: мы используем эти сервисы для обезличенной статистики посещаемости и поведения на сайте (просмотры страниц, источники переходов). Они устанавливают собственные cookies. Личные данные (имя, email, пароли, данные сделок) им не передаются.",
```

Then replace the RU `"privacy.s6text"` (line 1414) with:

```ts
    "privacy.s6text": "Мы используем httpOnly cookie для аутентификации, а также аналитические cookies сервисов Google Analytics и Яндекс.Метрика для обезличенной статистики посещаемости. Рекламные cookies мы не используем.",
```

- [ ] **Step 2: Add the EN analytics key + fix EN cookies text**

In the `en` block, add right after `"privacy.s5stripe": ...` (line 3184):

```ts
    "privacy.s5analytics": "Google Analytics & Yandex.Metrica: we use these services for anonymized traffic and usage statistics (page views, referral sources). They set their own cookies. No personal information (name, email, passwords, trade data) is shared with them.",
```

Then replace the EN `"privacy.s6text"` (line 3186) with:

```ts
    "privacy.s6text": "We use an httpOnly cookie for authentication, plus analytics cookies from Google Analytics and Yandex.Metrica for anonymized traffic statistics. We do not use advertising cookies.",
```

- [ ] **Step 3: Render the new line on the privacy page**

In `frontend/app/privacy/page.tsx`, in the section-5 `<ul>` (the one containing
`privacy.s5google` … `privacy.s5stripe`, lines 72-78), add a list item after the
`privacy.s5stripe` line:

```tsx
            <li>{t("privacy.s5analytics")}</li>
```

- [ ] **Step 4: Verify it compiles**

Run: `cd frontend && npx tsc --noEmit`
Expected: no errors.

---

### Task 5: Environment variable

**Files:**
- Modify: `frontend/.env.local`
- Modify: `CLAUDE.md` (env files section)

- [ ] **Step 1: Add the GA id to `.env.local`**

Append to `frontend/.env.local` (replace the placeholder with the real GA4
Measurement ID once the user provides it):

```
NEXT_PUBLIC_GA_ID=G-XXXXXXXX
```

- [ ] **Step 2: Document it in CLAUDE.md**

In `CLAUDE.md`, in the "Environment files" section, change the
`frontend/.env.local` line to also list `NEXT_PUBLIC_GA_ID`:

```
- `frontend/.env.local` — `NEXT_PUBLIC_API_URL=http://localhost:8000`, `NEXT_PUBLIC_GA_ID` (GA4 measurement id, optional — GA disabled if unset)
```

---

### Task 6: Full verification

- [ ] **Step 1: Unit tests (new + regression on touched areas)**

Run: `cd frontend && npx jest gtag Analytics --silent`
Expected: PASS (4 tests total).

- [ ] **Step 2: Types + lint (CI parity)**

Run: `cd frontend && npx tsc --noEmit && npm run lint`
Expected: no errors.

- [ ] **Step 3: Manual preview check**

Temporarily set a real (or test) `NEXT_PUBLIC_GA_ID` in `frontend/.env.local`,
start the dev server, and confirm in the browser Network tab:
- a request to `https://www.google-analytics.com/g/collect` (or `…/gtag/js`)
  fires on first load,
- a second `…/g/collect` fires after navigating between dashboard pages,
- the `_ga` cookie is set.

With `NEXT_PUBLIC_GA_ID` unset, confirm no gtag scripts/requests appear
(graceful no-op).

---

## Self-Review

- **Spec coverage:** GA4 load (Task 2-3), env id + no-op (Task 1/2/5), SPA
  pageview (Task 1-2), privacy truthfulness (Task 4), testing (Task 6). All spec
  sections covered.
- **Placeholders:** `G-XXXXXXXX` is the intended real-id placeholder, supplied by
  the user; no TBD/TODO in code.
- **Type consistency:** `GA_ID` and `pageview(url: string)` defined in Task 1 are
  used identically in Task 2. `Analytics` default export imported in Task 3.
