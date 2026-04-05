# Admin Panel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an admin panel where admin users can view platform stats, manage users, manage subscriptions, and review feature requests.

**Architecture:** Add `is_admin` field to User model, create `require_admin` dependency, build `/admin/*` API endpoints in a new router, and create a separate `/admin` frontend layout with dashboard, users table, and user detail pages. Feature requests stored in DB (new model) instead of only emailed.

**Tech Stack:** FastAPI + SQLAlchemy (backend), Next.js 16 + TanStack Query + shadcn/ui (frontend), pytest (tests)

---

## File Structure

### Backend (create)
- `backend/routers/admin.py` — admin API router (stats, users CRUD, subscriptions)
- `backend/tests/test_admin.py` — admin endpoint tests

### Backend (modify)
- `backend/models.py` — add `is_admin` to User, add `FeatureRequest` model
- `backend/schemas.py` — add `UserAdminOut`, `AdminStats`, `FeatureRequestOut` schemas
- `backend/auth.py` — add `require_admin()` dependency
- `backend/main.py` — include admin router, add `is_admin` column migration
- `backend/routers/auth.py` — update feature-request endpoint to save to DB
- `backend/tests/conftest.py` — add `admin_headers` fixture

### Frontend (create)
- `frontend/app/admin/layout.tsx` — admin layout with sidebar + admin check
- `frontend/app/admin/page.tsx` — admin dashboard (stats cards + charts)
- `frontend/app/admin/users/page.tsx` — users table with search/filter
- `frontend/app/admin/users/[id]/page.tsx` — user detail page

### Frontend (modify)
- `frontend/store/auth.ts` — add `is_admin` to User interface
- `frontend/lib/queries.ts` — add admin query hooks
- `frontend/lib/types.ts` — add admin TypeScript types
- `frontend/lib/i18n.ts` — add admin i18n keys (ru/en/uk)

---

### Task 1: Add `is_admin` to User model + migration

**Files:**
- Modify: `backend/models.py`
- Modify: `backend/main.py` (migration)

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_admin.py`:

```python
"""Tests for admin panel functionality."""
import sys
from unittest.mock import MagicMock

if "MetaTrader5" not in sys.modules:
    sys.modules["MetaTrader5"] = MagicMock()


def test_user_has_is_admin_field(client, auth_headers):
    """User model should have is_admin field, default False."""
    resp = client.get("/auth/me", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "is_admin" in data
    assert data["is_admin"] is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/test_admin.py::test_user_has_is_admin_field -v`
Expected: FAIL — `is_admin` not in response

- [ ] **Step 3: Add is_admin to User model**

In `backend/models.py`, add to User class after `is_verified`:

```python
is_admin = Column(Boolean, default=False)
```

- [ ] **Step 4: Add is_admin to UserOut schema**

In `backend/schemas.py`, add to `UserOut` class:

```python
is_admin: bool = False
```

- [ ] **Step 5: Add column migration in main.py**

In `backend/main.py`, find the migrations section (where other `ALTER TABLE ... ADD COLUMN` statements are) and add:

```python
{"table": "users", "column": "is_admin", "type": "BOOLEAN DEFAULT FALSE"},
```

- [ ] **Step 6: Run test to verify it passes**

Run: `cd backend && python -m pytest tests/test_admin.py::test_user_has_is_admin_field -v`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add backend/models.py backend/schemas.py backend/main.py backend/tests/test_admin.py
git commit -m "feat: add is_admin field to User model"
```

---

### Task 2: Add `require_admin` dependency

**Files:**
- Modify: `backend/auth.py`
- Modify: `backend/tests/test_admin.py`
- Modify: `backend/tests/conftest.py`

- [ ] **Step 1: Write the failing tests**

Add to `backend/tests/test_admin.py`:

```python
def test_non_admin_cannot_access_admin_endpoint(client, auth_headers):
    """Regular user should get 403 on admin endpoints."""
    resp = client.get("/admin/stats", headers=auth_headers)
    assert resp.status_code == 403


def test_admin_can_access_admin_endpoint(client, admin_headers):
    """Admin user should get 200 on admin endpoints."""
    resp = client.get("/admin/stats", headers=admin_headers)
    assert resp.status_code == 200
```

- [ ] **Step 2: Add admin_headers fixture to conftest**

In `backend/tests/conftest.py`, add after `auth_headers` fixture:

```python
@pytest.fixture
def admin_headers(client):
    # Register admin user
    client.post("/auth/register", json={
        "email": "admin@test.com",
        "username": "admin",
        "password": "admin1234",
    })
    # Login
    resp = client.post("/auth/login", json={
        "username": "admin",
        "password": "admin1234",
    })
    token = resp.json()["access_token"]
    # Set is_admin directly in DB
    from backend.models import User
    db = TestSession()
    user = db.query(User).filter(User.username == "admin").first()
    user.is_admin = True
    db.commit()
    db.close()
    return {"Authorization": f"Bearer {token}"}
```

- [ ] **Step 3: Add require_admin to auth.py**

In `backend/auth.py`, add after `get_current_user`:

```python
def require_admin(
    request: Request,
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    user = get_current_user(request, token, db)
    if not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return user
```

- [ ] **Step 4: Create minimal admin router**

Create `backend/routers/admin.py`:

```python
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import User
from ..auth import require_admin

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/stats")
def get_stats(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    total_users = db.query(User).count()
    return {"total_users": total_users}
```

- [ ] **Step 5: Include admin router in main.py**

In `backend/main.py`, add import and include:

```python
from .routers import auth, accounts, trades, tags, confluences, ws, trading, journal, rules, goals, backup, admin
```

And add:

```python
app.include_router(admin.router)
```

- [ ] **Step 6: Run tests to verify**

Run: `cd backend && python -m pytest tests/test_admin.py -v`
Expected: All PASS

- [ ] **Step 7: Commit**

```bash
git add backend/auth.py backend/routers/admin.py backend/main.py backend/tests/test_admin.py backend/tests/conftest.py
git commit -m "feat: add require_admin dependency and admin router"
```

---

### Task 3: Admin stats endpoint

**Files:**
- Modify: `backend/routers/admin.py`
- Modify: `backend/tests/test_admin.py`

- [ ] **Step 1: Write the failing test**

Add to `backend/tests/test_admin.py`:

```python
def test_admin_stats_structure(client, admin_headers):
    """Admin stats should return all expected fields."""
    resp = client.get("/admin/stats", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "total_users" in data
    assert "verified_users" in data
    assert "users_by_plan" in data
    assert "total_accounts" in data
    assert "total_trades" in data
    assert "new_users_today" in data
    assert "new_users_this_week" in data
    assert "new_users_this_month" in data
    assert data["total_users"] >= 1  # at least admin user


def test_admin_stats_unauthenticated(client):
    """Unauthenticated request should be rejected."""
    resp = client.get("/admin/stats")
    assert resp.status_code in (401, 403)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/test_admin.py::test_admin_stats_structure -v`
Expected: FAIL — missing fields

- [ ] **Step 3: Implement full stats endpoint**

Replace the `get_stats` function in `backend/routers/admin.py`:

```python
from datetime import datetime, timedelta, timezone
from sqlalchemy import func, and_

@router.get("/stats")
def get_stats(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    from ..models import Account, Trade

    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_ago = now - timedelta(days=7)
    month_ago = now - timedelta(days=30)

    total_users = db.query(User).count()
    verified_users = db.query(User).filter(User.is_verified == True).count()
    active_7d = db.query(User).filter(User.created_at >= week_ago).count()
    active_30d = db.query(User).filter(User.created_at >= month_ago).count()
    total_accounts = db.query(Account).count()
    total_trades = db.query(Trade).count()
    new_today = db.query(User).filter(User.created_at >= today_start).count()
    new_week = db.query(User).filter(User.created_at >= week_ago).count()
    new_month = db.query(User).filter(User.created_at >= month_ago).count()

    return {
        "total_users": total_users,
        "verified_users": verified_users,
        "active_last_7d": active_7d,
        "active_last_30d": active_30d,
        "users_by_plan": {"free": total_users, "gold": 0, "max": 0},
        "total_accounts": total_accounts,
        "total_trades": total_trades,
        "new_users_today": new_today,
        "new_users_this_week": new_week,
        "new_users_this_month": new_month,
    }
```

- [ ] **Step 4: Run tests to verify**

Run: `cd backend && python -m pytest tests/test_admin.py -v`
Expected: All PASS

- [ ] **Step 5: Commit**

```bash
git add backend/routers/admin.py backend/tests/test_admin.py
git commit -m "feat: add admin stats endpoint with platform metrics"
```

---

### Task 4: Admin users list + detail + update endpoints

**Files:**
- Modify: `backend/routers/admin.py`
- Modify: `backend/schemas.py`
- Modify: `backend/tests/test_admin.py`

- [ ] **Step 1: Write the failing tests**

Add to `backend/tests/test_admin.py`:

```python
def test_admin_list_users(client, admin_headers, auth_headers):
    """Admin should see all users."""
    resp = client.get("/admin/users", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "items" in data
    assert "total" in data
    assert data["total"] >= 2  # admin + trader


def test_admin_list_users_search(client, admin_headers, auth_headers):
    """Admin should be able to search users."""
    resp = client.get("/admin/users?search=trader", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["username"] == "trader"


def test_admin_get_user_detail(client, admin_headers, auth_headers):
    """Admin should see user detail with accounts and trade count."""
    # Get trader user ID
    resp = client.get("/admin/users?search=trader", headers=admin_headers)
    user_id = resp.json()["items"][0]["id"]

    resp = client.get(f"/admin/users/{user_id}", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["username"] == "trader"
    assert "accounts" in data
    assert "trade_count" in data


def test_admin_update_user(client, admin_headers, auth_headers):
    """Admin should be able to update user fields."""
    resp = client.get("/admin/users?search=trader", headers=admin_headers)
    user_id = resp.json()["items"][0]["id"]

    resp = client.patch(f"/admin/users/{user_id}", json={
        "is_verified": True,
    }, headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json()["is_verified"] is True


def test_admin_delete_user(client, admin_headers):
    """Admin should be able to delete a user."""
    # Create a user to delete
    client.post("/auth/register", json={
        "email": "delete@test.com",
        "username": "deleteme",
        "password": "pass1234",
    })
    resp = client.get("/admin/users?search=deleteme", headers=admin_headers)
    user_id = resp.json()["items"][0]["id"]

    resp = client.delete(f"/admin/users/{user_id}", headers=admin_headers)
    assert resp.status_code == 204

    # Verify deleted
    resp = client.get(f"/admin/users/{user_id}", headers=admin_headers)
    assert resp.status_code == 404


def test_admin_cannot_delete_self(client, admin_headers):
    """Admin should not be able to delete themselves."""
    resp = client.get("/auth/me", headers=admin_headers)
    admin_id = resp.json()["id"]

    resp = client.delete(f"/admin/users/{admin_id}", headers=admin_headers)
    assert resp.status_code == 400


def test_non_admin_cannot_list_users(client, auth_headers):
    """Regular user should get 403."""
    resp = client.get("/admin/users", headers=auth_headers)
    assert resp.status_code == 403
```

- [ ] **Step 2: Add UserAdminOut schema**

In `backend/schemas.py`, add:

```python
# ─── Admin ──────────────────────────────────────────────────────────────────

class UserAdminOut(BaseModel):
    id: int
    email: str
    username: str
    is_verified: bool
    is_active: bool
    is_admin: bool
    created_at: datetime
    account_count: int = 0
    trade_count: int = 0

    model_config = {"from_attributes": True}


class UserAdminUpdate(BaseModel):
    is_verified: Optional[bool] = None
    is_active: Optional[bool] = None
    is_admin: Optional[bool] = None


class UserAdminDetail(UserAdminOut):
    accounts: list = []
```

- [ ] **Step 3: Implement users endpoints**

Add to `backend/routers/admin.py`:

```python
from ..schemas import UserAdminOut, UserAdminUpdate, UserAdminDetail
from ..models import Account, Trade
from fastapi import HTTPException

@router.get("/users")
def list_users(
    page: int = 1,
    page_size: int = 20,
    search: str = "",
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = db.query(User)
    if search:
        query = query.filter(
            (User.username.ilike(f"%{search}%")) |
            (User.email.ilike(f"%{search}%"))
        )
    total = query.count()
    users = query.order_by(User.created_at.desc()).offset((page - 1) * page_size).limit(page_size).all()

    items = []
    for u in users:
        acc_count = db.query(Account).filter(Account.user_id == u.id).count()
        trade_count = db.query(Trade).join(Account).filter(Account.user_id == u.id).count()
        item = UserAdminOut.model_validate(u)
        item.account_count = acc_count
        item.trade_count = trade_count
        items.append(item)

    return {
        "items": [i.model_dump() for i in items],
        "total": total,
        "page": page,
        "pages": (total + page_size - 1) // page_size,
    }


@router.get("/users/{user_id}")
def get_user(user_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    accounts = db.query(Account).filter(Account.user_id == user.id).all()
    trade_count = db.query(Trade).join(Account).filter(Account.user_id == user.id).count()

    result = UserAdminDetail.model_validate(user)
    result.trade_count = trade_count
    result.account_count = len(accounts)
    result.accounts = [{"id": a.id, "name": a.name, "account_type": a.account_type, "initial_balance": a.initial_balance, "current_balance": a.current_balance, "trade_count": a.trade_count} for a in accounts]
    return result


@router.patch("/users/{user_id}")
def update_user(user_id: int, data: UserAdminUpdate, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    for field, value in data.model_dump(exclude_none=True).items():
        setattr(user, field, value)
    db.commit()
    db.refresh(user)
    return UserAdminOut.model_validate(user)


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if user_id == admin.id:
        raise HTTPException(status_code=400, detail="Cannot delete yourself")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    # Cascade: delete accounts (which cascade-delete trades)
    accounts = db.query(Account).filter(Account.user_id == user.id).all()
    for acc in accounts:
        db.delete(acc)
    db.delete(user)
    db.commit()
```

- [ ] **Step 4: Run tests to verify**

Run: `cd backend && python -m pytest tests/test_admin.py -v`
Expected: All PASS

- [ ] **Step 5: Commit**

```bash
git add backend/routers/admin.py backend/schemas.py backend/tests/test_admin.py
git commit -m "feat: add admin users list, detail, update, delete endpoints"
```

---

### Task 5: FeatureRequest model + admin endpoints

**Files:**
- Modify: `backend/models.py`
- Modify: `backend/routers/admin.py`
- Modify: `backend/routers/auth.py`
- Modify: `backend/main.py` (migration)
- Modify: `backend/tests/test_admin.py`

- [ ] **Step 1: Write the failing test**

Add to `backend/tests/test_admin.py`:

```python
def test_feature_request_saved_to_db(client, auth_headers, admin_headers):
    """Feature request should be saved to DB and visible to admin."""
    from unittest.mock import patch
    with patch("backend.email_service.send_feature_request", return_value=True):
        client.post("/auth/feature-request", json={
            "title": "Dark mode",
            "description": "Please add dark mode",
        }, headers=auth_headers)

    resp = client.get("/admin/feature-requests", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) >= 1
    assert data[0]["title"] == "Dark mode"
    assert data[0]["status"] == "new"


def test_admin_update_feature_request_status(client, auth_headers, admin_headers):
    """Admin should update feature request status."""
    from unittest.mock import patch
    with patch("backend.email_service.send_feature_request", return_value=True):
        client.post("/auth/feature-request", json={
            "title": "Test feature",
            "description": "Test",
        }, headers=auth_headers)

    resp = client.get("/admin/feature-requests", headers=admin_headers)
    fr_id = resp.json()[0]["id"]

    resp = client.patch(f"/admin/feature-requests/{fr_id}", json={
        "status": "planned",
    }, headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "planned"
```

- [ ] **Step 2: Add FeatureRequest model**

In `backend/models.py`, add:

```python
class FeatureRequest(Base):
    __tablename__ = "feature_requests"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    status = Column(String, default="new")  # new | reviewed | planned | done
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User")
```

- [ ] **Step 3: Update auth feature-request endpoint to save to DB**

In `backend/routers/auth.py`, update the `feature_request` function:

```python
@router.post("/feature-request")
def feature_request(data: dict, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    title = (data.get("title") or "").strip()
    description = (data.get("description") or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="Title is required")

    # Save to DB
    from ..models import FeatureRequest as FRModel
    fr = FRModel(user_id=current_user.id, title=title, description=description)
    db.add(fr)
    db.commit()

    # Also send email
    from ..email_service import send_feature_request
    send_feature_request(current_user.username, current_user.email, title, description)
    return {"ok": True}
```

- [ ] **Step 4: Add admin feature-request endpoints**

In `backend/routers/admin.py`, add:

```python
from ..models import FeatureRequest

@router.get("/feature-requests")
def list_feature_requests(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    frs = db.query(FeatureRequest).order_by(FeatureRequest.created_at.desc()).all()
    return [{
        "id": fr.id,
        "user_id": fr.user_id,
        "username": fr.user.username if fr.user else None,
        "title": fr.title,
        "description": fr.description,
        "status": fr.status,
        "created_at": fr.created_at.isoformat() if fr.created_at else None,
    } for fr in frs]


@router.patch("/feature-requests/{fr_id}")
def update_feature_request(fr_id: int, data: dict, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    fr = db.query(FeatureRequest).filter(FeatureRequest.id == fr_id).first()
    if not fr:
        raise HTTPException(status_code=404, detail="Not found")
    if "status" in data:
        fr.status = data["status"]
    db.commit()
    db.refresh(fr)
    return {
        "id": fr.id,
        "title": fr.title,
        "status": fr.status,
    }


@router.delete("/feature-requests/{fr_id}", status_code=204)
def delete_feature_request(fr_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    fr = db.query(FeatureRequest).filter(FeatureRequest.id == fr_id).first()
    if not fr:
        raise HTTPException(status_code=404, detail="Not found")
    db.delete(fr)
    db.commit()
```

- [ ] **Step 5: Run tests**

Run: `cd backend && python -m pytest tests/test_admin.py -v`
Expected: All PASS

- [ ] **Step 6: Run all tests**

Run: `cd backend && python -m pytest tests/ -q`
Expected: All PASS

- [ ] **Step 7: Commit**

```bash
git add backend/models.py backend/routers/admin.py backend/routers/auth.py backend/main.py backend/tests/test_admin.py
git commit -m "feat: add FeatureRequest model + admin feature-request endpoints"
```

---

### Task 6: Frontend — admin layout + auth store update

**Files:**
- Modify: `frontend/store/auth.ts`
- Create: `frontend/app/admin/layout.tsx`

- [ ] **Step 1: Add is_admin to auth store**

In `frontend/store/auth.ts`, update User interface:

```typescript
interface User {
  id: number;
  email: string;
  username: string;
  is_admin: boolean;
}
```

- [ ] **Step 2: Create admin layout**

Create `frontend/app/admin/layout.tsx`:

```typescript
"use client";
import { useEffect } from "react";
import { useRouter, usePathname } from "next/navigation";
import Link from "next/link";
import { useAuthStore } from "@/store/auth";
import { useThemeStore } from "@/store/theme";
import { LayoutDashboard, Users, CreditCard, Lightbulb, ArrowLeft } from "lucide-react";
import { Button } from "@/components/ui/button";

const NAV = [
  { href: "/admin", label: "Dashboard", icon: LayoutDashboard },
  { href: "/admin/users", label: "Users", icon: Users },
  { href: "/admin/feature-requests", label: "Feature Requests", icon: Lightbulb },
];

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  const { user, fetchMe } = useAuthStore();
  const { theme } = useThemeStore();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    document.documentElement.classList.toggle("light", theme === "light");
  }, [theme]);

  useEffect(() => {
    fetchMe().then(() => {});
  }, []);

  useEffect(() => {
    if (user && !user.is_admin) {
      router.push("/dashboard");
    }
  }, [user, router]);

  if (!user || !user.is_admin) return null;

  return (
    <div className="flex h-screen overflow-hidden">
      <aside className="w-56 flex-shrink-0 bg-sidebar border-r border-sidebar-border flex flex-col h-screen">
        <div className="p-5 border-b border-sidebar-border">
          <h1 className="font-bold text-lg text-sidebar-foreground flex items-center gap-2">
            <div className="w-7 h-7 rounded-lg bg-gradient-to-br from-red-500 to-orange-600 flex items-center justify-center text-white text-xs font-bold shrink-0">A</div>
            Admin Panel
          </h1>
          <p className="text-xs text-muted-foreground mt-1">@{user.username}</p>
        </div>

        <nav className="flex-1 overflow-y-auto p-3 space-y-1">
          {NAV.map(({ href, label, icon: Icon }) => {
            const active = pathname === href;
            return (
              <Link
                key={href}
                href={href}
                className={`flex items-center gap-3 px-3 py-2 rounded-lg text-sm transition-colors ${
                  active
                    ? "bg-sidebar-primary text-sidebar-primary-foreground"
                    : "text-sidebar-foreground/60 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
                }`}
              >
                <Icon size={16} />
                {label}
              </Link>
            );
          })}
        </nav>

        <div className="p-3">
          <Link href="/dashboard">
            <Button variant="ghost" className="w-full justify-start gap-3 text-sidebar-foreground/60">
              <ArrowLeft size={16} />
              Back to Dashboard
            </Button>
          </Link>
        </div>
      </aside>

      <main className="flex-1 overflow-auto">
        {children}
      </main>
    </div>
  );
}
```

- [ ] **Step 3: Verify TypeScript compiles**

Run: `cd frontend && npx tsc --noEmit`
Expected: No errors

- [ ] **Step 4: Commit**

```bash
git add frontend/store/auth.ts frontend/app/admin/layout.tsx
git commit -m "feat: add admin layout with sidebar and auth check"
```

---

### Task 7: Frontend — admin dashboard page

**Files:**
- Modify: `frontend/lib/queries.ts`
- Modify: `frontend/lib/types.ts`
- Create: `frontend/app/admin/page.tsx`

- [ ] **Step 1: Add admin types**

In `frontend/lib/types.ts`, add at the end:

```typescript
export interface AdminStats {
  total_users: number;
  verified_users: number;
  active_last_7d: number;
  active_last_30d: number;
  users_by_plan: { free: number; gold: number; max: number };
  total_accounts: number;
  total_trades: number;
  new_users_today: number;
  new_users_this_week: number;
  new_users_this_month: number;
}

export interface AdminUser {
  id: number;
  email: string;
  username: string;
  is_verified: boolean;
  is_active: boolean;
  is_admin: boolean;
  created_at: string;
  account_count: number;
  trade_count: number;
}

export interface PaginatedAdminUsers {
  items: AdminUser[];
  total: number;
  page: number;
  pages: number;
}

export interface AdminFeatureRequest {
  id: number;
  user_id: number;
  username: string | null;
  title: string;
  description: string | null;
  status: string;
  created_at: string | null;
}
```

- [ ] **Step 2: Add admin query hooks**

In `frontend/lib/queries.ts`, add at the end:

```typescript
import { AdminStats, PaginatedAdminUsers, AdminFeatureRequest } from "./types";

// ── Admin ────────────────────────────────────────────────────────────────────
export function useAdminStats() {
  return useQuery({
    queryKey: ["admin", "stats"],
    queryFn: () => api.get<AdminStats>("/admin/stats").then((r) => r.data),
    staleTime: 1000 * 60,
  });
}

export function useAdminUsers(page = 1, search = "", pageSize = 20) {
  return useQuery({
    queryKey: ["admin", "users", page, search, pageSize],
    queryFn: () => {
      const params = new URLSearchParams();
      params.set("page", String(page));
      params.set("page_size", String(pageSize));
      if (search) params.set("search", search);
      return api.get<PaginatedAdminUsers>(`/admin/users?${params}`).then((r) => r.data);
    },
    staleTime: 1000 * 30,
  });
}

export function useAdminFeatureRequests() {
  return useQuery({
    queryKey: ["admin", "feature-requests"],
    queryFn: () => api.get<AdminFeatureRequest[]>("/admin/feature-requests").then((r) => r.data),
    staleTime: 1000 * 60,
  });
}
```

- [ ] **Step 3: Create admin dashboard page**

Create `frontend/app/admin/page.tsx`:

```typescript
"use client";
import { useAdminStats } from "@/lib/queries";
import { Card, CardContent } from "@/components/ui/card";
import { Users, Wallet, TrendingUp, UserPlus, Shield, BarChart3 } from "lucide-react";

export default function AdminDashboard() {
  const { data: stats, isLoading } = useAdminStats();

  if (isLoading) return <div className="p-6 text-muted-foreground">Loading...</div>;

  const cards = [
    { label: "Total Users", value: stats?.total_users ?? 0, icon: Users, color: "text-blue-400" },
    { label: "Verified", value: stats?.verified_users ?? 0, icon: Shield, color: "text-green-400" },
    { label: "New Today", value: stats?.new_users_today ?? 0, icon: UserPlus, color: "text-violet-400" },
    { label: "New This Week", value: stats?.new_users_this_week ?? 0, icon: UserPlus, color: "text-orange-400" },
    { label: "New This Month", value: stats?.new_users_this_month ?? 0, icon: UserPlus, color: "text-cyan-400" },
    { label: "Active (7d)", value: stats?.active_last_7d ?? 0, icon: BarChart3, color: "text-emerald-400" },
    { label: "Total Accounts", value: stats?.total_accounts ?? 0, icon: Wallet, color: "text-yellow-400" },
    { label: "Total Trades", value: stats?.total_trades ?? 0, icon: TrendingUp, color: "text-pink-400" },
  ];

  return (
    <div className="p-6 space-y-6">
      <div>
        <h2 className="text-xl font-bold">Admin Dashboard</h2>
        <p className="text-sm text-muted-foreground">Platform overview</p>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        {cards.map(({ label, value, icon: Icon, color }) => (
          <Card key={label}>
            <CardContent className="p-5">
              <div className="flex items-center justify-between mb-2">
                <p className="text-sm text-muted-foreground">{label}</p>
                <Icon size={16} className={color} />
              </div>
              <p className="text-2xl font-bold">{value}</p>
            </CardContent>
          </Card>
        ))}
      </div>

      {stats && (
        <Card>
          <CardContent className="p-5">
            <p className="text-sm font-semibold text-muted-foreground mb-3">Users by Plan</p>
            <div className="flex gap-6">
              <div><span className="text-2xl font-bold">{stats.users_by_plan.free}</span> <span className="text-sm text-muted-foreground">Free</span></div>
              <div><span className="text-2xl font-bold text-yellow-400">{stats.users_by_plan.gold}</span> <span className="text-sm text-muted-foreground">Gold</span></div>
              <div><span className="text-2xl font-bold text-violet-400">{stats.users_by_plan.max}</span> <span className="text-sm text-muted-foreground">Max</span></div>
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
```

- [ ] **Step 4: Verify TypeScript compiles**

Run: `cd frontend && npx tsc --noEmit`
Expected: No errors

- [ ] **Step 5: Commit**

```bash
git add frontend/lib/types.ts frontend/lib/queries.ts frontend/app/admin/page.tsx
git commit -m "feat: add admin dashboard page with stats cards"
```

---

### Task 8: Frontend — admin users table

**Files:**
- Create: `frontend/app/admin/users/page.tsx`

- [ ] **Step 1: Create users table page**

Create `frontend/app/admin/users/page.tsx`:

```typescript
"use client";
import { useState } from "react";
import Link from "next/link";
import { useAdminUsers } from "@/lib/queries";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Search, ChevronLeft, ChevronRight } from "lucide-react";
import { format } from "date-fns";

export default function AdminUsersPage() {
  const [search, setSearch] = useState("");
  const [searchInput, setSearchInput] = useState("");
  const [page, setPage] = useState(1);
  const { data, isLoading } = useAdminUsers(page, search);

  function handleSearch(e: React.FormEvent) {
    e.preventDefault();
    setSearch(searchInput);
    setPage(1);
  }

  return (
    <div className="p-6 space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-bold">Users</h2>
          <p className="text-sm text-muted-foreground">{data?.total ?? 0} total</p>
        </div>
        <form onSubmit={handleSearch} className="flex gap-2">
          <Input
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder="Search by username or email..."
            className="w-64"
          />
          <Button type="submit" variant="outline" size="sm">
            <Search size={14} />
          </Button>
        </form>
      </div>

      <Card>
        <CardContent className="p-0">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-muted-foreground text-xs">
                <th className="text-left p-3">Username</th>
                <th className="text-left p-3">Email</th>
                <th className="text-center p-3">Verified</th>
                <th className="text-center p-3">Admin</th>
                <th className="text-right p-3">Accounts</th>
                <th className="text-right p-3">Trades</th>
                <th className="text-left p-3">Registered</th>
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                <tr><td colSpan={7} className="text-center p-8 text-muted-foreground">Loading...</td></tr>
              ) : data?.items.length === 0 ? (
                <tr><td colSpan={7} className="text-center p-8 text-muted-foreground">No users found</td></tr>
              ) : data?.items.map((u) => (
                <tr key={u.id} className="border-b border-border/50 hover:bg-muted/50 cursor-pointer transition-colors">
                  <td className="p-3">
                    <Link href={`/admin/users/${u.id}`} className="font-medium hover:text-primary">
                      {u.username}
                    </Link>
                  </td>
                  <td className="p-3 text-muted-foreground">{u.email}</td>
                  <td className="p-3 text-center">
                    {u.is_verified ? <Badge className="bg-green-900/50 text-green-400 border-transparent">Yes</Badge> : <Badge variant="outline">No</Badge>}
                  </td>
                  <td className="p-3 text-center">
                    {u.is_admin ? <Badge className="bg-red-900/50 text-red-400 border-transparent">Admin</Badge> : <span className="text-muted-foreground">—</span>}
                  </td>
                  <td className="p-3 text-right">{u.account_count}</td>
                  <td className="p-3 text-right">{u.trade_count}</td>
                  <td className="p-3 text-muted-foreground text-xs">{format(new Date(u.created_at), "dd.MM.yyyy")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>

      {data && data.pages > 1 && (
        <div className="flex items-center justify-center gap-2">
          <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>
            <ChevronLeft size={14} />
          </Button>
          <span className="text-sm text-muted-foreground">Page {page} of {data.pages}</span>
          <Button variant="outline" size="sm" disabled={page >= data.pages} onClick={() => setPage(page + 1)}>
            <ChevronRight size={14} />
          </Button>
        </div>
      )}
    </div>
  );
}
```

- [ ] **Step 2: Verify TypeScript compiles**

Run: `cd frontend && npx tsc --noEmit`
Expected: No errors

- [ ] **Step 3: Commit**

```bash
git add frontend/app/admin/users/page.tsx
git commit -m "feat: add admin users table with search and pagination"
```

---

### Task 9: Frontend — user detail page

**Files:**
- Create: `frontend/app/admin/users/[id]/page.tsx`

- [ ] **Step 1: Create user detail page**

Create `frontend/app/admin/users/[id]/page.tsx`:

```typescript
"use client";
import { use, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { ArrowLeft, Trash2, Shield, ShieldOff, CheckCircle, XCircle } from "lucide-react";
import { format } from "date-fns";

export default function AdminUserDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();
  const qc = useQueryClient();
  const [loading, setLoading] = useState("");

  const { data: user, isLoading } = useQuery({
    queryKey: ["admin", "user", id],
    queryFn: () => api.get(`/admin/users/${id}`).then((r) => r.data),
  });

  async function action(act: string) {
    setLoading(act);
    try {
      if (act === "delete") {
        if (!confirm("Delete this user and all their data?")) return;
        await api.delete(`/admin/users/${id}`);
        qc.invalidateQueries({ queryKey: ["admin"] });
        router.push("/admin/users");
        return;
      }
      const updates: Record<string, boolean> = {};
      if (act === "verify") updates.is_verified = true;
      if (act === "unverify") updates.is_verified = false;
      if (act === "makeAdmin") updates.is_admin = true;
      if (act === "removeAdmin") updates.is_admin = false;
      if (act === "activate") updates.is_active = true;
      if (act === "deactivate") updates.is_active = false;

      await api.patch(`/admin/users/${id}`, updates);
      qc.invalidateQueries({ queryKey: ["admin", "user", id] });
      qc.invalidateQueries({ queryKey: ["admin", "users"] });
    } finally {
      setLoading("");
    }
  }

  if (isLoading) return <div className="p-6 text-muted-foreground">Loading...</div>;
  if (!user) return <div className="p-6 text-muted-foreground">User not found</div>;

  return (
    <div className="p-6 space-y-6 max-w-3xl">
      <Button variant="ghost" size="sm" onClick={() => router.push("/admin/users")} className="gap-2">
        <ArrowLeft size={14} /> Back to Users
      </Button>

      <div>
        <h2 className="text-xl font-bold">{user.username}</h2>
        <p className="text-sm text-muted-foreground">{user.email}</p>
      </div>

      <div className="flex gap-3 flex-wrap">
        {user.is_verified
          ? <Badge className="bg-green-900/50 text-green-400 border-transparent">Verified</Badge>
          : <Badge variant="outline">Not verified</Badge>}
        {user.is_admin && <Badge className="bg-red-900/50 text-red-400 border-transparent">Admin</Badge>}
        {!user.is_active && <Badge variant="destructive">Deactivated</Badge>}
      </div>

      <Card>
        <CardContent className="p-5 space-y-3">
          <div className="grid grid-cols-2 gap-4 text-sm">
            <div><span className="text-muted-foreground">User ID:</span> <span className="font-medium">{user.id}</span></div>
            <div><span className="text-muted-foreground">Registered:</span> <span className="font-medium">{format(new Date(user.created_at), "dd.MM.yyyy HH:mm")}</span></div>
            <div><span className="text-muted-foreground">Accounts:</span> <span className="font-medium">{user.account_count}</span></div>
            <div><span className="text-muted-foreground">Total Trades:</span> <span className="font-medium">{user.trade_count}</span></div>
          </div>
        </CardContent>
      </Card>

      {user.accounts?.length > 0 && (
        <Card>
          <CardContent className="p-5">
            <p className="text-sm font-semibold text-muted-foreground mb-3">Accounts</p>
            <div className="space-y-2">
              {user.accounts.map((acc: { id: number; name: string; account_type: string; initial_balance: number; current_balance: number | null; trade_count: number }) => (
                <div key={acc.id} className="flex items-center justify-between text-sm py-2 border-b border-border/50 last:border-0">
                  <div>
                    <span className="font-medium">{acc.name}</span>
                    <Badge variant="outline" className="ml-2 text-xs">{acc.account_type}</Badge>
                  </div>
                  <div className="text-right text-muted-foreground">
                    ${(acc.current_balance ?? acc.initial_balance).toLocaleString()} · {acc.trade_count} trades
                  </div>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardContent className="p-5">
          <p className="text-sm font-semibold text-muted-foreground mb-3">Actions</p>
          <div className="flex gap-2 flex-wrap">
            {!user.is_verified ? (
              <Button variant="outline" size="sm" onClick={() => action("verify")} disabled={!!loading}>
                <CheckCircle size={14} className="mr-1.5" /> Verify
              </Button>
            ) : (
              <Button variant="outline" size="sm" onClick={() => action("unverify")} disabled={!!loading}>
                <XCircle size={14} className="mr-1.5" /> Unverify
              </Button>
            )}
            {!user.is_admin ? (
              <Button variant="outline" size="sm" onClick={() => action("makeAdmin")} disabled={!!loading}>
                <Shield size={14} className="mr-1.5" /> Make Admin
              </Button>
            ) : (
              <Button variant="outline" size="sm" onClick={() => action("removeAdmin")} disabled={!!loading}>
                <ShieldOff size={14} className="mr-1.5" /> Remove Admin
              </Button>
            )}
            <Button variant="destructive" size="sm" onClick={() => action("delete")} disabled={!!loading}>
              <Trash2 size={14} className="mr-1.5" /> Delete User
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
```

- [ ] **Step 2: Verify TypeScript compiles**

Run: `cd frontend && npx tsc --noEmit`
Expected: No errors

- [ ] **Step 3: Commit**

```bash
git add frontend/app/admin/users/[id]/page.tsx
git commit -m "feat: add admin user detail page with actions"
```

---

### Task 10: Frontend — feature requests page + final wiring

**Files:**
- Create: `frontend/app/admin/feature-requests/page.tsx`
- Modify: `frontend/app/dashboard/layout.tsx` (add admin link for admin users)

- [ ] **Step 1: Create feature requests page**

Create `frontend/app/admin/feature-requests/page.tsx`:

```typescript
"use client";
import { useAdminFeatureRequests } from "@/lib/queries";
import { useQueryClient } from "@tanstack/react-query";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Trash2 } from "lucide-react";
import { format } from "date-fns";
import api from "@/lib/api";

const STATUS_COLORS: Record<string, string> = {
  new: "bg-blue-900/50 text-blue-400",
  reviewed: "bg-yellow-900/50 text-yellow-400",
  planned: "bg-violet-900/50 text-violet-400",
  done: "bg-green-900/50 text-green-400",
};

export default function AdminFeatureRequestsPage() {
  const { data: requests, isLoading } = useAdminFeatureRequests();
  const qc = useQueryClient();

  async function updateStatus(id: number, status: string) {
    await api.patch(`/admin/feature-requests/${id}`, { status });
    qc.invalidateQueries({ queryKey: ["admin", "feature-requests"] });
  }

  async function deleteRequest(id: number) {
    if (!confirm("Delete this feature request?")) return;
    await api.delete(`/admin/feature-requests/${id}`);
    qc.invalidateQueries({ queryKey: ["admin", "feature-requests"] });
  }

  return (
    <div className="p-6 space-y-4">
      <div>
        <h2 className="text-xl font-bold">Feature Requests</h2>
        <p className="text-sm text-muted-foreground">{requests?.length ?? 0} total</p>
      </div>

      {isLoading ? (
        <p className="text-muted-foreground">Loading...</p>
      ) : requests?.length === 0 ? (
        <Card><CardContent className="p-8 text-center text-muted-foreground">No feature requests yet</CardContent></Card>
      ) : (
        <div className="space-y-3">
          {requests?.map((fr) => (
            <Card key={fr.id}>
              <CardContent className="p-5">
                <div className="flex items-start justify-between">
                  <div className="flex-1">
                    <div className="flex items-center gap-2 mb-1">
                      <p className="font-semibold">{fr.title}</p>
                      <Badge className={`${STATUS_COLORS[fr.status] ?? "bg-muted"} border-transparent text-xs`}>{fr.status}</Badge>
                    </div>
                    <p className="text-xs text-muted-foreground mb-2">
                      by {fr.username ?? "unknown"} · {fr.created_at ? format(new Date(fr.created_at), "dd.MM.yyyy HH:mm") : "—"}
                    </p>
                    {fr.description && <p className="text-sm text-muted-foreground">{fr.description}</p>}
                  </div>
                  <div className="flex items-center gap-1 ml-4 shrink-0">
                    {["new", "reviewed", "planned", "done"].map((s) => (
                      <Button
                        key={s}
                        variant={fr.status === s ? "default" : "ghost"}
                        size="xs"
                        onClick={() => updateStatus(fr.id, s)}
                        className="text-xs"
                      >
                        {s}
                      </Button>
                    ))}
                    <Button variant="ghost" size="xs" onClick={() => deleteRequest(fr.id)} className="text-destructive">
                      <Trash2 size={12} />
                    </Button>
                  </div>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
```

- [ ] **Step 2: Add admin link to dashboard sidebar for admin users**

In `frontend/app/dashboard/layout.tsx`, find the logout button section and add before it:

```typescript
{user?.is_admin && (
  <>
    <Separator className="bg-sidebar-border" />
    <div className="p-3">
      <Link href="/admin">
        <Button variant="ghost" className="w-full justify-start gap-3 text-red-400/60 hover:text-red-400">
          <Shield size={16} />
          Admin Panel
        </Button>
      </Link>
    </div>
  </>
)}
```

Add `Shield` to the lucide-react imports at the top of the file.

- [ ] **Step 3: Verify TypeScript compiles**

Run: `cd frontend && npx tsc --noEmit`
Expected: No errors

- [ ] **Step 4: Run all backend tests**

Run: `cd backend && python -m pytest tests/ -q`
Expected: All PASS

- [ ] **Step 5: Commit**

```bash
git add frontend/app/admin/feature-requests/page.tsx frontend/app/dashboard/layout.tsx
git commit -m "feat: add admin feature requests page + admin link in dashboard sidebar"
```

---

### Task 11: Final integration test

**Files:**
- Modify: `backend/tests/test_admin.py`

- [ ] **Step 1: Run full test suite**

Run: `cd backend && python -m pytest tests/ -v`
Expected: All PASS (existing 142 + new admin tests)

- [ ] **Step 2: Run frontend type check**

Run: `cd frontend && npx tsc --noEmit`
Expected: No errors

- [ ] **Step 3: Final commit**

```bash
git add -A
git commit -m "feat: complete admin panel — dashboard, users, feature requests"
git push origin master
```
