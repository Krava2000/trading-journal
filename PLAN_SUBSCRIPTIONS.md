# TradeLens — Subscription System Plan

## Tiers

| Feature | Free | Gold ($19/mo) | Max ($39/mo) |
|---------|------|---------------|--------------|
| MT5 accounts | 1 | 3 | Unlimited |
| Manual trade logging | Yes | Yes | Yes |
| Basic analytics (overview, win rate, P&L) | Yes | Yes | Yes |
| Trade calendar | Yes | Yes | Yes |
| Journal | Yes | Yes | Yes |
| Position size calculator | Yes | Yes | Yes |
| Full analytics (all 4 tabs) | No | Yes | Yes |
| P&L Heatmap | No | Yes | Yes |
| Monte Carlo simulation | No | Yes | Yes |
| Setups / Tags + combo analysis | No | Yes | Yes |
| Export / Import (CSV + backup) | No | Yes | Yes |
| Rule checklist | No | Yes | Yes |
| Trade duration chart | No | Yes | Yes |
| Priority support | No | No | Yes |
| API access | No | No | Yes |
| Early access to new features | No | No | Yes |

## Backend

### 1. Database model

```python
class Subscription(Base):
    __tablename__ = "subscriptions"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)
    plan = Column(String, default="free")  # "free" | "gold" | "max"
    status = Column(String, default="active")  # "active" | "cancelled" | "past_due"
    payment_provider = Column(String, nullable=True)  # "stripe" | "lemon" | null
    provider_subscription_id = Column(String, nullable=True)
    current_period_start = Column(DateTime, nullable=True)
    current_period_end = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, onupdate=func.now())

    user = relationship("User")
```

### 2. Add `plan` field to User model (or use Subscription table)

Option A: Separate Subscription table (recommended — cleaner separation)
Option B: Add `plan` column directly to User (simpler, less flexible)

### 3. Middleware / dependency for plan checking

```python
def require_plan(min_plan: str):
    """Dependency that checks user's subscription plan."""
    def checker(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
        sub = db.query(Subscription).filter_by(user_id=user.id).first()
        plan = sub.plan if sub else "free"
        plan_order = {"free": 0, "gold": 1, "max": 2}
        if plan_order.get(plan, 0) < plan_order[min_plan]:
            raise HTTPException(status_code=403, detail=f"Requires {min_plan} plan")
        return user
    return checker
```

### 4. Endpoints to protect

| Endpoint / Feature | Required plan |
|---------------------|--------------|
| `POST /accounts/` — limit check (1/3/unlimited) | free (with limit) |
| `GET /trades/analytics` — full analytics | gold |
| `POST /backup/export` | gold |
| `POST /backup/import` | gold |
| Analytics tabs: streaks, time, confluences | gold (frontend gate) |
| Monte Carlo data in analytics | gold |
| P&L Heatmap data | gold |

### 5. New endpoints

```
GET  /subscription/        — current user's subscription info
POST /subscription/checkout — create checkout session (Stripe/Lemon)
POST /subscription/webhook  — payment provider webhook
POST /subscription/cancel   — cancel subscription
POST /subscription/portal   — redirect to billing portal
```

## Frontend

### 1. Billing page (`/dashboard/billing`)

- Current plan display
- Upgrade/downgrade buttons
- Payment history
- Cancel subscription
- Next billing date

### 2. Plan gating (UI)

- Free users see locked features with upgrade prompt
- Example: analytics tabs show lock icon + "Upgrade to Gold"
- Account creation: if Free user has 1 account, "Add account" shows upgrade modal

### 3. Pricing page update

- Link "Get Started" / "Start Free Trial" to checkout flow
- Show current plan if logged in

## Payment Integration Options

### Option A: Stripe (recommended)
- Most popular, well-documented
- Stripe Checkout for payment page
- Webhooks for subscription lifecycle
- Customer portal for self-service billing
- Supports cards, Apple Pay, Google Pay

### Option B: LemonSqueezy
- Simpler than Stripe
- Built-in tax handling (EU VAT)
- Good for indie SaaS
- Less customizable

### Option C: Manual crypto (USDT)
- NOWPayments or manual wallet
- For users who prefer crypto
- Can be added later as alternative

## Implementation Order

1. [ ] Create Subscription model + migration
2. [ ] Add `GET /subscription/` endpoint (returns current plan)
3. [ ] Add `require_plan()` dependency
4. [ ] Protect backend endpoints with plan checks
5. [ ] Add account limit check (1/3/unlimited)
6. [ ] Frontend: billing page with current plan
7. [ ] Frontend: lock UI for gated features (upgrade prompts)
8. [ ] Integrate Stripe Checkout + webhooks
9. [ ] Frontend: checkout flow (pricing → Stripe → callback)
10. [ ] Test full flow: register → free → upgrade → gold features unlock
11. [ ] Add cancel/downgrade flow
