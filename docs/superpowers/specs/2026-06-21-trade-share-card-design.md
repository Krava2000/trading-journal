# Trade share card — design spec

Date: 2026-06-21
Status: approved design, pending implementation plan
Area: frontend (`frontend/`)

## 1. Goal

Add a **"Поделиться" (Share)** button to the trade edit modal that opens a
preview of a branded, square share card for that trade, which the user can
download or copy as a PNG and post anywhere (Telegram, X/Twitter, Instagram,
etc.). The card carries a non-removable `dnevnik.trade` watermark, so every
shared card is also brand exposure.

This is a growth / virality feature, deliberately **free for all plans**.

## 2. Scope

In scope (v1):
- Share button in `TradeModal` footer (left slot).
- A `ShareCardModal` with a live, WYSIWYG preview of the card.
- A `TradeShareCard` presentational component: **square 1:1**, summary layout.
- Actions: Download PNG, Copy to clipboard, native Web Share (mobile, when
  supported).
- **Customization panel** — per-element visibility toggles (date, direction,
  amount, R, prices, lots, setups). Choices persist in `localStorage`.
- Result shown as **$ (in user base currency)** and **R-multiple**.
- i18n RU/EN for all card labels and modal copy.

Explicitly OUT of scope (v1):
- **No price chart / candlesticks** on the card. (Considered and dropped — see
  §11. The chart was prototyped and removed at the user's request for a clean,
  universal card.)
- No account name on the card (users name accounts arbitrarily; it looks bad).
- No brand logo glyph anywhere on the card — brand is **text only** at the
  bottom.
- No public share link / share page / OG route. (Download + copy only.)
- No server-side image generation, no new backend endpoints, no DB changes.
- Open or unsaved trades (button is hidden for them — see §6).

## 3. UX flow

1. User opens an existing trade in `TradeModal`.
2. If the trade is **saved and closed with a result** (§6), a `Поделиться`
   button (lucide `Share2` icon) appears in the footer's left slot
   (`TradeModal.tsx` ~line 1115, where the error / "PRO required" text sits).
3. Click → `ShareCardModal` opens on top (same pattern as `ReplayModal`:
   a `showShare` state in `TradeModal`; the edit dialog stays mounted behind).
4. The modal shows:
   - A live preview of `TradeShareCard` (scaled to fit the modal width), which
     updates instantly as toggles change.
   - A gear button (`Настроить`, lucide `Settings` icon) in the modal header.
     Clicking it opens the visibility-settings popover (see §4a); the preview
     stays visible behind it. The settings are NOT an inline panel.
   - Buttons: `Скачать PNG`, `Копировать`, and `Поделиться` (the last only
     when `navigator.canShare({ files })` is supported).
5. Download saves a PNG; Copy puts a PNG on the clipboard; Share invokes the
   native share sheet with the PNG file. The exported PNG always matches the
   current preview (same DOM node).

## 4. Card content and layout (square 1:1, 1080×1080)

Dark card, brand palette. Always dark regardless of app theme (the exported
image must look identical for every viewer).

Top to bottom:
- **Header row**: left — `SYMBOL` (large) + direction pill (`BUY` green /
  `SELL` red); right — trade close date, formatted in the account timezone
  (date only, via `fmtTradeTime` / `tradeLocalParts`).
- **Hero result** — driven by the `amount` and `R` toggles (§4a):
  - both on: `$` value (large, green/red by sign) + an `R` pill (e.g. `+2.6R`).
  - amount off, R on: `R` becomes the large hero value. If `R` is unavailable
    (no SL), show the price-move `%` instead.
  - amount on, R off: `$` only, no pill.
  - both off: no hero metric (card still shows symbol/prices/setups).
- **Price row** (up to 4 columns): Вход / Выход / Стоп / Объём
  (Entry / Exit / Stop / Lots). Labels via `useT`. Values via `denoiseStr`.
  Individual columns are hidden per the `prices` and `lots` toggles.
- **Setups**: colored chips from `trade.confluences` (dot + name), capped at 4;
  if more, append a `+N` chip. Omit the row when empty or the `setups` toggle
  is off.
- **Footer**: `dnevnik.trade` (left) + a small caps tag
  `ЖУРНАЛ СДЕЛОК` / `TRADING JOURNAL` (right, via `useT`). Text only, no logo.

The card renders **no explanatory captions** (e.g. no "amount hidden" /
"private mode" label) — a hidden element simply does not appear. Notes are
intentionally never rendered (privacy + length).

Colors (hardcoded — branded graphic, must not invert):
- Card bg `#0b0e14`, border `#1c2330`, divider `#1c2330`.
- Win green `#34d399`, loss red `#f87171`.
- Muted text `#5d6878` / `#7b8696` / `#8b97a8`.
- Setup chips use each confluence's own `color` (tinted bg + border).

## 4a. Visibility settings (gear popover)

A `Что показать` / `What to show` popover, opened by the gear (`Настроить`)
button in the modal header — a separate popup, not an inline panel. It is an
anchored panel (same pattern as the emotion / confluence dropdowns in
`TradeModal`: absolute-positioned, closes on outside-click and `Esc`), using the
existing `ui/switch.tsx` `Switch` for each row. Toggling applies to the preview
live and persists. All default **on**; the user turns off what they don't want.

Toggles:
- `date` — close date.
- `direction` — BUY/SELL pill.
- `amount` — `$` value.
- `r` — R-multiple (or `%` fallback when no SL).
- `prices` — the Вход / Выход / Стоп columns (as a group).
- `lots` — the Объём column.
- `setups` — confluence chips.

Always shown (not toggleable): the **symbol** and the **`dnevnik.trade`
watermark + tagline**. The popover shows only the toggle rows — no helper
caption (no "symbol and dnevnik.trade always shown / choice remembered" note).

Persistence: the toggle state is saved to `localStorage` under
`shareCardPrefs` and restored on open (same approach as the trades-table column
prefs). A trade with no SL and `r` on falls back to `%`; a trade with no setups
hides the setups row regardless of the toggle.

## 5. Computations

All derived client-side from the `Trade` object.

- **$ value**: `net_pnl ?? profit_loss`, formatted with
  `useCurrency().format(value, trade.currency)` (converts the trade's native
  currency to the user's `base_currency`, same as the dashboards). Sign drives
  color.
- **R-multiple**:
  - `risk = |entry_price − stop_loss|` (per-price distance).
  - `reward = (exit_price − entry_price)` for `buy`, negated for `sell`.
  - `R = reward / risk`, rendered with a leading sign and one decimal
    (e.g. `+2.6R`, `−1.0R`).
  - Unavailable when `stop_loss` is null/0 or `risk === 0` → hide the `R` pill.
- **Price-move %** (privacy fallback when `R` unavailable):
  - `pct = ((exit − entry) / entry) * 100` for `buy`, negated for `sell`.
  - Rendered like `+0.81%`.
- **Visibility** is controlled by the §4a toggles, not a single privacy switch.
  Turning `amount` off hides the `$`; the hero then falls back to `R` (or `%`
  if `R` is unavailable). Turning both `amount` and `r` off leaves no hero
  metric.

## 6. Trade eligibility (when the button shows)

Button is visible only when ALL hold:
- `trade` is non-null and has an `id` (i.e. saved, not the new-trade form).
- `trade.status === "closed"`.
- `trade.exit_price != null`.
- `(trade.net_pnl ?? trade.profit_loss) != null`.

Otherwise the footer left slot keeps its current behaviour (error / lock text).
Read-only / mentor-view does not block sharing (sharing is non-mutating), but
the button still requires a saved closed trade.

## 7. Rendering approach

**Client-side rasterization** of a React component with `html-to-image`.

- `TradeShareCard` renders at its intrinsic **1080×1080** inside a wrapper that
  uses `transform: scale(...)` to fit the modal for preview. `html-to-image`
  captures the inner node at its intrinsic size (ignores the parent transform),
  so the export is full-resolution while the preview is scaled.
- Download: `htmlToImage.toPng(cardRef, { pixelRatio: 1 })` → anchor download.
  Filename: `${symbol}_${YYYY-MM-DD}_dnevniktrade.png`.
- Copy: `htmlToImage.toBlob(...)` → `navigator.clipboard.write([new
  ClipboardItem({ "image/png": blob })])`. Feature-detect `ClipboardItem`; hide
  the Copy button if unsupported.
- Share: build a `File` from the blob; `navigator.canShare({ files: [file] })`
  gate; `navigator.share({ files, title, text })`. Hide the button if
  unsupported.

Why client-side (not Satori `next/og`): there is no public link and no chart,
so the data is just trade fields the client already holds. Client render gives
a true WYSIWYG preview (the preview component IS the export source), needs no
new server route, and reuses the exact brand styles. The watermark is baked
into the PNG pixels either way, so server-side generation buys no extra
tamper-resistance here.

Font caveat: the card must rasterize with the app font. The app's fonts are
self-hosted (Next font pipeline), which `html-to-image` can embed. If any
preview shows a fallback font in the exported PNG, fix by pinning the card to an
explicitly-embedded/system font stack, or switch this one card to a Satori
POST-render route (alternative kept in reserve).

## 8. Components and files

New:
- `frontend/components/TradeShareCard.tsx` — presentational, props are the
  pre-computed display values (symbol, direction, dateLabel, pnlText, rText,
  pctText, prices, setups, labels) plus a `show` object of the §4a booleans.
  No data fetching; renders/omits elements purely from `show`.
- `frontend/components/ShareCardModal.tsx` — preview + actions + a gear button
  that opens the §4a settings popover (anchored panel + `ui/switch` rows). Owns
  the `cardRef`, the `show` toggle state (persisted to `localStorage`), the
  popover open/close + outside-click handling, and the export/copy/share
  handlers.

Changed:
- `frontend/components/TradeModal.tsx` — `showShare` state; conditionally
  render the Share button in the footer left slot; mount `<ShareCardModal>`
  (mirrors the existing `showReplay` / `ReplayModal` wiring, including dialog
  `open` coordination so the edit dialog isn't dismissed when the share modal
  opens).
- `frontend/lib/i18n.ts` — new keys (see §9).
- `frontend/package.json` — add `html-to-image`.

No backend changes.

## 9. i18n keys (RU / EN)

- `share.button` — "Поделиться" / "Share".
- `share.title` — "Поделиться сделкой" / "Share trade".
- `share.download` — "Скачать PNG" / "Download PNG".
- `share.copy` — "Копировать" / "Copy".
- `share.copied` — "Скопировано" / "Copied".
- `share.shareNative` — "Поделиться" / "Share".
- `share.tagline` — "ЖУРНАЛ СДЕЛОК" / "TRADING JOURNAL".
- `share.settings` — "Настроить" / "Customize" (gear button label / aria).
- `share.customize` — "Что показать" / "What to show" (popover heading).
- Toggle labels: `share.toggle.date`, `share.toggle.direction`,
  `share.toggle.amount`, `share.toggle.r`, `share.toggle.prices`,
  `share.toggle.lots`, `share.toggle.setups` (RU/EN per the §4a list).
- Reuse existing labels where possible: `modal.entryPrice`, `modal.exitPrice`,
  `modal.sl`, `modal.lots`, `trades.buy`, `trades.sell`.

## 10. Edge cases

- No SL → no `R`; if the `r` toggle is on, show `%` instead.
- Both `amount` and `r` toggles off → no hero metric; the card still shows
  symbol, prices, setups, watermark.
- All optional elements off → card is symbol + watermark only (allowed).
- Long symbol (e.g. `GER40.cash`) → header symbol font shrinks / truncates
  gracefully.
- Many setups → cap at 4 chips + `+N`.
- `Clipboard`/`Web Share` unsupported → hide those buttons; Download always
  present.
- Base-currency conversion: same `useCurrency` path as dashboards; if the trade
  currency is unknown it formats in base currency as-is.

## 11. Alternatives considered (and why dropped)

- **Chart on the card** (line, then real candlesticks with ±5 context candles):
  prototyped during design. Dropped — the user chose a clean, universal,
  chart-free card. Candle data is Pro-gated and limited to Dukascopy symbols,
  so a chart could never be universal anyway. Could return as a future opt-in
  enrichment, rendered as our own SVG candlesticks from `/simulator/candles`
  OHLC (reusing `minTimeframe` + `findEventCandleIndex`), gated to Pro +
  supported symbols.
- **Server-side Satori (`next/og`) generation**: reserved as a fallback if
  client-side font fidelity disappoints (see §7).
- **Public share link / OG page**: out of scope; download + copy chosen for a
  smaller, lower-risk MVP.

## 12. Testing

- Unit (jest): `computeR`, `computePct`, `$`-formatting, eligibility predicate,
  download filename builder.
- Component (jest + RTL): render `TradeShareCard` for win / loss / no-SL /
  many-setups / long-symbol, and across `show` combinations (amount off, both
  metrics off, lots off, setups off) — assert elements appear/disappear and the
  hero falls back correctly.
- Persistence: toggles round-trip through `localStorage` (`shareCardPrefs`).
- Manual: run the app, open a closed trade, open the share modal, flip toggles
  and watch the preview update, download + copy, verify the PNG matches the
  preview.
