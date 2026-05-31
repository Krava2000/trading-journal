# Crypto payment periods + requested-amount tracking

**Date:** 2026-05-31
**Status:** Approved (design), implementation in progress

## Problem

Crypto (USDT TRC-20) payments currently support **only the annual plan**. On submit,
`crypto_billing.py` hardcodes `amount=129, plan="pro", plan_duration_days=365` regardless
of what the user intended. So when a user submits a TX hash, the operator cannot tell which
plan/amount the user actually requested — e.g. a user could request a 1-year plan but only
send $15 (one month's worth), and there is nothing recording the *requested* amount to
compare the on-chain transfer against.

## Goal

1. Offer crypto payment for all three billing periods (1 / 6 / 12 months), not just annual.
2. Record the **requested** plan + amount + duration on each payment, and surface it
   prominently to the admin (panel + email) so the operator can compare the requested
   amount with the amount actually received on-chain before confirming.
3. Show the user what they requested (pay step, history, submitted confirmation).

## Pricing (confirmed)

Mirror the landing page; durations are fixed-day one-off grants (no auto-renew):

| period key | amount (USDT) | duration (days) | label       |
|------------|---------------|-----------------|-------------|
| `month`    | 15            | 30              | 1 month     |
| `6mo`      | 79            | 182             | 6 months    |
| `12mo`     | 129           | 365             | 12 months   |

Plan is always `pro`; only the duration differs (same model as Stripe, where all three
prices map to `pro`).

## Design

### Backend — `backend/routers/crypto_billing.py`
- Replace the `ANNUAL_PRICE_USDT` / `ANNUAL_DURATION_DAYS` constants with a `CRYPTO_PLANS`
  table keyed by period; `DEFAULT_CRYPTO_PERIOD = "12mo"` for backward compatibility.
- `GET /crypto/info?period=...` returns the selected period's amount/duration/label (no
  param ⇒ `12mo`, so existing callers/tests keep working). Includes a `plans` map for the UI.
- `POST /crypto/submit` accepts `{tx_hash, period}`; looks up amount + duration from the
  table and stores them on the `CryptoPayment`. Unknown period ⇒ 400 (validated before the
  rate-limit / duplicate checks).
- `my-payments` and `admin/pending` responses include `amount` + `duration_label`.
- `_notify_admin` email shows the requested period label + amount prominently.

No DB migration — `CryptoPayment.amount / plan / plan_duration_days` already exist.
Admin confirm already extends the subscription by `payment.plan_duration_days`, so it is
already period-aware.

### Frontend
- `lib/queries.ts`: `useSubmitCryptoPayment` sends `{tx_hash, period}`; admin pending type
  gains `duration_label`.
- `app/dashboard/billing/page.tsx`: remove the "12mo only" gate (crypto offered for all
  periods); fetch `/crypto/info?period=<billingPeriod>`; show `Pro · <period> · <amount> USDT`
  in the pay step; pass the period on submit; show amount + period in the submitted modal and
  in the my-payments history rows.
- `app/admin/crypto/page.tsx`: render the requested plan + amount prominently next to the
  TRONSCAN link so the operator can compare against the on-chain amount.
- `lib/i18n.ts` (RU+EN): `cryptoDesc` gains a `{period}` param; add crypto period labels
  (`1 месяц` / `1 month`, reuse `6 месяцев`/`12 месяцев`).

### Confirmation flow
Unchanged and **manual**: operator verifies the on-chain amount on TRONSCAN against the
requested amount shown in the panel, then clicks Confirm.

## Testing
- `GET /crypto/info` per period returns correct amount + duration; no-param defaults to 129/365.
- `POST /crypto/submit` with each period stores the right amount + duration.
- Invalid period ⇒ 400.
- Admin confirm activates the subscription for the requested duration.
- Existing tests (default annual) keep passing.
