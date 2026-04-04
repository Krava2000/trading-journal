# TradeLens — Admin Panel Plan

## Admin User

### Admin role in database

```python
# Add to User model
is_admin = Column(Boolean, default=False)
```

First admin created manually via DB or CLI command:
```sql
UPDATE users SET is_admin = true WHERE username = 'admin';
```

### Admin auth dependency

```python
def require_admin(user: User = Depends(get_current_user)):
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    return user
```

## Admin API Endpoints

### Users
```
GET    /admin/users                — list all users (paginated, search, filter)
GET    /admin/users/{id}           — single user details
PATCH  /admin/users/{id}           — edit user (is_active, is_verified, is_admin)
DELETE /admin/users/{id}           — delete user + all data
GET    /admin/users/{id}/accounts  — user's trading accounts
GET    /admin/users/{id}/trades    — user's trades (paginated)
```

### Subscriptions
```
GET    /admin/subscriptions              — all subscriptions (filter by plan/status)
PATCH  /admin/subscriptions/{user_id}    — manually set plan (e.g. gift Gold)
POST   /admin/subscriptions/{user_id}/extend — extend subscription period
```

### Dashboard stats
```
GET    /admin/stats — platform overview
```

Returns:
```json
{
  "total_users": 156,
  "verified_users": 132,
  "active_last_7d": 89,
  "active_last_30d": 124,
  "users_by_plan": { "free": 100, "gold": 45, "max": 11 },
  "total_accounts": 280,
  "total_trades": 45000,
  "new_users_today": 3,
  "new_users_this_week": 18,
  "new_users_this_month": 52,
  "revenue_monthly": 1254.00,
  "feature_requests": 23
}
```

### Feature Requests
```
GET    /admin/feature-requests           — all feature requests (newest first)
PATCH  /admin/feature-requests/{id}      — update status (new/reviewed/planned/done)
DELETE /admin/feature-requests/{id}      — delete
```

### System
```
GET    /admin/logs          — recent error logs
GET    /admin/sync-status   — MT5 sync status across all users
POST   /admin/announce      — send announcement to all users (future)
```

## Admin Frontend

### Route: `/admin` (separate layout, not inside `/dashboard`)

Protected by `is_admin` check — redirect to `/dashboard` if not admin.

### Pages

#### 1. `/admin` — Dashboard
- Total users, active users, revenue
- Users by plan (pie chart)
- New registrations chart (last 30 days)
- Recent signups list

#### 2. `/admin/users` — Users Table
- Columns: Username, Email, Plan, Verified, Active, Accounts, Trades, Registered
- Search by username/email
- Filter by plan (free/gold/max), verified (yes/no), active (yes/no)
- Sort by any column
- Click row → user detail page
- Actions: verify, deactivate, change plan, delete

#### 3. `/admin/users/{id}` — User Detail
- User info (email, username, registered, verified, last login)
- Subscription info (plan, status, period, payment provider)
- Accounts list with sync status
- Recent trades
- Actions: change plan, extend subscription, reset password, delete

#### 4. `/admin/subscriptions` — Subscriptions
- Table: User, Plan, Status, Started, Expires, Provider
- Filter by plan, status
- Manual plan override (e.g. gift trial)

#### 5. `/admin/feature-requests` — Feature Requests
- Table: User, Title, Description, Date, Status
- Status badges: New, Reviewed, Planned, Done
- Click to expand description

#### 6. `/admin/settings` — Platform Settings (future)
- SMTP configuration
- Sync intervals
- Maintenance mode toggle

## Implementation Order

1. [ ] Add `is_admin` to User model + migration
2. [ ] Create `require_admin` dependency
3. [ ] `GET /admin/stats` endpoint
4. [ ] `GET /admin/users` endpoint (paginated + search)
5. [ ] `PATCH /admin/users/{id}` endpoint
6. [ ] `PATCH /admin/subscriptions/{user_id}` endpoint
7. [ ] Frontend: admin layout + dashboard page
8. [ ] Frontend: users table with search/filter
9. [ ] Frontend: user detail page with actions
10. [ ] Frontend: subscriptions management
11. [ ] Feature requests management (store in DB instead of email)
12. [ ] Delete user with full cascade

## Security

- All `/admin/*` endpoints protected by `require_admin`
- Admin actions logged (who changed what, when)
- Admin cannot delete themselves
- Rate limiting on admin endpoints
- No admin registration via API — only manual DB update
