# Trade share card — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a "Поделиться" button to the trade edit modal that opens a branded, customizable square share card (PNG) the user can download, copy, or share.

**Architecture:** Pure helpers (`lib/shareCard.ts`) compute the displayed values and persistence. A presentational `TradeShareCard` renders a fixed 1080×1080 card from pre-computed props. `ShareCardModal` wires the preview, a gear-popover of visibility toggles, and download/copy/share via client-side `html-to-image`. `TradeModal` gains a Share button + `showShare` state. No backend changes.

**Tech Stack:** Next.js 16 / React 19, TypeScript, Tailwind, `@base-ui/react` (Switch/Dialog), `html-to-image` (new), `date-fns` + `date-fns-tz`, Jest + ts-jest + Testing Library.

Design spec: `docs/superpowers/specs/2026-06-21-trade-share-card-design.md`.

## Global Constraints

- Frontend only. No backend endpoints, no DB changes.
- Card is **1080×1080**, always dark (hardcoded hex — must NOT invert with theme).
- Brand is **text only** at the bottom (`dnevnik.trade` + tagline). No logo glyph, no top brand, no account name. The card renders no explanatory captions.
- Money via `useCurrency().format(value, trade.currency)` (converts to base currency). Dates via `lib/tradeTime` `toAccountTime` (account TZ — never `new Date(trade.x)`).
- All user-facing strings via `useT()` with keys in BOTH `ru` and `en` in `frontend/lib/i18n.ts` (flat dot-keys).
- Brand colors: card bg `#0b0e14`, border/divider `#1c2330`, win `#34d399`, loss `#f87171`, muted `#5d6878` / `#7b8696` / `#8b97a8`.
- Tests live under `frontend/__tests__/**/*.test.(ts|tsx)`. Run from `frontend/`.
- Do NOT extend `frontend/__tests__/TradeModal.test.tsx` — it is pre-existing and red (uses lowercase `<wrapper>`). New tests are self-contained.
- Commands run from `frontend/`. Python/backend untouched.

---

### Task 1: Share-card pure helpers

**Files:**
- Create: `frontend/lib/shareCard.ts`
- Test: `frontend/__tests__/shareCard.test.ts`

**Interfaces:**
- Consumes: `Trade` from `@/lib/types`.
- Produces:
  - `interface ShareShow { date; direction; amount; r; prices; lots; setups: boolean }`
  - `const DEFAULT_SHARE_PREFS: ShareShow`
  - `loadSharePrefs(): ShareShow`, `saveSharePrefs(prefs: ShareShow): void`
  - `canShareTrade(trade: Trade | null | undefined): trade is Trade`
  - `computeR(trade): number | null`, `computePricePct(trade): number | null`
  - `formatR(r: number): string`, `formatPct(p: number): string`
  - `shareFileName(symbol: string, closeTimeIso: string | null): string`

- [ ] **Step 1: Write the failing test**

Create `frontend/__tests__/shareCard.test.ts`:

```ts
import {
  computeR, computePricePct, formatR, formatPct, canShareTrade,
  shareFileName, loadSharePrefs, saveSharePrefs, DEFAULT_SHARE_PREFS,
} from "@/lib/shareCard";
import type { Trade } from "@/lib/types";

const base: Trade = {
  id: 1, account_id: 1, account_timezone: "UTC", symbol: "XAUUSD",
  direction: "buy", status: "closed", entry_price: 1985.2, exit_price: 2001.3,
  stop_loss: 1979.0, take_profit: null, lots: 0.5, currency: "USD",
  profit_loss: 312.4, profit_loss_pips: null, commission: 0, swap: 0,
  net_pnl: 312.4, mfe: null, open_time: "2026-06-19T14:31:00Z",
  close_time: "2026-06-19T14:36:00Z", notes: null, setup: null, emotion: null,
  mt5_ticket: null, created_at: "", session: null, is_missed: false,
  missed_distance: null, missed_entry_zone: null, missed_outcome: null,
  tags: [], confluences: [], images: [],
};

describe("computeR", () => {
  it("buy: reward/risk", () => {
    expect(computeR(base)).toBeCloseTo((2001.3 - 1985.2) / (1985.2 - 1979.0), 2);
  });
  it("sell: direction-aware", () => {
    expect(computeR({ ...base, direction: "sell", entry_price: 100, exit_price: 90, stop_loss: 105 }))
      .toBeCloseTo((100 - 90) / (105 - 100), 2);
  });
  it("null without SL", () => {
    expect(computeR({ ...base, stop_loss: null })).toBeNull();
  });
  it("null when risk is zero", () => {
    expect(computeR({ ...base, stop_loss: 1985.2 })).toBeNull();
  });
});

describe("computePricePct", () => {
  it("buy move percent", () => {
    expect(computePricePct(base)).toBeCloseTo(((2001.3 - 1985.2) / 1985.2) * 100, 4);
  });
  it("null without exit", () => {
    expect(computePricePct({ ...base, exit_price: null })).toBeNull();
  });
});

describe("formatR / formatPct", () => {
  it("formats with sign", () => {
    expect(formatR(2.59)).toBe("+2.6R");
    expect(formatR(-1)).toBe("-1.0R");
    expect(formatPct(0.811)).toBe("+0.81%");
    expect(formatPct(-1.2)).toBe("-1.20%");
  });
});

describe("canShareTrade", () => {
  it("true for saved closed trade with result", () => {
    expect(canShareTrade(base)).toBe(true);
  });
  it("false for null / new / open / no exit / no result", () => {
    expect(canShareTrade(null)).toBe(false);
    expect(canShareTrade({ ...base, id: 0 } as Trade)).toBe(false);
    expect(canShareTrade({ ...base, status: "open" })).toBe(false);
    expect(canShareTrade({ ...base, exit_price: null })).toBe(false);
    expect(canShareTrade({ ...base, net_pnl: null, profit_loss: null })).toBe(false);
  });
});

describe("shareFileName", () => {
  it("symbol + date + suffix", () => {
    expect(shareFileName("XAUUSD", "2026-06-19T14:36:00Z")).toBe("XAUUSD_2026-06-19_dnevniktrade.png");
  });
  it("strips unsafe chars, handles null date", () => {
    expect(shareFileName("GER40.cash!", null)).toBe("GER40.cash_trade_dnevniktrade.png");
  });
});

describe("prefs persistence", () => {
  beforeEach(() => window.localStorage.clear());
  it("defaults when empty", () => {
    expect(loadSharePrefs()).toEqual(DEFAULT_SHARE_PREFS);
  });
  it("round-trips and merges missing keys", () => {
    saveSharePrefs({ ...DEFAULT_SHARE_PREFS, amount: false });
    expect(loadSharePrefs().amount).toBe(false);
    window.localStorage.setItem("shareCardPrefs", JSON.stringify({ lots: false }));
    const loaded = loadSharePrefs();
    expect(loaded.lots).toBe(false);
    expect(loaded.date).toBe(true);
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `npx jest __tests__/shareCard.test.ts`
Expected: FAIL — "Cannot find module '@/lib/shareCard'".

- [ ] **Step 3: Write the implementation**

Create `frontend/lib/shareCard.ts`:

```ts
import { Trade } from "@/lib/types";

export interface ShareShow {
  date: boolean;
  direction: boolean;
  amount: boolean;
  r: boolean;
  prices: boolean;
  lots: boolean;
  setups: boolean;
}

export const DEFAULT_SHARE_PREFS: ShareShow = {
  date: true, direction: true, amount: true, r: true,
  prices: true, lots: true, setups: true,
};

const PREFS_KEY = "shareCardPrefs";

export function loadSharePrefs(): ShareShow {
  if (typeof window === "undefined") return { ...DEFAULT_SHARE_PREFS };
  try {
    const raw = window.localStorage.getItem(PREFS_KEY);
    if (!raw) return { ...DEFAULT_SHARE_PREFS };
    return { ...DEFAULT_SHARE_PREFS, ...(JSON.parse(raw) as Partial<ShareShow>) };
  } catch {
    return { ...DEFAULT_SHARE_PREFS };
  }
}

export function saveSharePrefs(prefs: ShareShow): void {
  if (typeof window === "undefined") return;
  try { window.localStorage.setItem(PREFS_KEY, JSON.stringify(prefs)); } catch { /* ignore quota */ }
}

/** Eligible to share: a saved, closed trade that has an exit and a result. */
export function canShareTrade(trade: Trade | null | undefined): trade is Trade {
  if (!trade || !trade.id) return false;
  if (trade.status !== "closed") return false;
  if (trade.exit_price == null) return false;
  return (trade.net_pnl ?? trade.profit_loss) != null;
}

/** Realized R-multiple. Null when SL is missing or risk is zero. */
export function computeR(
  trade: Pick<Trade, "direction" | "entry_price" | "exit_price" | "stop_loss">,
): number | null {
  const { entry_price: entry, exit_price: exit, stop_loss: stop, direction } = trade;
  if (exit == null || stop == null) return null;
  const risk = Math.abs(entry - stop);
  if (risk === 0) return null;
  const reward = direction === "buy" ? exit - entry : entry - exit;
  return reward / risk;
}

/** Price-move percent (privacy fallback when R is unavailable). Null without an exit. */
export function computePricePct(
  trade: Pick<Trade, "direction" | "entry_price" | "exit_price">,
): number | null {
  const { entry_price: entry, exit_price: exit, direction } = trade;
  if (exit == null || entry === 0) return null;
  const move = direction === "buy" ? (exit - entry) / entry : (entry - exit) / entry;
  return move * 100;
}

export function formatR(r: number): string {
  return `${r >= 0 ? "+" : "-"}${Math.abs(r).toFixed(1)}R`;
}

export function formatPct(p: number): string {
  return `${p >= 0 ? "+" : "-"}${Math.abs(p).toFixed(2)}%`;
}

/** e.g. "XAUUSD_2026-06-19_dnevniktrade.png". Date from the close_time UTC date part. */
export function shareFileName(symbol: string, closeTimeIso: string | null): string {
  const datePart = closeTimeIso ? closeTimeIso.slice(0, 10) : "trade";
  const safeSymbol = symbol.replace(/[^A-Za-z0-9.]+/g, "") || "trade";
  return `${safeSymbol}_${datePart}_dnevniktrade.png`;
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `npx jest __tests__/shareCard.test.ts`
Expected: PASS (all cases).

- [ ] **Step 5: Commit**

```bash
git add frontend/lib/shareCard.ts frontend/__tests__/shareCard.test.ts
git commit -m "feat(share): trade-share-card pure helpers + tests"
```

---

### Task 2: i18n keys

**Files:**
- Modify: `frontend/lib/i18n.ts` (add keys to both `ru` and `en` maps)
- Test: `frontend/__tests__/shareI18n.test.ts`

**Interfaces:**
- Produces translation keys consumed by Tasks 3–5: `share.button`, `share.title`, `share.download`, `share.copy`, `share.copied`, `share.shareNative`, `share.settings`, `share.customize`, `share.tagline`, `share.toggle.date|direction|amount|r|prices|lots|setups`.

- [ ] **Step 1: Write the failing test**

Create `frontend/__tests__/shareI18n.test.ts`:

```ts
import { translations } from "@/lib/i18n";

const KEYS = [
  "share.button", "share.title", "share.download", "share.copy", "share.copied",
  "share.shareNative", "share.settings", "share.customize", "share.tagline",
  "share.toggle.date", "share.toggle.direction", "share.toggle.amount",
  "share.toggle.r", "share.toggle.prices", "share.toggle.lots", "share.toggle.setups",
];

describe("share i18n", () => {
  it.each(KEYS)("ru has %s", (k) => expect(typeof translations.ru[k]).toBe("string"));
  it.each(KEYS)("en has %s", (k) => expect(typeof translations.en[k]).toBe("string"));
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `npx jest __tests__/shareI18n.test.ts`
Expected: FAIL — `typeof undefined` is not `"string"`.

- [ ] **Step 3: Add the keys**

In `frontend/lib/i18n.ts`, inside the `ru: { ... }` object add:

```ts
    // Share card
    "share.button": "Поделиться",
    "share.title": "Поделиться сделкой",
    "share.download": "Скачать PNG",
    "share.copy": "Копировать",
    "share.copied": "Скопировано",
    "share.shareNative": "Поделиться",
    "share.settings": "Настроить",
    "share.customize": "Что показать",
    "share.tagline": "ЖУРНАЛ СДЕЛОК",
    "share.toggle.date": "Дата",
    "share.toggle.direction": "Направление",
    "share.toggle.amount": "Сумма ($)",
    "share.toggle.r": "R-мультипл",
    "share.toggle.prices": "Цены",
    "share.toggle.lots": "Объём",
    "share.toggle.setups": "Сетапы",
```

And inside the `en: { ... }` object add:

```ts
    // Share card
    "share.button": "Share",
    "share.title": "Share trade",
    "share.download": "Download PNG",
    "share.copy": "Copy",
    "share.copied": "Copied",
    "share.shareNative": "Share",
    "share.settings": "Customize",
    "share.customize": "What to show",
    "share.tagline": "TRADING JOURNAL",
    "share.toggle.date": "Date",
    "share.toggle.direction": "Direction",
    "share.toggle.amount": "Amount ($)",
    "share.toggle.r": "R-multiple",
    "share.toggle.prices": "Prices",
    "share.toggle.lots": "Lots",
    "share.toggle.setups": "Setups",
```

- [ ] **Step 4: Run test to verify it passes**

Run: `npx jest __tests__/shareI18n.test.ts`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/lib/i18n.ts frontend/__tests__/shareI18n.test.ts
git commit -m "feat(share): RU/EN i18n keys for share card"
```

---

### Task 3: TradeShareCard presentational component

**Files:**
- Create: `frontend/components/TradeShareCard.tsx`
- Test: `frontend/__tests__/TradeShareCard.test.tsx`

**Interfaces:**
- Consumes: `ShareShow` from `@/lib/shareCard`.
- Produces:
  - `interface ShareSetup { name: string; color: string }`
  - `interface TradeShareCardProps { symbol; direction: "buy"|"sell"; isWin: boolean; dateLabel: string; pnlText: string; rText: string|null; pctText: string|null; entry: string; exit: string; stop: string; lots: string; setups: ShareSetup[]; labels: { entry; exit; stop; lots; buy; sell; tagline: string }; show: ShareShow }`
  - `default` export: `forwardRef<HTMLDivElement, TradeShareCardProps>`.

- [ ] **Step 1: Write the failing test**

Create `frontend/__tests__/TradeShareCard.test.tsx`:

```tsx
import React from "react";
import { render, screen } from "@testing-library/react";
import TradeShareCard, { TradeShareCardProps } from "@/components/TradeShareCard";
import { DEFAULT_SHARE_PREFS } from "@/lib/shareCard";

const baseProps: TradeShareCardProps = {
  symbol: "XAUUSD", direction: "buy", isWin: true, dateLabel: "19 июн 2026",
  pnlText: "+$312.40", rText: "+2.6R", pctText: "+0.81%",
  entry: "1985.20", exit: "2001.30", stop: "1979.00", lots: "0.50",
  setups: [{ name: "Order Block", color: "#8b5cf6" }, { name: "FVG", color: "#0ea5e9" }],
  labels: { entry: "Вход", exit: "Выход", stop: "Стоп", lots: "Объём", buy: "buy", sell: "sell", tagline: "ЖУРНАЛ СДЕЛОК" },
  show: { ...DEFAULT_SHARE_PREFS },
};

describe("TradeShareCard", () => {
  it("renders symbol, dollar hero, R pill, prices, setups, watermark", () => {
    render(<TradeShareCard {...baseProps} />);
    expect(screen.getByText("XAUUSD")).toBeInTheDocument();
    expect(screen.getByText("+$312.40")).toBeInTheDocument();
    expect(screen.getByText("+2.6R")).toBeInTheDocument();
    expect(screen.getByText("Order Block")).toBeInTheDocument();
    expect(screen.getByText("dnevnik.trade")).toBeInTheDocument();
  });

  it("amount off: hides $ and shows R as hero", () => {
    render(<TradeShareCard {...baseProps} show={{ ...baseProps.show, amount: false }} />);
    expect(screen.queryByText("+$312.40")).not.toBeInTheDocument();
    expect(screen.getByText("+2.6R")).toBeInTheDocument();
  });

  it("r unavailable: hero falls back to %", () => {
    render(<TradeShareCard {...baseProps} rText={null} show={{ ...baseProps.show, amount: false }} />);
    expect(screen.getByText("+0.81%")).toBeInTheDocument();
  });

  it("lots off hides the lots column; setups off hides setups", () => {
    render(<TradeShareCard {...baseProps} show={{ ...baseProps.show, lots: false, setups: false }} />);
    expect(screen.queryByText("Объём")).not.toBeInTheDocument();
    expect(screen.queryByText("Order Block")).not.toBeInTheDocument();
  });

  it("caps setups at 4 with +N", () => {
    const many = Array.from({ length: 6 }, (_, i) => ({ name: `S${i}`, color: "#888888" }));
    render(<TradeShareCard {...baseProps} setups={many} />);
    expect(screen.getByText("+2")).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `npx jest __tests__/TradeShareCard.test.tsx`
Expected: FAIL — "Cannot find module '@/components/TradeShareCard'".

- [ ] **Step 3: Write the component**

Create `frontend/components/TradeShareCard.tsx`:

```tsx
import { forwardRef } from "react";
import { ShareShow } from "@/lib/shareCard";

export interface ShareSetup { name: string; color: string; }

export interface TradeShareCardProps {
  symbol: string;
  direction: "buy" | "sell";
  isWin: boolean;
  dateLabel: string;
  pnlText: string;
  rText: string | null;
  pctText: string | null;
  entry: string;
  exit: string;
  stop: string;
  lots: string;
  setups: ShareSetup[];
  labels: { entry: string; exit: string; stop: string; lots: string; buy: string; sell: string; tagline: string };
  show: ShareShow;
}

const C = {
  bg: "#0b0e14", border: "#1c2330", divider: "#1c2330", text: "#e7ecf3",
  muted: "#5d6878", muted2: "#7b8696", muted3: "#8b97a8",
  green: "#34d399", red: "#f87171", tag: "#475063",
};

const TradeShareCard = forwardRef<HTMLDivElement, TradeShareCardProps>(function TradeShareCard(p, ref) {
  const result = p.isWin ? C.green : C.red;
  const dir = p.direction === "buy" ? C.green : C.red;
  const heroR = p.rText ?? p.pctText;

  const showDollarHero = p.show.amount;
  const showRPill = p.show.amount && p.show.r && heroR != null;
  const showRHero = !p.show.amount && p.show.r && heroR != null;
  const showHero = showDollarHero || showRHero;

  const priceCols: { label: string; value: string }[] = [];
  if (p.show.prices) {
    priceCols.push({ label: p.labels.entry, value: p.entry });
    priceCols.push({ label: p.labels.exit, value: p.exit });
    if (p.stop) priceCols.push({ label: p.labels.stop, value: p.stop });
  }
  if (p.show.lots) priceCols.push({ label: p.labels.lots, value: p.lots });

  const setups = p.show.setups ? p.setups.slice(0, 4) : [];
  const extra = p.show.setups ? Math.max(0, p.setups.length - 4) : 0;

  return (
    <div ref={ref} style={{
      width: 1080, height: 1080, background: C.bg, borderRadius: 48,
      border: `2px solid ${C.border}`, padding: "72px 76px 56px", boxSizing: "border-box",
      display: "flex", flexDirection: "column", color: C.text, overflow: "hidden",
    }}>
      <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 24 }}>
          <span style={{ fontSize: 92, fontWeight: 500, letterSpacing: "-1px" }}>{p.symbol}</span>
          {p.show.direction && (
            <span style={{ fontSize: 32, fontWeight: 500, color: dir, background: dir + "20", border: `2px solid ${dir}40`, padding: "8px 28px", borderRadius: 999 }}>
              {p.direction === "buy" ? p.labels.buy : p.labels.sell}
            </span>
          )}
        </div>
        {p.show.date && p.dateLabel && (
          <span style={{ fontSize: 32, color: C.muted3, paddingTop: 16 }}>{p.dateLabel}</span>
        )}
      </div>

      {showHero && (
        <div style={{ display: "flex", alignItems: "baseline", gap: 28, marginTop: 56 }}>
          {showDollarHero && <span style={{ fontSize: 116, fontWeight: 500, color: result, letterSpacing: "-2px" }}>{p.pnlText}</span>}
          {showRPill && <span style={{ fontSize: 48, fontWeight: 500, color: result, background: result + "15", border: `2px solid ${result}40`, padding: "8px 28px", borderRadius: 24 }}>{heroR}</span>}
          {showRHero && <span style={{ fontSize: 116, fontWeight: 500, color: result, letterSpacing: "-2px" }}>{heroR}</span>}
        </div>
      )}

      {priceCols.length > 0 && <div style={{ height: 2, background: C.divider, margin: "64px 0 40px" }} />}

      {priceCols.length > 0 && (
        <div style={{ display: "flex", justifyContent: "space-between", gap: 24 }}>
          {priceCols.map((c) => (
            <div key={c.label}>
              <div style={{ fontSize: 30, color: C.muted, marginBottom: 8 }}>{c.label}</div>
              <div style={{ fontSize: 46, fontWeight: 500 }}>{c.value}</div>
            </div>
          ))}
        </div>
      )}

      {setups.length > 0 && (
        <div style={{ display: "flex", gap: 16, marginTop: 44, flexWrap: "wrap" }}>
          {setups.map((s) => (
            <span key={s.name} style={{ fontSize: 28, color: s.color, background: s.color + "1f", border: `2px solid ${s.color}40`, padding: "8px 24px", borderRadius: 999, display: "flex", alignItems: "center", gap: 12 }}>
              <span style={{ width: 16, height: 16, borderRadius: "50%", background: s.color }} />
              {s.name}
            </span>
          ))}
          {extra > 0 && (
            <span style={{ fontSize: 28, color: C.muted2, background: C.muted2 + "1f", border: `2px solid ${C.muted2}40`, padding: "8px 24px", borderRadius: 999 }}>+{extra}</span>
          )}
        </div>
      )}

      <div style={{ marginTop: "auto", display: "flex", alignItems: "center", justifyContent: "space-between", paddingTop: 44 }}>
        <span style={{ fontSize: 32, color: C.muted2, letterSpacing: "0.5px" }}>dnevnik.trade</span>
        <span style={{ fontSize: 26, color: C.tag, letterSpacing: "1px" }}>{p.labels.tagline}</span>
      </div>
    </div>
  );
});

export default TradeShareCard;
```

- [ ] **Step 4: Run test to verify it passes**

Run: `npx jest __tests__/TradeShareCard.test.tsx`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/components/TradeShareCard.tsx frontend/__tests__/TradeShareCard.test.tsx
git commit -m "feat(share): TradeShareCard presentational component + tests"
```

---

### Task 4: ShareCardModal (preview + gear popover + actions)

**Files:**
- Modify: `frontend/package.json` (add `html-to-image`)
- Create: `frontend/components/ShareCardModal.tsx`
- Test: `frontend/__tests__/ShareCardModal.test.tsx`

**Interfaces:**
- Consumes: `TradeShareCard` (Task 3), helpers (Task 1), i18n keys (Task 2), `useCurrency`, `useLangStore`, `useT`, `toAccountTime`, `denoiseStr`, `ui/dialog`, `ui/button`, `ui/switch`.
- Produces: `default` export `ShareCardModal({ trade: Trade; open: boolean; onClose: () => void })`.

- [ ] **Step 1: Install the dependency**

Run: `npm install html-to-image@^1.11.13`
Expected: `html-to-image` appears in `frontend/package.json` dependencies.

- [ ] **Step 2: Write the failing test**

Create `frontend/__tests__/ShareCardModal.test.tsx`:

```tsx
import React from "react";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import type { Trade } from "@/lib/types";

jest.mock("html-to-image", () => ({
  toPng: jest.fn().mockResolvedValue("data:image/png;base64,AAAA"),
  toBlob: jest.fn().mockResolvedValue(new Blob(["x"], { type: "image/png" })),
}));
jest.mock("@/lib/useT", () => ({
  useT: () => {
    const { translations } = require("@/lib/i18n");
    return (k: string) => translations.ru[k] ?? k;
  },
}));
jest.mock("@/store/lang", () => ({ useLangStore: (sel: (s: { lang: string }) => unknown) => sel({ lang: "ru" }) }));
jest.mock("@/lib/useCurrency", () => ({
  useCurrency: () => ({
    format: (v: number) => `${v >= 0 ? "+" : "-"}$${Math.abs(v).toFixed(2)}`,
    symbol: "$", convert: (v: number) => v, formatNoSign: () => "", currency: "USD", rates: {},
  }),
}));

import ShareCardModal from "@/components/ShareCardModal";
import { toPng } from "html-to-image";

const trade: Trade = {
  id: 1, account_id: 1, account_timezone: "UTC", symbol: "XAUUSD",
  direction: "buy", status: "closed", entry_price: 1985.2, exit_price: 2001.3,
  stop_loss: 1979.0, take_profit: null, lots: 0.5, currency: "USD",
  profit_loss: 312.4, profit_loss_pips: null, commission: 0, swap: 0,
  net_pnl: 312.4, mfe: null, open_time: "2026-06-19T14:31:00Z",
  close_time: "2026-06-19T14:36:00Z", notes: null, setup: null, emotion: null,
  mt5_ticket: null, created_at: "", session: null, is_missed: false,
  missed_distance: null, missed_entry_zone: null, missed_outcome: null,
  tags: [], confluences: [], images: [],
};

beforeEach(() => window.localStorage.clear());

describe("ShareCardModal", () => {
  it("renders preview with symbol and dollar result", () => {
    render(<ShareCardModal trade={trade} open onClose={jest.fn()} />);
    expect(screen.getByText("XAUUSD")).toBeInTheDocument();
    expect(screen.getByText("+$312.40")).toBeInTheDocument();
  });

  it("gear opens the settings popover; toggling amount off hides the $", () => {
    render(<ShareCardModal trade={trade} open onClose={jest.fn()} />);
    fireEvent.click(screen.getByText("Настроить"));
    const amountRow = screen.getByText("Сумма ($)").closest("label") as HTMLElement;
    fireEvent.click(amountRow.querySelector("[data-slot=switch]") as HTMLElement);
    expect(screen.queryByText("+$312.40")).not.toBeInTheDocument();
    expect(screen.getByText("+2.6R")).toBeInTheDocument();
  });

  it("download calls toPng", async () => {
    render(<ShareCardModal trade={trade} open onClose={jest.fn()} />);
    fireEvent.click(screen.getByText("Скачать PNG"));
    await waitFor(() => expect(toPng).toHaveBeenCalled());
  });
});
```

- [ ] **Step 3: Run test to verify it fails**

Run: `npx jest __tests__/ShareCardModal.test.tsx`
Expected: FAIL — "Cannot find module '@/components/ShareCardModal'".

- [ ] **Step 4: Write the component**

Create `frontend/components/ShareCardModal.tsx`:

```tsx
"use client";
import { useEffect, useRef, useState } from "react";
import { toPng, toBlob } from "html-to-image";
import { format as fmtDate } from "date-fns";
import { ru, enUS } from "date-fns/locale";
import { Settings, Download, Copy, Share2, Check } from "lucide-react";
import { Trade } from "@/lib/types";
import { useT } from "@/lib/useT";
import { useLangStore } from "@/store/lang";
import { useCurrency } from "@/lib/useCurrency";
import { toAccountTime } from "@/lib/tradeTime";
import { denoiseStr } from "@/lib/utils";
import {
  ShareShow, loadSharePrefs, saveSharePrefs, computeR, computePricePct,
  formatR, formatPct, shareFileName,
} from "@/lib/shareCard";
import TradeShareCard, { ShareSetup } from "@/components/TradeShareCard";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";

const PREVIEW_W = 360; // card is 1080 → scale 1/3 for the preview

export default function ShareCardModal({ trade, open, onClose }: { trade: Trade; open: boolean; onClose: () => void }) {
  const t = useT();
  const lang = useLangStore((s) => s.lang);
  const { format } = useCurrency();
  const cardRef = useRef<HTMLDivElement>(null);
  const settingsRef = useRef<HTMLDivElement>(null);
  const [show, setShow] = useState<ShareShow>(() => loadSharePrefs());
  const [showSettings, setShowSettings] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => { saveSharePrefs(show); }, [show]);

  useEffect(() => {
    if (!showSettings) return;
    function onClick(e: MouseEvent) {
      if (settingsRef.current && !settingsRef.current.contains(e.target as Node)) setShowSettings(false);
    }
    function onKey(e: KeyboardEvent) { if (e.key === "Escape") setShowSettings(false); }
    document.addEventListener("mousedown", onClick);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onClick); document.removeEventListener("keydown", onKey); };
  }, [showSettings]);

  const r = computeR(trade);
  const pct = computePricePct(trade);
  const pnlVal = trade.net_pnl ?? trade.profit_loss ?? 0;
  const dateLabel = trade.close_time
    ? fmtDate(toAccountTime(trade.close_time, trade.account_timezone), "d MMM yyyy", { locale: lang === "ru" ? ru : enUS })
    : "";
  const setups: ShareSetup[] = trade.confluences.map((c) => ({ name: c.name, color: c.color }));

  const cardProps = {
    symbol: trade.symbol,
    direction: trade.direction,
    isWin: pnlVal >= 0,
    dateLabel,
    pnlText: format(pnlVal, trade.currency),
    rText: r != null ? formatR(r) : null,
    pctText: pct != null ? formatPct(pct) : null,
    entry: denoiseStr(trade.entry_price),
    exit: trade.exit_price != null ? denoiseStr(trade.exit_price) : "",
    stop: trade.stop_loss != null ? denoiseStr(trade.stop_loss) : "",
    lots: denoiseStr(trade.lots),
    setups,
    labels: {
      entry: t("modal.entryPrice"), exit: t("modal.exitPrice"), stop: t("modal.sl"),
      lots: t("modal.lots"), buy: t("trades.buy"), sell: t("trades.sell"), tagline: t("share.tagline"),
    },
    show,
  };

  async function handleDownload() {
    if (!cardRef.current) return;
    const dataUrl = await toPng(cardRef.current, { pixelRatio: 2, cacheBust: true });
    const a = document.createElement("a");
    a.href = dataUrl;
    a.download = shareFileName(trade.symbol, trade.close_time);
    a.click();
  }

  async function handleCopy() {
    if (!cardRef.current) return;
    const blob = await toBlob(cardRef.current, { pixelRatio: 2, cacheBust: true });
    if (!blob) return;
    await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }

  async function handleShare() {
    if (!cardRef.current) return;
    const blob = await toBlob(cardRef.current, { pixelRatio: 2, cacheBust: true });
    if (!blob) return;
    const file = new File([blob], shareFileName(trade.symbol, trade.close_time), { type: "image/png" });
    if (navigator.canShare?.({ files: [file] })) {
      await navigator.share({ files: [file], title: t("share.title") });
    }
  }

  const canCopy = typeof window !== "undefined" && typeof window.ClipboardItem !== "undefined";
  const canNativeShare = typeof navigator !== "undefined" && typeof navigator.canShare === "function";

  const toggles: { key: keyof ShareShow; label: string }[] = [
    { key: "date", label: t("share.toggle.date") },
    { key: "direction", label: t("share.toggle.direction") },
    { key: "amount", label: t("share.toggle.amount") },
    { key: "r", label: t("share.toggle.r") },
    { key: "prices", label: t("share.toggle.prices") },
    { key: "lots", label: t("share.toggle.lots") },
    { key: "setups", label: t("share.toggle.setups") },
  ];

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="max-w-[460px]" showCloseButton={true}>
        <DialogHeader>
          <div className="flex items-center justify-between pr-8">
            <DialogTitle>{t("share.title")}</DialogTitle>
            <div className="relative" ref={settingsRef}>
              <Button type="button" variant="outline" size="sm" onClick={() => setShowSettings((v) => !v)}>
                <Settings size={14} className="mr-1.5" />
                {t("share.settings")}
              </Button>
              {showSettings && (
                <div className="absolute right-0 top-full mt-2 z-50 w-60 rounded-xl border border-border bg-popover shadow-xl p-3">
                  <div className="text-xs uppercase tracking-wide text-muted-foreground mb-1.5">{t("share.customize")}</div>
                  {toggles.map((tg) => (
                    <label key={tg.key} className="flex items-center justify-between py-1.5 cursor-pointer">
                      <span className="text-sm">{tg.label}</span>
                      <Switch checked={show[tg.key]} onCheckedChange={(v) => setShow((s) => ({ ...s, [tg.key]: v }))} />
                    </label>
                  ))}
                </div>
              )}
            </div>
          </div>
        </DialogHeader>

        <div className="flex justify-center py-2">
          <div style={{ width: PREVIEW_W, height: PREVIEW_W, overflow: "hidden" }}>
            <div style={{ transform: `scale(${PREVIEW_W / 1080})`, transformOrigin: "top left" }}>
              <TradeShareCard ref={cardRef} {...cardProps} />
            </div>
          </div>
        </div>

        <div className="flex flex-wrap gap-2 justify-end pt-2">
          <Button type="button" variant="outline" onClick={handleDownload}>
            <Download size={14} className="mr-1.5" />{t("share.download")}
          </Button>
          {canCopy && (
            <Button type="button" variant="outline" onClick={handleCopy}>
              {copied ? <Check size={14} className="mr-1.5" /> : <Copy size={14} className="mr-1.5" />}
              {copied ? t("share.copied") : t("share.copy")}
            </Button>
          )}
          {canNativeShare && (
            <Button type="button" onClick={handleShare}>
              <Share2 size={14} className="mr-1.5" />{t("share.shareNative")}
            </Button>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
```

- [ ] **Step 5: Run test to verify it passes**

Run: `npx jest __tests__/ShareCardModal.test.tsx`
Expected: PASS. (If the popover Switch query is flaky because `data-slot=switch` sits on the Root, assert via the visible R/`$` text change instead — the test already asserts both.)

- [ ] **Step 6: Commit**

```bash
git add frontend/package.json frontend/package-lock.json frontend/components/ShareCardModal.tsx frontend/__tests__/ShareCardModal.test.tsx
git commit -m "feat(share): ShareCardModal with preview, gear settings, export"
```

---

### Task 5: Wire the Share button into TradeModal

**Files:**
- Modify: `frontend/components/TradeModal.tsx`
- Test: `frontend/__tests__/TradeShareWiring.test.tsx`

**Interfaces:**
- Consumes: `canShareTrade` (Task 1), `ShareCardModal` (Task 4), `Share2` (lucide).
- Produces: no new exports; adds `showShare` state + Share button + `<ShareCardModal>` mount.

- [ ] **Step 1: Write the failing test**

Create `frontend/__tests__/TradeShareWiring.test.tsx`:

```tsx
import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { Account, Trade } from "@/lib/types";

jest.mock("@/lib/useT", () => ({
  useT: () => {
    const { translations } = require("@/lib/i18n");
    return (k: string, p?: Record<string, string>) => {
      let v = translations.ru[k] ?? k;
      if (p) Object.entries(p).forEach(([key, val]) => { v = v.replace(`{${key}}`, String(val)); });
      return v;
    };
  },
}));
jest.mock("@/lib/api", () => ({ __esModule: true, default: { post: jest.fn(), patch: jest.fn(), delete: jest.fn(), put: jest.fn() } }));
jest.mock("@/lib/queries", () => ({
  useConfluences: () => ({ data: [] }),
  useRules: () => ({ data: [] }),
  useRuleChecks: () => ({ data: [] }),
  useSetupChecks: () => ({ data: [] }),
  useMySubscription: () => ({ data: { plan: "pro", status: "active" } }),
  useCustomEmotions: () => ({ data: [] }),
  useCreateEmotion: () => ({ mutateAsync: jest.fn() }),
  useDeleteEmotion: () => ({ mutateAsync: jest.fn() }),
}));
jest.mock("@/lib/simulator", () => ({ useReplayResolve: () => ({ data: undefined }) }));
jest.mock("@/components/ReplayModal", () => ({ __esModule: true, default: () => null }));
jest.mock("@/components/ShareCardModal", () => ({
  __esModule: true,
  default: ({ open }: { open: boolean }) => (open ? <div data-testid="share-modal-open" /> : null),
}));

import TradeModal from "@/components/TradeModal";

const accounts: Account[] = [{
  id: 1, name: "Test", broker: null, account_type: "real", currency: "USD",
  initial_balance: 10000, current_balance: null, is_active: true,
  prop_firm: null, max_drawdown: null, profit_target: null, timezone: "UTC",
  created_at: "2026-01-01T00:00:00Z",
} as Account];

const closedTrade: Trade = {
  id: 7, account_id: 1, account_timezone: "UTC", symbol: "XAUUSD",
  direction: "buy", status: "closed", entry_price: 1985.2, exit_price: 2001.3,
  stop_loss: 1979, take_profit: null, lots: 0.5, currency: "USD",
  profit_loss: 312.4, profit_loss_pips: null, commission: 0, swap: 0, net_pnl: 312.4,
  mfe: null, open_time: "2026-06-19T14:31:00Z", close_time: "2026-06-19T14:36:00Z",
  notes: null, setup: null, emotion: null, mt5_ticket: null, created_at: "",
  session: null, is_missed: false, missed_distance: null, missed_entry_zone: null,
  missed_outcome: null, tags: [], confluences: [], images: [],
};

function Wrapper({ children }: { children: React.ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

describe("TradeModal share wiring", () => {
  it("shows the Share button for an eligible closed trade and opens the modal", () => {
    render(<Wrapper><TradeModal trade={closedTrade} accounts={accounts} onClose={jest.fn()} onSaved={jest.fn()} /></Wrapper>);
    const btn = screen.getByText("Поделиться");
    expect(btn).toBeInTheDocument();
    fireEvent.click(btn);
    expect(screen.getByTestId("share-modal-open")).toBeInTheDocument();
  });

  it("hides the Share button for a new (null) trade", () => {
    render(<Wrapper><TradeModal trade={null} accounts={accounts} onClose={jest.fn()} onSaved={jest.fn()} /></Wrapper>);
    expect(screen.queryByText("Поделиться")).not.toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `npx jest __tests__/TradeShareWiring.test.tsx`
Expected: FAIL — no "Поделиться" button yet.

- [ ] **Step 3: Add imports**

In `frontend/components/TradeModal.tsx`, add `Share2` to the existing lucide import (line 6):

```tsx
import { ChevronDown, Upload, Trash2, ZoomIn, ChevronLeft, ChevronRight, X, Plus, HelpCircle, Play, Share2 } from "lucide-react";
```

Add these imports near the other component/lib imports (after the `ReplayModal` import, line 9):

```tsx
import ShareCardModal from "@/components/ShareCardModal";
import { canShareTrade } from "@/lib/shareCard";
```

- [ ] **Step 4: Add the showShare state**

In `TradeModal`, next to `const [showReplay, setShowReplay] = useState(false);` (line 212) add:

```tsx
  const [showShare, setShowShare] = useState(false);
```

- [ ] **Step 5: Coordinate the dialog open state**

Change the Dialog open prop (line 508) from:

```tsx
      <Dialog open={!showReplay} onOpenChange={(open) => { if (!open && !showReplay) onClose(); }}>
```

to:

```tsx
      <Dialog open={!showReplay && !showShare} onOpenChange={(open) => { if (!open && !showReplay && !showShare) onClose(); }}>
```

- [ ] **Step 6: Add the Share button to the footer left slot**

Replace the footer left-slot block (lines 1116–1121):

```tsx
              {readOnly && !isMentorView ? (
                <div className="flex items-center gap-2 text-muted-foreground text-sm">
                  <Lock size={14} />
                  {t("plan.required", { plan: "PRO" })}
                </div>
              ) : error ? <p className="text-red-400 text-sm">{error}</p> : <div />}
```

with:

```tsx
              <div className="flex items-center gap-3">
                {canShareTrade(trade) && (
                  <Button type="button" variant="outline" onClick={() => setShowShare(true)}>
                    <Share2 size={14} className="mr-1.5" />
                    {t("share.button")}
                  </Button>
                )}
                {readOnly && !isMentorView ? (
                  <div className="flex items-center gap-2 text-muted-foreground text-sm">
                    <Lock size={14} />
                    {t("plan.required", { plan: "PRO" })}
                  </div>
                ) : error ? <p className="text-red-400 text-sm">{error}</p> : null}
              </div>
```

- [ ] **Step 7: Mount ShareCardModal**

Right after the `ReplayModal` mount block (lines 1162–1168), add:

```tsx
      {showShare && canShareTrade(trade) && (
        <ShareCardModal
          trade={trade}
          open={showShare}
          onClose={() => setShowShare(false)}
        />
      )}
```

- [ ] **Step 8: Run the wiring test to verify it passes**

Run: `npx jest __tests__/TradeShareWiring.test.tsx`
Expected: PASS (both cases).

- [ ] **Step 9: Run the full new-test set + typecheck**

Run: `npx jest __tests__/shareCard.test.ts __tests__/shareI18n.test.ts __tests__/TradeShareCard.test.tsx __tests__/ShareCardModal.test.tsx __tests__/TradeShareWiring.test.tsx`
Expected: PASS.

Run: `npx tsc --noEmit`
Expected: no new errors from the added files.

- [ ] **Step 10: Commit**

```bash
git add frontend/components/TradeModal.tsx frontend/__tests__/TradeShareWiring.test.tsx
git commit -m "feat(share): Share button in TradeModal wiring to ShareCardModal"
```

---

### Task 6: Manual verification in the running app

**Files:** none (verification only).

- [ ] **Step 1: Ensure dev servers are running**

Backend and frontend should be up (preview tools). If not, start them (`preview_start backend`, `preview_start frontend`).

- [ ] **Step 2: Open a closed trade and the share modal**

In the demo/dashboard, open the Trades table, open an existing closed trade. Confirm a "Поделиться" button appears in the modal footer (left). Click it.

- [ ] **Step 3: Verify the card + customization**

- The preview shows symbol, BUY/SELL, `$` + `R`, prices, setups, `dnevnik.trade` + tagline. No logo, no account name, no captions.
- Click the gear ("Настроить"); toggle Сумма off → `$` disappears, `R` becomes the hero. Toggle Объём/Сетапы → columns/chips disappear. Reopen the modal → choices persisted.

- [ ] **Step 4: Verify export**

- Click "Скачать PNG" → a 2160×2160 PNG downloads; open it and confirm it matches the preview and the brand font renders (NOT a fallback serif). If fonts are wrong, set the card `font-family` in `TradeShareCard.tsx` to the app stack and re-test.
- Click "Копировать" (desktop Chrome) → paste into a chat to confirm the image is on the clipboard.

- [ ] **Step 5: Final commit (if any tweak was needed)**

```bash
git add -A
git commit -m "fix(share): manual-verification adjustments"
```

---

## Self-Review

**Spec coverage:**
- Share button (saved/closed/result only) → Task 5 + `canShareTrade` Task 1. ✓
- ShareCardModal preview + download/copy/native share → Task 4. ✓
- Customization gear popover + persistence → Task 4 (Switch popover, `loadSharePrefs`/`saveSharePrefs` Task 1). ✓
- Square 1:1 summary card, no chart/logo/account/captions, brand text only → Task 3. ✓
- `$` (base currency) + `R`, `%` fallback, hero logic by toggles → Task 1 + Task 3 + Task 4. ✓
- i18n RU/EN → Task 2. ✓
- No backend changes → respected (frontend-only tasks). ✓
- Edge cases (no SL, both metrics off, lots/setups off, many setups, unsupported clipboard/share) → Tasks 1/3/4 tests + feature-detect in Task 4. ✓

**Placeholder scan:** none — every step has full code/commands.

**Type consistency:** `ShareShow`, `TradeShareCardProps`, `ShareSetup`, helper signatures, and the `show` prop are consistent across Tasks 1/3/4/5. `canShareTrade` narrows to `Trade` so Task 5's `<ShareCardModal trade={trade}>` typechecks under the `canShareTrade(trade) &&` guard.

**Known pre-existing issue (out of scope):** `frontend/__tests__/TradeModal.test.tsx` is already red (lowercase `<wrapper>` → no QueryClientProvider). Not touched here; fix separately.
